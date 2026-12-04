"""Install the independent, diagnostic-only protected native evidence contract."""

from alembic import context, op

revision = "0015_native_evidence"
down_revision = "0014_admission_principals"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("""
        CREATE TABLE mrml_authority.native_evidence (
            id uuid PRIMARY KEY,
            scope_id uuid NOT NULL,
            intent_id uuid NOT NULL,
            operator_id uuid NOT NULL,
            acquisition_id uuid NOT NULL UNIQUE,
            request_id uuid NOT NULL UNIQUE,
            session_id uuid NOT NULL UNIQUE,
            service_name name NOT NULL CHECK (service_name = 'mrml_admission_service'),
            contract text NOT NULL CHECK (contract = 'ig-demo-mini-native-evidence-v1'),
            intent_sha256 text NOT NULL CHECK (intent_sha256 ~ '^[0-9a-f]{64}$'),
            policy_sha256 text NOT NULL CHECK (policy_sha256 ~ '^[0-9a-f]{64}$'),
            authenticated_at timestamptz NOT NULL,
            completed_at timestamptz NOT NULL,
            assessed_at timestamptz NOT NULL,
            attested_at timestamptz NOT NULL,
            recorded_at timestamptz NOT NULL,
            record_before timestamptz NOT NULL,
            canonical_evidence text NOT NULL CHECK (
                octet_length(canonical_evidence) BETWEEN 1 AND 4000000
            ),
            evidence_sha256 text GENERATED ALWAYS AS
                (mrml_authority.acquisition_digest(canonical_evidence)) STORED,
            UNIQUE (scope_id, intent_id, id),
            FOREIGN KEY (scope_id, intent_id)
                REFERENCES public.execution_intents(scope_id, id),
            FOREIGN KEY (scope_id, operator_id)
                REFERENCES mrml_authority.operator_principals(scope_id, principal_id),
            CHECK (
                isfinite(authenticated_at) AND authenticated_at <= completed_at
                AND completed_at <= assessed_at AND assessed_at <= attested_at
                AND attested_at <= recorded_at AND recorded_at < record_before
                AND record_before <= authenticated_at + interval '30 seconds'
            )
        );
        CREATE TRIGGER a_account_serialization BEFORE INSERT
        ON mrml_authority.native_evidence
        FOR EACH ROW EXECUTE FUNCTION mrml_authority.serialize_scoped_insert();
        CREATE TRIGGER execution_immutable BEFORE UPDATE OR DELETE OR TRUNCATE
        ON mrml_authority.native_evidence
        FOR EACH STATEMENT EXECUTE FUNCTION public.mrml_execution_immutable();

        CREATE FUNCTION mrml_acquisition_api.resolve_native_intent(
            target uuid, principal uuid
        ) RETURNS TABLE (
            id uuid, scope_id uuid, account_id text, operation text, request json,
            fingerprint text, request_reference text,
            quantity numeric, level numeric, stop_level numeric, stop_distance numeric,
            limit_level numeric, limit_distance numeric
        ) LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            RETURN QUERY
            SELECT i.id, i.scope_id, r.account_id, i.operation::text, i.request,
                i.fingerprint::text, i.request_reference::text,
                i.quantity, i.level, i.stop_level, i.stop_distance,
                i.limit_level, i.limit_distance
            FROM mrml_acquisition_api.resolve_intent(target) r
            JOIN public.execution_intents i ON (i.scope_id, i.id) = (r.scope_id, target)
            JOIN mrml_authority.operator_principals p ON p.scope_id = i.scope_id
            WHERE session_user = 'mrml_admission_service'
                AND p.principal_id = principal AND p.active
                AND i.operation = 'OPEN'
                AND i.request::text IS JSON OBJECT WITH UNIQUE KEYS
                AND i.request::jsonb @> '{
                    "version": 2, "operation": "OPEN", "order_type": "MARKET",
                    "instrument": "CS.D.EURUSD.CEEM.IP", "expiry": "-",
                    "currency": "USD",
                    "quantity": "0.1", "stop_distance": "100",
                    "stop_distance_unit": "CONVENTIONAL_PIPS",
                    "guaranteed_stop": false, "force_open": true, "level": null,
                    "stop_level": null, "limit_level": null, "limit_distance": null,
                    "target_deal_id": null, "time_in_force": null
                }'::jsonb
                AND i.request->>'side' IN ('BUY', 'SELL')
                AND i.quantity = 0.1 AND i.stop_distance = 100
                AND i.level IS NULL AND i.stop_level IS NULL
                AND i.limit_level IS NULL AND i.limit_distance IS NULL;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Protected native intent or principal refused'
                    USING ERRCODE = '42501';
            END IF;
        END;
        $$;

        CREATE FUNCTION mrml_authority.check_native_binding() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
        DECLARE
            resolved record;
            data jsonb := NEW.canonical_evidence::jsonb;
            capture jsonb := data->'capture';
            times jsonb;
            label text;
            first_at timestamptz;
            last_at timestamptz := (capture->>'started_at')::timestamptz;
        BEGIN
            -- The serialization trigger runs first. Re-resolve on a fresh
            -- snapshot after waiting, including mapping and active principal.
            SELECT * INTO STRICT resolved
            FROM mrml_acquisition_api.resolve_native_intent(
                NEW.intent_id, NEW.operator_id
            );
            IF resolved.scope_id IS DISTINCT FROM NEW.scope_id
                OR resolved.fingerprint IS DISTINCT FROM NEW.intent_sha256
                OR (data->>'canonical_intent')::jsonb
                    IS DISTINCT FROM resolved.request::jsonb
                OR mrml_authority.acquisition_digest(data->>'canonical_intent')
                    IS DISTINCT FROM NEW.intent_sha256
                OR data->'identity' IS DISTINCT FROM jsonb_build_object(
                    'scope_id', NEW.scope_id, 'scope', jsonb_build_object(
                        'provider', 'IG', 'environment', 'demo',
                        'account_id', resolved.account_id
                    ), 'intent_id', NEW.intent_id, 'intent_sha256', NEW.intent_sha256,
                    'operator_id', NEW.operator_id, 'service', NEW.service_name,
                    'acquisition_id', NEW.acquisition_id, 'request_id', NEW.request_id,
                    'session_id', NEW.session_id, 'attestation_id', NEW.id
                )
                OR capture->'account_scope' IS DISTINCT FROM jsonb_build_object(
                    'scope', data#>'{identity,scope}', 'currency', 'SEK'
                )
                OR capture#>>'{account,account_id}' IS DISTINCT FROM resolved.account_id
                OR capture#>>'{account,currency}' IS DISTINCT FROM 'SEK'
                OR capture#>>'{account,account_type}' IS DISTINCT FROM 'CFD'
                OR capture#>>'{account,status}' IS DISTINCT FROM 'ENABLED'
                OR capture#>'{account,active}' IS DISTINCT FROM 'true'::jsonb
                OR capture->>'coverage' IS DISTINCT FROM 'ACCOUNT_WIDE_SEQUENTIAL'
                OR data#>>'{clock,evaluated_at}' IS DISTINCT FROM data->>'assessed_at'
                OR data#>'{clock,relative_utc_error}' IS DISTINCT FROM 'null'::jsonb
                OR data#>>'{result,outcome}' IS DISTINCT FROM 'refused'
                OR data#>'{result,operational_authorization}'
                    IS DISTINCT FROM 'null'::jsonb
                OR data#>'{result,remaining_validity}' IS DISTINCT FROM 'null'::jsonb
                OR NOT coalesce(NEW.authenticated_at <= last_at, false)
            THEN
                RAISE EXCEPTION 'Protected native evidence binding refused';
            END IF;
            FOREACH label IN ARRAY ARRAY[
                'account_timing', 'market_v2_timing', 'market_v4_timing',
                'positions_timing', 'orders_timing'
            ] LOOP
                times := capture->label;
                first_at := (times->>'started_at')::timestamptz;
                IF NOT coalesce(last_at <= first_at, false) THEN
                    RAISE EXCEPTION 'Protected native evidence read order refused';
                END IF;
                last_at := (times->>'received_at')::timestamptz;
                IF NOT coalesce(first_at <= last_at AND last_at <= NEW.completed_at,
                    false) THEN
                    RAISE EXCEPTION 'Protected native evidence read timing refused';
                END IF;
            END LOOP;
            NEW.attested_at := clock_timestamp();
            NEW.recorded_at := clock_timestamp();
            RETURN NEW;
        END;
        $$;
        CREATE TRIGGER b_validate_binding BEFORE INSERT
        ON mrml_authority.native_evidence
        FOR EACH ROW EXECUTE FUNCTION mrml_authority.check_native_binding();

        CREATE FUNCTION mrml_authority.native_commit_window() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            IF NOT (NEW.recorded_at <= clock_timestamp()
                AND clock_timestamp() < NEW.record_before) THEN
                RAISE EXCEPTION 'Protected native evidence recording window expired';
            END IF;
            RETURN NULL;
        END;
        $$;
        CREATE CONSTRAINT TRIGGER native_commit_window AFTER INSERT
        ON mrml_authority.native_evidence DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION mrml_authority.native_commit_window();

        CREATE FUNCTION mrml_acquisition_api.record_native_capture(
            target uuid, scope uuid, principal uuid, evidence text, expected_sha256 text
        ) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        DECLARE
            data jsonb;
            resolved record;
        BEGIN
            SELECT * INTO STRICT resolved FROM
                mrml_acquisition_api.resolve_native_intent(target, principal);
            IF scope IS DISTINCT FROM resolved.scope_id
                OR evidence IS NULL OR octet_length(evidence) > 4000000
                OR NOT (evidence IS JSON OBJECT WITH UNIQUE KEYS)
                OR mrml_authority.acquisition_digest(evidence)
                    IS DISTINCT FROM expected_sha256
            THEN
                RAISE EXCEPTION 'Protected native evidence encoding refused';
            END IF;
            data := evidence::jsonb;
            IF NOT mrml_authority.acquisition_keys(data, ARRAY[
                'contract', 'collector', 'identity', 'canonical_intent', 'intent',
                'policy_version', 'policy', 'policy_sha256', 'capture', 'clock',
                'assessed_at', 'record_before', 'result', 'blockers'
            ]) OR data->>'contract' IS DISTINCT FROM 'ig-demo-mini-native-evidence-v1'
              OR data->>'collector' IS DISTINCT FROM 'e2c-2c3a-v1'
              OR data->>'policy_version' IS DISTINCT FROM 'mini-diagnostic-policy-v1'
              OR NOT mrml_authority.acquisition_keys(data->'policy', ARRAY[
                  'policy_id', 'max_gross_eur', 'max_margin_sek',
                  'max_stressed_stop_sek', 'max_spread_points', 'price_stress_points',
                  'fx_stress_fraction', 'reserve_sek', 'balance_tolerance_sek',
                  'max_quote_age', 'max_receipt_age', 'max_fx_receipt_age',
                  'max_acquisition_span', 'max_clock_error'
              ])
              OR data->>'policy_sha256' IS DISTINCT FROM
                  mrml_authority.acquisition_digest(
                    '["mini-diagnostic-policy-v1",'
                    || (evidence::json->'policy')::text || ']'
                  )
              OR data->'blockers' IS DISTINCT FROM to_jsonb(ARRAY[
                  'broker_session_expiry_unknown', 'mini_size_increment_unsupported',
                  'mini_rest_size_acceptance_unverified',
                  'native_quote_scaling_unverified',
                  'broker_quote_update_freshness_unverified',
                  'rest_protective_stop_conversion_unverified',
                  'sek_execution_margin_unverified'
              ])
              OR NOT coalesce(
                  data#>'{result,refusals}' @> '[["clock_quality","missing"]]'::jsonb,
                  false
              )
              OR data#>>'{result,assessment_version}'
                    IS DISTINCT FROM 'mini-diagnostic-risk-v1'
              OR data#>>'{result,profile_version}'
                    IS DISTINCT FROM 'ig-demo-eurusd-mini-market-open-v1'
            THEN
                RAISE EXCEPTION 'Protected native evidence version refused';
            END IF;
            INSERT INTO mrml_authority.native_evidence (
                id, scope_id, intent_id, operator_id, acquisition_id, request_id,
                session_id, service_name, contract, intent_sha256, policy_sha256,
                authenticated_at, completed_at, assessed_at,
                record_before, canonical_evidence
            ) VALUES (
                (data#>>'{identity,attestation_id}')::uuid, scope, target, principal,
                (data#>>'{identity,acquisition_id}')::uuid,
                (data#>>'{identity,request_id}')::uuid,
                (data#>>'{identity,session_id}')::uuid, session_user, data->>'contract',
                data#>>'{identity,intent_sha256}', data->>'policy_sha256',
                (data#>>'{capture,authenticated_at}')::timestamptz,
                (data#>>'{capture,completed_at}')::timestamptz,
                (data->>'assessed_at')::timestamptz,
                (data->>'record_before')::timestamptz, evidence
            );
            IF clock_timestamp() >= (data->>'record_before')::timestamptz THEN
                RAISE EXCEPTION 'Protected native evidence recording window expired';
            END IF;
        EXCEPTION WHEN data_exception OR integrity_constraint_violation THEN
            RAISE EXCEPTION 'Protected native evidence storage refused'
                USING ERRCODE = SQLSTATE;
        END;
        $$;

        -- The original first-OPEN guard is unchanged. The new intent encoding
        -- is diagnostic only and also refuses direct preparatory claim inserts.
        CREATE FUNCTION mrml_authority.refuse_native_claim() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            IF EXISTS (
                SELECT FROM public.execution_intents i
                WHERE (i.scope_id, i.id) = (NEW.scope_id, NEW.intent_id)
                    AND i.request::jsonb->'version' = '2'::jsonb
            ) THEN
                RAISE EXCEPTION 'Diagnostic intent cannot allocate a dispatch claim'
                    USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END;
        $$;
        CREATE TRIGGER refuse_native_claim BEFORE INSERT ON public.execution_claims
        FOR EACH ROW EXECUTE FUNCTION mrml_authority.refuse_native_claim();

        REVOKE ALL ON mrml_authority.native_evidence FROM PUBLIC;
        REVOKE ALL ON FUNCTION mrml_authority.check_native_binding(),
            mrml_authority.native_commit_window(), mrml_authority.refuse_native_claim(),
            mrml_acquisition_api.resolve_native_intent(uuid, uuid),
            mrml_acquisition_api.record_native_capture(uuid, uuid, uuid, text, text)
            FROM PUBLIC;
    """)


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    if context.is_offline_mode():
        raise RuntimeError("Native evidence downgrade requires an online history check")
    op.execute("""
        LOCK TABLE public.execution_intents, public.execution_claims,
            mrml_authority.native_evidence IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (SELECT FROM mrml_authority.native_evidence) OR EXISTS (
                SELECT FROM public.execution_intents
                WHERE request::jsonb->'version' = '2'::jsonb
            ) THEN
                RAISE EXCEPTION
                    'Cannot downgrade with protected native evidence or intent history';
            END IF;
        END $$;
        DROP TRIGGER refuse_native_claim ON public.execution_claims;
        DROP FUNCTION mrml_authority.refuse_native_claim();
        DROP TABLE mrml_authority.native_evidence;
        DROP FUNCTION mrml_authority.native_commit_window();
        DROP FUNCTION mrml_authority.check_native_binding();
        DROP FUNCTION mrml_acquisition_api.record_native_capture(
            uuid, uuid, uuid, text, text
        );
        DROP FUNCTION mrml_acquisition_api.resolve_native_intent(uuid, uuid);
    """)
