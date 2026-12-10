"""Finalize empirical OPEN from native evidence in one protected transaction."""

from alembic import op

revision = "0034_empirical_open_atomic"
down_revision = "0033_empirical_native_successor"


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("""
        CREATE FUNCTION mrml_authority.empirical_projection_json(value jsonb)
        RETURNS text LANGUAGE plpgsql IMMUTABLE STRICT
        SET search_path = pg_catalog, pg_temp AS $$
        DECLARE result text;
        BEGIN
            CASE jsonb_typeof(value)
            WHEN 'object' THEN
                SELECT '{' || coalesce(string_agg(
                    to_jsonb(item.key)::text || ':' ||
                        mrml_authority.empirical_projection_json(item.value),
                    ',' ORDER BY item.key COLLATE "C"
                ), '') || '}'
                INTO result FROM jsonb_each(value) AS item;
                RETURN result;
            WHEN 'array' THEN
                SELECT '[' || coalesce(string_agg(
                    mrml_authority.empirical_projection_json(item.value),
                    ',' ORDER BY item.ordinality
                ), '') || ']'
                INTO result
                FROM jsonb_array_elements(value) WITH ORDINALITY
                    AS item(value, ordinality);
                RETURN result;
            WHEN 'number' THEN
                RETURN trim_scale((value #>> '{}')::numeric)::text;
            ELSE
                RETURN value::text;
            END CASE;
        END;
        $$;
        CREATE FUNCTION mrml_authority.empirical_projection_timestamp(
            value timestamptz
        ) RETURNS text LANGUAGE sql IMMUTABLE
        SET search_path = pg_catalog, pg_temp AS $$
            SELECT to_char(value AT TIME ZONE 'UTC',
                    'YYYY-MM-DD"T"HH24:MI:SS')
                || CASE
                    WHEN extract(microseconds FROM value AT TIME ZONE 'UTC')::bigint
                            % 1000000 = 0 THEN ''
                    ELSE '.' || lpad((
                        extract(microseconds FROM value AT TIME ZONE 'UTC')::bigint
                            % 1000000
                    )::text, 6, '0')
                END
                || '+00:00'
        $$;
        CREATE FUNCTION mrml_authority.empirical_observation_digest(
            observation_id uuid, scope_id uuid, intent_id uuid,
            original_id text, kind text, source text, observed_at timestamptz,
            started_at timestamptz, ended_at timestamptz,
            collection_status text, target_deal_id text, member_count integer,
            schema_version integer, payload jsonb
        ) RETURNS text LANGUAGE sql IMMUTABLE
        SET search_path = pg_catalog, pg_temp AS $$
            SELECT mrml_authority.acquisition_digest(
                mrml_authority.empirical_projection_json(jsonb_build_object(
                    'observation_id', observation_id,
                    'scope_id', scope_id,
                    'original_id', original_id,
                    'intent_id', intent_id,
                    'kind', kind,
                    'source', source,
                    'observed_at',
                        mrml_authority.empirical_projection_timestamp(observed_at),
                    'started_at', CASE WHEN started_at IS NULL THEN NULL
                        ELSE mrml_authority.empirical_projection_timestamp(started_at)
                    END,
                    'ended_at', CASE WHEN ended_at IS NULL THEN NULL
                        ELSE mrml_authority.empirical_projection_timestamp(ended_at)
                    END,
                    'collection_status', collection_status,
                    'target_deal_id', target_deal_id,
                    'member_count', member_count,
                    'schema_version', schema_version,
                    'payload', payload
                ))
            )
        $$;

        CREATE TABLE mrml_authority.empirical_native_projection_lineage (
            attempt_id uuid NOT NULL
                REFERENCES mrml_authority.dispatch_attempts(id),
            scope_id uuid NOT NULL REFERENCES public.execution_accounts(id),
            intent_id uuid NOT NULL REFERENCES public.execution_intents(id),
            projection_role text NOT NULL CHECK (projection_role IN (
                'acknowledgement', 'confirmation', 'positions', 'orders',
                'assessment'
            )),
            source_observation_id uuid REFERENCES
                mrml_authority.empirical_reconciliation_observations(id),
            source_sha256 text NOT NULL
                CHECK (source_sha256 ~ '^[0-9a-f]{64}$'),
            projection_id uuid NOT NULL,
            projection_sha256 text NOT NULL
                CHECK (projection_sha256 ~ '^[0-9a-f]{64}$'),
            projection_kind text NOT NULL,
            input_ids uuid[] NOT NULL DEFAULT ARRAY[]::uuid[],
            recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            PRIMARY KEY (attempt_id, projection_role),
            UNIQUE (scope_id, projection_id),
            CHECK (
                (projection_role = 'assessment'
                    AND projection_kind = 'ASSESSMENT'
                    AND cardinality(input_ids) BETWEEN 1 AND 2)
                OR (projection_role <> 'assessment' AND cardinality(input_ids) = 0)
            ),
            FOREIGN KEY (scope_id, intent_id)
                REFERENCES public.execution_intents(scope_id, id)
        );
        REVOKE ALL ON mrml_authority.empirical_native_projection_lineage
            FROM PUBLIC;
        CREATE TRIGGER immutable_empirical_native_projection_lineage
        BEFORE UPDATE OR DELETE OR TRUNCATE ON
            mrml_authority.empirical_native_projection_lineage
        FOR EACH STATEMENT EXECUTE FUNCTION public.mrml_execution_immutable();

        CREATE FUNCTION mrml_authority.bind_empirical_native_projection()
        RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        DECLARE linked mrml_authority.empirical_native_projection_lineage%ROWTYPE;
            expected text;
        BEGIN
            IF TG_TABLE_NAME = 'broker_observations' THEN
                SELECT * INTO linked
                FROM mrml_authority.empirical_native_projection_lineage
                WHERE scope_id = NEW.scope_id AND projection_id = NEW.id;
                IF NEW.intent_id IS NOT NULL AND EXISTS (
                    SELECT FROM public.execution_claims claim
                    WHERE claim.intent_id = NEW.intent_id
                        AND claim.scope_id = NEW.scope_id
                        AND claim.empirical_decision_id IS NOT NULL
                ) AND linked.projection_id IS NULL THEN
                    RAISE EXCEPTION 'Empirical transaction requires native lineage';
                END IF;
                IF linked.projection_id IS NOT NULL THEN
                    expected := mrml_authority.empirical_observation_digest(
                        NEW.id, NEW.scope_id, NEW.intent_id, NEW.original_id,
                        NEW.kind, NEW.source, NEW.observed_at, NEW.started_at,
                        NEW.ended_at, NEW.collection_status, NEW.target_deal_id,
                        NEW.member_count, NEW.schema_version, NEW.payload
                    );
                    IF linked.projection_sha256 <> expected OR
                        (
                            linked.intent_id IS DISTINCT FROM NEW.intent_id
                            AND NOT (
                                linked.projection_role IN ('positions', 'orders')
                                AND NEW.intent_id IS NULL
                            )
                        ) OR
                        linked.projection_kind IS DISTINCT FROM NEW.kind OR
                        linked.attempt_id IS NULL THEN
                        RAISE EXCEPTION 'Empirical observation lineage mismatch';
                    END IF;
                END IF;
                RETURN NEW;
            ELSIF TG_TABLE_NAME = 'broker_assessments' THEN
                SELECT * INTO linked
                FROM mrml_authority.empirical_native_projection_lineage
                WHERE scope_id = NEW.scope_id AND projection_id = NEW.id
                    AND projection_role = 'assessment';
                IF EXISTS (
                    SELECT FROM public.execution_claims claim
                    WHERE claim.intent_id = NEW.intent_id
                        AND claim.scope_id = NEW.scope_id
                        AND claim.empirical_decision_id IS NOT NULL
                ) AND linked.projection_id IS NULL THEN
                    RAISE EXCEPTION 'Empirical assessment requires native lineage';
                END IF;
                IF linked.projection_id IS NOT NULL THEN
                    expected := mrml_authority.acquisition_digest(
                        mrml_authority.empirical_projection_json(jsonb_build_object(
                            'id', NEW.id, 'scope_id', NEW.scope_id,
                            'intent_id', NEW.intent_id,
                            'positions_id', NEW.positions_id,
                            'orders_id', NEW.orders_id,
                            'transaction_count', NEW.transaction_count,
                            'algorithm', NEW.algorithm,
                            'evaluated_at',
                                mrml_authority.empirical_projection_timestamp(
                                    NEW.evaluated_at
                                ),
                            'max_age_us', NEW.max_age_us, 'status', NEW.status,
                            'reason', NEW.reason,
                            'confirmation_outcome', NEW.confirmation_outcome,
                            'evidence_ids', to_jsonb(NEW.evidence_ids)
                        ))
                    );
                    IF linked.projection_sha256 <> expected OR
                        linked.intent_id IS DISTINCT FROM NEW.intent_id OR
                        linked.projection_kind <> 'ASSESSMENT' OR
                        linked.attempt_id IS NULL THEN
                        RAISE EXCEPTION 'Empirical assessment lineage mismatch';
                    END IF;
                END IF;
                RETURN NEW;
            ELSE
                SELECT * INTO linked
                FROM mrml_authority.empirical_native_projection_lineage line
                WHERE line.scope_id = NEW.scope_id
                    AND line.intent_id = NEW.intent_id
                    AND line.projection_role = 'assessment'
                    AND line.projection_id = NEW.assessment_id;
                IF linked.projection_id IS NOT NULL AND (
                    NEW.ordinal >= cardinality(linked.input_ids)
                    OR linked.input_ids[NEW.ordinal + 1] IS DISTINCT FROM
                        NEW.observation_id
                ) THEN
                    RAISE EXCEPTION 'Empirical assessment input lineage mismatch';
                END IF;
                RETURN NEW;
            END IF;
        END;
        $$;
        REVOKE ALL ON FUNCTION
            mrml_authority.bind_empirical_native_projection() FROM PUBLIC;
        CREATE TRIGGER bind_empirical_native_observation
        BEFORE INSERT ON public.broker_observations
        FOR EACH ROW EXECUTE FUNCTION
            mrml_authority.bind_empirical_native_projection();
        CREATE TRIGGER bind_empirical_native_assessment
        BEFORE INSERT ON public.broker_assessments
        FOR EACH ROW EXECUTE FUNCTION
            mrml_authority.bind_empirical_native_projection();
        CREATE TRIGGER bind_empirical_native_assessment_input
        BEFORE INSERT ON public.broker_assessment_inputs
        FOR EACH ROW EXECUTE FUNCTION
            mrml_authority.bind_empirical_native_projection();

        CREATE FUNCTION
        mrml_acquisition_api.lock_empirical_open_finalization_scope(
            wanted_attempt uuid, wanted_principal uuid, wanted_account text
        ) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        DECLARE source jsonb; scope uuid;
        BEGIN
            IF session_user <> 'mrml_reconciliation_service'
                OR wanted_attempt IS NULL OR wanted_principal IS NULL
                OR wanted_account IS NULL THEN
                RAISE EXCEPTION 'Restricted empirical finalization lock required';
            END IF;
            PERFORM mrml_authority.require_recovery_transaction(true);
            source := mrml_acquisition_api.read_empirical_reconciliation_source(
                wanted_attempt, wanted_principal, wanted_account
            );
            IF source IS NULL THEN
                RAISE EXCEPTION 'Exact empirical finalization source required';
            END IF;
            scope := (source->>'scope')::uuid;
            PERFORM mrml_authority.lock_account(scope);
            source := mrml_acquisition_api.read_empirical_reconciliation_source(
                wanted_attempt, wanted_principal, wanted_account
            );
            IF source IS NULL OR source->>'scope' IS DISTINCT FROM scope::text
                OR source->>'attempt' IS DISTINCT FROM wanted_attempt::text
                OR source->>'principal' IS DISTINCT FROM wanted_principal::text THEN
                RAISE EXCEPTION 'Empirical finalization scope changed';
            END IF;
            RETURN scope;
        END;
        $$;
        REVOKE ALL ON FUNCTION
            mrml_acquisition_api.lock_empirical_open_finalization_scope(
                uuid,uuid,text
            ) FROM PUBLIC;

        CREATE FUNCTION mrml_acquisition_api.read_empirical_open_finalization(
            wanted_attempt uuid, wanted_principal uuid, wanted_account text
        ) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        DECLARE source jsonb; predicate jsonb; result_row record;
            expected_event boolean; expected_transition boolean;
            projection_count integer; transaction_count integer;
            assessment_count integer; input_count integer;
            inventory_document jsonb; confirmation_document jsonb;
            position_document jsonb;
        BEGIN
            IF session_user <> 'mrml_reconciliation_service'
                OR wanted_attempt IS NULL OR wanted_principal IS NULL
                OR wanted_account IS NULL THEN
                RAISE EXCEPTION 'Restricted empirical finalization reader required';
            END IF;
            source := mrml_acquisition_api.read_empirical_reconciliation_source(
                wanted_attempt, wanted_principal, wanted_account
            );
            IF source IS NULL THEN
                RETURN NULL;
            END IF;
            predicate :=
                mrml_acquisition_api.empirical_native_successor_predicate(
                    wanted_attempt, wanted_principal, wanted_account
                );
            SELECT r.* INTO result_row
            FROM mrml_authority.empirical_open_reconciliation_results r
            WHERE r.attempt_id = wanted_attempt;
            IF NOT FOUND THEN
                RETURN NULL;
            END IF;
            IF result_row.scope_id::text IS DISTINCT FROM source->>'scope'
                OR result_row.intent_id::text IS DISTINCT FROM source->>'intent'
                OR result_row.source_sha256 IS DISTINCT FROM source->>'digest'
                OR result_row.outcome IS DISTINCT FROM predicate->>'outcome'
                OR result_row.attribution IS DISTINCT FROM
                    mrml_authority.empirical_projection_json(predicate)
                OR result_row.attribution_sha256 IS DISTINCT FROM
                    mrml_authority.acquisition_digest(result_row.attribution)
                OR NOT EXISTS (
                    SELECT FROM mrml_authority.empirical_native_reconciliation_lineage l
                    WHERE l.attempt_id = wanted_attempt
                        AND l.scope_id = result_row.scope_id
                        AND l.principal_id = wanted_principal
                        AND l.account_id = wanted_account
                        AND l.source_sha256 = result_row.source_sha256
                        AND l.predicate_version = 'empirical-native-successor-v1'
                        AND l.outcome = result_row.outcome
                        AND l.attribution = predicate
                ) THEN
                RAISE EXCEPTION 'Empirical finalization source binding mismatch';
            END IF;
            IF result_row.outcome = 'expected' THEN
                SELECT (item->>'canonical')::jsonb->'value'
                INTO STRICT confirmation_document
                FROM jsonb_array_elements(source->'observations') AS item
                WHERE (item->>'canonical')::jsonb->>'last_kind' = 'confirmation'
                    AND (item->>'canonical')::jsonb->'value' <> 'null'::jsonb
                    AND (item->>'canonical')::jsonb->'value'->>'deal_status'
                        = 'ACCEPTED';
                SELECT (item->>'canonical')::jsonb->'value'
                INTO STRICT inventory_document
                FROM jsonb_array_elements(source->'observations') AS item
                WHERE (item->>'canonical')::jsonb->>'last_kind' = 'session';
                SELECT position INTO STRICT position_document
                FROM jsonb_array_elements(inventory_document->'positions')
                    AS positions(position)
                WHERE position->>'deal_id' = result_row.deal_id;
                SELECT count(*) INTO projection_count
                FROM mrml_authority.empirical_native_projection_lineage line
                WHERE line.attempt_id = wanted_attempt;
                SELECT count(*) INTO transaction_count
                FROM public.broker_observations observation
                WHERE observation.scope_id = result_row.scope_id
                    AND observation.intent_id = result_row.intent_id
                    AND observation.kind IN ('ACKNOWLEDGEMENT', 'CONFIRMATION');
                SELECT count(*) INTO assessment_count
                FROM public.broker_assessments assessment
                WHERE assessment.scope_id = result_row.scope_id
                    AND assessment.intent_id = result_row.intent_id;
                SELECT count(*) INTO input_count
                FROM public.broker_assessment_inputs input
                WHERE input.scope_id = result_row.scope_id
                    AND input.intent_id = result_row.intent_id
                    AND input.assessment_id = result_row.assessment_id;
                expected_transition := EXISTS (
                    SELECT FROM public.broker_gate_transitions transition
                    WHERE transition.id = result_row.transition_id
                        AND transition.scope_id = result_row.scope_id
                        AND transition.revision = result_row.successor_revision
                        AND transition.previous_revision =
                            result_row.successor_revision - 1
                        AND transition.reason = 'OPENING_RESOLVED'
                        AND transition.claim_id = result_row.claim_id
                        AND transition.intent_id = result_row.intent_id
                        AND transition.assessment_id = result_row.assessment_id
                        AND transition.positions_id = result_row.positions_id
                        AND transition.orders_id = result_row.orders_id
                        AND transition.actor = 'protected-empirical-open'
                        AND transition.policy = 'account-gate-v1'
                );
                expected_event := EXISTS (
                    SELECT FROM mrml_authority.native_recovery_events event
                    WHERE event.hold_id = result_row.hold_id
                        AND event.state = 'committed'
                        AND event.original_xact_status = 'committed'
                        AND event.primary_snapshot_sha256 =
                            result_row.source_sha256
                        AND event.marker_snapshot_sha256 =
                            result_row.source_sha256
                );
                IF projection_count <> (CASE
                        WHEN result_row.acknowledgement_id IS NULL THEN 4
                        ELSE 5 END)
                    OR transaction_count <> (CASE
                        WHEN result_row.acknowledgement_id IS NULL THEN 1
                        ELSE 2 END)
                    OR assessment_count <> 1
                    OR input_count <> transaction_count
                    OR NOT expected_transition OR NOT expected_event
                    OR mrml_authority.native_hold_state(result_row.hold_id)
                        <> 'committed'
                    OR position_document->>'direction' IS DISTINCT FROM
                        (((source->>'document')::jsonb
                            ->'action'->>'canonical')::jsonb->>'side')
                    OR position_document->>'epic' IS DISTINCT FROM
                        (((source->>'document')::jsonb
                            ->'action'->>'canonical')::jsonb->>'instrument')
                    OR NULLIF(position_document->>'size', 'null')::numeric
                        IS DISTINCT FROM result_row.quantity
                    OR position_document->'booked_terms'->'stop_level'->>'status'
                        IS DISTINCT FROM 'available'
                    OR position_document->'booked_terms'->'stop_level'->'value'
                        IS DISTINCT FROM confirmation_document->'stop_level'
                    OR position_document->'booked_terms'->'limit_level'->>'status'
                        IS DISTINCT FROM 'missing'
                    OR coalesce(
                        confirmation_document->'limit_level', 'null'::jsonb
                    ) IS DISTINCT FROM 'null'::jsonb
                    OR NOT EXISTS (
                        SELECT
                        FROM mrml_authority.empirical_native_projection_lineage line
                        WHERE line.attempt_id = wanted_attempt
                            AND line.projection_role = 'assessment'
                            AND line.projection_id = result_row.assessment_id
                            AND line.input_ids = ARRAY(
                                SELECT input.observation_id
                                FROM public.broker_assessment_inputs input
                                WHERE input.assessment_id = result_row.assessment_id
                                ORDER BY input.ordinal
                            )
                    )
                    OR EXISTS (
                        SELECT FROM public.broker_observations observation
                        WHERE observation.scope_id = result_row.scope_id
                            AND observation.intent_id = result_row.intent_id
                            AND observation.kind IN (
                                'ACKNOWLEDGEMENT', 'CONFIRMATION'
                            )
                            AND NOT EXISTS (
                                SELECT FROM mrml_authority
                                    .empirical_native_projection_lineage line
                                WHERE line.attempt_id = wanted_attempt
                                    AND line.projection_id = observation.id
                            )
                    ) THEN
                        RAISE EXCEPTION 'Empirical successor gate readback mismatch';
                END IF;
            ELSE
                expected_transition := false;
                expected_event := false;
                IF result_row.transition_id IS NOT NULL
                    OR result_row.assessment_id IS NOT NULL
                    OR mrml_authority.native_hold_state(result_row.hold_id)
                        <> 'pending'
                    OR EXISTS (
                        SELECT FROM public.broker_gate_transitions transition
                        WHERE transition.claim_id = result_row.claim_id
                            AND transition.reason = 'OPENING_RESOLVED'
                    ) THEN
                    RAISE EXCEPTION 'Held empirical outcome was resolved';
                END IF;
            END IF;
            RETURN jsonb_build_object(
                'attempt_id', result_row.attempt_id,
                'scope_id', result_row.scope_id,
                'intent_id', result_row.intent_id,
                'decision_id', result_row.decision_id,
                'claim_id', result_row.claim_id,
                'hold_id', result_row.hold_id,
                'source_sha256', result_row.source_sha256,
                'outcome', result_row.outcome,
                'attribution', result_row.attribution::jsonb,
                'attribution_sha256', result_row.attribution_sha256,
                'transport_outcome', source->>'transport_outcome',
                'transition_id', result_row.transition_id,
                'successor_revision', result_row.successor_revision,
                'assessment_id', result_row.assessment_id,
                'acknowledgement_id', result_row.acknowledgement_id,
                'confirmation_id', result_row.confirmation_id,
                'positions_id', result_row.positions_id,
                'orders_id', result_row.orders_id,
                'transition_present', expected_transition,
                'hold_event_present', expected_event,
                'hold_state', mrml_authority.native_hold_state(result_row.hold_id),
                'close_predecessor', CASE WHEN result_row.outcome = 'expected'
                    THEN jsonb_build_object(
                        'deal_id', result_row.deal_id,
                        'quantity', result_row.quantity,
                        'instrument', (((source->>'document')::jsonb
                            ->'action'->>'canonical')::jsonb->>'instrument'),
                        'side', position_document->>'direction',
                        'stop_level', position_document
                            ->'booked_terms'->'stop_level'->'value',
                        'stop_status', position_document
                            ->'booked_terms'->'stop_level'->>'status',
                        'limit_level', position_document
                            ->'booked_terms'->'limit_level'->'value',
                        'limit_status', position_document
                            ->'booked_terms'->'limit_level'->>'status',
                        'confirmation_stop_level',
                            confirmation_document->'stop_level',
                        'successor_revision', result_row.successor_revision
                    )
                    ELSE NULL
                END
            );
        END;
        $$;

        CREATE FUNCTION mrml_acquisition_api.finalize_empirical_open(
            wanted_attempt uuid, wanted_principal uuid, wanted_account text
        ) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        DECLARE source jsonb; predicate jsonb; scope uuid; intent uuid;
            decision uuid; claim uuid; hold uuid; original_xid xid8;
            source_sha text; outcome text; attribution text;
            context record; confirmation_record jsonb; inventory_record jsonb;
            confirmation_document jsonb; inventory_document jsonb;
            confirmation jsonb; exposure jsonb; reads jsonb;
            read_item jsonb; position_item jsonb; order_item jsonb;
            acknowledgement_id uuid; confirmation_id uuid;
            positions_id uuid; orders_id uuid; assessment_id uuid;
            transition_id uuid; confirmation_source_id uuid;
            inventory_source_id uuid; confirmation_source_sha text;
            inventory_source_sha text; confirmation_receipt uuid;
            positions_receipt uuid; orders_receipt uuid;
            confirmation_observed timestamptz; positions_observed timestamptz;
            orders_observed timestamptz; positions_started timestamptz;
            orders_started timestamptz; evaluated timestamptz;
            confirmation_payload jsonb; positions_payload jsonb;
            orders_payload jsonb; evidence_ids jsonb; ack_original text;
            ack_observed timestamptz; ack_payload jsonb;
            position_count integer; order_count integer;
            row_digest text; projection_source text;
            transition_revision integer; event_revision integer;
            request_context jsonb; unresolved_holds integer;
            has_ack boolean;
        BEGIN
            IF session_user <> 'mrml_reconciliation_service'
                OR wanted_attempt IS NULL OR wanted_principal IS NULL
                OR wanted_account IS NULL OR pg_is_in_recovery() THEN
                RAISE EXCEPTION 'Restricted empirical OPEN finalizer required';
            END IF;
            PERFORM mrml_authority.require_recovery_transaction(true);
            source := mrml_acquisition_api.read_empirical_reconciliation_source(
                wanted_attempt, wanted_principal, wanted_account
            );
            IF source IS NULL THEN
                RAISE EXCEPTION 'Exact empirical OPEN source unavailable';
            END IF;
            scope := (source->>'scope')::uuid;
            PERFORM mrml_authority.lock_account(scope);
            source := mrml_acquisition_api.read_empirical_reconciliation_source(
                wanted_attempt, wanted_principal, wanted_account
            );
            IF source IS NULL OR source->>'scope' IS DISTINCT FROM scope::text
                OR source->>'attempt' IS DISTINCT FROM wanted_attempt::text
                OR source->>'principal' IS DISTINCT FROM wanted_principal::text THEN
                RAISE EXCEPTION 'Empirical OPEN source changed under account lock';
            END IF;
            IF EXISTS (
                SELECT FROM mrml_authority.empirical_open_reconciliation_results r
                WHERE r.attempt_id = wanted_attempt
            ) THEN
                RETURN mrml_acquisition_api.read_empirical_open_finalization(
                    wanted_attempt, wanted_principal, wanted_account
                );
            END IF;
            predicate :=
                mrml_acquisition_api.empirical_native_successor_predicate(
                    wanted_attempt, wanted_principal, wanted_account
                );
            outcome := predicate->>'outcome';
            IF outcome = 'unresolved' THEN
                RETURN predicate;
            END IF;
            IF outcome NOT IN ('expected', 'abnormal', 'rejected') THEN
                RAISE EXCEPTION 'Empirical attribution outcome unavailable';
            END IF;
            source_sha := source->>'digest';
            intent := (source->>'intent')::uuid;
            decision := (source->>'decision')::uuid;
            claim := (source->>'claim')::uuid;
            hold := (source->>'hold')::uuid;
            original_xid := (source->>'admission_xid')::xid8;
            attribution := mrml_authority.empirical_projection_json(predicate);
            SELECT d.gate_revision, h.request_context, h.original_xid,
                mrml_authority.native_hold_state(h.id),
                (SELECT count(*) FROM mrml_authority.native_recovery_holds other
                    WHERE other.scope_id = d.scope_id
                    AND mrml_authority.native_hold_state(other.id) <> 'cleared')
                    AS unresolved_holds
            INTO context
            FROM mrml_authority.dispatch_attempts a
            JOIN mrml_authority.empirical_open_decisions d
                ON (d.scope_id, d.id, d.intent_id, d.claim_id, d.hold_id,
                    d.original_xid) =
                   (a.scope_id, a.empirical_decision_id, a.intent_id, a.claim_id,
                    a.admission_hold_id, a.admission_xid)
            JOIN mrml_authority.native_recovery_holds h
                ON (h.scope_id, h.id, h.original_xid) =
                   (d.scope_id, d.hold_id, d.original_xid)
            WHERE a.id = wanted_attempt AND a.scope_id = scope
                AND a.intent_id = intent AND d.id = decision
                AND d.claim_id = claim AND d.principal_id = wanted_principal
                AND d.purpose = 'BOUNDED_DEMO_LIFECYCLE'
                AND a.purpose = 'connected-synthetic'
                AND d.evidence_lane = 'connected-synthetic'
                AND h.service_name = 'mrml_admission_service'
                AND pg_xact_status(d.original_xid) = 'committed';
            IF NOT FOUND OR context.native_hold_state <> 'pending'
                OR context.unresolved_holds <> 1
                OR context.original_xid <> original_xid
                OR context.request_context->>'decision' <> decision::text
                OR context.request_context->>'claim' <> claim::text
                OR context.request_context->>'intent' <> intent::text
                OR context.gate_revision <> 0
                OR EXISTS (
                    SELECT FROM public.broker_observations observation
                    WHERE observation.scope_id = scope
                        AND observation.intent_id = intent
                )
                OR EXISTS (
                    SELECT FROM public.broker_assessments assessment
                    WHERE assessment.scope_id = scope
                        AND assessment.intent_id = intent
                ) THEN
                RAISE EXCEPTION 'Exact pending empirical OPEN hold unavailable';
            END IF;
            SELECT coalesce(max(transition.revision), 0)
            INTO transition_revision
            FROM public.broker_gate_transitions transition
            WHERE transition.scope_id = scope;
            IF transition_revision <> context.gate_revision THEN
                RAISE EXCEPTION 'Empirical successor gate revision changed';
            END IF;

            INSERT INTO mrml_authority.empirical_native_reconciliation_lineage (
                attempt_id, scope_id, principal_id, account_id, source_sha256,
                predicate_version, outcome, attribution
            ) VALUES (
                wanted_attempt, scope, wanted_principal, wanted_account,
                source_sha, 'empirical-native-successor-v1', outcome, predicate
            );

            IF outcome IN ('abnormal', 'rejected') THEN
                INSERT INTO mrml_authority.empirical_open_reconciliation_results (
                    attempt_id, scope_id, intent_id, decision_id, claim_id, hold_id,
                    original_xid, source_sha256, attribution, attribution_sha256,
                    outcome, deal_id, quantity
                ) VALUES (
                    wanted_attempt, scope, intent, decision, claim, hold,
                    original_xid, source_sha, attribution,
                    mrml_authority.acquisition_digest(attribution), outcome,
                    predicate->>'deal_id',
                    NULLIF(predicate->>'quantity', '')::numeric
                );
                RETURN mrml_acquisition_api.read_empirical_open_finalization(
                    wanted_attempt, wanted_principal, wanted_account
                );
            END IF;

            SELECT item INTO STRICT confirmation_record
            FROM jsonb_array_elements(source->'observations') item
            WHERE (item->>'canonical')::jsonb->>'last_kind' = 'confirmation'
                AND (item->>'canonical')::jsonb->'value' IS NOT NULL
                AND (item->>'canonical')::jsonb->'value' <> 'null'::jsonb
                AND (item->>'canonical')::jsonb->'value'->>'deal_status'
                    = 'ACCEPTED';
            SELECT item INTO STRICT inventory_record
            FROM jsonb_array_elements(source->'observations') item
            WHERE (item->>'canonical')::jsonb->>'last_kind' = 'session'
                AND ((item->>'canonical')::jsonb->'value')
                    ?& ARRAY['positions', 'working_orders'];
            confirmation_source_id := (confirmation_record->>'id')::uuid;
            inventory_source_id := (inventory_record->>'id')::uuid;
            confirmation_source_sha := confirmation_record->>'digest';
            inventory_source_sha := inventory_record->>'digest';
            confirmation_document := (confirmation_record->>'canonical')::jsonb;
            inventory_document := (inventory_record->>'canonical')::jsonb;
            confirmation := confirmation_document->'value';
            exposure := inventory_document->'value';
            reads := confirmation_document->'receipts';
            confirmation_receipt := (reads->0->>'receipt_id')::uuid;
            confirmation_observed := (reads->0->'timing'->>'received_at')::timestamptz;
            reads := inventory_document->'receipts';
            positions_receipt := (reads->2->>'receipt_id')::uuid;
            orders_receipt := (reads->3->>'receipt_id')::uuid;
            positions_started := (reads->2->'timing'->>'started_at')::timestamptz;
            positions_observed := (reads->2->'timing'->>'received_at')::timestamptz;
            orders_started := (reads->3->'timing'->>'started_at')::timestamptz;
            orders_observed := (reads->3->'timing'->>'received_at')::timestamptz;
            evaluated := greatest(
                confirmation_observed, positions_observed, orders_observed
            );
            position_count := jsonb_array_length(exposure->'positions');
            order_count := jsonb_array_length(exposure->'working_orders');
            has_ack := source->>'transport_outcome' = 'acknowledged';
            IF has_ack THEN
                ack_original := wanted_attempt::text || '-dispatch-ack';
                ack_observed := (source->>'outcome_recorded_at')::timestamptz;
                ack_payload := jsonb_build_object(
                    'returned_reference', source->>'reference'
                );
                acknowledgement_id := gen_random_uuid();
            END IF;
            confirmation_id := gen_random_uuid();
            positions_id := gen_random_uuid();
            orders_id := gen_random_uuid();
            assessment_id := gen_random_uuid();
            transition_id := gen_random_uuid();

            SELECT jsonb_build_object(
                'returned_reference', confirmation->'deal_reference',
                'outcome', confirmation->'deal_status',
                'transaction_deal_id', confirmation->'deal_id',
                'affected_deals', CASE
                    WHEN confirmation->'affected_deals' IS NULL
                        OR confirmation->'affected_deals' = 'null'::jsonb
                    THEN NULL
                    ELSE (
                        SELECT jsonb_agg(jsonb_build_object(
                            'deal_id', affected.value->'deal_id',
                            'effect', affected.value->'status'
                        ) ORDER BY affected.ordinality)
                        FROM jsonb_array_elements(
                            confirmation->'affected_deals'
                        ) WITH ORDINALITY AS affected(value, ordinality)
                    )
                END,
                'instrument', confirmation->'epic',
                'side', confirmation->'direction',
                'quantity', NULLIF(confirmation->>'size', 'null')::numeric,
                'reason', confirmation->'reason',
                'object_status', confirmation->'status',
                'definitive_rejection', (
                    confirmation->>'deal_status' = 'REJECTED'
                    AND confirmation->>'reason' IN (
                        'MARKET_CLOSED', 'MARKET_OFFLINE', 'INSTRUMENT_NOT_FOUND'
                    )
                ),
                'level', NULLIF(confirmation->>'level', 'null')::numeric,
                'stop_level', NULLIF(confirmation->>'stop_level', 'null')::numeric,
                'limit_level', NULLIF(confirmation->>'limit_level', 'null')::numeric,
                'raw_date', confirmation->'raw_date'
            ) INTO confirmation_payload;
            SELECT coalesce(jsonb_agg(jsonb_build_object(
                'deal_id', position.value->'deal_id',
                'instrument', position.value->'epic',
                'side', position.value->'direction',
                'quantity', NULLIF(position.value->>'size', 'null')::numeric,
                'reference', position.value->'deal_reference',
                'status', position.value->'status',
                'open_level', NULLIF(position.value->>'open_level', 'null')::numeric,
                'created_date', position.value->'created_date',
                'created_date_utc', position.value->'created_date_utc',
                'stop_level', CASE
                    WHEN position.value->'booked_terms'->'stop_level'->>'status'
                        = 'available'
                    THEN NULLIF(
                        position.value->'booked_terms'->'stop_level'->>'value',
                        'null'
                    )::numeric ELSE NULL END,
                'limit_level', CASE
                    WHEN position.value->'booked_terms'->'limit_level'->>'status'
                        = 'available'
                    THEN NULLIF(
                        position.value->'booked_terms'->'limit_level'->>'value',
                        'null'
                    )::numeric ELSE NULL END
            ) ORDER BY position.ordinality), '[]'::jsonb)
            INTO positions_payload
            FROM jsonb_array_elements(exposure->'positions')
                WITH ORDINALITY AS position(value, ordinality);
            SELECT coalesce(jsonb_agg(jsonb_build_object(
                'deal_id', order_row.value->'deal_id',
                'instrument', order_row.value->'epic',
                'reference', order_row.value->'deal_reference',
                'side', order_row.value->'direction',
                'quantity', NULLIF(order_row.value->>'size', 'null')::numeric,
                'status', order_row.value->'status',
                'order_type', order_row.value->'order_type',
                'time_in_force', order_row.value->'time_in_force',
                'order_level', NULLIF(
                    order_row.value->>'order_level', 'null'
                )::numeric,
                'created_date', order_row.value->'created_date',
                'created_date_utc', order_row.value->'created_date_utc',
                'good_till_date', order_row.value->'good_till_date'
            ) ORDER BY order_row.ordinality), '[]'::jsonb)
            INTO orders_payload
            FROM jsonb_array_elements(exposure->'working_orders')
                WITH ORDINALITY AS order_row(value, ordinality);

            IF has_ack THEN
                row_digest := mrml_authority.empirical_observation_digest(
                    acknowledgement_id, scope, intent, ack_original,
                    'ACKNOWLEDGEMENT', 'connected-synthetic-dispatch',
                    ack_observed, NULL, NULL, NULL, NULL, NULL, 1, ack_payload
                );
                INSERT INTO mrml_authority.empirical_native_projection_lineage (
                    attempt_id, scope_id, intent_id, projection_role,
                    source_observation_id, source_sha256, projection_id,
                    projection_sha256, projection_kind
                ) VALUES (
                    wanted_attempt, scope, intent, 'acknowledgement', NULL,
                    source_sha, acknowledgement_id, row_digest, 'ACKNOWLEDGEMENT'
                );
                INSERT INTO public.broker_observations (
                    id, scope_id, intent_id, original_id, kind, source, observed_at,
                    recorded_at, started_at, ended_at, collection_status,
                    target_deal_id, member_count, schema_version, digest, payload
                ) VALUES (
                    acknowledgement_id, scope, intent, ack_original,
                    'ACKNOWLEDGEMENT', 'connected-synthetic-dispatch',
                    ack_observed, clock_timestamp(), NULL, NULL, NULL, NULL, NULL,
                    1, row_digest, ack_payload
                );
            END IF;
            projection_source := 'connected-synthetic-confirmation';
            row_digest := mrml_authority.empirical_observation_digest(
                confirmation_id, scope, intent, confirmation_receipt::text,
                'CONFIRMATION', projection_source, confirmation_observed,
                NULL, NULL, NULL, NULL, NULL, 1, confirmation_payload
            );
            INSERT INTO mrml_authority.empirical_native_projection_lineage (
                attempt_id, scope_id, intent_id, projection_role,
                source_observation_id, source_sha256, projection_id,
                projection_sha256, projection_kind
            ) VALUES (
                wanted_attempt, scope, intent, 'confirmation',
                confirmation_source_id, confirmation_source_sha, confirmation_id,
                row_digest, 'CONFIRMATION'
            );
            INSERT INTO public.broker_observations (
                id, scope_id, intent_id, original_id, kind, source, observed_at,
                recorded_at, started_at, ended_at, collection_status,
                target_deal_id, member_count, schema_version, digest, payload
            ) VALUES (
                confirmation_id, scope, intent, confirmation_receipt::text,
                'CONFIRMATION', projection_source, confirmation_observed,
                clock_timestamp(), NULL, NULL, NULL, NULL, NULL, 1, row_digest,
                confirmation_payload
            );
            row_digest := mrml_authority.empirical_observation_digest(
                positions_id, scope, NULL, positions_receipt::text, 'POSITIONS',
                'connected-synthetic-positions', positions_observed,
                positions_started, positions_observed, 'COMPLETE', NULL,
                position_count, 1, positions_payload
            );
            INSERT INTO mrml_authority.empirical_native_projection_lineage (
                attempt_id, scope_id, intent_id, projection_role,
                source_observation_id, source_sha256, projection_id,
                projection_sha256, projection_kind
            ) VALUES (
                wanted_attempt, scope, intent, 'positions', inventory_source_id,
                inventory_source_sha, positions_id, row_digest, 'POSITIONS'
            );
            INSERT INTO public.broker_observations (
                id, scope_id, intent_id, original_id, kind, source, observed_at,
                recorded_at, started_at, ended_at, collection_status,
                target_deal_id, member_count, schema_version, digest, payload
            ) VALUES (
                positions_id, scope, NULL, positions_receipt::text, 'POSITIONS',
                'connected-synthetic-positions', positions_observed,
                clock_timestamp(), positions_started, positions_observed,
                'COMPLETE', NULL, position_count, 1, row_digest, positions_payload
            );
            row_digest := mrml_authority.empirical_observation_digest(
                orders_id, scope, NULL, orders_receipt::text, 'WORKING_ORDERS',
                'connected-synthetic-working-orders', orders_observed,
                orders_started, orders_observed, 'COMPLETE', NULL, order_count,
                1, orders_payload
            );
            INSERT INTO mrml_authority.empirical_native_projection_lineage (
                attempt_id, scope_id, intent_id, projection_role,
                source_observation_id, source_sha256, projection_id,
                projection_sha256, projection_kind
            ) VALUES (
                wanted_attempt, scope, intent, 'orders', inventory_source_id,
                inventory_source_sha, orders_id, row_digest, 'WORKING_ORDERS'
            );
            INSERT INTO public.broker_observations (
                id, scope_id, intent_id, original_id, kind, source, observed_at,
                recorded_at, started_at, ended_at, collection_status,
                target_deal_id, member_count, schema_version, digest, payload
            ) VALUES (
                orders_id, scope, NULL, orders_receipt::text, 'WORKING_ORDERS',
                'connected-synthetic-working-orders', orders_observed,
                clock_timestamp(), orders_started, orders_observed, 'COMPLETE',
                NULL, order_count, 1, row_digest, orders_payload
            );
            SELECT coalesce(jsonb_agg(item ORDER BY item), '[]'::jsonb)
            INTO evidence_ids
            FROM unnest(
                CASE WHEN has_ack THEN ARRAY[
                    ack_original, confirmation_receipt::text,
                    positions_receipt::text, orders_receipt::text
                ] ELSE ARRAY[
                    confirmation_receipt::text, positions_receipt::text,
                    orders_receipt::text
                ] END
            ) item;
            SELECT jsonb_build_object(
                'id', assessment_id, 'scope_id', scope, 'intent_id', intent,
                'positions_id', positions_id, 'orders_id', orders_id,
                'transaction_count', CASE WHEN has_ack THEN 2 ELSE 1 END,
                'algorithm', 'opening-v1',
                'evaluated_at',
                    mrml_authority.empirical_projection_timestamp(evaluated),
                'max_age_us', 30000000, 'status', 'MATCHED',
                'reason', 'OPEN_POSITION_MATCHED',
                'confirmation_outcome', 'ACCEPTED',
                'evidence_ids', evidence_ids
            ) INTO confirmation_payload;
            row_digest := mrml_authority.acquisition_digest(
                mrml_authority.empirical_projection_json(confirmation_payload)
            );
            INSERT INTO mrml_authority.empirical_native_projection_lineage (
                attempt_id, scope_id, intent_id, projection_role,
                source_observation_id, source_sha256, projection_id,
                projection_sha256, projection_kind, input_ids
            ) VALUES (
                wanted_attempt, scope, intent, 'assessment', confirmation_source_id,
                confirmation_source_sha, assessment_id, row_digest, 'ASSESSMENT',
                CASE WHEN has_ack THEN ARRAY[acknowledgement_id, confirmation_id]
                    ELSE ARRAY[confirmation_id] END
            );
            INSERT INTO public.broker_assessments (
                id, scope_id, intent_id, positions_id, orders_id,
                transaction_count, algorithm, evaluated_at, max_age_us, status,
                reason, confirmation_outcome, evidence_ids
            ) VALUES (
                assessment_id, scope, intent, positions_id, orders_id,
                CASE WHEN has_ack THEN 2 ELSE 1 END, 'opening-v1', evaluated,
                30000000, 'MATCHED', 'OPEN_POSITION_MATCHED', 'ACCEPTED',
                evidence_ids
            );
            INSERT INTO public.broker_assessment_inputs (
                assessment_id, ordinal, scope_id, intent_id, observation_id
            )
            SELECT assessment_id, item.ordinality - 1, scope, intent, item.value
            FROM unnest(
                CASE WHEN has_ack THEN ARRAY[acknowledgement_id, confirmation_id]
                    ELSE ARRAY[confirmation_id] END
            ) WITH ORDINALITY AS item(value, ordinality);

            transition_revision := transition_revision + 1;
            INSERT INTO mrml_authority.empirical_open_reconciliation_results (
                attempt_id, scope_id, intent_id, decision_id, claim_id, hold_id,
                original_xid, source_sha256, attribution, attribution_sha256,
                outcome, deal_id, quantity, transition_id, successor_revision,
                assessment_id, acknowledgement_id, confirmation_id, positions_id,
                orders_id
            ) VALUES (
                wanted_attempt, scope, intent, decision, claim, hold,
                original_xid, source_sha, attribution,
                mrml_authority.acquisition_digest(attribution), 'expected',
                predicate->>'deal_id', (predicate->>'quantity')::numeric,
                transition_id, transition_revision, assessment_id,
                acknowledgement_id, confirmation_id, positions_id, orders_id
            );
            INSERT INTO public.broker_gate_transitions (
                id, scope_id, revision, previous_revision, reason, before_blockers,
                after_blockers, claim_id, intent_id, assessment_id, positions_id,
                orders_id, actor, policy, decided_at, recorded_at
            ) VALUES (
                transition_id, scope, transition_revision,
                transition_revision - 1, 'OPENING_RESOLVED',
                '["BROKER_IDENTITY_UNVERIFIED","CLAIM_UNRESOLVED",'
                    '"CONFIRMATION_MISSING","EXPOSURE_UNVERIFIED"]'::json,
                '["BROKER_IDENTITY_UNVERIFIED","EXPOSURE_UNVERIFIED",'
                    '"KNOWN_POSITION"]'::json,
                claim, intent, assessment_id, positions_id, orders_id,
                'protected-empirical-open', 'account-gate-v1',
                clock_timestamp(), clock_timestamp()
            );
            SELECT coalesce(max(event.revision), 0) + 1 INTO event_revision
            FROM mrml_authority.native_recovery_events event
            WHERE event.hold_id = hold;
            INSERT INTO mrml_authority.native_recovery_events (
                hold_id, revision, state, original_xact_status,
                primary_snapshot_sha256, marker_snapshot_sha256
            ) VALUES (
                hold, event_revision, 'committed', 'committed', source_sha, source_sha
            );
            RETURN mrml_acquisition_api.read_empirical_open_finalization(
                wanted_attempt, wanted_principal, wanted_account
            );
        END;
        $$;

        CREATE FUNCTION mrml_authority.empirical_open_gate_replay(
            wanted_claim uuid, wanted_transition uuid
        ) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
            SELECT jsonb_build_object(
                'assessment_id', result.assessment_id,
                'attempt_id', result.attempt_id,
                'transition_id', transition.id,
                'source_sha256', result.source_sha256
            )
            FROM mrml_authority.empirical_open_reconciliation_results result
            JOIN mrml_authority.dispatch_attempts attempt
                ON (attempt.scope_id, attempt.id, attempt.intent_id,
                    attempt.claim_id, attempt.empirical_decision_id) =
                   (result.scope_id, result.attempt_id, result.intent_id,
                    result.claim_id, result.decision_id)
            JOIN mrml_authority.empirical_open_decisions decision
                ON (decision.scope_id, decision.id, decision.intent_id,
                    decision.claim_id, decision.hold_id, decision.original_xid) =
                   (result.scope_id, result.decision_id, result.intent_id,
                    result.claim_id, result.hold_id, result.original_xid)
            JOIN public.broker_gate_transitions transition
                ON (transition.scope_id, transition.id, transition.claim_id,
                    transition.intent_id, transition.revision, transition.reason,
                    transition.assessment_id, transition.positions_id,
                    transition.orders_id, transition.actor, transition.policy) =
                   (result.scope_id, wanted_transition, result.claim_id,
                    result.intent_id, result.successor_revision, 'OPENING_RESOLVED',
                    result.assessment_id, result.positions_id, result.orders_id,
                    'protected-empirical-open', 'account-gate-v1')
            JOIN mrml_authority.empirical_native_reconciliation_lineage native
                ON (native.attempt_id, native.scope_id, native.source_sha256,
                    native.outcome) =
                   (result.attempt_id, result.scope_id, result.source_sha256,
                    'expected')
            JOIN mrml_authority.empirical_native_projection_lineage assessment_line
                ON (assessment_line.attempt_id, assessment_line.scope_id,
                    assessment_line.intent_id, assessment_line.projection_role,
                    assessment_line.projection_id) =
                   (result.attempt_id, result.scope_id, result.intent_id,
                    'assessment', result.assessment_id)
            JOIN mrml_authority.native_recovery_holds hold
                ON (hold.scope_id, hold.id, hold.original_xid) =
                   (result.scope_id, result.hold_id, result.original_xid)
            WHERE (
                    session_user IN (
                    'mrml_runtime', 'mrml_issuer', 'mrml_admission_service',
                    'mrml_reconciliation_service'
                    )
                    OR pg_has_role(
                        session_user, 'mrml_admission_owner', 'MEMBER'
                    )
                )
                AND result.claim_id = wanted_claim
                AND result.outcome = 'expected'
                AND result.deal_id = native.attribution->>'deal_id'
                AND result.quantity =
                    NULLIF(native.attribution->>'quantity', '')::numeric
                AND native.attribution->>'outcome' = 'expected'
                AND native.attribution->'findings' = '[]'::jsonb
                AND attempt.evidence_digest = result.source_sha256
                AND hold.service_name = 'mrml_admission_service'
                AND result.attribution_sha256 =
                    mrml_authority.acquisition_digest(result.attribution)
                AND mrml_authority.native_hold_state(hold.id) = 'committed'
                AND EXISTS (
                    SELECT FROM mrml_authority.native_recovery_events event
                    WHERE event.hold_id = hold.id AND event.state = 'committed'
                        AND event.original_xact_status = 'committed'
                        AND event.primary_snapshot_sha256 = result.source_sha256
                        AND event.marker_snapshot_sha256 = result.source_sha256
                )
                AND (
                    SELECT count(*) FROM
                        mrml_authority.empirical_native_projection_lineage line
                    WHERE line.attempt_id = result.attempt_id
                ) = CASE WHEN result.acknowledgement_id IS NULL THEN 4 ELSE 5 END
                AND (
                    SELECT count(*) FROM public.broker_observations observation
                    WHERE observation.scope_id = result.scope_id
                        AND observation.intent_id = result.intent_id
                        AND observation.kind IN ('ACKNOWLEDGEMENT', 'CONFIRMATION')
                ) = CASE WHEN result.acknowledgement_id IS NULL THEN 1 ELSE 2 END
                AND NOT EXISTS (
                    SELECT FROM public.broker_observations observation
                    WHERE observation.scope_id = result.scope_id
                        AND observation.intent_id = result.intent_id
                        AND observation.kind IN ('ACKNOWLEDGEMENT', 'CONFIRMATION')
                        AND NOT EXISTS (
                            SELECT FROM mrml_authority
                                .empirical_native_projection_lineage line
                            WHERE line.attempt_id = result.attempt_id
                                AND line.projection_id = observation.id
                        )
                )
                AND (
                    SELECT count(*) FROM public.broker_assessments assessment
                    WHERE assessment.scope_id = result.scope_id
                        AND assessment.intent_id = result.intent_id
                        AND assessment.id = result.assessment_id
                        AND assessment.status = 'MATCHED'
                        AND assessment.reason = 'OPEN_POSITION_MATCHED'
                ) = 1
                AND (
                    SELECT count(*) FROM public.broker_gate_transitions other
                    WHERE other.scope_id = result.scope_id
                        AND other.claim_id = result.claim_id
                ) = 1
                AND (
                    SELECT count(*) FROM public.broker_assessment_inputs input
                    WHERE input.scope_id = result.scope_id
                        AND input.intent_id = result.intent_id
                        AND input.assessment_id = result.assessment_id
                ) = cardinality(assessment_line.input_ids)
                AND assessment_line.input_ids = ARRAY(
                    SELECT input.observation_id
                    FROM public.broker_assessment_inputs input
                    WHERE input.assessment_id = result.assessment_id
                    ORDER BY input.ordinal
                )
        $$;
        REVOKE ALL ON FUNCTION
            mrml_authority.empirical_open_gate_replay(uuid,uuid) FROM PUBLIC;

        REVOKE ALL ON FUNCTION
            mrml_authority.empirical_projection_json(jsonb),
            mrml_authority.empirical_projection_timestamp(timestamptz),
            mrml_authority.empirical_observation_digest(
                uuid,uuid,uuid,text,text,text,timestamptz,timestamptz,timestamptz,
                text,text,integer,integer,jsonb
            ),
            mrml_authority.bind_empirical_native_projection()
            FROM PUBLIC;
        REVOKE ALL ON FUNCTION
            mrml_acquisition_api.lock_empirical_open_finalization_scope(
                uuid,uuid,text
            ) FROM PUBLIC;
        DO $privileges$
        BEGIN
            IF EXISTS (
                SELECT FROM pg_roles WHERE rolname = 'mrml_admission_owner'
            ) THEN
                ALTER FUNCTION mrml_authority.empirical_projection_json(jsonb)
                    OWNER TO mrml_admission_owner;
                ALTER FUNCTION
                    mrml_authority.empirical_projection_timestamp(timestamptz)
                    OWNER TO mrml_admission_owner;
                ALTER FUNCTION mrml_authority.empirical_observation_digest(
                    uuid,uuid,uuid,text,text,text,timestamptz,timestamptz,timestamptz,
                    text,text,integer,integer,jsonb
                ) OWNER TO mrml_admission_owner;
                ALTER FUNCTION
                    mrml_authority.bind_empirical_native_projection()
                    OWNER TO mrml_admission_owner;
                ALTER FUNCTION
                    public.mrml_check_broker_assessment_manifest()
                    OWNER TO mrml_admission_owner;
                ALTER FUNCTION
                    public.mrml_check_broker_assessment_manifest()
                    SECURITY DEFINER;
                ALTER FUNCTION
                    public.mrml_check_broker_assessment_manifest()
                    SET search_path = pg_catalog, public, pg_temp;
                REVOKE ALL ON FUNCTION
                    public.mrml_check_broker_assessment_manifest() FROM PUBLIC;
                GRANT EXECUTE ON FUNCTION
                    public.mrml_check_broker_assessment_manifest()
                    TO mrml_admission_owner;
                ALTER FUNCTION
                    mrml_acquisition_api.finalize_empirical_open(uuid,uuid,text)
                    OWNER TO mrml_admission_owner;
                ALTER FUNCTION
                    mrml_acquisition_api.read_empirical_open_finalization(
                        uuid,uuid,text
                    ) OWNER TO mrml_admission_owner;
                ALTER FUNCTION
                    mrml_acquisition_api.lock_empirical_open_finalization_scope(
                        uuid,uuid,text
                    ) OWNER TO mrml_admission_owner;
                ALTER FUNCTION mrml_authority.empirical_open_gate_replay(uuid,uuid)
                    OWNER TO mrml_admission_owner;
                GRANT EXECUTE ON FUNCTION
                    mrml_authority.empirical_projection_json(jsonb),
                    mrml_authority.empirical_projection_timestamp(timestamptz),
                    mrml_authority.empirical_observation_digest(
                        uuid,uuid,uuid,text,text,text,timestamptz,timestamptz,
                        timestamptz,text,text,integer,integer,jsonb
                    )
                    TO mrml_admission_owner;
                GRANT SELECT, INSERT ON
                    mrml_authority.empirical_native_projection_lineage,
                    mrml_authority.empirical_native_reconciliation_lineage,
                    mrml_authority.empirical_open_reconciliation_results
                    TO mrml_admission_owner;
                GRANT INSERT ON public.broker_observations,
                    public.broker_assessments, public.broker_assessment_inputs
                    TO mrml_admission_owner;
                GRANT SELECT ON public.broker_observations,
                    public.broker_assessments, public.broker_assessment_inputs,
                    public.broker_gate_transitions
                    TO mrml_admission_owner;
                GRANT EXECUTE ON FUNCTION
                    mrml_acquisition_api.read_empirical_reconciliation_source(
                        uuid,uuid,text
                    ),
                    mrml_acquisition_api.empirical_native_successor_predicate(
                        uuid,uuid,text
                    ),
                    mrml_authority.lock_account(uuid),
                    mrml_authority.require_recovery_transaction(boolean),
                    mrml_authority.native_hold_state(uuid),
                    mrml_authority.acquisition_digest(text)
                    TO mrml_admission_owner;
            END IF;
            IF EXISTS (
                SELECT FROM pg_roles WHERE rolname = 'mrml_reconciliation_service'
            ) THEN
                GRANT EXECUTE ON FUNCTION
                    mrml_acquisition_api.finalize_empirical_open(uuid,uuid,text),
                    mrml_acquisition_api.read_empirical_open_finalization(
                        uuid,uuid,text
                    ),
                    mrml_acquisition_api.lock_empirical_open_finalization_scope(
                        uuid,uuid,text
                    ),
                    mrml_acquisition_api.lock_empirical_open_finalization_scope(
                        uuid,uuid,text
                    ),
                    mrml_authority.empirical_open_gate_replay(uuid,uuid)
                    TO mrml_reconciliation_service;
            END IF;
            IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'mrml_runtime') THEN
                GRANT USAGE ON SCHEMA mrml_authority TO mrml_runtime;
                GRANT EXECUTE ON FUNCTION
                    mrml_authority.empirical_open_gate_replay(uuid,uuid)
                    TO mrml_runtime;
            END IF;
            IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'mrml_issuer') THEN
                GRANT USAGE ON SCHEMA mrml_authority TO mrml_issuer;
                GRANT EXECUTE ON FUNCTION
                    mrml_authority.empirical_open_gate_replay(uuid,uuid)
                    TO mrml_issuer;
            END IF;
            IF EXISTS (
                SELECT FROM pg_roles WHERE rolname = 'mrml_admission_service'
            ) THEN
                GRANT USAGE ON SCHEMA mrml_authority TO mrml_admission_service;
                GRANT EXECUTE ON FUNCTION
                    mrml_authority.empirical_open_gate_replay(uuid,uuid)
                    TO mrml_admission_service;
            END IF;
        END
        $privileges$;
    """)


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (
                SELECT FROM mrml_authority.empirical_open_reconciliation_results
                WHERE outcome = 'expected'
            ) OR EXISTS (
                SELECT FROM mrml_authority.empirical_native_reconciliation_lineage
            ) OR EXISTS (
                SELECT FROM mrml_authority.empirical_native_projection_lineage
            ) THEN
                RAISE EXCEPTION
                    'Cannot discard authoritative empirical OPEN reconciliation';
            END IF;
        END $$;
        DO $manifest$
        DECLARE journal_owner name;
        BEGIN
            SELECT pg_get_userbyid(relowner) INTO STRICT journal_owner
            FROM pg_class WHERE oid = 'public.broker_assessments'::regclass;
            EXECUTE format(
                'ALTER FUNCTION public.mrml_check_broker_assessment_manifest() '
                'OWNER TO %I', journal_owner
            );
        END
        $manifest$;
        ALTER FUNCTION public.mrml_check_broker_assessment_manifest()
            SECURITY INVOKER;
        ALTER FUNCTION public.mrml_check_broker_assessment_manifest()
            RESET search_path;
        GRANT EXECUTE ON FUNCTION public.mrml_check_broker_assessment_manifest()
            TO PUBLIC;
        DROP FUNCTION mrml_authority.empirical_open_gate_replay(uuid,uuid);
        DROP FUNCTION mrml_acquisition_api.finalize_empirical_open(uuid,uuid,text);
        DROP FUNCTION
            mrml_acquisition_api.read_empirical_open_finalization(uuid,uuid,text);
        DROP FUNCTION
            mrml_acquisition_api.lock_empirical_open_finalization_scope(
                uuid,uuid,text
            );
        DROP TRIGGER bind_empirical_native_assessment_input
            ON public.broker_assessment_inputs;
        DROP TRIGGER bind_empirical_native_assessment
            ON public.broker_assessments;
        DROP TRIGGER bind_empirical_native_observation ON public.broker_observations;
        DROP FUNCTION mrml_authority.bind_empirical_native_projection();
        DROP TABLE mrml_authority.empirical_native_projection_lineage;
        DROP FUNCTION mrml_authority.empirical_observation_digest(
            uuid,uuid,uuid,text,text,text,timestamptz,timestamptz,timestamptz,
            text,text,integer,integer,jsonb
        );
        DROP FUNCTION mrml_authority.empirical_projection_timestamp(timestamptz);
        DROP FUNCTION mrml_authority.empirical_projection_json(jsonb);
    """)
