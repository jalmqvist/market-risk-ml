"""Resolve the bounded empirical CLOSE from independently saved native receipts."""

from alembic import op

revision = "0036_empirical_close_terminal"
down_revision = "0035_empirical_full_close"

_REASON = """
    (reason = 'OPERATIONAL_RESTRICTION' AND claim_id IS NULL
        AND intent_id IS NULL AND assessment_id IS NULL
        AND positions_id IS NULL AND orders_id IS NULL)
    OR (reason IN ('OPENING_RESOLVED', 'REJECTION_RESOLVED')
        AND claim_id IS NOT NULL AND intent_id IS NOT NULL
        AND assessment_id IS NOT NULL AND positions_id IS NOT NULL
        AND orders_id IS NOT NULL)
"""

_CLOSE_REASON = """
    OR (reason = 'CLOSING_RESOLVED'
        AND claim_id IS NOT NULL AND intent_id IS NOT NULL
        AND assessment_id IS NULL AND positions_id IS NOT NULL
        AND orders_id IS NOT NULL)
"""

_SOURCE = """
    DO $migration$
    DECLARE definition text;
    BEGIN
        SELECT pg_get_functiondef(
            'mrml_acquisition_api.empirical_reconciliation_snapshot(uuid,uuid,text)'
                ::regprocedure
        ) INTO STRICT definition;
        IF strpos(definition, 'a.operation = approval.operation') = 0 THEN
            RAISE EXCEPTION 'Missing operation-aware attempt source';
        END IF;
        definition := replace(definition,
            'mrml_acquisition_api.empirical_reconciliation_snapshot',
            'mrml_authority.empirical_close_source');
        definition := replace(definition,
            'session_user = ''mrml_admission_service'' AND NOT pg_is_in_recovery()',
            'NOT pg_is_in_recovery() AND a.operation = ''CLOSE''');
        definition := replace(definition,
            '= session_user', '= ''mrml_admission_service''');
        EXECUTE definition;
    END;
    $migration$;
    REVOKE ALL ON FUNCTION mrml_authority.empirical_close_source(uuid,uuid,text)
        FROM PUBLIC;

    CREATE TABLE mrml_authority.empirical_close_results (
        attempt_id uuid PRIMARY KEY REFERENCES mrml_authority.dispatch_attempts,
        scope_id uuid NOT NULL UNIQUE REFERENCES public.execution_accounts,
        claim_id uuid NOT NULL UNIQUE REFERENCES public.execution_claims,
        predecessor uuid NOT NULL REFERENCES
            mrml_authority.empirical_open_reconciliation_results(attempt_id),
        hold_id uuid NOT NULL UNIQUE REFERENCES mrml_authority.native_recovery_holds,
        transition_id uuid NOT NULL UNIQUE REFERENCES public.broker_gate_transitions
            DEFERRABLE INITIALLY DEFERRED,
        source_digest text NOT NULL,
        confirmation_source uuid NOT NULL REFERENCES
            mrml_authority.empirical_reconciliation_observations,
        inventory_source uuid NOT NULL REFERENCES
            mrml_authority.empirical_reconciliation_observations,
        confirmation_id uuid NOT NULL REFERENCES public.broker_observations,
        positions_id uuid NOT NULL REFERENCES public.broker_observations,
        orders_id uuid NOT NULL REFERENCES public.broker_observations,
        recorded_at timestamptz NOT NULL DEFAULT clock_timestamp()
    );
    CREATE TRIGGER immutable_empirical_close_results
        BEFORE UPDATE OR DELETE OR TRUNCATE ON mrml_authority.empirical_close_results
        FOR EACH STATEMENT EXECUTE FUNCTION public.mrml_execution_immutable();
    REVOKE ALL ON mrml_authority.empirical_close_results FROM PUBLIC;
"""

_EVIDENCE = """
    CREATE FUNCTION mrml_authority.empirical_close_evidence(source jsonb, account text)
    RETURNS jsonb LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
    DECLARE document jsonb; prior jsonb; action jsonb; observation jsonb;
        receipt jsonb; confirmation jsonb; inventory jsonb; raw jsonb;
        exposure jsonb; quote jsonb; funds jsonb; ids uuid[] := ARRAY[]::uuid[];
        receipts uuid[] := ARRAY[]::uuid[]; kinds text[] := ARRAY[]::text[];
        last_completed timestamptz; observed timestamptz; started timestamptz;
        anchor timestamptz; acknowledged timestamptz; last_poll timestamptz;
        deadline timestamptz; tick numeric; last_tick numeric; total integer;
    BEGIN
        document := (source->>'document')::jsonb;
        action := (document#>>'{action,canonical}')::jsonb;
        prior := mrml_authority.empirical_close_predecessor((source->>'scope')::uuid);
        anchor := (source->>'anchor')::timestamptz;
        acknowledged := (source->>'outcome_recorded_at')::timestamptz;
        deadline := anchor + interval '20 seconds';
        IF NOT coalesce(
            source->>'operation' = 'CLOSE'
            AND source->>'transport_outcome' = 'acknowledged'
            AND source->>'reference' ~ '^[A-Za-z0-9_-]{1,30}$'
            AND source->>'reference' <> prior#>>'{confirmation,returned_reference}'
            AND source->>'digest' =
                mrml_authority.acquisition_digest(source->>'document')
            AND document->>'contract' = 'protected-empirical-close-v1'
            AND document->'predecessor' = prior
            AND source->>'gate_revision' = prior->>'revision'
            AND document#>'{eligibility,refusals}' = '[]'::jsonb
            AND action->>'operation' = 'CLOSE'
            AND action->>'instrument' = prior->>'instrument'
            AND action->>'target_deal_id' = prior->>'deal'
            AND action->>'side' = CASE prior->>'side' WHEN 'BUY' THEN 'SELL'
                WHEN 'SELL' THEN 'BUY' END
            AND (action->>'quantity')::numeric = 0.10
            AND anchor <= acknowledged AND acknowledged < deadline, false
        ) THEN RETURN NULL; END IF;

        FOR observation IN
            SELECT value FROM jsonb_array_elements(source->'observations')
        LOOP
            raw := (observation->>'canonical')::jsonb;
            IF raw IS NULL THEN CONTINUE; END IF;
            IF NOT coalesce(
                raw->>'contract' = 'empirical-close-observation-v1'
                AND raw->>'session' = source->>'session'
                AND raw->>'reference' = source->>'reference'
                AND raw->>'attempt' = source->>'attempt'
                AND observation->>'digest' =
                    mrml_authority.acquisition_digest(observation->>'canonical')
                AND (observation->>'recorded_at')::timestamptz < deadline
                AND inventory IS NULL, false
            ) THEN RETURN NULL; END IF;
            kinds := ARRAY[]::text[];
            FOR receipt IN SELECT value FROM jsonb_array_elements(raw->'receipts')
            LOOP
                started := (receipt#>>'{timing,started_at}')::timestamptz;
                observed := (receipt#>>'{timing,received_at}')::timestamptz;
                tick := (receipt#>>'{timing,started_tick}')::numeric;
                IF NOT coalesce(
                    acknowledged <= started AND started <= observed
                    AND observed <= (observation->>'recorded_at')::timestamptz
                    AND observed < deadline
                    AND observed - started < interval '2 seconds'
                    AND coalesce(last_completed, acknowledged) <= started
                    AND coalesce(last_tick, tick) <= tick
                    AND tick <= (receipt#>>'{timing,received_tick}')::numeric
                    AND (receipt#>>'{timing,received_tick}')::numeric - tick < 2
                    AND NOT (receipt->>'request_id')::uuid = ANY(ids)
                    AND NOT (receipt->>'receipt_id')::uuid = ANY(receipts)
                    AND receipt->>'receipt_id' IS NOT NULL
                    AND EXISTS (
                        SELECT FROM mrml_authority.empirical_reconciliation_reads r
                        WHERE r.id = (receipt->>'request_id')::uuid
                            AND r.scope_id = (source->>'scope')::uuid
                            AND r.attempt_id = (source->>'attempt')::uuid
                            AND r.kind = receipt->>'kind'
                            AND anchor <= r.reserved_at AND r.reserved_at <= started
                    ), false
                ) THEN RETURN NULL; END IF;
                ids := array_append(ids, (receipt->>'request_id')::uuid);
                receipts := array_append(receipts, (receipt->>'receipt_id')::uuid);
                kinds := array_append(kinds, receipt->>'kind');
                last_completed := observed;
                last_tick := (receipt#>>'{timing,received_tick}')::numeric;
            END LOOP;
            IF observation->>'id' IS DISTINCT FROM ids[cardinality(ids)]::text
                OR raw->>'last_kind' IS DISTINCT FROM kinds[cardinality(kinds)]
            THEN RETURN NULL; END IF;
            IF kinds = ARRAY['confirmation'] AND confirmation IS NULL THEN
                IF last_poll IS NOT NULL AND
                    (raw#>>'{receipts,0,timing,started_at}')::timestamptz
                        < last_poll + interval '2 seconds'
                THEN RETURN NULL; END IF;
                last_poll := (raw#>>'{receipts,0,timing,started_at}')::timestamptz;
                IF raw#>>'{value,deal_status}' IN ('ACCEPTED', 'REJECTED') THEN
                    confirmation := observation;
                END IF;
            ELSIF kinds =
                ARRAY['session','accounts','positions','working_orders','session']
                AND confirmation IS NOT NULL THEN
                inventory := observation;
            ELSE RETURN NULL;
            END IF;
        END LOOP;

        SELECT count(*) INTO total FROM mrml_authority.empirical_reconciliation_reads
        WHERE attempt_id = (source->>'attempt')::uuid;
        IF total <> cardinality(ids) OR total NOT BETWEEN 6 AND 10
            OR confirmation IS NULL OR inventory IS NULL THEN RETURN NULL; END IF;
        quote := (confirmation->>'canonical')::jsonb->'value';
        exposure := (inventory->>'canonical')::jsonb->'value';
        funds := exposure#>'{account,balances}';
        IF NOT coalesce(
            quote->>'deal_reference' = source->>'reference'
            AND quote->>'deal_status' = 'ACCEPTED' AND quote->>'status' = 'CLOSED'
            AND quote->>'reason' IN ('SUCCESS')
            AND quote->>'epic' = action->>'instrument'
            AND quote->>'direction' = action->>'side'
            AND quote->>'deal_id' = prior->>'deal'
            AND (quote->>'size')::numeric = 0.10
            AND quote->'affected_deals' = jsonb_build_array(
                jsonb_build_object('deal_id', prior->>'deal', 'status', 'FULLY_CLOSED')
            )
            AND exposure->'positions' = '[]'::jsonb
            AND exposure->'working_orders' = '[]'::jsonb
            AND exposure#>'{account_scope,scope}' = document#>'{action,scope}'
            AND exposure#>>'{account_scope,currency}' = 'SEK'
            AND exposure#>>'{account,account_id}' = account
            AND exposure#>>'{account,currency}' = 'SEK'
            AND exposure#>>'{account,account_type}' = 'CFD'
            AND exposure#>>'{account,status}' = 'ENABLED'
            AND exposure#>'{account,active}' = 'true'::jsonb
            AND (funds->>'deposit')::numeric = 0
            AND (funds->>'profit_loss')::numeric = 0
            AND abs((funds->>'balance')::numeric - (funds->>'available')::numeric)
                <= 0.01, false
        ) THEN RETURN NULL; END IF;
        RETURN jsonb_build_object(
            'prior', prior, 'confirmation', confirmation, 'inventory', inventory,
            'digest', mrml_authority.acquisition_digest(
                (source - 'exposure_pending')::text
            )
        );
    EXCEPTION WHEN data_exception THEN RETURN NULL;
    END;
    $$;
    REVOKE ALL ON FUNCTION
        mrml_authority.empirical_close_evidence(jsonb,text) FROM PUBLIC;
"""

_PROJECTION = """
    CREATE FUNCTION mrml_authority.project_empirical_close_observation(
        attempt uuid, scope uuid, intent uuid, role text, receipt jsonb,
        source_id uuid, source_sha text, payload jsonb
    ) RETURNS uuid LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
    DECLARE projection uuid := gen_random_uuid(); kind text; label text;
        recorded timestamptz; started timestamptz; collection text;
        member_count integer; owning_intent uuid; original text; fingerprint text;
    BEGIN
        kind := CASE role WHEN 'confirmation' THEN 'CONFIRMATION'
            WHEN 'positions' THEN 'POSITIONS' WHEN 'orders' THEN 'WORKING_ORDERS' END;
        label := 'connected-synthetic-close-' || role;
        original := receipt->>'receipt_id';
        recorded := (receipt#>>'{timing,received_at}')::timestamptz;
        IF role = 'confirmation' THEN
            owning_intent := intent;
        ELSE
            started := (receipt#>>'{timing,started_at}')::timestamptz;
            collection := 'COMPLETE';
            member_count := 0;
        END IF;
        fingerprint := mrml_authority.empirical_observation_digest(
            projection, scope, owning_intent, original, kind, label, recorded,
            started, CASE WHEN started IS NOT NULL THEN recorded END,
            collection, NULL, member_count, 1, payload
        );
        INSERT INTO mrml_authority.empirical_native_projection_lineage (
            attempt_id, scope_id, intent_id, projection_role, source_observation_id,
            source_sha256, projection_id, projection_sha256, projection_kind
        ) VALUES (attempt, scope, intent, role, source_id, source_sha,
            projection, fingerprint, kind);
        INSERT INTO public.broker_observations (
            id, scope_id, intent_id, original_id, kind, source, observed_at,
            recorded_at, started_at, ended_at, collection_status,
            target_deal_id, member_count, schema_version, digest, payload
        ) VALUES (
            projection, scope, owning_intent, original, kind, label, recorded,
            clock_timestamp(), started, CASE WHEN started IS NOT NULL THEN recorded END,
            collection, NULL, member_count, 1, fingerprint, payload
        );
        RETURN projection;
    END;
    $$;
    REVOKE ALL ON FUNCTION mrml_authority.project_empirical_close_observation(
        uuid,uuid,uuid,text,jsonb,uuid,text,jsonb
    ) FROM PUBLIC;
"""

_REPLAY = """
    CREATE FUNCTION mrml_authority.empirical_close_gate_replay(
        wanted_claim uuid, wanted_transition uuid
    ) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER
    SET search_path = pg_catalog, pg_temp SET timezone = 'UTC' AS $$
    DECLARE result mrml_authority.empirical_close_results%ROWTYPE;
        attempt mrml_authority.dispatch_attempts%ROWTYPE;
        source jsonb; proof jsonb; account text;
    BEGIN
        IF session_user NOT IN ('mrml_runtime','mrml_reconciliation_service')
            AND NOT pg_has_role(session_user, 'mrml_admission_owner', 'MEMBER')
        THEN RETURN NULL; END IF;
        SELECT * INTO result FROM mrml_authority.empirical_close_results r
        WHERE r.claim_id = wanted_claim AND r.transition_id = wanted_transition;
        IF NOT FOUND THEN RETURN NULL; END IF;
        SELECT * INTO STRICT attempt FROM mrml_authority.dispatch_attempts a
        WHERE a.id = result.attempt_id AND a.scope_id = result.scope_id
            AND a.claim_id = result.claim_id AND a.operation = 'CLOSE'
            AND a.admission_hold_id = result.hold_id;
        SELECT account_id INTO STRICT account FROM public.execution_accounts
        WHERE id = result.scope_id AND provider = 'IG' AND environment = 'demo';
        source := mrml_authority.empirical_close_source(
            attempt.id, attempt.principal_id, account);
        proof := mrml_authority.empirical_close_evidence(source, account);
        IF NOT coalesce(
            proof->>'digest' = result.source_digest
            AND proof#>>'{prior,attempt}' = result.predecessor::text
            AND proof#>>'{confirmation,id}' = result.confirmation_source::text
            AND proof#>>'{inventory,id}' = result.inventory_source::text
            AND mrml_authority.native_hold_state(result.hold_id) = 'committed'
            AND EXISTS (
                SELECT FROM mrml_authority.native_recovery_events e
                WHERE e.hold_id = result.hold_id AND e.state = 'committed'
                    AND e.original_xact_status = 'committed'
                    AND e.primary_snapshot_sha256 = result.source_digest
                    AND e.marker_snapshot_sha256 = result.source_digest
            )
            AND EXISTS (
                SELECT FROM public.broker_gate_transitions t
                WHERE t.id = result.transition_id AND t.scope_id = result.scope_id
                    AND t.claim_id = result.claim_id AND t.intent_id = attempt.intent_id
                    AND t.reason = 'CLOSING_RESOLVED'
                    AND t.actor = 'protected-empirical-close'
                    AND t.policy = 'account-gate-v1'
                    AND t.previous_revision = attempt.gate_revision
                    AND t.revision = attempt.gate_revision + 1
                    AND t.positions_id = result.positions_id
                    AND t.orders_id = result.orders_id
            )
            AND 3 = (
                SELECT count(*)
                FROM mrml_authority.empirical_native_projection_lineage l
                JOIN public.broker_observations o
                    ON (o.id, o.scope_id, o.digest, o.kind) =
                       (l.projection_id, l.scope_id,
                        l.projection_sha256, l.projection_kind)
                WHERE l.attempt_id = attempt.id AND l.scope_id = result.scope_id
                    AND l.intent_id = attempt.intent_id
                    AND l.projection_sha256 =
                        mrml_authority.empirical_observation_digest(
                        o.id, o.scope_id, o.intent_id, o.original_id, o.kind, o.source,
                        o.observed_at, o.started_at, o.ended_at, o.collection_status,
                        o.target_deal_id, o.member_count, o.schema_version, o.payload
                    )
                    AND (
                        (l.projection_role = 'confirmation'
                            AND o.id = result.confirmation_id
                            AND l.source_observation_id = result.confirmation_source
                            AND l.source_sha256 = proof#>>'{confirmation,digest}')
                        OR (l.projection_role IN ('positions', 'orders')
                            AND o.id = CASE l.projection_role WHEN 'positions'
                                THEN result.positions_id ELSE result.orders_id END
                            AND o.payload::jsonb = '[]'::jsonb
                            AND l.source_observation_id = result.inventory_source
                            AND l.source_sha256 = proof#>>'{inventory,digest}')
                    )
            ), false
        ) THEN RETURN NULL; END IF;
        RETURN jsonb_build_object(
            'outcome', 'expected', 'attempt', attempt.id,
            'reference', source->>'reference', 'opening_claim', proof#>>'{prior,claim}',
            'confirmation', result.confirmation_id, 'positions', result.positions_id,
            'orders', result.orders_id, 'transition', result.transition_id,
            'source_digest', result.source_digest, 'hold', result.hold_id,
            'recovery_pending', EXISTS (
                SELECT FROM mrml_authority.native_recovery_holds h
                WHERE h.scope_id = result.scope_id AND h.id <> result.hold_id
                    AND h.id <> (proof#>>'{prior,hold}')::uuid
                    AND mrml_authority.native_hold_state(h.id) <> 'cleared'
            )
        );
    END;
    $$;
    REVOKE ALL ON FUNCTION
        mrml_authority.empirical_close_gate_replay(uuid,uuid) FROM PUBLIC;

    CREATE FUNCTION mrml_acquisition_api.read_empirical_close_finalization(
        wanted_attempt uuid, principal uuid, account text
    ) RETURNS jsonb LANGUAGE sql SECURITY DEFINER
    SET search_path = pg_catalog, pg_temp AS $$
        SELECT mrml_authority.empirical_close_gate_replay(r.claim_id, r.transition_id)
        FROM mrml_authority.empirical_close_results r
        JOIN mrml_authority.dispatch_attempts a ON a.id = r.attempt_id
        JOIN public.execution_accounts s ON s.id = r.scope_id
        WHERE session_user = 'mrml_reconciliation_service'
            AND a.id = wanted_attempt AND a.principal_id = principal
            AND s.account_id = account AND s.provider = 'IG' AND s.environment = 'demo'
    $$;
    REVOKE ALL ON FUNCTION mrml_acquisition_api.read_empirical_close_finalization(
        uuid,uuid,text
    ) FROM PUBLIC;
"""

_FINALIZER = """
    CREATE FUNCTION mrml_acquisition_api.finalize_empirical_close(
        wanted_attempt uuid, principal uuid, account text
    ) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER
    SET search_path = pg_catalog, pg_temp SET timezone = 'UTC' AS $$
    DECLARE source jsonb; scope uuid; intent uuid; claim uuid; hold uuid; attempt uuid;
        proof jsonb; prior jsonb; raw jsonb; inventory jsonb; confirmation jsonb;
        transition uuid; confirmation_id uuid; positions_id uuid; orders_id uuid;
        confirmation_source uuid; inventory_source uuid; previous integer;
        result jsonb; finalized timestamptz; exposure_started timestamptz;
    BEGIN
        IF session_user <> 'mrml_reconciliation_service' OR wanted_attempt IS NULL
            OR principal IS NULL OR account IS NULL
        THEN RAISE EXCEPTION 'Restricted empirical CLOSE finalizer required'; END IF;
        PERFORM mrml_authority.require_recovery_transaction(true);
        source := mrml_authority.empirical_close_source(
            wanted_attempt, principal, account);
        IF source IS NULL THEN RETURN NULL; END IF;
        scope := (source->>'scope')::uuid;
        PERFORM mrml_authority.lock_account(scope);
        source := mrml_authority.empirical_close_source(
            wanted_attempt, principal, account);
        IF source IS NULL OR source->>'scope' IS DISTINCT FROM scope::text
        THEN RETURN NULL; END IF;
        IF EXISTS (
            SELECT FROM mrml_authority.empirical_close_results r
            WHERE r.attempt_id = wanted_attempt
        ) THEN
            RETURN mrml_acquisition_api.read_empirical_close_finalization(
                wanted_attempt, principal, account);
        END IF;
        proof := mrml_authority.empirical_close_evidence(source, account);
        IF proof IS NULL THEN RETURN NULL; END IF;
        prior := proof->'prior';
        hold := (source->>'hold')::uuid;
        IF NOT mrml_authority.empirical_close_gate(scope, prior, hold)
            OR mrml_authority.native_hold_state(hold) <> 'pending'
            OR pg_xact_status((source->>'admission_xid')::xid8)
                IS DISTINCT FROM 'committed'
        THEN RETURN NULL; END IF;
        attempt := wanted_attempt;
        intent := (source->>'intent')::uuid;
        claim := (source->>'claim')::uuid;
        previous := (source->>'gate_revision')::integer;
        transition := gen_random_uuid();
        confirmation := (proof#>>'{confirmation,canonical}')::jsonb;
        inventory := (proof#>>'{inventory,canonical}')::jsonb;
        exposure_started :=
            (inventory#>>'{receipts,1,timing,started_at}')::timestamptz;
        finalized := clock_timestamp();
        IF exposure_started > finalized
            OR finalized >= exposure_started + interval '30 seconds'
        THEN RETURN NULL; END IF;

        confirmation_source := (proof#>>'{confirmation,id}')::uuid;
        inventory_source := (proof#>>'{inventory,id}')::uuid;
        raw := confirmation->'value';
        confirmation_id := mrml_authority.project_empirical_close_observation(
            attempt, scope, intent, 'confirmation', confirmation#>'{receipts,0}',
            confirmation_source, proof#>>'{confirmation,digest}',
            jsonb_build_object(
                'returned_reference', raw->'deal_reference',
                'outcome', raw->'deal_status',
                'transaction_deal_id', raw->'deal_id',
                'affected_deals', jsonb_build_array(jsonb_build_object(
                    'deal_id', raw->'deal_id', 'effect', 'FULLY_CLOSED')),
                'instrument', raw->'epic', 'side', raw->'direction',
                'quantity', (raw->>'size')::numeric, 'reason', raw->'reason',
                'object_status', raw->'status', 'definitive_rejection', false,
                'level', (raw->>'level')::numeric,
                'stop_level', (raw->>'stop_level')::numeric,
                'limit_level', (raw->>'limit_level')::numeric,
                'raw_date', raw->'raw_date'
            )
        );
        positions_id := mrml_authority.project_empirical_close_observation(
            attempt, scope, intent, 'positions', inventory#>'{receipts,2}',
            inventory_source, proof#>>'{inventory,digest}', '[]'::jsonb
        );
        orders_id := mrml_authority.project_empirical_close_observation(
            attempt, scope, intent, 'orders', inventory#>'{receipts,3}',
            inventory_source, proof#>>'{inventory,digest}', '[]'::jsonb
        );
        INSERT INTO mrml_authority.empirical_close_results (
            attempt_id, scope_id, claim_id, predecessor, hold_id, transition_id,
            source_digest, confirmation_source, inventory_source, confirmation_id,
            positions_id, orders_id
        ) VALUES (
            attempt, scope, claim, (prior->>'attempt')::uuid, hold, transition,
            proof->>'digest', confirmation_source, inventory_source, confirmation_id,
            positions_id, orders_id
        );
        INSERT INTO public.broker_gate_transitions (
            id, scope_id, revision, previous_revision, reason, before_blockers,
            after_blockers, claim_id, intent_id, positions_id, orders_id, actor,
            policy, decided_at, recorded_at
        ) VALUES (
            transition, scope, previous + 1, previous, 'CLOSING_RESOLVED',
            '["BROKER_IDENTITY_UNVERIFIED","CLAIM_UNRESOLVED"]'::json,
            '["BROKER_IDENTITY_UNVERIFIED"]'::json, claim, intent, positions_id,
            orders_id, 'protected-empirical-close', 'account-gate-v1', finalized,
            clock_timestamp()
        );
        INSERT INTO mrml_authority.native_recovery_events (
            hold_id, revision, state, original_xact_status,
            primary_snapshot_sha256, marker_snapshot_sha256
        ) VALUES (
            hold, 1, 'committed', 'committed', proof->>'digest', proof->>'digest'
        );
        result := mrml_acquisition_api.read_empirical_close_finalization(
            wanted_attempt, principal, account);
        IF result IS NULL THEN
            RAISE EXCEPTION 'Terminal empirical CLOSE replay refused';
        END IF;
        RETURN result;
    END;
    $$;
    REVOKE ALL ON FUNCTION mrml_acquisition_api.finalize_empirical_close(uuid,uuid,text)
    FROM PUBLIC;
"""

_GUARD = """
    CREATE FUNCTION mrml_authority.bind_empirical_close_terminal()
    RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
    SET search_path = pg_catalog, pg_temp AS $$
    BEGIN
        IF NEW.reason = 'CLOSING_RESOLVED' AND (
            session_user <> 'mrml_reconciliation_service' OR NOT EXISTS (
                SELECT FROM mrml_authority.empirical_close_results r
                JOIN mrml_authority.dispatch_attempts a ON a.id = r.attempt_id
                WHERE r.transition_id = NEW.id AND r.scope_id = NEW.scope_id
                    AND r.claim_id = NEW.claim_id AND a.intent_id = NEW.intent_id
                    AND a.operation = 'CLOSE'
                    AND a.gate_revision = NEW.previous_revision
                    AND r.positions_id = NEW.positions_id
                    AND r.orders_id = NEW.orders_id
                    AND NEW.actor = 'protected-empirical-close'
            )
        ) THEN
            RAISE EXCEPTION 'Terminal CLOSE requires protected reconciliation';
        END IF;
        RETURN NEW;
    END;
    $$;
    REVOKE ALL ON FUNCTION mrml_authority.bind_empirical_close_terminal() FROM PUBLIC;
    CREATE TRIGGER bind_empirical_close_terminal
        BEFORE INSERT ON public.broker_gate_transitions
        FOR EACH ROW EXECUTE FUNCTION mrml_authority.bind_empirical_close_terminal();
"""

_PATCHES = (
    (
        "public.mrml_check_gate_transition()",
        "IF NEW.claim_id IS NOT NULL THEN",
        "IF NEW.claim_id IS NOT NULL AND NEW.reason <> 'CLOSING_RESOLVED' THEN",
    ),
    (
        "mrml_authority.require_empirical_hold_resolution()",
        """THEN
                RAISE EXCEPTION 'Empirical hold requires protected reconciliation';""",
        """AND NOT EXISTS (
                SELECT FROM mrml_authority.empirical_close_results r
                JOIN public.broker_gate_transitions t ON t.id = r.transition_id
                WHERE r.hold_id = NEW.hold_id AND t.reason = 'CLOSING_RESOLVED'
                    AND session_user = 'mrml_reconciliation_service'
                    AND NEW.original_xact_status = 'committed'
                    AND NEW.primary_snapshot_sha256 = r.source_digest
                    AND NEW.marker_snapshot_sha256 = r.source_digest
            ) THEN
                RAISE EXCEPTION 'Empirical hold requires protected reconciliation';""",
    ),
    (
        "mrml_acquisition_api.reserve_empirical_reconciliation_read"
        "(uuid,uuid,text,uuid,text)",
        "IF kind = 'confirmation' AND evidence->>'operation' = 'CLOSE'",
        """IF EXISTS (
                SELECT FROM mrml_authority.empirical_close_results r
                WHERE r.attempt_id = wanted_attempt
            ) THEN RAISE EXCEPTION 'Terminal CLOSE read source is sealed'; END IF;
            IF kind = 'confirmation' AND evidence->>'operation' = 'CLOSE'""",
    ),
)


def _patch(downgrade: bool = False) -> None:
    for signature, before, after in _PATCHES:
        if downgrade:
            before, after = after, before
        op.execute(f"""
            DO $migration$
            DECLARE definition text;
            BEGIN
                SELECT pg_get_functiondef('{signature}'::regprocedure)
                    INTO STRICT definition;
                IF strpos(definition, $before${before}$before$) = 0 THEN
                    RAISE EXCEPTION 'Unexpected reconciliation function definition';
                END IF;
                EXECUTE replace(definition,
                    $before${before}$before$, $after${after}$after$);
            END;
            $migration$;
        """)


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.drop_constraint(
        "ck_gate_transition_reason", "broker_gate_transitions", type_="check"
    )
    op.create_check_constraint(
        "ck_gate_transition_reason", "broker_gate_transitions", _REASON + _CLOSE_REASON
    )
    for statement in (_SOURCE, _EVIDENCE, _PROJECTION, _REPLAY, _FINALIZER, _GUARD):
        op.execute(statement)
    _patch()


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("""
        LOCK TABLE mrml_authority.empirical_close_results IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (SELECT FROM mrml_authority.empirical_close_results) THEN
                RAISE EXCEPTION 'Cannot discard terminal empirical CLOSE history';
            END IF;
        END $$;
    """)
    _patch(downgrade=True)
    op.execute("""
        DROP TRIGGER bind_empirical_close_terminal ON public.broker_gate_transitions;
        DROP FUNCTION mrml_authority.bind_empirical_close_terminal(),
            mrml_acquisition_api.finalize_empirical_close(uuid,uuid,text),
            mrml_acquisition_api.read_empirical_close_finalization(uuid,uuid,text),
            mrml_authority.empirical_close_gate_replay(uuid,uuid),
            mrml_authority.project_empirical_close_observation(
                uuid,uuid,uuid,text,jsonb,uuid,text,jsonb),
            mrml_authority.empirical_close_evidence(jsonb,text),
            mrml_authority.empirical_close_source(uuid,uuid,text);
        DROP TABLE mrml_authority.empirical_close_results;
    """)
    op.drop_constraint(
        "ck_gate_transition_reason", "broker_gate_transitions", type_="check"
    )
    op.create_check_constraint(
        "ck_gate_transition_reason", "broker_gate_transitions", _REASON
    )
