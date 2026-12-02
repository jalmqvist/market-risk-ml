"""Bind protected approval issuance to a stable, scoped principal."""

from alembic import context, op

revision = "0014_admission_principals"
down_revision = "0013_account_integrity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("""
        CREATE TABLE mrml_authority.operator_principals (
            scope_id uuid NOT NULL REFERENCES public.execution_accounts(id),
            issuer_operator text NOT NULL CHECK (
                length(issuer_operator) BETWEEN 1 AND 128
                AND btrim(issuer_operator) <> ''
            ),
            principal_id uuid NOT NULL CHECK (
                principal_id <> '00000000-0000-0000-0000-000000000000'
            ),
            active boolean NOT NULL DEFAULT true,
            PRIMARY KEY (scope_id, issuer_operator),
            UNIQUE (scope_id, principal_id)
        );

        CREATE FUNCTION mrml_authority.retire_operator_principal() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            IF NOT OLD.active OR NEW.active OR
                (OLD.scope_id, OLD.issuer_operator, OLD.principal_id)
                IS DISTINCT FROM
                (NEW.scope_id, NEW.issuer_operator, NEW.principal_id) THEN
                RAISE EXCEPTION 'Operator identity permits permanent retirement only'
                    USING ERRCODE = '23514';
            END IF;
            PERFORM mrml_authority.lock_account(OLD.scope_id);
            RETURN NEW;
        END;
        $$;
        CREATE TRIGGER account_serialization BEFORE INSERT
        ON mrml_authority.operator_principals
        FOR EACH ROW EXECUTE FUNCTION mrml_authority.serialize_scoped_insert();
        CREATE TRIGGER retire_operator_principal BEFORE UPDATE
        ON mrml_authority.operator_principals
        FOR EACH ROW EXECUTE FUNCTION mrml_authority.retire_operator_principal();
        CREATE TRIGGER execution_immutable BEFORE DELETE OR TRUNCATE
        ON mrml_authority.operator_principals
        FOR EACH STATEMENT EXECUTE FUNCTION public.mrml_execution_immutable();

        CREATE TABLE mrml_authority.approval_principals (
            authorization_id uuid PRIMARY KEY,
            scope_id uuid NOT NULL,
            principal_id uuid NOT NULL,
            issued_at timestamptz NOT NULL,
            expires_at timestamptz NOT NULL,
            UNIQUE (scope_id, authorization_id, principal_id),
            FOREIGN KEY (scope_id, authorization_id, issued_at, expires_at)
                REFERENCES public.execution_approvals
                    (scope_id, authorization_id, issued_at, expires_at),
            FOREIGN KEY (scope_id, principal_id)
                REFERENCES mrml_authority.operator_principals (scope_id, principal_id)
        );
        CREATE TRIGGER account_serialization BEFORE INSERT
        ON mrml_authority.approval_principals
        FOR EACH ROW EXECUTE FUNCTION mrml_authority.serialize_scoped_insert();
        CREATE TRIGGER execution_immutable BEFORE UPDATE OR DELETE OR TRUNCATE
        ON mrml_authority.approval_principals
        FOR EACH STATEMENT EXECUTE FUNCTION public.mrml_execution_immutable();

        CREATE FUNCTION mrml_authority.bind_issued_principal() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            -- 0013 already holds the account lock before protected issuance.
            IF session_user = 'mrml_issuer' THEN
                INSERT INTO mrml_authority.approval_principals
                    (authorization_id, scope_id, principal_id, issued_at, expires_at)
                SELECT NEW.authorization_id, p.scope_id, p.principal_id,
                    NEW.issued_at, NEW.expires_at
                FROM mrml_authority.operator_principals p
                WHERE p.scope_id = NEW.scope_id AND p.active
                    AND p.issuer_operator = NEW.operator;
            END IF;
            RETURN NEW;
        END;
        $$;
        CREATE TRIGGER bind_issued_principal AFTER INSERT ON public.execution_approvals
        FOR EACH ROW EXECUTE FUNCTION mrml_authority.bind_issued_principal();

        ALTER TABLE mrml_authority.acquisition_attestations
            ADD CONSTRAINT uq_attestation_operator_binding
                UNIQUE (scope_id, id, operator_id);
        CREATE UNIQUE INDEX uq_observation_admission_binding
            ON public.broker_observations (scope_id, id, kind, digest);

        ALTER TABLE mrml_authority.operational_decisions
            ADD COLUMN principal_id uuid,
            ADD COLUMN positions_id uuid,
            ADD COLUMN positions_digest text,
            ADD COLUMN positions_kind text GENERATED ALWAYS AS ('POSITIONS') STORED,
            ADD COLUMN orders_id uuid,
            ADD COLUMN orders_digest text,
            ADD COLUMN orders_kind text GENERATED ALWAYS AS ('WORKING_ORDERS') STORED,
            ADD COLUMN exposure_valid_until timestamptz,
            ADD COLUMN monotonic_valid_until timestamptz,
            ADD COLUMN manifest_version integer,
            ADD CONSTRAINT operational_write_context_required CHECK (
                principal_id IS NOT NULL AND manifest_version IS NOT NULL
                AND manifest_version = 1
                AND positions_id IS NOT NULL AND positions_digest IS NOT NULL
                AND orders_id IS NOT NULL AND orders_digest IS NOT NULL
                AND positions_digest ~ '^[0-9a-f]{64}$'
                AND orders_digest ~ '^[0-9a-f]{64}$'
                AND exposure_valid_until IS NOT NULL
                AND isfinite(exposure_valid_until)
                AND expires_at <= exposure_valid_until
                AND monotonic_valid_until IS NOT NULL
                AND isfinite(monotonic_valid_until)
                AND expires_at <= monotonic_valid_until
            ),
            ADD CONSTRAINT fk_decision_issued_principal
                FOREIGN KEY (scope_id, authorization_id, principal_id)
                REFERENCES mrml_authority.approval_principals
                    (scope_id, authorization_id, principal_id),
            ADD CONSTRAINT fk_decision_attested_principal
                FOREIGN KEY (scope_id, attestation_id, principal_id)
                REFERENCES mrml_authority.acquisition_attestations
                    (scope_id, id, operator_id),
            ADD CONSTRAINT fk_decision_positions
                FOREIGN KEY (scope_id, positions_id, positions_kind, positions_digest)
                REFERENCES public.broker_observations (scope_id, id, kind, digest),
            ADD CONSTRAINT fk_decision_orders
                FOREIGN KEY (scope_id, orders_id, orders_kind, orders_digest)
                REFERENCES public.broker_observations (scope_id, id, kind, digest);

        REVOKE ALL ON mrml_authority.operator_principals,
            mrml_authority.approval_principals FROM PUBLIC;
        REVOKE ALL ON FUNCTION mrml_authority.retire_operator_principal(),
            mrml_authority.bind_issued_principal() FROM PUBLIC;
    """)


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    if context.is_offline_mode():
        raise RuntimeError("Principal downgrade requires an online history check")
    op.execute("""
        LOCK TABLE public.execution_approvals, mrml_authority.operator_principals,
            mrml_authority.approval_principals, mrml_authority.operational_decisions
            IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (SELECT FROM mrml_authority.operator_principals)
                OR EXISTS (SELECT FROM mrml_authority.approval_principals)
                OR EXISTS (SELECT FROM mrml_authority.operational_decisions) THEN
                RAISE EXCEPTION 'Cannot downgrade with principal or decision history';
            END IF;
        END $$;
        ALTER TABLE mrml_authority.operational_decisions
            DROP COLUMN principal_id,
            DROP COLUMN positions_id, DROP COLUMN positions_digest,
            DROP COLUMN positions_kind,
            DROP COLUMN orders_id, DROP COLUMN orders_digest, DROP COLUMN orders_kind,
            DROP COLUMN exposure_valid_until, DROP COLUMN monotonic_valid_until,
            DROP COLUMN manifest_version;
        DROP INDEX public.uq_observation_admission_binding;
        ALTER TABLE mrml_authority.acquisition_attestations
            DROP CONSTRAINT uq_attestation_operator_binding;
        DROP TRIGGER bind_issued_principal ON public.execution_approvals;
        DROP TABLE mrml_authority.approval_principals;
        DROP TABLE mrml_authority.operator_principals;
        DROP FUNCTION mrml_authority.bind_issued_principal();
        DROP FUNCTION mrml_authority.retire_operator_principal();
    """)
