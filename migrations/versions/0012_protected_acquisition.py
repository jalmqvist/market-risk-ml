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

        CREATE FUNCTION mrml_authority.acquisition_keys(doc jsonb, keys text[])
        RETURNS boolean
        LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp
        RETURN CASE WHEN jsonb_typeof(doc) = 'object'
            THEN doc ?& keys AND doc - keys = '{}'::jsonb
            ELSE false END;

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
            elapsed jsonb;
            balance jsonb;
            market jsonb;
            limitations jsonb;
            wall_span interval;
            positions_elapsed numeric;
            orders_elapsed numeric;
            exposure_span numeric;
            exposure_age numeric;
            session_age numeric;
            timestamp_field constant text[] := ARRAY[
                'authenticated', 'started', 'account_started', 'account_received',
                'market_started', 'market_received', 'positions_started',
                'positions_received', 'orders_started', 'orders_received',
                'captured', 'local_valid_until'
            ];
            received timestamptz;
            checked_at timestamptz;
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
            IF NOT (evidence IS JSON OBJECT WITH UNIQUE KEYS) THEN
                RAISE EXCEPTION 'Protected acquisition evidence encoding refused';
            END IF;
            data := evidence::jsonb;
            IF NOT mrml_authority.acquisition_keys(data, ARRAY[
                'version', 'collector', 'profile', 'identity', 'local_session_closed',
                'dealing_entitlement', 'account', 'timing', 'monotonic_elapsed_seconds',
                'coverage', 'positions_count', 'orders_count', 'positions',
                'working_orders', 'market', 'limitations'
            ]) THEN
                RAISE EXCEPTION 'Protected acquisition evidence fields refused';
            END IF;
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

            IF NOT coalesce(
                data->>'dealing_entitlement' IN (
                    'MISSING', 'MALFORMED', 'ENABLED', 'DISABLED'
                )
                AND jsonb_typeof(data->'positions_count') = 'number'
                AND jsonb_typeof(data->'orders_count') = 'number'
                AND data->>'positions_count' ~ '^(0|[1-9][0-9]*)$'
                AND data->>'orders_count' ~ '^(0|[1-9][0-9]*)$'
                AND jsonb_typeof(data->'positions') = 'array'
                AND jsonb_typeof(data->'working_orders') = 'array', false
            ) THEN
                RAISE EXCEPTION 'Protected acquisition collection fields refused';
            END IF;

            balance := data#>'{account,balances}';
            IF NOT mrml_authority.acquisition_keys(data->'account',
                ARRAY['active', 'status', 'currency', 'type', 'balances'])
                OR NOT coalesce(
                    data#>'{account,status}' = 'null'::jsonb
                    OR data#>>'{account,status}' IN (
                        'ENABLED', 'DISABLED', 'SUSPENDED'
                    ),
                    false
                )
                OR (balance <> 'null'::jsonb AND NOT mrml_authority.acquisition_keys(
                    balance, ARRAY['available', 'balance', 'deposit', 'profit_loss']
                ))
            THEN
                RAISE EXCEPTION 'Protected acquisition account fields refused';
            END IF;
            IF jsonb_typeof(balance) = 'object' AND EXISTS (
                SELECT FROM jsonb_each(balance) AS f
                WHERE jsonb_typeof(f.value) NOT IN ('null', 'number')
            ) THEN
                RAISE EXCEPTION 'Protected acquisition balance fields refused';
            END IF;

            market := data->'market';
            IF NOT mrml_authority.acquisition_keys(market, ARRAY[
                'epic', 'instrument_type', 'expiry', 'size_unit', 'size_increment',
                'size_precision', 'contract_size', 'lot_size', 'currencies',
                'market_status', 'native_bid', 'native_offer', 'native_update_time',
                'native_delay', 'market_order_preference', 'force_open_allowed',
                'stops_limits_allowed', 'controlled_risk_allowed', 'minimum_deal_size',
                'minimum_normal_stop_or_limit', 'minimum_controlled_risk_stop',
                'maximum_stop_or_limit', 'minimum_step_distance',
                'limited_risk_premium',
                'slippage_factor', 'margin_factor', 'margin_factor_unit',
                'margin_bands',
                'quote_decimal_places_factor', 'scaling_factor', 'one_pip_means',
                'value_of_one_pip'
            ]) THEN
                RAISE EXCEPTION 'Protected acquisition market fields refused';
            END IF;
            IF EXISTS (
                SELECT FROM jsonb_each(market - ARRAY['epic', 'instrument_type']) AS f
                WHERE NOT coalesce(
                    mrml_authority.acquisition_keys(f.value, ARRAY['status', 'value'])
                    AND f.value->>'status' IN (
                        'available', 'missing', 'malformed', 'unsupported', 'ambiguous'
                    )
                    AND CASE WHEN f.value->'value' = 'null'::jsonb
                        THEN f.value->>'status' <> 'available'
                        ELSE f.value->>'status' IN ('available', 'ambiguous')
                            AND jsonb_typeof(f.value->'value') = CASE
                                WHEN f.key IN ('currencies', 'margin_bands')
                                    THEN 'array'
                                WHEN f.key IN ('minimum_deal_size',
                                    'minimum_normal_stop_or_limit',
                                    'minimum_controlled_risk_stop',
                                    'maximum_stop_or_limit', 'minimum_step_distance',
                                    'limited_risk_premium', 'slippage_factor')
                                    THEN 'object'
                                WHEN f.key IN ('force_open_allowed',
                                    'stops_limits_allowed', 'controlled_risk_allowed')
                                    THEN 'boolean'
                                WHEN f.key IN ('expiry', 'size_unit', 'market_status',
                                    'native_update_time', 'market_order_preference',
                                    'margin_factor_unit', 'one_pip_means')
                                    THEN 'string'
                                ELSE 'number'
                            END
                    END, false
                )
            ) THEN
                RAISE EXCEPTION 'Protected acquisition native fields refused';
            END IF;

            IF EXISTS (
                WITH nested(doc, keys) AS (
                    SELECT f.value->'value', ARRAY['value', 'unit']
                    FROM jsonb_each(market) AS f
                    WHERE jsonb_typeof(f.value->'value') = 'object'
                    UNION ALL
                    SELECT item, ARRAY['code', 'default']
                    FROM jsonb_array_elements(coalesce(
                        nullif(market#>'{currencies,value}', 'null'::jsonb), '[]'::jsonb
                    )) AS rows(item)
                    UNION ALL
                    SELECT item,
                        ARRAY['currency', 'margin_percent', 'minimum', 'maximum']
                    FROM jsonb_array_elements(coalesce(
                        nullif(market#>'{margin_bands,value}', 'null'::jsonb),
                        '[]'::jsonb
                    )) AS rows(item)
                )
                SELECT FROM nested AS n
                WHERE NOT mrml_authority.acquisition_keys(n.doc, n.keys)
                    OR EXISTS (
                        SELECT FROM unnest(n.keys) AS f(key)
                        WHERE NOT coalesce(
                            mrml_authority.acquisition_keys(
                                n.doc->f.key, ARRAY['status', 'value']
                            )
                            AND n.doc->f.key->>'status' IN (
                                'available', 'missing', 'malformed',
                                'unsupported', 'ambiguous'
                            )
                            AND CASE WHEN n.doc->f.key->'value' = 'null'::jsonb
                                THEN n.doc->f.key->>'status' <> 'available'
                                ELSE n.doc->f.key->>'status' IN (
                                    'available', 'ambiguous'
                                )
                                    AND jsonb_typeof(n.doc->f.key->'value') = CASE
                                        WHEN f.key IN ('unit', 'code', 'currency')
                                            THEN 'string'
                                        WHEN f.key = 'default' THEN 'boolean'
                                        ELSE 'number'
                                    END
                            END, false
                        )
                    )
            ) THEN
                RAISE EXCEPTION 'Protected acquisition nested native fields refused';
            END IF;

            limitations := data->'limitations';
            IF jsonb_typeof(limitations) IS DISTINCT FROM 'array'
                OR NOT (limitations ?& ARRAY[
                    'broker_session_expiry_unknown', 'sequential_non_atomic_exposure',
                    'broker_timestamps_unverified',
                    'local_session_closed_at_collection_completion',
                    'native_execution_terms_unverified', 'non_dispatchable',
                    'execution_readiness_not_evaluated'
                ])
            THEN
                RAISE EXCEPTION 'Protected acquisition limitations refused';
            END IF;
            IF EXISTS (
                SELECT FROM jsonb_array_elements(limitations) AS finding(value)
                WHERE jsonb_typeof(finding.value) <> 'string'
                    OR finding.value #>> '{}' NOT IN (
                        'broker_session_expiry_unknown',
                        'sequential_non_atomic_exposure',
                        'broker_timestamps_unverified',
                        'local_session_closed_at_collection_completion',
                        'native_execution_terms_unverified', 'non_dispatchable',
                        'execution_readiness_not_evaluated',
                        'unrecognized_optional_exposure_fields_omitted',
                        'mini_size_increment_unsupported',
                        'mini_rest_size_acceptance_unverified',
                        'native_quote_scaling_unverified',
                        'broker_quote_update_freshness_unverified',
                        'rest_protective_stop_conversion_unverified',
                        'sek_execution_margin_unverified',
                        'session_dealing_permission_unavailable_or_disabled',
                        'account_type_not_verified_cfd',
                        'account_currency_not_reviewed_sek',
                        'available_funds_missing', 'market_not_tradeable_at_receipt',
                        'native_bid_offer_unavailable', 'native_quote_reported_delayed',
                        'native_order_rules_unavailable_or_unsupported',
                        'native_size_or_stop_limits_unavailable',
                        'native_margin_rules_unavailable'
                    )
            ) THEN
                RAISE EXCEPTION 'Protected acquisition limitations refused';
            END IF;

            elapsed := data->'monotonic_elapsed_seconds';
            IF NOT mrml_authority.acquisition_keys(elapsed, ARRAY[
                'positions', 'orders', 'exposure_span', 'exposure_age', 'session_age'
            ]) THEN
                RAISE EXCEPTION 'Protected acquisition elapsed fields refused';
            END IF;
            IF EXISTS (
                SELECT FROM jsonb_each(elapsed) AS f
                WHERE jsonb_typeof(f.value) <> 'number'
            ) THEN
                RAISE EXCEPTION 'Protected acquisition elapsed fields refused';
            END IF;
            positions_elapsed := (elapsed->>'positions')::numeric;
            orders_elapsed := (elapsed->>'orders')::numeric;
            exposure_span := (elapsed->>'exposure_span')::numeric;
            exposure_age := (elapsed->>'exposure_age')::numeric;
            session_age := (elapsed->>'session_age')::numeric;
            IF NOT (
                least(positions_elapsed, orders_elapsed) >= 0
                AND greatest(positions_elapsed, orders_elapsed) <= exposure_span
                AND exposure_span <= 10
                AND exposure_span <= exposure_age
                AND exposure_age <= session_age
                AND session_age < 30
            ) THEN
                RAISE EXCEPTION 'Protected acquisition elapsed ordering refused';
            END IF;

            timing := data->'timing';
            IF NOT mrml_authority.acquisition_keys(
                timing, timestamp_field || 'broker_quote_at'::text
            ) OR timing->'broker_quote_at' IS DISTINCT FROM 'null'::jsonb THEN
                RAISE EXCEPTION 'Protected acquisition timing fields refused';
            END IF;
            IF EXISTS (
                SELECT FROM unnest(timestamp_field) AS f(key)
                WHERE jsonb_typeof(timing->f.key) IS DISTINCT FROM 'string'
                    OR timing->>f.key !~
                        '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}[.][0-9]{6}Z$'
            ) THEN
                RAISE EXCEPTION 'Protected acquisition timing encoding refused';
            END IF;
            IF EXISTS (
                SELECT FROM generate_subscripts(timestamp_field, 1) AS f(i)
                WHERE f.i < cardinality(timestamp_field) - 1
                    AND (timing->>timestamp_field[f.i])::timestamptz >
                        (timing->>timestamp_field[f.i + 1])::timestamptz
            ) THEN
                RAISE EXCEPTION 'Protected acquisition timing ordering refused';
            END IF;
            wall_span := (timing->>'orders_received')::timestamptz
                - (timing->>'positions_started')::timestamptz;
            IF wall_span > interval '10 seconds' THEN
                RAISE EXCEPTION 'Protected acquisition exposure window refused';
            END IF;
            authenticated := (timing->>'authenticated')::timestamptz;
            captured := (timing->>'captured')::timestamptz;
            local_deadline := (timing->>'local_valid_until')::timestamptz;
            received := clock_timestamp();
            IF NOT coalesce(captured <= received AND received < local_deadline
                AND local_deadline <= authenticated + interval '30 seconds'
                AND extract(epoch FROM local_deadline - captured)
                    <= 30 - session_age, false) THEN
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

            checked_at := clock_timestamp();
            IF checked_at < received OR checked_at >= local_deadline THEN
                RAISE EXCEPTION 'Protected acquisition freshness refused';
            END IF;
            INSERT INTO mrml_authority.acquisition_attestations (
                id, scope_id, intent_id, acquisition_id, request_id, session_id,
                operator_id, service_name, contract_version, attested_at,
                positions_sha256, orders_sha256, canonical_evidence
            ) VALUES (
                attestation, scope, target, acquisition, request_identity,
                session_identity, operator_identity, session_user, 1, checked_at,
                position_digest, order_digest, evidence
            );
            received := clock_timestamp();
            IF received < checked_at OR received >= local_deadline THEN
                RAISE EXCEPTION 'Protected acquisition freshness refused';
            END IF;
        EXCEPTION WHEN integrity_constraint_violation OR data_exception THEN
            RAISE EXCEPTION 'Protected acquisition storage refused'
                USING ERRCODE = SQLSTATE;
        END;
        $$;

        REVOKE ALL ON TABLE mrml_authority.acquisition_service_scope,
            mrml_authority.acquisition_attestations FROM PUBLIC;
        REVOKE ALL ON FUNCTION mrml_authority.acquisition_digest(text),
            mrml_authority.acquisition_keys(jsonb, text[]) FROM PUBLIC;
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
        DROP FUNCTION mrml_authority.acquisition_keys(jsonb, text[]);
        DROP TABLE mrml_authority.acquisition_service_scope;
    """)
