"""Add the restricted IG demo acquisition provenance contract."""

from alembic import context, op

revision = "0012_protected_acquisition"
down_revision = "0011_atomic_admission_foundation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("""
        SET LOCAL search_path = pg_catalog, public, pg_temp;
        CREATE SCHEMA mrml_acquisition_api;
        REVOKE ALL ON SCHEMA mrml_acquisition_api FROM PUBLIC;

        CREATE TABLE mrml_authority.acquisition_service_scope (
            service_name name PRIMARY KEY
                CHECK (service_name = 'mrml_admission_service'),
            scope_id uuid NOT NULL REFERENCES public.execution_accounts(id)
        );

        CREATE FUNCTION mrml_authority.acquisition_digest(canonical text) RETURNS text
        LANGUAGE sql IMMUTABLE STRICT SET search_path = pg_catalog, pg_temp
        RETURN encode(sha256(convert_to(canonical, 'UTF8')), 'hex');

        CREATE TABLE mrml_authority.acquisition_attestations (
            id uuid PRIMARY KEY,
            scope_id uuid NOT NULL,
            intent_id uuid NOT NULL,
            acquisition_id uuid NOT NULL UNIQUE,
            request_id uuid NOT NULL UNIQUE,
            session_id uuid NOT NULL UNIQUE,
            operator_id uuid NOT NULL,
            service_name name NOT NULL CHECK (service_name = 'mrml_admission_service'),
            contract_version integer NOT NULL CHECK (contract_version = 1),
            attested_at timestamptz NOT NULL,
            positions_sha256 text NOT NULL,
            orders_sha256 text NOT NULL,
            canonical_evidence text NOT NULL,
            evidence_sha256 text GENERATED ALWAYS AS
                (mrml_authority.acquisition_digest(canonical_evidence)) STORED,
            FOREIGN KEY (scope_id, acquisition_id)
                REFERENCES mrml_authority.trusted_acquisitions(scope_id, id),
            FOREIGN KEY (scope_id, intent_id)
                REFERENCES public.execution_intents(scope_id, id)
        );
        CREATE TRIGGER execution_immutable
        BEFORE UPDATE OR DELETE OR TRUNCATE ON mrml_authority.acquisition_attestations
        FOR EACH STATEMENT EXECUTE FUNCTION public.mrml_execution_immutable();

        CREATE FUNCTION mrml_acquisition_api.resolve_intent(target uuid)
        RETURNS TABLE (scope_id uuid, account_id text)
        LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            RETURN QUERY
            SELECT a.id, a.account_id::text
            FROM mrml_authority.acquisition_service_scope AS m
            JOIN public.execution_accounts AS a ON a.id = m.scope_id
            JOIN public.execution_intents AS i ON i.scope_id = a.id
            WHERE m.service_name = session_user AND i.id = target
                AND a.provider = 'IG' AND a.environment = 'demo'
                AND i.request->>'instrument' = 'CS.D.EURUSD.CEEM.IP';
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Protected acquisition scope refused'
                    USING ERRCODE = '42501';
            END IF;
        END;
        $$;

        CREATE FUNCTION mrml_acquisition_api.record_capture(
            target uuid, acquisition uuid, request_identity uuid, session_identity uuid,
            attestation uuid, operator_identity uuid, evidence text
        ) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        DECLARE
            broker_account text;
            scope uuid;
            data jsonb;
            timing jsonb;
            received timestamptz;
            local_deadline timestamptz;
            authenticated timestamptz;
            captured timestamptz;
            position_digest text;
            order_digest text;
        BEGIN
            SELECT r.scope_id, r.account_id INTO STRICT scope, broker_account
            FROM mrml_acquisition_api.resolve_intent(target) AS r;

            IF evidence IS NULL OR octet_length(evidence) > 4000000 THEN
                RAISE EXCEPTION 'Protected acquisition evidence refused';
            END IF;
            BEGIN
                data := evidence::jsonb;
            EXCEPTION WHEN data_exception THEN
                RAISE EXCEPTION 'Protected acquisition evidence encoding refused';
            END;
            IF (data->'identity') IS DISTINCT FROM jsonb_build_object(
                'provider', 'IG', 'environment', 'demo', 'account', broker_account,
                'epic', 'CS.D.EURUSD.CEEM.IP', 'intent', target,
                'acquisition', acquisition, 'request', request_identity,
                'session', session_identity, 'operator', operator_identity
            ) OR data->'version' IS DISTINCT FROM '1'::jsonb
                OR data->>'collector' IS DISTINCT FROM 'E2A-1'
                OR data->>'profile' IS DISTINCT FROM 'EURUSD-MINI-DIAGNOSTIC-1'
                OR data#>>'{market,epic}' IS DISTINCT FROM 'CS.D.EURUSD.CEEM.IP'
                OR data#>>'{market,instrument_type}' IS DISTINCT FROM 'CURRENCIES'
                OR data->'local_session_closed' IS DISTINCT FROM 'true'::jsonb
                OR data#>'{account,active}' IS DISTINCT FROM 'true'::jsonb
                OR data#>>'{account,type}' IS DISTINCT FROM 'CFD'
                OR data#>>'{account,currency}' IS DISTINCT FROM 'SEK'
                OR data->>'coverage' IS DISTINCT FROM 'ACCOUNT_WIDE_SEQUENTIAL'
            THEN
                RAISE EXCEPTION 'Protected acquisition evidence binding refused';
            END IF;

            timing := data->'timing';
            authenticated := (timing->>'authenticated')::timestamptz;
            captured := (timing->>'captured')::timestamptz;
            local_deadline := (timing->>'local_valid_until')::timestamptz;
            received := clock_timestamp();
            IF NOT coalesce(captured <= received AND received < local_deadline
                AND local_deadline <= authenticated + interval '30 seconds', false) THEN
                RAISE EXCEPTION 'Protected acquisition freshness refused';
            END IF;

            INSERT INTO mrml_authority.trusted_acquisitions (
                id, scope_id, epic, contract_version, capture_id, session_id,
                bound_account_id, account_type, account_currency, account_active,
                authenticated_at, positions_started_at, positions_received_at,
                orders_started_at, orders_received_at, captured_at, local_valid_until,
                positions_count, orders_count, positions, working_orders,
                evidence_limitations
            ) VALUES (
                acquisition, scope, 'CS.D.EURUSD.CEEM.IP', 1, request_identity,
                session_identity, broker_account, 'CFD', 'SEK', true, authenticated,
                (timing->>'positions_started')::timestamptz,
                (timing->>'positions_received')::timestamptz,
                (timing->>'orders_started')::timestamptz,
                (timing->>'orders_received')::timestamptz, captured, local_deadline,
                (data->>'positions_count')::integer, (data->>'orders_count')::integer,
                data->'positions', data->'working_orders',
                ARRAY['UNATTESTED_PROVENANCE', 'SEQUENTIAL_EXPOSURE',
                    'SESSION_EXPIRY_UNKNOWN', 'BROKER_TIMESTAMPS_UNVERIFIED',
                    'NATIVE_TERMS_UNVERIFIED']
            )
            RETURNING positions_sha256, orders_sha256
                INTO position_digest, order_digest;

            received := clock_timestamp();
            INSERT INTO mrml_authority.acquisition_attestations (
                id, scope_id, intent_id, acquisition_id, request_id, session_id,
                operator_id, service_name, contract_version, attested_at,
                positions_sha256, orders_sha256, canonical_evidence
            ) VALUES (
                attestation, scope, target, acquisition, request_identity,
                session_identity, operator_identity, session_user, 1, received,
                position_digest, order_digest, evidence
            );
            IF clock_timestamp() >= local_deadline THEN
                RAISE EXCEPTION 'Protected acquisition freshness refused';
            END IF;
        EXCEPTION WHEN integrity_constraint_violation OR data_exception THEN
            RAISE EXCEPTION 'Protected acquisition storage refused'
                USING ERRCODE = SQLSTATE;
        END;
        $$;

        REVOKE ALL ON TABLE mrml_authority.acquisition_service_scope,
            mrml_authority.acquisition_attestations FROM PUBLIC;
        REVOKE ALL ON FUNCTION mrml_authority.acquisition_digest(text) FROM PUBLIC;
        REVOKE ALL ON ALL ROUTINES IN SCHEMA mrml_acquisition_api FROM PUBLIC;
    """)


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    if context.is_offline_mode():
        raise RuntimeError("Protected acquisition downgrade requires an online check")
    op.execute("""
        LOCK TABLE mrml_authority.acquisition_attestations,
            mrml_authority.acquisition_service_scope IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (SELECT FROM mrml_authority.acquisition_attestations)
                OR EXISTS (SELECT FROM mrml_authority.acquisition_service_scope) THEN
                RAISE EXCEPTION 'Protected history or configuration prevents downgrade';
            END IF;
        END $$;
        DROP FUNCTION mrml_acquisition_api.record_capture(
            uuid, uuid, uuid, uuid, uuid, uuid, text
        );
        DROP FUNCTION mrml_acquisition_api.resolve_intent(uuid);
        DROP SCHEMA mrml_acquisition_api;
        DO $$ BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'mrml_admission_owner') THEN
                REVOKE USAGE ON SCHEMA public, mrml_authority FROM mrml_admission_owner;
                REVOKE SELECT (id, provider, environment, account_id)
                    ON public.execution_accounts FROM mrml_admission_owner;
                REVOKE SELECT (id, scope_id, request)
                    ON public.execution_intents FROM mrml_admission_owner;
                REVOKE INSERT, SELECT (positions_sha256, orders_sha256)
                    ON mrml_authority.trusted_acquisitions FROM mrml_admission_owner;
                REVOKE EXECUTE ON FUNCTION mrml_authority.collection_digest(jsonb),
                    mrml_authority.valid_collection(jsonb, integer, boolean)
                    FROM mrml_admission_owner;
            END IF;
        END $$;
        DROP TABLE mrml_authority.acquisition_attestations;
        DROP FUNCTION mrml_authority.acquisition_digest(text);
        DROP TABLE mrml_authority.acquisition_service_scope;
    """)
