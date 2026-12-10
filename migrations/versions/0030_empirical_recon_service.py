"""Connect empirical OPEN reconciliation to the restricted service role."""

from alembic import op

revision = "0030_empirical_recon_service"
down_revision = "0029_empirical_open_recon"


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("""
        CREATE FUNCTION mrml_acquisition_api.empirical_reconciliation_scope_allowed(
            wanted_scope uuid
        ) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
            SELECT session_user = 'mrml_admission_service' AND EXISTS (
                SELECT FROM mrml_authority.acquisition_service_scope service
                WHERE service.scope_id = wanted_scope
                    AND service.service_name = session_user
            )
        $$;
        REVOKE ALL ON FUNCTION
            mrml_acquisition_api.empirical_reconciliation_scope_allowed(uuid)
            FROM PUBLIC;

        CREATE FUNCTION mrml_acquisition_api.lock_empirical_reconciliation_scope(
            wanted_attempt uuid, wanted_principal uuid, wanted_account text
        ) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        DECLARE evidence jsonb; scope uuid;
        BEGIN
            IF session_user <> 'mrml_admission_service' THEN
                RAISE EXCEPTION 'Protected empirical reconciliation service required';
            END IF;
            PERFORM mrml_authority.require_recovery_transaction(true);
            evidence := mrml_acquisition_api.empirical_reconciliation_snapshot(
                wanted_attempt, wanted_principal, wanted_account
            );
            IF evidence IS NULL THEN
                RAISE EXCEPTION 'Exact empirical reconciliation predecessor required';
            END IF;
            scope := (evidence->>'scope')::uuid;
            PERFORM mrml_authority.lock_account(scope);
            evidence := mrml_acquisition_api.empirical_reconciliation_snapshot(
                wanted_attempt, wanted_principal, wanted_account
            );
            IF evidence IS NULL OR (evidence->>'scope')::uuid <> scope THEN
                RAISE EXCEPTION 'Empirical reconciliation scope changed';
            END IF;
            RETURN scope;
        END;
        $$;

        CREATE FUNCTION mrml_acquisition_api.empirical_reconciliation_context(
            wanted_attempt uuid, wanted_principal uuid, wanted_account text
        ) RETURNS jsonb LANGUAGE sql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
            SELECT evidence || jsonb_build_object(
                'decided_at', d.decided_at,
                'expires_at', d.expires_at,
                'hold_state', mrml_authority.native_hold_state(h.id),
                'request_context', h.request_context,
                'unresolved_holds', (
                    SELECT count(*) FROM mrml_authority.native_recovery_holds other
                    WHERE other.scope_id = d.scope_id
                        AND mrml_authority.native_hold_state(other.id) <> 'cleared'
                ),
                'original_xid', d.original_xid::text,
                'purpose', a.purpose,
                'evidence_lane', d.evidence_lane
            )
            FROM mrml_acquisition_api.empirical_reconciliation_snapshot(
                wanted_attempt, wanted_principal, wanted_account
            ) AS snap(evidence)
            JOIN mrml_authority.dispatch_attempts a
                ON a.id = (evidence->>'attempt')::uuid
                AND a.scope_id = (evidence->>'scope')::uuid
            JOIN mrml_authority.empirical_open_decisions d
                ON (d.scope_id, d.id, d.intent_id, d.claim_id, d.hold_id) =
                    (a.scope_id, a.empirical_decision_id, a.intent_id, a.claim_id,
                        a.admission_hold_id)
            JOIN mrml_authority.native_recovery_holds h
                ON (h.scope_id, h.id, h.original_xid) =
                    (d.scope_id, d.hold_id, d.original_xid)
            WHERE session_user = 'mrml_admission_service'
                AND a.id = wanted_attempt
                AND d.principal_id = wanted_principal
                AND h.service_name = session_user
        $$;

        CREATE FUNCTION mrml_acquisition_api.record_empirical_open_reconciliation(
            wanted_attempt uuid, wanted_principal uuid, wanted_account text,
            source text, attribution_document text, transition_id uuid,
            successor_revision integer, assessment_id uuid, acknowledgement_id uuid,
            confirmation_id uuid, positions_id uuid, orders_id uuid,
            decided_at timestamptz, recorded_at timestamptz,
            before_blockers jsonb, after_blockers jsonb
        ) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        DECLARE evidence jsonb; attribution jsonb; scope uuid;
            intent uuid; decision uuid; claim uuid; hold uuid; original xid8;
            position_deal text; position_quantity numeric;
        BEGIN
            IF session_user <> 'mrml_admission_service' THEN
                RAISE EXCEPTION 'Protected empirical reconciliation service required';
            END IF;
            evidence := mrml_acquisition_api.empirical_reconciliation_context(
                wanted_attempt, wanted_principal, wanted_account
            );
            IF evidence IS NULL THEN
                RAISE EXCEPTION 'Exact empirical reconciliation predecessor required';
            END IF;
            scope := (evidence->>'scope')::uuid;
            PERFORM mrml_authority.lock_account(scope);
            evidence := mrml_acquisition_api.empirical_reconciliation_context(
                wanted_attempt, wanted_principal, wanted_account
            );
            IF evidence IS NULL OR evidence->>'hold_state' <> 'pending'
                OR evidence->>'transport_outcome' <> 'acknowledged'
                OR evidence->>'purpose' <> 'connected-synthetic'
                OR evidence->>'evidence_lane' <> 'connected-synthetic'
                OR evidence->>'unresolved_holds' <> '1'
                OR ((evidence->>'request_context')::jsonb->>'decision')
                    <> (evidence->>'decision')
                OR ((evidence->>'request_context')::jsonb->>'claim')
                    <> (evidence->>'claim')
                OR ((evidence->>'request_context')::jsonb->>'intent')
                    <> (evidence->>'intent')
                OR source <> (evidence->>'digest') THEN
                RAISE EXCEPTION 'Exact empirical OPEN recovery hold unavailable';
            END IF;
            attribution := attribution_document::jsonb;
            IF attribution->>'outcome' <> 'expected'
                OR attribution->>'deal_id' IS NULL
                OR (attribution->>'quantity')::numeric <> 0.10
                OR coalesce(attribution->'findings', '[]'::jsonb) <> '[]'::jsonb THEN
                RAISE EXCEPTION 'Expected empirical OPEN attribution required';
            END IF;
            intent := (evidence->>'intent')::uuid;
            decision := (evidence->>'decision')::uuid;
            claim := (evidence->>'claim')::uuid;
            hold := (evidence->>'hold')::uuid;
            original := (evidence->>'original_xid')::xid8;
            position_deal := attribution->>'deal_id';
            position_quantity := (attribution->>'quantity')::numeric;
            IF NOT EXISTS (
                SELECT FROM public.broker_assessments assessment
                WHERE assessment.id = assessment_id
                    AND assessment.scope_id = scope
                    AND assessment.intent_id = intent
                    AND assessment.positions_id = positions_id
                    AND assessment.orders_id = orders_id
                    AND assessment.status = 'MATCHED'
                    AND assessment.reason = 'OPEN_POSITION_MATCHED'
            ) OR NOT EXISTS (
                SELECT FROM public.broker_observations ack
                JOIN public.broker_observations confirmation
                    ON confirmation.scope_id = ack.scope_id
                    AND confirmation.intent_id = ack.intent_id
                WHERE ack.id = acknowledgement_id AND ack.scope_id = scope
                    AND ack.intent_id = intent AND ack.kind = 'ACKNOWLEDGEMENT'
                    AND confirmation.id = confirmation_id
                    AND confirmation.intent_id = intent
                    AND confirmation.kind = 'CONFIRMATION'
            ) THEN
                RAISE EXCEPTION 'Exact empirical successor evidence required';
            END IF;
            INSERT INTO mrml_authority.empirical_open_reconciliation_results (
                attempt_id, scope_id, intent_id, decision_id, claim_id, hold_id,
                original_xid, source_sha256, attribution, attribution_sha256,
                outcome, deal_id, quantity, transition_id, successor_revision,
                assessment_id, acknowledgement_id, confirmation_id, positions_id,
                orders_id
            ) VALUES (
                wanted_attempt, scope, intent, decision, claim, hold, original,
                source, attribution_document,
                mrml_authority.acquisition_digest(attribution_document),
                'expected', position_deal, position_quantity, transition_id,
                successor_revision, assessment_id, acknowledgement_id,
                confirmation_id, positions_id, orders_id
            );
            INSERT INTO public.broker_gate_transitions (
                id, scope_id, revision, previous_revision, reason, before_blockers,
                after_blockers, claim_id, intent_id, assessment_id, positions_id,
                orders_id, actor, policy, decided_at, recorded_at
            ) VALUES (
                transition_id, scope, successor_revision, successor_revision - 1,
                'OPENING_RESOLVED', before_blockers, after_blockers, claim, intent,
                assessment_id, positions_id, orders_id, 'protected-empirical-open',
                'account-gate-v1', decided_at, recorded_at
            );
            INSERT INTO mrml_authority.native_recovery_events (
                hold_id, revision, state, original_xact_status,
                primary_snapshot_sha256, marker_snapshot_sha256
            )
            SELECT hold, coalesce(max(revision), 0) + 1, 'committed', 'committed',
                source, source
            FROM mrml_authority.native_recovery_events existing_event
            WHERE existing_event.hold_id = hold;
        END;
        $$;

        CREATE FUNCTION mrml_acquisition_api.read_empirical_open_reconciliation(
            wanted_attempt uuid, wanted_principal uuid, wanted_account text
        ) RETURNS jsonb LANGUAGE sql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
            SELECT jsonb_build_object(
                'attempt_id', r.attempt_id,
                'source_sha256', r.source_sha256,
                'attribution', r.attribution,
                'attribution_sha256', r.attribution_sha256,
                'outcome', r.outcome,
                'deal_id', r.deal_id,
                'quantity', r.quantity,
                'transition_id', r.transition_id,
                'successor_revision', r.successor_revision,
                'assessment_id', r.assessment_id,
                'acknowledgement_id', r.acknowledgement_id,
                'confirmation_id', r.confirmation_id,
                'positions_id', r.positions_id,
                'orders_id', r.orders_id,
                'hold_state', mrml_authority.native_hold_state(r.hold_id),
                'transition_present', EXISTS (
                    SELECT FROM public.broker_gate_transitions transition
                    WHERE transition.id = r.transition_id
                        AND transition.scope_id = r.scope_id
                        AND transition.revision = r.successor_revision
                        AND transition.reason = 'OPENING_RESOLVED'
                        AND transition.assessment_id = r.assessment_id
                        AND transition.positions_id = r.positions_id
                        AND transition.orders_id = r.orders_id
                        AND transition.claim_id = r.claim_id
                        AND transition.intent_id = r.intent_id
                        AND transition.previous_revision = r.successor_revision - 1
                        AND transition.actor = 'protected-empirical-open'
                        AND transition.policy = 'account-gate-v1'
                )
            )
            FROM mrml_authority.empirical_open_reconciliation_results r
            JOIN mrml_acquisition_api.empirical_reconciliation_snapshot(
                wanted_attempt, wanted_principal, wanted_account
            ) AS snap(evidence) ON (snap.evidence->>'scope')::uuid = r.scope_id
                AND (snap.evidence->>'attempt')::uuid = r.attempt_id
            WHERE session_user = 'mrml_admission_service'
                AND r.attempt_id = wanted_attempt
        $$;

        REVOKE ALL ON FUNCTION
            mrml_acquisition_api.lock_empirical_reconciliation_scope(uuid,uuid,text),
            mrml_acquisition_api.empirical_reconciliation_context(uuid,uuid,text),
            mrml_acquisition_api.record_empirical_open_reconciliation(
                uuid,uuid,text,text,text,uuid,integer,uuid,uuid,uuid,uuid,uuid,
                timestamptz,timestamptz,jsonb,jsonb
            ),
            mrml_acquisition_api.read_empirical_open_reconciliation(uuid,uuid,text)
            FROM PUBLIC;
    """)


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (
                SELECT FROM mrml_authority.empirical_open_reconciliation_results
            ) THEN
                RAISE EXCEPTION
                    'Cannot discard protected empirical reconciliation APIs';
            END IF;
        END $$;
        DO $rls$
        DECLARE relation_name text;
        BEGIN
            FOREACH relation_name IN ARRAY ARRAY[
                'execution_accounts', 'execution_intents', 'execution_claims',
                'broker_observations', 'broker_assessments',
                'broker_assessment_inputs', 'broker_gate_transitions'
            ] LOOP
                EXECUTE format(
                    'DROP POLICY IF EXISTS mrml_empirical_service_scope ON public.%I',
                    relation_name
                );
            END LOOP;
        END;
        $rls$;
        DROP FUNCTION mrml_acquisition_api.read_empirical_open_reconciliation(
            uuid,uuid,text
        );
        DROP FUNCTION mrml_acquisition_api.record_empirical_open_reconciliation(
            uuid,uuid,text,text,text,uuid,integer,uuid,uuid,uuid,uuid,uuid,
            timestamptz,timestamptz,jsonb,jsonb
        );
        DROP FUNCTION mrml_acquisition_api.empirical_reconciliation_context(
            uuid,uuid,text
        );
        DROP FUNCTION mrml_acquisition_api.lock_empirical_reconciliation_scope(
            uuid,uuid,text
        );
        DROP FUNCTION mrml_acquisition_api.empirical_reconciliation_scope_allowed(
            uuid
        );
    """)
