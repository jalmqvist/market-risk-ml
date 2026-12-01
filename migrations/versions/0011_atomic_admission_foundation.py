"""Add private, non-dispatchable admission storage on PostgreSQL."""

from alembic import context, op

revision = "0011_atomic_admission_foundation"
down_revision = "0010_execution_reservations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("""
        DO $$ BEGIN
            IF pg_catalog.current_schema() IS DISTINCT FROM 'public' THEN
                RAISE EXCEPTION 'Expected the public journal schema';
            END IF;
        END $$;
        SET LOCAL search_path = pg_catalog, public, pg_temp;
        CREATE SCHEMA mrml_authority;
        REVOKE ALL ON SCHEMA mrml_authority FROM PUBLIC;

        CREATE FUNCTION mrml_authority.valid_collection(
            rows jsonb, expected_count integer, working boolean
        ) RETURNS boolean
        LANGUAGE sql IMMUTABLE STRICT SET search_path = pg_catalog, pg_temp
        RETURN CASE WHEN jsonb_typeof(rows) = 'array' THEN (
            SELECT count(*) = expected_count
                AND count(DISTINCT item->>'deal_id') = expected_count
                AND coalesce(bool_and(coalesce(
                    jsonb_typeof(item) = 'object'
                    AND jsonb_typeof(item->'deal_id') = 'string'
                    AND item->>'deal_id' ~ '^[A-Za-z0-9._:-]{1,128}$'
                    AND jsonb_typeof(item->'epic') = 'string'
                    AND item->>'epic' ~ '^[A-Z0-9._]{1,64}$'
                    AND item->>'side' IN ('BUY', 'SELL')
                    AND jsonb_typeof(item->'quantity') = 'number'
                    AND CASE WHEN jsonb_typeof(item->'quantity') = 'number'
                        THEN (item->>'quantity')::numeric > 0 ELSE false END
                    AND NOT EXISTS (
                        SELECT FROM jsonb_each(
                            CASE WHEN jsonb_typeof(item) = 'object'
                                THEN item ELSE '{}'::jsonb END
                        ) AS field(key, value)
                        WHERE NOT CASE
                            WHEN key IN ('deal_id', 'epic', 'side', 'quantity')
                                THEN true
                            WHEN key IN (
                                'deal_reference', 'status', 'created_date',
                                'created_date_utc'
                            ) OR (working AND key IN (
                                'order_type', 'time_in_force', 'good_till_date'
                            )) THEN jsonb_typeof(value) IN ('null', 'string')
                                AND length(value::text) <= 258
                            WHEN (working AND key = 'order_level')
                                OR (NOT working AND key = 'open_level')
                                THEN jsonb_typeof(value) IN ('null', 'number')
                            ELSE false END
                    ), false)), true)
            FROM jsonb_array_elements(rows) AS entries(item)
        ) ELSE false END;

        CREATE FUNCTION mrml_authority.collection_digest(manifest jsonb) RETURNS text
        LANGUAGE sql IMMUTABLE STRICT SET search_path = pg_catalog, pg_temp
        RETURN encode(sha256(convert_to(manifest::text, 'UTF8')), 'hex');

        CREATE TABLE mrml_authority.trusted_acquisitions (
            id uuid PRIMARY KEY,
            scope_id uuid NOT NULL REFERENCES public.execution_accounts(id),
            epic text NOT NULL CHECK (epic = 'CS.D.EURUSD.CEEM.IP'),
            contract_version integer NOT NULL CHECK (contract_version = 1),
            provenance text NOT NULL DEFAULT 'UNTRUSTED'
                CHECK (provenance = 'UNTRUSTED'),
            capture_id uuid NOT NULL UNIQUE,
            session_id uuid NOT NULL,
            bound_account_id text NOT NULL,
            account_type text NOT NULL CHECK (account_type = 'CFD'),
            account_currency text NOT NULL CHECK (account_currency = 'SEK'),
            account_active boolean NOT NULL CHECK (account_active),
            authenticated_at timestamptz NOT NULL,
            positions_started_at timestamptz NOT NULL,
            positions_received_at timestamptz NOT NULL,
            orders_started_at timestamptz NOT NULL,
            orders_received_at timestamptz NOT NULL,
            captured_at timestamptz NOT NULL,
            local_valid_until timestamptz NOT NULL,
            broker_quote_at timestamptz,
            positions_count integer NOT NULL CHECK (positions_count >= 0),
            orders_count integer NOT NULL CHECK (orders_count >= 0),
            positions jsonb NOT NULL,
            working_orders jsonb NOT NULL,
            evidence_limitations text[] NOT NULL CHECK (
                cardinality(evidence_limitations) > 0
                AND array_position(evidence_limitations, NULL) IS NULL
                AND evidence_limitations <@ ARRAY[
                    'UNATTESTED_PROVENANCE', 'SEQUENTIAL_EXPOSURE',
                    'SESSION_EXPIRY_UNKNOWN', 'BROKER_TIMESTAMPS_UNVERIFIED',
                    'NATIVE_TERMS_UNVERIFIED'
                ]::text[]
                AND 'UNATTESTED_PROVENANCE' = ANY(evidence_limitations)
            ),
            positions_sha256 text GENERATED ALWAYS AS
                (mrml_authority.collection_digest(positions)) STORED,
            orders_sha256 text GENERATED ALWAYS AS
                (mrml_authority.collection_digest(working_orders)) STORED,
            UNIQUE (scope_id, id),
            CONSTRAINT acquisition_window CHECK (
                isfinite(authenticated_at) AND isfinite(local_valid_until)
                AND authenticated_at <= positions_started_at
                AND positions_started_at <= positions_received_at
                AND positions_received_at <= orders_started_at
                AND orders_started_at <= orders_received_at
                AND orders_received_at <= captured_at
                AND captured_at < local_valid_until
                AND (broker_quote_at IS NULL OR isfinite(broker_quote_at))
            ),
            CHECK (mrml_authority.valid_collection(positions, positions_count, false)),
            CHECK (mrml_authority.valid_collection(working_orders, orders_count, true))
        );

        CREATE FUNCTION mrml_authority.bind_acquisition_scope() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            IF NOT EXISTS (
                SELECT FROM public.execution_accounts
                WHERE id = NEW.scope_id AND provider = 'IG' AND environment = 'demo'
                    AND account_id = NEW.bound_account_id
            ) THEN
                RAISE EXCEPTION 'Acquisition account binding refused'
                    USING ERRCODE = '23503';
            END IF;
            IF pg_catalog.jsonb_typeof(NEW.positions) = 'array'
                AND pg_catalog.jsonb_typeof(NEW.working_orders) = 'array'
                AND EXISTS (
                SELECT FROM pg_catalog.jsonb_array_elements(NEW.positions) AS p(item)
                JOIN pg_catalog.jsonb_array_elements(NEW.working_orders) AS w(item)
                    ON p.item->>'deal_id' = w.item->>'deal_id'
            ) THEN
                RAISE EXCEPTION 'Duplicate acquisition deal identity'
                    USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END;
        $$;
        CREATE TRIGGER bind_acquisition_scope
        BEFORE INSERT ON mrml_authority.trusted_acquisitions
        FOR EACH ROW EXECUTE FUNCTION mrml_authority.bind_acquisition_scope();

        CREATE UNIQUE INDEX uq_execution_approval_decision_binding
            ON public.execution_approvals
            (scope_id, intent_id, authorization_id, operation, fingerprint);

        CREATE TABLE mrml_authority.operational_decisions (
            id uuid PRIMARY KEY,
            scope_id uuid NOT NULL,
            intent_id uuid NOT NULL UNIQUE,
            authorization_id uuid NOT NULL UNIQUE,
            acquisition_id uuid NOT NULL UNIQUE,
            operation text NOT NULL CHECK (operation IN ('OPEN', 'CLOSE')),
            predecessor_id uuid UNIQUE,
            gate_revision integer NOT NULL CHECK (gate_revision >= 0),
            policy_version text NOT NULL CHECK (btrim(policy_version) <> ''),
            profile_version text NOT NULL CHECK (btrim(profile_version) <> ''),
            fingerprint text NOT NULL CHECK (fingerprint ~ '^[0-9a-f]{64}$'),
            decided_at timestamptz NOT NULL,
            expires_at timestamptz NOT NULL,
            UNIQUE (scope_id, id),
            FOREIGN KEY (scope_id, intent_id)
                REFERENCES public.execution_intents(scope_id, id),
            FOREIGN KEY (scope_id, intent_id, authorization_id, operation, fingerprint)
                REFERENCES public.execution_approvals
                (scope_id, intent_id, authorization_id, operation, fingerprint),
            FOREIGN KEY (scope_id, acquisition_id)
                REFERENCES mrml_authority.trusted_acquisitions(scope_id, id),
            FOREIGN KEY (scope_id, predecessor_id)
                REFERENCES mrml_authority.operational_decisions(scope_id, id),
            CHECK ((operation = 'CLOSE') = (predecessor_id IS NOT NULL)),
            CHECK (predecessor_id IS DISTINCT FROM id),
            CHECK (isfinite(decided_at) AND isfinite(expires_at)
                AND decided_at < expires_at),
            CONSTRAINT operational_decisions_disabled CHECK (false)
        );

        CREATE TRIGGER execution_immutable
        BEFORE UPDATE OR DELETE OR TRUNCATE ON mrml_authority.trusted_acquisitions
        FOR EACH STATEMENT EXECUTE FUNCTION public.mrml_execution_immutable();
        CREATE TRIGGER execution_immutable
        BEFORE UPDATE OR DELETE OR TRUNCATE ON mrml_authority.operational_decisions
        FOR EACH STATEMENT EXECUTE FUNCTION public.mrml_execution_immutable();

        REVOKE ALL ON ALL TABLES IN SCHEMA mrml_authority FROM PUBLIC;
        REVOKE ALL ON ALL ROUTINES IN SCHEMA mrml_authority FROM PUBLIC;
    """)


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    if context.is_offline_mode():
        raise RuntimeError(
            "Admission foundation downgrade requires an online emptiness check"
        )
    op.execute("""
        LOCK TABLE mrml_authority.trusted_acquisitions,
            mrml_authority.operational_decisions IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (SELECT FROM mrml_authority.trusted_acquisitions)
                OR EXISTS (SELECT FROM mrml_authority.operational_decisions) THEN
                RAISE EXCEPTION 'Cannot downgrade with immutable admission history';
            END IF;
        END $$;
        DROP TABLE mrml_authority.operational_decisions;
        DROP INDEX public.uq_execution_approval_decision_binding;
        DROP TABLE mrml_authority.trusted_acquisitions;
        DROP FUNCTION mrml_authority.bind_acquisition_scope();
        DROP FUNCTION mrml_authority.collection_digest(jsonb);
        DROP FUNCTION mrml_authority.valid_collection(jsonb, integer, boolean);
        DROP SCHEMA mrml_authority;
    """)
