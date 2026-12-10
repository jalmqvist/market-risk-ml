"""Establish the staged native-backed empirical successor boundary."""

from alembic import op

revision = "0033_empirical_native_successor"
down_revision = "0032_empirical_recon_uncertain"

_READER = "mrml_acquisition_api.read_empirical_reconciliation_source(uuid,uuid,text)"


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute(f"""
        CREATE TABLE mrml_authority.empirical_native_reconciliation_lineage (
            attempt_id uuid PRIMARY KEY
                REFERENCES mrml_authority.dispatch_attempts(id),
            scope_id uuid NOT NULL REFERENCES public.execution_accounts(id),
            principal_id uuid NOT NULL,
            account_id text NOT NULL,
            source_sha256 text NOT NULL
                CHECK (source_sha256 ~ '^[0-9a-f]{{64}}$'),
            predicate_version text NOT NULL
                CHECK (predicate_version = 'empirical-native-successor-v1'),
            outcome text NOT NULL
                CHECK (outcome IN ('expected', 'abnormal', 'rejected', 'unresolved')),
            attribution jsonb NOT NULL,
            recorded_at timestamptz NOT NULL DEFAULT clock_timestamp()
        );
        REVOKE ALL ON mrml_authority.empirical_native_reconciliation_lineage
            FROM PUBLIC;
        CREATE TRIGGER immutable_empirical_native_reconciliation_lineage
        BEFORE UPDATE OR DELETE OR TRUNCATE ON
            mrml_authority.empirical_native_reconciliation_lineage
        FOR EACH STATEMENT EXECUTE FUNCTION public.mrml_execution_immutable();

        DO $reader$
        DECLARE definition text;
        BEGIN
            SELECT pg_get_functiondef(
                'mrml_acquisition_api.empirical_reconciliation_snapshot(uuid,uuid,text)'
                    ::regprocedure
            ) INTO STRICT definition;
            definition := replace(
                definition,
                'empirical_reconciliation_snapshot',
                'read_empirical_reconciliation_source'
            );
            definition := replace(
                definition,
                'session_user = ''mrml_admission_service''',
                'session_user = ''mrml_reconciliation_service'''
            );
            definition := replace(
                definition,
                'service.service_name = session_user',
                'service.service_name = ''mrml_admission_service'''
            );
            definition := replace(
                definition,
                'h.service_name = session_user',
                'h.service_name = ''mrml_admission_service'''
            );
            IF strpos(
                definition,
                'session_user = ''mrml_reconciliation_service'''
            ) = 0 OR strpos(
                definition,
                'service.service_name = ''mrml_admission_service'''
            ) = 0 OR strpos(
                definition,
                'h.service_name = ''mrml_admission_service'''
            ) = 0 THEN
                RAISE EXCEPTION 'Unexpected empirical source reader definition';
            END IF;
            EXECUTE definition;
        END;
        $reader$;
        REVOKE ALL ON FUNCTION {_READER} FROM PUBLIC;

        CREATE FUNCTION
        mrml_acquisition_api.empirical_native_successor_predicate(
            wanted_attempt uuid, wanted_principal uuid, wanted_account text
        ) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $predicate$
        DECLARE
            source jsonb;
            opening jsonb;
            action jsonb;
            capture jsonb;
            economics jsonb;
            observations jsonb;
            item jsonb;
            read_document jsonb;
            read_value jsonb;
            confirmation jsonb;
            exposure jsonb;
            positions jsonb;
            orders jsonb;
            position jsonb;
            terms jsonb;
            balances jsonb;
            receipt jsonb;
            bracket jsonb;
            physical_receipt jsonb;
            prior_received timestamptz;
            prior_tick numeric;
            last_poll timestamptz;
            anchor timestamptz;
            deadline timestamptz;
            observation_recorded_at timestamptz;
            reservation_reserved_at timestamptz;
            received_at timestamptz;
            started_at timestamptz;
            bracket_started_at timestamptz;
            bracket_received_at timestamptz;
            received_tick numeric;
            started_tick numeric;
            bracket_started_tick numeric;
            bracket_received_tick numeric;
            request_id uuid;
            receipt_identity uuid;
            receipt_count integer := 0;
            reservation_count integer := 0;
            observation_index integer := 0;
            receipt_index integer := 0;
            poll_count integer := 0;
            terminal_count integer := 0;
            inventory_count integer := 0;
            deal_matches integer := 0;
            outcome text;
            side text;
            deal_id text;
            findings jsonb := '[]'::jsonb;
            level numeric;
            quantity numeric;
            confirmed_level numeric;
            confirmed_size numeric;
            stop_level numeric;
            confirmation_stop numeric;
            original_reference numeric;
            deviation numeric;
            margin numeric;
            candidate_margin numeric;
            stressed_margin numeric;
            balance numeric;
            profit_loss numeric;
            deposit numeric;
            available numeric;
            financial_inconsistent boolean := true;
            isolated boolean;
            seen_receipts uuid[] := ARRAY[]::uuid[];
            seen_requests uuid[] := ARRAY[]::uuid[];
            seen_reservations uuid[] := ARRAY[]::uuid[];
            expected_inventory_kinds text[] := ARRAY[
                'session', 'accounts', 'positions', 'working_orders', 'session'
            ];
            bracket_names text[] := ARRAY[
                'account_timing', 'positions_timing', 'working_orders_timing'
            ];
            bracket_indexes integer[] := ARRAY[2, 3, 4];
            bracket_index integer;
            bracket_name text;
        BEGIN
            IF session_user <> 'mrml_reconciliation_service' OR
                wanted_attempt IS NULL OR wanted_principal IS NULL OR
                wanted_account IS NULL THEN
                RAISE EXCEPTION 'Restricted empirical reconciliation reader required';
            END IF;
            source := mrml_acquisition_api.read_empirical_reconciliation_source(
                wanted_attempt, wanted_principal, wanted_account
            );
            IF source IS NULL THEN
                RETURN NULL;
            END IF;
            opening := (source->>'document')::jsonb;
            IF source->>'attempt' IS DISTINCT FROM wanted_attempt::text OR
                source->>'principal' IS DISTINCT FROM wanted_principal::text OR
                source->>'digest' IS DISTINCT FROM mrml_authority.acquisition_digest(
                    source->>'document'
                ) THEN
                RETURN jsonb_build_object(
                    'outcome', 'unresolved', 'findings',
                    '["source_identity_refused"]'::jsonb
                );
            END IF;
            IF opening->>'contract' IS DISTINCT FROM 'protected-empirical-open-v1'
                OR opening->>'purpose' IS DISTINCT FROM 'BOUNDED_DEMO_LIFECYCLE'
                OR opening->>'lane' IS DISTINCT FROM 'connected-synthetic'
                OR opening->>'evaluator' IS DISTINCT FROM
                    'mini-empirical-eligibility-v1'
                OR opening->>'policy_id' IS NULL
                OR opening->>'policy_approved_at' IS NULL
                OR opening->>'true_source_age_verified' IS DISTINCT FROM 'false'
                OR opening->'broker_relative_utc_error_bound'
                    IS DISTINCT FROM 'null'::jsonb
                OR (opening->'eligibility'->'refusals') IS DISTINCT FROM '[]'::jsonb
                OR opening->'eligibility'->'valid_before' IS NULL
                OR opening->'action'->>'policy_sha256' IS DISTINCT FROM
                    'e51321b71a560724414884791164b24e05f1fe95e3cdd7f3d3a8913649ef53b5'
                THEN
                RETURN jsonb_build_object(
                    'outcome', 'unresolved', 'findings',
                    '["upstream_source_refused"]'::jsonb
                );
            END IF;
            action := (opening->'action'->>'canonical')::jsonb;
            capture := opening->'capture';
            economics := opening->'eligibility'->'economics';
            side := action->>'side';
            IF jsonb_typeof(action) IS DISTINCT FROM 'object'
                OR action - ARRAY[
                    'currency', 'expiry', 'force_open', 'guaranteed_stop',
                    'instrument', 'level', 'limit_distance', 'limit_level',
                    'operation', 'order_type', 'quantity', 'request_reference',
                    'side', 'stop_distance', 'stop_distance_unit', 'stop_level',
                    'target_deal_id', 'time_in_force', 'version'
                ] <> '{{}}'::jsonb
                OR NOT action ?& ARRAY[
                    'currency', 'expiry', 'force_open', 'guaranteed_stop',
                    'instrument', 'level', 'limit_distance', 'limit_level',
                    'operation', 'order_type', 'quantity', 'request_reference',
                    'side', 'stop_distance', 'stop_distance_unit', 'stop_level',
                    'target_deal_id', 'time_in_force', 'version'
                ]
                OR jsonb_typeof(action->'version') IS DISTINCT FROM 'number'
                OR action->'version' <> '2'::jsonb
                OR jsonb_typeof(action->'force_open') IS DISTINCT FROM 'boolean'
                OR jsonb_typeof(action->'guaranteed_stop') IS DISTINCT FROM 'boolean'
                OR jsonb_typeof(action->'quantity') IS DISTINCT FROM 'string'
                OR jsonb_typeof(action->'stop_distance') IS DISTINCT FROM 'string'
                OR action->>'version' IS DISTINCT FROM '2'
                OR action->>'operation' IS DISTINCT FROM 'OPEN'
                OR action->>'instrument' IS DISTINCT FROM 'CS.D.EURUSD.CEEM.IP'
                OR action->>'quantity' IS DISTINCT FROM '0.1'
                OR action->>'order_type' IS DISTINCT FROM 'MARKET'
                OR action->>'currency' IS DISTINCT FROM 'USD'
                OR action->>'force_open' IS DISTINCT FROM 'true'
                OR action->>'guaranteed_stop' IS DISTINCT FROM 'false'
                OR action->>'stop_distance' IS DISTINCT FROM '100'
                OR action->>'stop_distance_unit' IS DISTINCT FROM 'CONVENTIONAL_PIPS'
                OR side IS NULL OR side NOT IN ('BUY', 'SELL')
                OR (action->>'request_reference') IS DISTINCT FROM source->>'reference'
                OR (capture->'scope') IS DISTINCT FROM (opening->'action'->'scope')
                OR capture->'quote'->>'epic' IS DISTINCT FROM 'CS.D.EURUSD.CEEM.IP'
                OR capture->'quote'->>'version' IS DISTINCT FROM '4'
                OR capture->'quote'->'v4_quote'->'price_ladder'->0 IS NULL THEN
                RETURN jsonb_build_object(
                    'outcome', 'unresolved', 'findings',
                    '["upstream_action_refused"]'::jsonb
                );
            END IF;
            original_reference := NULLIF(
                economics->>'native_reference', ''
            )::numeric;
            IF original_reference IS NOT NULL AND
                jsonb_typeof(economics->'native_reference')
                    IS DISTINCT FROM 'string' OR
                (
                    economics->>'native_reference' !~
                        '^[+-]?[0-9]+([.][0-9]+)?([eE][+-]?[0-9]+)?$'
                    OR original_reference::text IN ('NaN', 'Infinity', '-Infinity')
                ) THEN
                RETURN jsonb_build_object(
                    'outcome', 'unresolved', 'findings',
                    '["native_reference_numeric_refused"]'::jsonb
                );
            END IF;
            IF original_reference IS NOT NULL AND original_reference IS DISTINCT FROM (
                (capture->'quote'->'v4_quote'->'price_ladder'->0
                    ->> CASE WHEN side = 'BUY' THEN 'ask' ELSE 'bid' END)::numeric
            ) THEN
                RETURN jsonb_build_object(
                    'outcome', 'unresolved', 'findings',
                    '["native_reference_refused"]'::jsonb
                );
            END IF;

            anchor := (source->>'anchor')::timestamptz;
            deadline := anchor + interval '20 seconds';
            observations := source->'observations';
            IF jsonb_typeof(observations) IS DISTINCT FROM 'array' OR
                jsonb_array_length(observations) = 0 OR
                jsonb_typeof(source->'anchor') IS DISTINCT FROM 'string' OR
                source->>'transport_outcome' IS NULL OR
                source->>'transport_outcome' NOT IN (
                    'acknowledged', 'timeout', 'lost_response', 'malformed',
                    'reference_mismatch', 'unknown'
                ) THEN
                RETURN jsonb_build_object(
                    'outcome', 'unresolved', 'findings',
                    '["source_coverage_refused"]'::jsonb
                );
            END IF;

            FOR item IN SELECT value FROM jsonb_array_elements(observations)
            LOOP
                observation_index := observation_index + 1;
                IF jsonb_typeof(item->'id') IS DISTINCT FROM 'string'
                    OR jsonb_typeof(item->'scope') IS DISTINCT FROM 'string'
                    OR jsonb_typeof(item->'attempt') IS DISTINCT FROM 'string'
                    OR jsonb_typeof(item->'kind') IS DISTINCT FROM 'string'
                    OR jsonb_typeof(item->'reserved_at') IS DISTINCT FROM 'string'
                    OR item->>'scope' IS DISTINCT FROM
                        source->>'scope'
                    OR item->>'attempt' IS DISTINCT FROM wanted_attempt::text
                    OR item->>'kind' NOT IN (
                        'confirmation', 'session', 'accounts', 'positions',
                        'working_orders'
                    )
                    OR item->>'reserved_at' IN ('infinity', '-infinity') THEN
                    RETURN jsonb_build_object(
                        'outcome', 'unresolved', 'findings',
                        '["reservation_source_refused"]'::jsonb
                    );
                END IF;
                IF (item->>'id')::uuid = ANY(seen_reservations) THEN
                    RETURN jsonb_build_object(
                        'outcome', 'unresolved', 'findings',
                        '["duplicate_reservation_identity"]'::jsonb
                    );
                END IF;
                seen_reservations := array_append(
                    seen_reservations, (item->>'id')::uuid
                );
                reservation_reserved_at := (item->>'reserved_at')::timestamptz;
                IF reservation_reserved_at < anchor OR
                    reservation_reserved_at >= deadline OR
                    reservation_reserved_at::text IN ('infinity', '-infinity')
                THEN
                    RETURN jsonb_build_object(
                        'outcome', 'unresolved', 'findings',
                        '["reservation_chronology_refused"]'::jsonb
                    );
                END IF;
                reservation_count := reservation_count + 1;
                IF item->>'canonical' IS NULL AND item->>'digest' IS NULL
                    AND item->>'recorded_at' IS NULL THEN
                    CONTINUE;
                END IF;
                IF item->>'canonical' IS NULL OR item->>'digest' IS NULL OR
                    jsonb_typeof(item->'canonical') IS DISTINCT FROM 'string'
                    OR jsonb_typeof(item->'digest') IS DISTINCT FROM 'string'
                    OR jsonb_typeof(item->'recorded_at') IS DISTINCT FROM 'string'
                    OR item->>'recorded_at' IS NULL OR
                    item->>'recorded_at' IN ('infinity', '-infinity') OR
                    item->>'digest' <> mrml_authority.acquisition_digest(
                        item->>'canonical'
                    ) THEN
                    RETURN jsonb_build_object(
                        'outcome', 'unresolved', 'findings',
                        '["observation_digest_refused"]'::jsonb
                    );
                END IF;
                read_document := (item->>'canonical')::jsonb;
                IF read_document->>'contract' IS DISTINCT FROM
                        'empirical-open-observation-v1'
                    OR read_document->>'attempt' IS DISTINCT FROM wanted_attempt::text
                    OR read_document->>'session' IS DISTINCT FROM source->>'session'
                    OR read_document->>'reference' IS DISTINCT FROM source->>'reference'
                    OR jsonb_typeof(read_document->'receipts') <> 'array'
                    OR jsonb_array_length(read_document->'receipts') = 0 THEN
                    RETURN jsonb_build_object(
                        'outcome', 'unresolved', 'findings',
                        '["observation_identity_refused"]'::jsonb
                    );
                END IF;
                receipt_count := receipt_count + jsonb_array_length(
                    read_document->'receipts'
                );
                IF read_document->>'last_kind' = 'confirmation' AND
                    jsonb_array_length(read_document->'receipts') = 1 AND
                    read_document->>'last_kind' = 'confirmation' THEN
                    read_value := read_document->'value';
                    IF read_value = 'null'::jsonb THEN
                        IF terminal_count > 0 THEN
                            RETURN jsonb_build_object(
                                'outcome', 'unresolved', 'findings',
                                '["confirmation_after_terminal"]'::jsonb
                            );
                        END IF;
                    ELSE
                        terminal_count := terminal_count + 1;
                        confirmation := read_value;
                    END IF;
                ELSIF read_document->>'last_kind' = 'session' AND
                    read_document->>'last_kind' = 'session' AND
                    jsonb_array_length(read_document->'receipts') = 5 AND
                    read_document->'value' ? 'positions' AND terminal_count = 1 AND
                    inventory_count = 0 AND
                    observation_index = jsonb_array_length(observations) THEN
                    inventory_count := inventory_count + 1;
                    exposure := read_document->'value';
                ELSE
                    RETURN jsonb_build_object(
                        'outcome', 'unresolved', 'findings',
                        '["observation_kind_refused"]'::jsonb
                    );
                END IF;

                receipt_index := 0;
                FOR receipt IN SELECT value
                    FROM jsonb_array_elements(read_document->'receipts')
                LOOP
                    receipt_index := receipt_index + 1;
                    request_id := (receipt->>'request_id')::uuid;
                    receipt_identity := (receipt->>'receipt_id')::uuid;
                    IF jsonb_typeof(receipt) IS DISTINCT FROM 'object'
                        OR jsonb_typeof(receipt->'timing') IS DISTINCT FROM 'object'
                        OR jsonb_typeof(receipt->'request_id') IS DISTINCT FROM 'string'
                        OR jsonb_typeof(receipt->'receipt_id') IS DISTINCT FROM 'string'
                        OR jsonb_typeof(receipt->'kind') IS DISTINCT FROM 'string'
                        OR jsonb_typeof(receipt->'timing'->'started_at')
                            IS DISTINCT FROM 'string'
                        OR jsonb_typeof(receipt->'timing'->'received_at')
                            IS DISTINCT FROM 'string'
                        OR receipt->'timing'->>'started_at' !~ '(\\+00:00|Z)$'
                        OR receipt->'timing'->>'received_at' !~ '(\\+00:00|Z)$'
                        OR jsonb_typeof(receipt->'timing'->'started_tick')
                            IS DISTINCT FROM 'number'
                        OR jsonb_typeof(receipt->'timing'->'received_tick')
                            IS DISTINCT FROM 'number' THEN
                        RETURN jsonb_build_object(
                            'outcome', 'unresolved', 'findings',
                            '["receipt_timing_type_refused"]'::jsonb
                        );
                    END IF;
                    started_at := (receipt->'timing'->>'started_at')::timestamptz;
                    received_at := (receipt->'timing'->>'received_at')::timestamptz;
                    started_tick := (receipt->'timing'->>'started_tick')::numeric;
                    received_tick := (receipt->'timing'->>'received_tick')::numeric;
                    IF request_id IS NULL OR receipt_identity IS NULL OR
                        request_id = ANY(seen_requests) OR
                        receipt_identity = ANY(seen_receipts) OR started_at < anchor OR
                        started_at::text IN ('infinity', '-infinity') OR
                        received_at::text IN ('infinity', '-infinity') OR
                        started_tick::text IN ('NaN', 'Infinity', '-Infinity') OR
                        received_tick::text IN ('NaN', 'Infinity', '-Infinity') OR
                        received_at >= deadline OR received_at < started_at OR
                        received_tick < started_tick OR
                        received_at - started_at >= interval '2 seconds' OR
                        received_tick - started_tick >= 2 OR
                        (prior_received IS NOT NULL AND (
                            prior_received > started_at OR prior_tick > started_tick
                        )) OR NOT EXISTS (
                            SELECT FROM mrml_authority.empirical_reconciliation_reads r
                            WHERE r.id = request_id AND r.scope_id =
                                    (source->>'scope')::uuid
                                AND r.attempt_id = wanted_attempt
                                AND r.kind = receipt->>'kind'
                                AND r.reserved_at <= started_at
                                AND r.reserved_at >= anchor
                                AND r.reserved_at < deadline
                        ) THEN
                        RETURN jsonb_build_object(
                            'outcome', 'unresolved', 'findings',
                            '["receipt_chronology_refused"]'::jsonb
                        );
                    END IF;
                    observation_recorded_at := (item->>'recorded_at')::timestamptz;
                    SELECT r.reserved_at INTO reservation_reserved_at
                    FROM mrml_authority.empirical_reconciliation_reads r
                    WHERE r.id = request_id
                        AND r.scope_id = (source->>'scope')::uuid
                        AND r.attempt_id = wanted_attempt
                        AND r.kind = receipt->>'kind';
                    IF NOT FOUND OR received_at > observation_recorded_at
                        OR observation_recorded_at < reservation_reserved_at
                        OR observation_recorded_at >= deadline THEN
                        RETURN jsonb_build_object(
                            'outcome', 'unresolved', 'findings',
                            '["observation_recording_chronology_refused"]'::jsonb
                        );
                    END IF;
                    IF receipt_index = jsonb_array_length(
                        read_document->'receipts'
                    ) AND NOT EXISTS (
                        SELECT FROM mrml_authority.empirical_reconciliation_reads r
                        JOIN mrml_authority.empirical_reconciliation_observations o
                            ON o.id = r.id
                        WHERE r.id = request_id AND r.scope_id =
                                (source->>'scope')::uuid
                            AND r.attempt_id = wanted_attempt
                            AND r.kind = read_document->>'last_kind'
                            AND r.id = (item->>'id')::uuid
                            AND item->>'kind' = read_document->>'last_kind'
                            AND o.digest = item->>'digest'
                            AND o.recorded_at = observation_recorded_at
                            AND o.recorded_at >= r.reserved_at
                            AND o.recorded_at < deadline
                    ) THEN
                        RETURN jsonb_build_object(
                            'outcome', 'unresolved', 'findings',
                            '["observation_reservation_refused"]'::jsonb
                        );
                    END IF;
                    IF read_document->>'last_kind' = 'session' AND
                        receipt->>'kind' IS DISTINCT FROM
                            expected_inventory_kinds[receipt_index] THEN
                        RETURN jsonb_build_object(
                            'outcome', 'unresolved', 'findings',
                            '["inventory_receipt_order_refused"]'::jsonb
                        );
                    END IF;
                    seen_requests := array_append(seen_requests, request_id);
                    seen_receipts := array_append(seen_receipts, receipt_identity);
                    IF receipt->>'kind' = 'confirmation' THEN
                        poll_count := poll_count + 1;
                        IF poll_count > 5 OR (
                            last_poll IS NOT NULL AND
                            started_at < last_poll + interval '2 seconds'
                        ) THEN
                            RETURN jsonb_build_object(
                                'outcome', 'unresolved', 'findings',
                                '["confirmation_poll_budget_refused"]'::jsonb
                            );
                        END IF;
                        last_poll := started_at;
                    END IF;
                    prior_received := received_at;
                    prior_tick := received_tick;
                END LOOP;
            END LOOP;

            IF jsonb_typeof(exposure->'positions') IS DISTINCT FROM 'array' OR
                jsonb_typeof(exposure->'working_orders') IS DISTINCT FROM 'array' THEN
                RETURN jsonb_build_object(
                    'outcome', 'unresolved', 'findings',
                    '["incomplete_source"]'::jsonb
                );
            END IF;
            IF jsonb_typeof(exposure) IS DISTINCT FROM 'object'
                OR exposure - ARRAY[
                    'account', 'account_scope', 'account_timing', 'positions',
                    'working_orders', 'positions_timing', 'working_orders_timing'
                ] <> '{{}}'::jsonb
                OR NOT exposure ?& ARRAY[
                    'account', 'account_scope', 'account_timing', 'positions',
                    'working_orders', 'positions_timing', 'working_orders_timing'
                ]
                OR jsonb_typeof(exposure->'account') IS DISTINCT FROM 'object'
                OR (exposure->'account') - ARRAY[
                    'account_id', 'currency', 'account_type', 'status', 'balances',
                    'active'
                ] <> '{{}}'::jsonb
                OR NOT (exposure->'account') ?& ARRAY[
                    'account_id', 'currency', 'account_type', 'status', 'balances',
                    'active'
                ]
                OR jsonb_typeof(exposure->'account'->'account_id')
                    IS DISTINCT FROM 'string'
                OR jsonb_typeof(exposure->'account'->'currency')
                    IS DISTINCT FROM 'string'
                OR jsonb_typeof(exposure->'account'->'active')
                    IS DISTINCT FROM 'boolean'
                OR (
                    exposure->'account'->'balances' IS NOT NULL AND
                    exposure->'account'->'balances' <> 'null'::jsonb AND
                    (
                        jsonb_typeof(exposure->'account'->'balances')
                            IS DISTINCT FROM 'object'
                        OR (exposure->'account'->'balances') - ARRAY[
                            'balance', 'available', 'deposit', 'profit_loss'
                        ] <> '{{}}'::jsonb
                        OR NOT (exposure->'account'->'balances') ?& ARRAY[
                            'balance', 'available', 'deposit', 'profit_loss'
                        ]
                    )
                )
                OR jsonb_typeof(exposure->'account_scope') IS DISTINCT FROM 'object'
                OR (exposure->'account_scope') - ARRAY['scope', 'currency']
                    <> '{{}}'::jsonb
                OR NOT (exposure->'account_scope') ?& ARRAY['scope', 'currency']
                OR jsonb_typeof(exposure->'account_scope'->'scope')
                    IS DISTINCT FROM 'object'
                OR (exposure->'account_scope'->'scope') - ARRAY[
                    'provider', 'environment', 'account_id'
                ] <> '{{}}'::jsonb
                OR NOT (exposure->'account_scope'->'scope') ?& ARRAY[
                    'provider', 'environment', 'account_id'
                ]
                OR jsonb_typeof(exposure->'account_scope'->'currency')
                    IS DISTINCT FROM 'string'
                OR jsonb_typeof(exposure->'account_scope'->'scope'->'provider')
                    IS DISTINCT FROM 'string'
                OR jsonb_typeof(exposure->'account_scope'->'scope'->'environment')
                    IS DISTINCT FROM 'string'
                OR jsonb_typeof(exposure->'account_scope'->'scope'->'account_id')
                    IS DISTINCT FROM 'string'
                OR jsonb_typeof(exposure->'account_timing')
                    IS DISTINCT FROM 'object'
                OR (exposure->'account_timing') - ARRAY[
                    'started_at', 'received_at', 'started_tick', 'received_tick'
                ] <> '{{}}'::jsonb
                OR NOT (exposure->'account_timing') ?& ARRAY[
                    'started_at', 'received_at', 'started_tick', 'received_tick'
                ]
                OR jsonb_typeof(exposure->'positions_timing')
                    IS DISTINCT FROM 'object'
                OR (exposure->'positions_timing') - ARRAY[
                    'started_at', 'received_at', 'started_tick', 'received_tick'
                ] <> '{{}}'::jsonb
                OR NOT (exposure->'positions_timing') ?& ARRAY[
                    'started_at', 'received_at', 'started_tick', 'received_tick'
                ]
                OR jsonb_typeof(exposure->'working_orders_timing')
                    IS DISTINCT FROM 'object'
                OR (exposure->'working_orders_timing') - ARRAY[
                    'started_at', 'received_at', 'started_tick', 'received_tick'
                ] <> '{{}}'::jsonb
                OR NOT (exposure->'working_orders_timing') ?& ARRAY[
                    'started_at', 'received_at', 'started_tick', 'received_tick'
                ]
                OR EXISTS (
                    SELECT FROM jsonb_array_elements(exposure->'positions') p
                    WHERE jsonb_typeof(p) IS DISTINCT FROM 'object'
                        OR p - ARRAY[
                            'deal_id', 'epic', 'direction', 'size',
                            'deal_reference', 'status', 'open_level',
                            'created_date', 'created_date_utc', 'booked_terms'
                        ] <> '{{}}'::jsonb
                        OR NOT p ?& ARRAY[
                            'deal_id', 'epic', 'direction', 'size',
                            'deal_reference', 'status', 'open_level',
                            'created_date', 'created_date_utc', 'booked_terms'
                        ]
                ) THEN
                RETURN jsonb_build_object(
                    'outcome', 'unresolved', 'findings',
                    '["native_typed_shape_refused"]'::jsonb
                );
            END IF;
            IF receipt_count <> (
                SELECT count(*) FROM mrml_authority.empirical_reconciliation_reads r
                WHERE r.scope_id = (source->>'scope')::uuid
                    AND r.attempt_id = wanted_attempt
            ) OR reservation_count <> cardinality(seen_requests)
                OR reservation_count <> cardinality(seen_reservations)
                OR terminal_count <> 1 OR inventory_count <> 1 OR
                (SELECT count(*) FROM jsonb_array_elements(observations) x
                    WHERE (x->>'canonical')::jsonb->>'last_kind' = 'session')
                    <> 1 THEN
                RETURN jsonb_build_object(
                    'outcome', 'unresolved', 'findings',
                    '["incomplete_source"]'::jsonb
                );
            END IF;
            IF confirmation IS NULL THEN
                RETURN jsonb_build_object(
                    'outcome', 'unresolved', 'findings',
                    '["missing_confirmation"]'::jsonb
                );
            END IF;
            IF exposure->'account_scope'->'scope' IS DISTINCT FROM
                    opening->'action'->'scope'
                OR exposure->'account_scope'->>'currency' IS DISTINCT FROM 'SEK'
                OR exposure->'account'->>'account_id' IS DISTINCT FROM wanted_account
                OR exposure->'account'->>'active' IS DISTINCT FROM 'true'
                OR exposure->'account'->>'account_type' IS DISTINCT FROM 'CFD'
                OR exposure->'account'->>'status' IS DISTINCT FROM 'ENABLED'
                OR exposure->'account'->>'currency' IS DISTINCT FROM 'SEK' THEN
                RETURN jsonb_build_object(
                    'outcome', 'unresolved', 'findings',
                    '["protected_account_scope_refused"]'::jsonb
                );
            END IF;

            positions := exposure->'positions';
            orders := exposure->'working_orders';
            FOR bracket_index IN 1..array_length(bracket_indexes, 1)
            LOOP
                bracket_name := bracket_names[bracket_index];
                bracket := exposure->bracket_name;
                physical_receipt := (read_document->'receipts')
                    ->(bracket_indexes[bracket_index] - 1);
                IF jsonb_typeof(bracket) IS DISTINCT FROM 'object'
                    OR jsonb_typeof(bracket->'started_at')
                        IS DISTINCT FROM 'string'
                    OR jsonb_typeof(bracket->'received_at')
                        IS DISTINCT FROM 'string'
                    OR jsonb_typeof(bracket->'started_tick')
                        IS DISTINCT FROM 'number'
                    OR jsonb_typeof(bracket->'received_tick')
                        IS DISTINCT FROM 'number'
                    OR bracket->>'started_at' !~ '(\\+00:00|Z)$'
                    OR bracket->>'received_at' !~ '(\\+00:00|Z)$' THEN
                    RETURN jsonb_build_object(
                        'outcome', 'unresolved', 'findings',
                        '["inventory_timing_type_refused"]'::jsonb
                    );
                END IF;
                bracket_started_at := (bracket->>'started_at')::timestamptz;
                bracket_received_at := (bracket->>'received_at')::timestamptz;
                bracket_started_tick := (bracket->>'started_tick')::numeric;
                bracket_received_tick := (bracket->>'received_tick')::numeric;
                started_at := (
                    physical_receipt->'timing'->>'started_at'
                )::timestamptz;
                received_at := (
                    physical_receipt->'timing'->>'received_at'
                )::timestamptz;
                started_tick := (
                    physical_receipt->'timing'->>'started_tick'
                )::numeric;
                received_tick := (
                    physical_receipt->'timing'->>'received_tick'
                )::numeric;
                IF bracket_started_at::text IN ('infinity', '-infinity')
                    OR bracket_received_at::text IN ('infinity', '-infinity')
                    OR bracket_started_tick::text IN ('NaN', 'Infinity', '-Infinity')
                    OR bracket_received_tick::text IN ('NaN', 'Infinity', '-Infinity')
                    OR NOT (
                        bracket_started_at <= started_at
                        AND started_at <= received_at
                        AND received_at <= bracket_received_at
                        AND bracket_started_tick <= started_tick
                        AND started_tick <= received_tick
                        AND received_tick <= bracket_received_tick
                    ) THEN
                    RETURN jsonb_build_object(
                        'outcome', 'unresolved', 'findings',
                        '["inventory_receipt_bracket_refused"]'::jsonb
                    );
                END IF;
            END LOOP;
            IF jsonb_typeof(confirmation) IS DISTINCT FROM 'object'
                OR confirmation - ARRAY[
                    'deal_reference', 'deal_status', 'affected_deals', 'deal_id',
                    'status', 'reason', 'epic', 'direction', 'size', 'level',
                    'stop_level', 'limit_level', 'raw_date'
                ] <> '{{}}'::jsonb
                OR NOT confirmation ?& ARRAY[
                    'deal_reference', 'deal_status', 'affected_deals', 'deal_id',
                    'status', 'reason', 'epic', 'direction', 'size', 'level',
                    'stop_level', 'limit_level', 'raw_date'
                ]
                OR jsonb_typeof(confirmation->'deal_reference')
                    IS DISTINCT FROM 'string'
                OR jsonb_typeof(confirmation->'deal_status')
                    IS DISTINCT FROM 'string'
                OR (
                    confirmation->'affected_deals' IS NOT NULL AND
                    confirmation->'affected_deals' <> 'null'::jsonb AND
                    (
                        jsonb_typeof(confirmation->'affected_deals')
                            IS DISTINCT FROM 'array'
                        OR EXISTS (
                            SELECT FROM jsonb_array_elements(
                                confirmation->'affected_deals'
                            ) a
                            WHERE jsonb_typeof(a) IS DISTINCT FROM 'object'
                                OR a - ARRAY['deal_id', 'status']
                                    <> '{{}}'::jsonb
                                OR NOT a ?& ARRAY['deal_id', 'status']
                                OR jsonb_typeof(a->'deal_id')
                                    IS DISTINCT FROM 'string'
                                OR jsonb_typeof(a->'status')
                                    IS DISTINCT FROM 'string'
                        )
                    )
                ) THEN
                RETURN jsonb_build_object(
                    'outcome', 'unresolved', 'findings',
                    '["confirmation_typed_shape_refused"]'::jsonb
                );
            END IF;
            IF confirmation->>'deal_reference' IS DISTINCT FROM
                source->>'reference' THEN
                RETURN jsonb_build_object(
                    'outcome', 'unresolved', 'findings',
                    '["confirmation_reference"]'::jsonb
                );
            END IF;
            IF confirmation->>'deal_status' = 'REJECTED' THEN
                IF confirmation->>'reason' IN (
                    'MARKET_CLOSED', 'MARKET_OFFLINE', 'INSTRUMENT_NOT_FOUND'
                ) AND jsonb_array_length(positions) = 0 AND
                    jsonb_array_length(orders) = 0 AND
                    (CASE
                        WHEN confirmation->'affected_deals' IS NULL OR
                            confirmation->'affected_deals' = 'null'::jsonb
                        THEN true
                        WHEN jsonb_typeof(confirmation->'affected_deals') = 'array'
                        THEN jsonb_array_length(confirmation->'affected_deals') = 0
                        ELSE false
                    END) THEN
                    RETURN jsonb_build_object(
                        'outcome', 'rejected', 'deal_id', NULL, 'quantity', NULL,
                        'findings', '[]'::jsonb
                    );
                END IF;
                RETURN jsonb_build_object(
                    'outcome', 'unresolved', 'findings',
                    '["rejection_evidence_refused"]'::jsonb
                );
            END IF;
            deal_id := confirmation->>'deal_id';
            IF confirmation->>'deal_status' IS DISTINCT FROM 'ACCEPTED'
                OR confirmation->>'status' IS DISTINCT FROM 'OPEN'
                OR deal_id IS NULL OR deal_id = ''
                OR confirmation->>'epic' IS DISTINCT FROM 'CS.D.EURUSD.CEEM.IP'
                OR confirmation->>'direction' IS DISTINCT FROM side
                OR confirmation->'affected_deals' IS NULL
                OR jsonb_array_length(confirmation->'affected_deals') <> 1
                OR confirmation->'affected_deals'->0->>'deal_id'
                    IS DISTINCT FROM deal_id
                OR confirmation->'affected_deals'->0->>'status'
                    IS DISTINCT FROM 'OPENED' THEN
                RETURN jsonb_build_object(
                    'outcome', 'unresolved', 'findings',
                    '["confirmation_identity_refused"]'::jsonb
                );
            END IF;
            SELECT count(*) INTO deal_matches FROM jsonb_array_elements(positions) p
            WHERE p->>'deal_id' = deal_id;
            IF deal_matches <> 1 THEN
                RETURN jsonb_build_object(
                    'outcome', 'unresolved', 'findings',
                    '["position_identity_refused"]'::jsonb
                );
            END IF;
            SELECT value INTO position FROM jsonb_array_elements(positions)
                WHERE value->>'deal_id' = deal_id;
            IF position->>'deal_reference' IS DISTINCT FROM source->>'reference'
                OR position->>'epic' IS DISTINCT FROM 'CS.D.EURUSD.CEEM.IP'
                OR position->>'direction' IS DISTINCT FROM side
                OR (position->>'status' IS NOT NULL AND
                    position->>'status' IS DISTINCT FROM 'OPEN')
                OR position->>'open_level' IS NULL
                OR position->>'size' IS NULL THEN
                RETURN jsonb_build_object(
                    'outcome', 'unresolved', 'findings',
                    '["position_source_refused"]'::jsonb
                );
            END IF;
            IF jsonb_typeof(position->'open_level') IS DISTINCT FROM 'string'
                OR jsonb_typeof(position->'size') IS DISTINCT FROM 'string'
                OR (position->>'open_level') !~
                    '^[+-]?[0-9]+([.][0-9]+)?([eE][+-]?[0-9]+)?$'
                OR (position->>'size') !~
                    '^[+-]?[0-9]+([.][0-9]+)?([eE][+-]?[0-9]+)?$' THEN
                RETURN jsonb_build_object(
                    'outcome', 'unresolved', 'findings',
                    '["position_numeric_refused"]'::jsonb
                );
            END IF;
            level := (position->>'open_level')::numeric;
            quantity := (position->>'size')::numeric;
            IF confirmation->'level' IS NOT NULL AND
                confirmation->'level' <> 'null'::jsonb AND (
                    jsonb_typeof(confirmation->'level')
                        IS DISTINCT FROM 'string'
                    OR (confirmation->>'level') !~
                        '^[+-]?[0-9]+([.][0-9]+)?([eE][+-]?[0-9]+)?$'
                ) OR confirmation->'size' IS NOT NULL AND
                confirmation->'size' <> 'null'::jsonb AND (
                    jsonb_typeof(confirmation->'size')
                        IS DISTINCT FROM 'string'
                    OR (confirmation->>'size') !~
                        '^[+-]?[0-9]+([.][0-9]+)?([eE][+-]?[0-9]+)?$'
                ) THEN
                RETURN jsonb_build_object(
                    'outcome', 'unresolved', 'findings',
                    '["confirmation_numeric_refused"]'::jsonb
                );
            END IF;
            confirmed_level := NULLIF(confirmation->>'level', 'null')::numeric;
            confirmed_size := NULLIF(confirmation->>'size', 'null')::numeric;
            terms := position->'booked_terms';
            IF terms IS NOT NULL AND terms <> 'null'::jsonb AND (
                jsonb_typeof(terms) IS DISTINCT FROM 'object'
                OR terms - ARRAY[
                    'contract_size', 'currency', 'stop_level', 'limit_level',
                    'controlled_risk', 'trailing_step', 'trailing_stop_distance',
                    'market'
                ] <> '{{}}'::jsonb
                OR NOT terms ?& ARRAY[
                    'contract_size', 'currency', 'stop_level', 'limit_level',
                    'controlled_risk', 'trailing_step', 'trailing_stop_distance',
                    'market'
                ]
                OR jsonb_typeof(terms->'stop_level') IS DISTINCT FROM 'object'
                OR (terms->'stop_level') - ARRAY['status', 'value']
                    <> '{{}}'::jsonb
                OR NOT (terms->'stop_level') ?& ARRAY['status', 'value']
                OR jsonb_typeof(terms->'stop_level'->'status')
                    IS DISTINCT FROM 'string'
                OR terms->'stop_level'->>'status' NOT IN (
                    'available', 'missing', 'ambiguous'
                )
                OR (
                    terms->'stop_level'->>'status' = 'available'
                    AND terms->'stop_level'->'value' = 'null'::jsonb
                )
                OR (
                    terms->'stop_level'->'value' <> 'null'::jsonb
                    AND terms->'stop_level'->>'status' NOT IN (
                        'available', 'ambiguous'
                    )
                )
                OR (
                    terms->'stop_level'->'value' <> 'null'::jsonb
                    AND (
                        jsonb_typeof(terms->'stop_level'->'value')
                            IS DISTINCT FROM 'string'
                        OR (terms->'stop_level'->>'value') !~
                            '^[+-]?[0-9]+([.][0-9]+)?([eE][+-]?[0-9]+)?$'
                    )
                )
            ) OR (
                confirmation->'stop_level' IS NOT NULL
                AND confirmation->'stop_level' <> 'null'::jsonb
                AND (
                    jsonb_typeof(confirmation->'stop_level')
                        IS DISTINCT FROM 'string'
                    OR (confirmation->>'stop_level') !~
                        '^[+-]?[0-9]+([.][0-9]+)?([eE][+-]?[0-9]+)?$'
                )
            ) THEN
                RETURN jsonb_build_object(
                    'outcome', 'unresolved', 'findings',
                    '["protection_numeric_refused"]'::jsonb
                );
            END IF;
            stop_level := CASE
                WHEN terms IS NULL OR terms = 'null'::jsonb OR
                    terms->'stop_level'->'value' = 'null'::jsonb THEN NULL
                ELSE (terms->'stop_level'->>'value')::numeric
            END;
            confirmation_stop := NULLIF(
                confirmation->>'stop_level', 'null'
            )::numeric;
            IF level <= 0 OR quantity <= 0 OR level::text IN (
                'NaN', 'Infinity', '-Infinity'
            ) OR quantity::text IN ('NaN', 'Infinity', '-Infinity') THEN
                RETURN jsonb_build_object(
                    'outcome', 'unresolved', 'findings',
                    '["position_numeric_refused"]'::jsonb
                );
            END IF;

            IF quantity <> 0.10 THEN
                findings := findings || '["unexpected_quantity"]'::jsonb;
            END IF;
            IF confirmed_size IS DISTINCT FROM quantity THEN
                findings := findings || '["confirmation_quantity_mismatch"]'::jsonb;
            END IF;
            IF confirmed_level IS DISTINCT FROM level THEN
                findings := findings || '["confirmation_execution_mismatch"]'::jsonb;
            END IF;
            IF terms IS NULL OR terms = 'null'::jsonb OR
                terms->'stop_level'->>'status' IS DISTINCT FROM 'available' OR
                stop_level IS DISTINCT FROM confirmation_stop OR
                (CASE WHEN side = 'BUY' THEN level - stop_level
                    ELSE stop_level - level END) IS DISTINCT FROM 100::numeric OR
                terms->'controlled_risk'->>'status' IS DISTINCT FROM 'available' OR
                terms->'controlled_risk'->>'value' IS DISTINCT FROM 'false' OR
                terms->'limit_level'->>'status' IS DISTINCT FROM 'missing' OR
                terms->'limit_level'->'value' IS DISTINCT FROM 'null'::jsonb OR
                confirmation->'limit_level' IS DISTINCT FROM 'null'::jsonb OR
                terms->'trailing_step'->>'status' IS DISTINCT FROM 'missing' OR
                terms->'trailing_step'->'value' IS DISTINCT FROM 'null'::jsonb OR
                terms->'trailing_stop_distance'->>'status' IS DISTINCT FROM 'missing' OR
                terms->'trailing_stop_distance'->'value' IS DISTINCT FROM 'null'::jsonb
            THEN
                findings := findings || '["unexpected_protection"]'::jsonb;
            END IF;
            isolated := jsonb_array_length(positions) = 1 AND
                jsonb_array_length(orders) = 0;
            IF NOT isolated THEN
                findings := findings || '["unrelated_exposure"]'::jsonb;
            END IF;
            deviation := CASE WHEN original_reference IS NULL THEN NULL
                WHEN side = 'BUY' THEN level - original_reference
                ELSE original_reference - level END;
            IF deviation IS NULL OR abs(deviation) > 50 THEN
                findings := findings || '["execution_deviation"]'::jsonb;
            END IF;

            balances := exposure->'account'->'balances';
            IF balances IS NOT NULL AND balances <> 'null'::jsonb AND
                jsonb_typeof(balances) IS DISTINCT FROM 'object' THEN
                RETURN jsonb_build_object(
                    'outcome', 'unresolved', 'findings',
                    '["account_numeric_source_refused"]'::jsonb
                );
            END IF;
            IF balances IS NOT NULL AND balances <> 'null'::jsonb AND EXISTS (
                SELECT FROM (VALUES
                    (balances->'balance'), (balances->'profit_loss'),
                    (balances->'deposit'), (balances->'available')
                ) AS amount(value)
                WHERE value IS NOT NULL AND value <> 'null'::jsonb AND (
                    jsonb_typeof(value) IS DISTINCT FROM 'string'
                    OR value#>>'{{}}' !~
                        '^[+-]?[0-9]+([.][0-9]+)?([eE][+-]?[0-9]+)?$'
                )
            ) THEN
                RETURN jsonb_build_object(
                    'outcome', 'unresolved', 'findings',
                    '["account_numeric_source_refused"]'::jsonb
                );
            END IF;
            IF balances IS NOT NULL AND
                balances->>'balance' IS NOT NULL AND
                balances->>'profit_loss' IS NOT NULL AND
                balances->>'deposit' IS NOT NULL AND
                balances->>'available' IS NOT NULL THEN
                balance := (balances->>'balance')::numeric;
                profit_loss := (balances->>'profit_loss')::numeric;
                deposit := (balances->>'deposit')::numeric;
                available := (balances->>'available')::numeric;
                financial_inconsistent := deposit < 0 OR
                    abs(available - (balance + profit_loss - deposit)) > 0.01;
            END IF;
            IF financial_inconsistent THEN
                findings := findings || '["account_financial_consistency"]'::jsonb;
            END IF;
            margin := CASE WHEN isolated THEN deposit ELSE NULL END;
            IF margin IS NULL OR margin < 0 OR margin > 500 THEN
                findings := findings || '["account_margin"]'::jsonb;
            END IF;
            candidate_margin := NULLIF(
                opening->'eligibility'->'conversion'->>'margin_sek', ''
            )::numeric;
            stressed_margin := NULLIF(
                opening->'eligibility'->'conversion'->>'stressed_margin_sek', ''
            )::numeric;
            IF candidate_margin IS NULL OR stressed_margin IS NULL OR
                jsonb_typeof(
                    opening->'eligibility'->'conversion'->'margin_sek'
                ) IS DISTINCT FROM 'string' OR
                jsonb_typeof(
                    opening->'eligibility'->'conversion'->'stressed_margin_sek'
                ) IS DISTINCT FROM 'string' OR
                opening->'eligibility'->'conversion'->>'margin_sek' !~
                    '^[+-]?[0-9]+([.][0-9]+)?([eE][+-]?[0-9]+)?$' OR
                opening->'eligibility'->'conversion'->>'stressed_margin_sek' !~
                    '^[+-]?[0-9]+([.][0-9]+)?([eE][+-]?[0-9]+)?$' OR
                candidate_margin::text IN ('NaN', 'Infinity', '-Infinity') OR
                stressed_margin::text IN ('NaN', 'Infinity', '-Infinity') THEN
                RETURN jsonb_build_object(
                    'outcome', 'unresolved', 'findings',
                    '["upstream_numeric_source_refused"]'::jsonb
                );
            END IF;
            outcome := CASE WHEN findings = '[]'::jsonb THEN 'expected'
                ELSE 'abnormal' END;
            RETURN jsonb_build_object(
                'outcome', outcome, 'deal_id', deal_id, 'quantity', quantity,
                'execution_level', level, 'reference_level', original_reference,
                'adverse_deviation', deviation, 'account_margin_sek', margin,
                'candidate_margin_sek', candidate_margin,
                'stressed_margin_sek', stressed_margin,
                'margin_difference_sek', margin - candidate_margin,
                'stressed_margin_difference_sek', margin - stressed_margin,
                'findings', findings
            );
        EXCEPTION
        WHEN data_exception THEN
            RETURN jsonb_build_object(
                'outcome', 'unresolved', 'findings', '["malformed_source"]'::jsonb
            );
        WHEN others THEN
            RAISE EXCEPTION 'Empirical predicate unavailable'
                USING ERRCODE = 'P0001';
        END;
        $predicate$;
        REVOKE ALL ON FUNCTION
            mrml_acquisition_api.empirical_native_successor_predicate(uuid,uuid,text)
            FROM PUBLIC;
        REVOKE ALL ON FUNCTION
            mrml_acquisition_api.record_empirical_open_reconciliation(
                uuid,uuid,text,text,text,uuid,integer,uuid,uuid,uuid,uuid,uuid,
                timestamptz,timestamptz,jsonb,jsonb
            ) FROM PUBLIC;
        REVOKE ALL ON FUNCTION
            mrml_acquisition_api.record_empirical_open_attribution(
                uuid,uuid,text,text,text
            ) FROM PUBLIC;

        DO $legacy$
        BEGIN
            IF EXISTS (
                SELECT FROM pg_roles WHERE rolname = 'mrml_admission_service'
            ) THEN
                REVOKE ALL ON FUNCTION
                    mrml_acquisition_api.record_empirical_open_reconciliation(
                        uuid,uuid,text,text,text,uuid,integer,uuid,uuid,uuid,uuid,uuid,
                        timestamptz,timestamptz,jsonb,jsonb
                    ) FROM mrml_admission_service;
                REVOKE ALL ON FUNCTION
                    mrml_acquisition_api.record_empirical_open_attribution(
                        uuid,uuid,text,text,text
                    ) FROM mrml_admission_service;
                REVOKE INSERT ON public.execution_accounts,
                    public.broker_observations, public.broker_assessments,
                    public.broker_assessment_inputs FROM mrml_admission_service;
                REVOKE INSERT (id, provider, environment, account_id)
                    ON public.execution_accounts FROM mrml_admission_service;
                REVOKE INSERT (
                    id, scope_id, intent_id, original_id, kind, source, observed_at,
                    recorded_at, started_at, ended_at, collection_status,
                    target_deal_id, member_count, schema_version, digest, payload
                ) ON public.broker_observations FROM mrml_admission_service;
                REVOKE INSERT (
                    id, scope_id, intent_id, positions_id, orders_id,
                    transaction_count, algorithm, evaluated_at, max_age_us,
                    status, reason, confirmation_outcome, evidence_ids
                ) ON public.broker_assessments FROM mrml_admission_service;
                REVOKE INSERT (
                    assessment_id, ordinal, scope_id, intent_id, observation_id
                ) ON public.broker_assessment_inputs FROM mrml_admission_service;
            END IF;
        END;
        $legacy$;
    """)


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute(f"""
        DO $rollback$
        BEGIN
            IF EXISTS (
                SELECT FROM mrml_authority.empirical_native_reconciliation_lineage
            ) THEN
                RAISE EXCEPTION
                    'Cannot discard immutable empirical reconciliation lineage';
            END IF;
        END;
        $rollback$;
        DROP FUNCTION {_READER};
        DROP FUNCTION
            mrml_acquisition_api.empirical_native_successor_predicate(uuid,uuid,text);
        DROP TABLE mrml_authority.empirical_native_reconciliation_lineage;
    """)
