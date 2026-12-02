"""Serialize account writers and bind parked operational decision facts."""

from alembic import context, op

revision = "0013_account_integrity"
down_revision = "0012_protected_acquisition"
branch_labels = None
depends_on = None

_SERIALIZED_INSERTS = (
    "public.execution_approvals",
    "public.broker_observations",
    "public.broker_assessments",
    "public.broker_assessment_inputs",
    "public.broker_gate_transitions",
    "mrml_authority.trusted_acquisitions",
    "mrml_authority.acquisition_attestations",
    "mrml_authority.operational_decisions",
)

# The 0009 issuer checks its confirmation clock after the account and intent locks.
# Keep the original deadline and restore the original lock sequence on downgrade.
_ISSUER = """
CREATE OR REPLACE FUNCTION public.mrml_issue_approval(
    p_intent uuid, p_authorization uuid, p_account text, p_canonical text,
    p_fingerprint text, p_operator text, p_started timestamptz
) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    bound_scope uuid;
    bound_operation text;
    issued timestamptz;
BEGIN
    IF session_user <> 'mrml_issuer' THEN
        RAISE EXCEPTION 'Issuer login required' USING ERRCODE = '42501';
    END IF;
    SELECT i.scope_id, i.operation INTO bound_scope, bound_operation
    FROM public.execution_intents i
    JOIN public.execution_accounts a ON a.id = i.scope_id
    WHERE i.id = p_intent AND a.provider = 'IG' AND a.environment = 'demo'
        AND a.account_id = p_account
        AND i.authorization_id = p_authorization::text
        AND i.operation = i.request->>'operation'
        AND i.request->>'version' = '1'
        AND i.request->>'instrument' = 'CS.D.EURUSD.CEEM.IP'
        AND i.request::jsonb = p_canonical::jsonb
        AND i.fingerprint = p_fingerprint
        AND i.fingerprint =
            encode(sha256(convert_to(p_canonical, 'UTF8')), 'hex');
    IF NOT FOUND OR p_operator IS NULL
        OR length(p_operator) NOT BETWEEN 1 AND 128
    THEN
        RAISE EXCEPTION 'Approval binding refused' USING ERRCODE = '22023';
    END IF;

{account_lock}    -- Serialize concurrent attempts for this intent before checking time.
    PERFORM pg_advisory_xact_lock(hashtextextended(p_intent::text, 51831));
    issued := clock_timestamp();
    IF p_started IS NULL OR issued < p_started
        OR issued >= p_started + interval '60 seconds' THEN
        RAISE EXCEPTION 'Confirmation expired' USING ERRCODE = '22023';
    END IF;
    INSERT INTO public.execution_approvals (
        authorization_id, intent_id, scope_id, account_id, operation,
        canonical_request, fingerprint, operator, confirmation,
        issued_at, expires_at
    ) VALUES (
        p_authorization, p_intent, bound_scope, p_account, bound_operation,
        p_canonical, p_fingerprint, p_operator, 'CONFIRMED', issued,
        p_started + interval '5 minutes'
    ) ON CONFLICT DO NOTHING;
END;
$$;
"""


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("""
        CREATE FUNCTION mrml_authority.lock_account(target uuid) RETURNS void
        LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            IF current_setting('transaction_isolation') <> 'read committed' THEN
                RAISE EXCEPTION 'Account serialization requires read committed'
                    USING ERRCODE = '22023';
            END IF;
            PERFORM a.id FROM public.execution_accounts AS a
                WHERE a.id = target FOR UPDATE;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Execution account scope not found'
                    USING ERRCODE = '23503';
            END IF;
        END;
        $$;

        CREATE FUNCTION mrml_authority.serialize_scoped_insert() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            PERFORM mrml_authority.lock_account(NEW.scope_id);
            RETURN NEW;
        END;
        $$;

        CREATE FUNCTION mrml_authority.check_capture_mapping() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            -- The preceding insert trigger holds the account. This query sees a
            -- fresh snapshot even if record_capture resolved scope before waiting.
            IF session_user = 'mrml_admission_service' AND NOT EXISTS (
                SELECT FROM mrml_authority.acquisition_service_scope
                WHERE service_name = session_user AND scope_id = NEW.scope_id
            ) THEN
                RAISE EXCEPTION 'Protected acquisition scope changed'
                    USING ERRCODE = '42501';
            END IF;
            RETURN NEW;
        END;
        $$;

        CREATE FUNCTION mrml_authority.serialize_scope_mapping() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            IF TG_OP = 'UPDATE' AND (
                OLD.scope_id IS DISTINCT FROM NEW.scope_id
                OR OLD.service_name IS DISTINCT FROM NEW.service_name
            ) THEN
                RAISE EXCEPTION
                    'Acquisition mapping reassignment requires delete/insert'
                    USING ERRCODE = '22023';
            END IF;
            IF TG_OP = 'DELETE' THEN
                PERFORM mrml_authority.lock_account(OLD.scope_id);
                RETURN OLD;
            END IF;
            PERFORM mrml_authority.lock_account(NEW.scope_id);
            RETURN NEW;
        END;
        $$;

        REVOKE ALL ON FUNCTION mrml_authority.lock_account(uuid),
            mrml_authority.serialize_scoped_insert(),
            mrml_authority.check_capture_mapping(),
            mrml_authority.serialize_scope_mapping() FROM PUBLIC;

        CREATE TRIGGER check_capture_mapping
        BEFORE INSERT ON mrml_authority.trusted_acquisitions
        FOR EACH ROW EXECUTE FUNCTION mrml_authority.check_capture_mapping();

        CREATE TRIGGER serialize_scope_mapping
        BEFORE INSERT OR UPDATE OR DELETE ON mrml_authority.acquisition_service_scope
        FOR EACH ROW EXECUTE FUNCTION mrml_authority.serialize_scope_mapping();

        CREATE TRIGGER reject_mapping_truncate
        BEFORE TRUNCATE
            ON mrml_authority.acquisition_service_scope
        FOR EACH STATEMENT EXECUTE FUNCTION public.mrml_execution_immutable();

        ALTER TABLE public.execution_claims
            ADD COLUMN operational_decision_id uuid,
            ADD CONSTRAINT uq_claim_decision_binding
                UNIQUE (scope_id, intent_id, id, operational_decision_id);
        ALTER TABLE public.execution_approvals
            ADD CONSTRAINT uq_approval_time_binding
                UNIQUE (scope_id, authorization_id, issued_at, expires_at);
        ALTER TABLE public.execution_reservations
            ADD CONSTRAINT uq_reservation_decision_binding
                UNIQUE (id, scope_id, authorization_id, gate_revision, decided_at);
        ALTER TABLE mrml_authority.acquisition_attestations
            ADD CONSTRAINT uq_attestation_decision_binding
                UNIQUE (scope_id, intent_id, acquisition_id, id, attested_at);
        ALTER TABLE mrml_authority.trusted_acquisitions
            ADD CONSTRAINT uq_acquisition_time_binding
                UNIQUE (scope_id, id, captured_at, local_valid_until);

        ALTER TABLE mrml_authority.operational_decisions
            ADD COLUMN attestation_id uuid NOT NULL UNIQUE,
            ADD COLUMN reservation_id uuid NOT NULL UNIQUE,
            ADD COLUMN claim_id uuid NOT NULL UNIQUE,
            ADD COLUMN approval_issued_at timestamptz NOT NULL,
            ADD COLUMN approval_expires_at timestamptz NOT NULL,
            ADD COLUMN acquisition_captured_at timestamptz NOT NULL,
            ADD COLUMN acquisition_attested_at timestamptz NOT NULL,
            ADD COLUMN acquisition_valid_until timestamptz NOT NULL,
            ADD CONSTRAINT uq_decision_claim_binding
                UNIQUE (scope_id, intent_id, claim_id, id),
            ADD CONSTRAINT fk_decision_attestation
                FOREIGN KEY (scope_id, intent_id, acquisition_id, attestation_id,
                    acquisition_attested_at)
                REFERENCES mrml_authority.acquisition_attestations
                    (scope_id, intent_id, acquisition_id, id, attested_at),
            ADD CONSTRAINT fk_decision_reservation
                FOREIGN KEY (reservation_id, scope_id, authorization_id,
                    gate_revision, decided_at)
                REFERENCES public.execution_reservations
                    (id, scope_id, authorization_id, gate_revision, decided_at),
            ADD CONSTRAINT fk_decision_approval_time
                FOREIGN KEY (scope_id, authorization_id,
                    approval_issued_at, approval_expires_at)
                REFERENCES public.execution_approvals
                    (scope_id, authorization_id, issued_at, expires_at),
            ADD CONSTRAINT fk_decision_acquisition_time
                FOREIGN KEY (scope_id, acquisition_id, acquisition_captured_at,
                    acquisition_valid_until)
                REFERENCES mrml_authority.trusted_acquisitions
                    (scope_id, id, captured_at, local_valid_until),
            ADD CONSTRAINT ck_decision_acquisition_order CHECK (
                isfinite(acquisition_captured_at) AND isfinite(acquisition_attested_at)
                AND acquisition_captured_at <= acquisition_attested_at
                AND acquisition_attested_at <= decided_at
            ),
            ADD CONSTRAINT ck_decision_effective_window CHECK (
                isfinite(approval_issued_at) AND isfinite(approval_expires_at)
                AND approval_issued_at <= decided_at
                AND expires_at <= approval_expires_at
                AND expires_at <= acquisition_valid_until
            ),
            ADD CONSTRAINT fk_decision_claim
                FOREIGN KEY (scope_id, intent_id, claim_id, id)
                REFERENCES public.execution_claims
                    (scope_id, intent_id, id, operational_decision_id)
                DEFERRABLE INITIALLY DEFERRED;
        ALTER TABLE public.execution_claims
            ADD CONSTRAINT fk_claim_operational_decision
                FOREIGN KEY (scope_id, intent_id, id, operational_decision_id)
                REFERENCES mrml_authority.operational_decisions
                    (scope_id, intent_id, claim_id, id)
                DEFERRABLE INITIALLY DEFERRED;
    """)
    # PostgreSQL fires BEFORE triggers in name order. Lock before existing checks.
    for table in _SERIALIZED_INSERTS:
        op.execute(f"""
            CREATE TRIGGER account_serialization BEFORE INSERT ON {table}
            FOR EACH ROW EXECUTE FUNCTION mrml_authority.serialize_scoped_insert()
        """)
    op.execute(
        _ISSUER.format(
            account_lock="    PERFORM mrml_authority.lock_account(bound_scope);\n"
        )
    )


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    if context.is_offline_mode():
        raise RuntimeError(
            "Account integrity downgrade requires an online history check"
        )
    op.execute("""
        LOCK TABLE public.execution_claims, mrml_authority.operational_decisions
            IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (
                SELECT FROM public.execution_claims
                WHERE operational_decision_id IS NOT NULL
            ) OR EXISTS (SELECT FROM mrml_authority.operational_decisions) THEN
                RAISE EXCEPTION
                    'Cannot downgrade with operational decision or claim history';
            END IF;
        END $$;
        ALTER TABLE public.execution_claims
            DROP CONSTRAINT fk_claim_operational_decision;
        ALTER TABLE mrml_authority.operational_decisions
            DROP COLUMN claim_id,
            DROP COLUMN reservation_id,
            DROP COLUMN attestation_id,
            DROP COLUMN approval_issued_at,
            DROP COLUMN approval_expires_at,
            DROP COLUMN acquisition_captured_at,
            DROP COLUMN acquisition_attested_at,
            DROP COLUMN acquisition_valid_until;
        ALTER TABLE public.execution_claims DROP COLUMN operational_decision_id;
        ALTER TABLE public.execution_approvals DROP CONSTRAINT uq_approval_time_binding;
        ALTER TABLE public.execution_reservations
            DROP CONSTRAINT uq_reservation_decision_binding;
        ALTER TABLE mrml_authority.acquisition_attestations
            DROP CONSTRAINT uq_attestation_decision_binding;
        ALTER TABLE mrml_authority.trusted_acquisitions
            DROP CONSTRAINT uq_acquisition_time_binding;
        DROP TRIGGER reject_mapping_truncate
            ON mrml_authority.acquisition_service_scope;
        DROP TRIGGER serialize_scope_mapping
            ON mrml_authority.acquisition_service_scope;
        DROP TRIGGER check_capture_mapping ON mrml_authority.trusted_acquisitions;
    """)
    for table in _SERIALIZED_INSERTS:
        op.execute(f"DROP TRIGGER account_serialization ON {table}")
    op.execute(_ISSUER.format(account_lock=""))
    op.execute("""
        DROP FUNCTION mrml_authority.serialize_scope_mapping();
        DROP FUNCTION mrml_authority.check_capture_mapping();
        DROP FUNCTION mrml_authority.serialize_scoped_insert();
        DROP FUNCTION mrml_authority.lock_account(uuid);
    """)
