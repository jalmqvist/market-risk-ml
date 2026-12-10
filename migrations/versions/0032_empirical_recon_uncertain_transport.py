"""Reconcile independently confirmed exposure without fabricating dispatch ACKs."""

from alembic import op

revision = "0032_empirical_recon_uncertain"
down_revision = "0031_empirical_recon_readback"


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("""
        DO $migration$
        DECLARE definition text;
        BEGIN
            SELECT pg_get_functiondef(
                'mrml_acquisition_api.record_empirical_open_reconciliation(
                    uuid,uuid,text,text,text,uuid,integer,uuid,uuid,uuid,uuid,uuid,
                    timestamptz,timestamptz,jsonb,jsonb
                )'::regprocedure
            ) INTO STRICT definition;
            IF strpos(
                definition, $before$transport_outcome' <> 'acknowledged'$before$
            ) = 0 OR strpos(
                definition, $before$ack.id = acknowledgement_id$before$
            ) = 0 THEN
                RAISE EXCEPTION 'Unexpected empirical reconciliation writer';
            END IF;
            definition := replace(
                definition,
                $before$transport_outcome' <> 'acknowledged'$before$,
                $after$transport_outcome' NOT IN (
                    'acknowledged', 'timeout', 'lost_response', 'malformed',
                    'reference_mismatch', 'unknown'
                )$after$
            );
            definition := replace(
                definition,
                $before$SELECT FROM public.broker_observations ack
                JOIN public.broker_observations confirmation
                    ON confirmation.scope_id = ack.scope_id
                    AND confirmation.intent_id = ack.intent_id$before$,
                $after$SELECT FROM public.broker_observations confirmation
                LEFT JOIN public.broker_observations ack
                    ON ack.scope_id = scope AND ack.intent_id = intent$after$
            );
            definition := replace(
                definition,
                $before$WHERE ack.id = acknowledgement_id AND ack.scope_id = scope
                    AND ack.intent_id = intent AND ack.kind = 'ACKNOWLEDGEMENT'
                    AND confirmation.id = confirmation_id
                    AND confirmation.intent_id = intent
                    AND confirmation.kind = 'CONFIRMATION'$before$,
                $after$WHERE confirmation.id = confirmation_id
                    AND confirmation.scope_id = scope
                    AND confirmation.intent_id = intent
                    AND confirmation.kind = 'CONFIRMATION'
                    AND (
                        (acknowledgement_id IS NULL AND NOT EXISTS (
                            SELECT FROM public.broker_observations any_ack
                            WHERE any_ack.scope_id = scope
                                AND any_ack.intent_id = intent
                                AND any_ack.kind = 'ACKNOWLEDGEMENT'
                        ))
                        OR (ack.id = acknowledgement_id
                            AND ack.kind = 'ACKNOWLEDGEMENT')
                    )$after$
            );
            EXECUTE definition;
        END;
        $migration$;

        DO $migration$
        DECLARE definition text;
        BEGIN
            SELECT pg_get_functiondef(
                'mrml_acquisition_api.read_empirical_open_reconciliation(
                    uuid,uuid,text
                )'::regprocedure
            ) INTO STRICT definition;
            IF strpos(definition, $before$'outcome', r.outcome,$before$) = 0 THEN
                RAISE EXCEPTION 'Unexpected empirical reconciliation readback';
            END IF;
            definition := replace(
                definition,
                $before$'outcome', r.outcome,$before$,
                $after$'outcome', r.outcome,
                'transport_outcome', (
                    SELECT dispatch.outcome
                    FROM mrml_authority.empirical_dispatch_outcomes dispatch
                    WHERE dispatch.attempt_id = r.attempt_id
                ),$after$
            );
            EXECUTE definition;
        END;
        $migration$;

        DO $migration$
        DECLARE constraint_name text;
        BEGIN
            SELECT constraint_row.conname INTO STRICT constraint_name
            FROM pg_constraint constraint_row
            WHERE constraint_row.conrelid =
                'mrml_authority.empirical_open_reconciliation_results'::regclass
                AND constraint_row.contype = 'c'
                AND pg_get_constraintdef(constraint_row.oid) LIKE
                    '%transition_id IS NULL%'
                    AND pg_get_constraintdef(constraint_row.oid) LIKE
                    '%acknowledgement_id IS NULL%';
            EXECUTE format(
                'ALTER TABLE mrml_authority.empirical_open_reconciliation_results '
                'DROP CONSTRAINT %I',
                constraint_name
            );
            ALTER TABLE mrml_authority.empirical_open_reconciliation_results
                ADD CONSTRAINT empirical_open_reconciliation_evidence_shape
                CHECK (
                    (
                        transition_id IS NULL AND successor_revision IS NULL
                        AND assessment_id IS NULL AND acknowledgement_id IS NULL
                        AND confirmation_id IS NULL AND positions_id IS NULL
                        AND orders_id IS NULL
                    ) OR (
                        transition_id IS NOT NULL AND successor_revision > 0
                        AND assessment_id IS NOT NULL
                        AND confirmation_id IS NOT NULL
                        AND positions_id IS NOT NULL AND orders_id IS NOT NULL
                    )
                );
        END;
        $migration$;

        CREATE OR REPLACE FUNCTION
        mrml_authority.bind_empirical_open_reconciliation_result()
        RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            IF NOT EXISTS (
                SELECT FROM mrml_authority.dispatch_attempts a
                JOIN mrml_authority.empirical_open_decisions d
                    ON (d.scope_id, d.id, d.intent_id, d.claim_id, d.hold_id,
                        d.original_xid) =
                       (a.scope_id, a.empirical_decision_id, a.intent_id, a.claim_id,
                        a.admission_hold_id, a.admission_xid)
                JOIN mrml_authority.native_recovery_holds h
                    ON (h.scope_id, h.id, h.original_xid) =
                       (d.scope_id, d.hold_id, d.original_xid)
                JOIN mrml_authority.empirical_open_evidence e
                    ON (e.scope_id, e.id, e.digest, e.hold_id, e.original_xid) =
                       (d.scope_id, d.acquisition_id, a.evidence_digest, d.hold_id,
                        d.original_xid)
                JOIN mrml_authority.empirical_dispatch_outcomes outcome
                    ON outcome.attempt_id = a.id
                WHERE a.id = NEW.attempt_id AND a.scope_id = NEW.scope_id
                    AND d.intent_id = NEW.intent_id AND d.id = NEW.decision_id
                    AND d.claim_id = NEW.claim_id AND d.hold_id = NEW.hold_id
                    AND d.original_xid = NEW.original_xid
                    AND e.digest = NEW.source_sha256
                    AND (
                        outcome.outcome = 'acknowledged'
                        OR (
                            NEW.acknowledgement_id IS NULL
                            AND outcome.outcome IN (
                                'timeout', 'lost_response', 'malformed',
                                'reference_mismatch', 'unknown'
                            )
                        )
                    )
                    AND h.request_context->>'decision' = d.id::text
                    AND h.request_context->>'claim' = d.claim_id::text
                    AND h.request_context->>'intent' = d.intent_id::text
                    AND mrml_authority.native_hold_state(h.id) = 'pending'
                    AND pg_xact_status(d.original_xid) = 'committed'
            ) THEN
                RAISE EXCEPTION 'Exact empirical OPEN reconciliation required';
            END IF;
            IF NEW.transition_id IS NOT NULL AND NOT EXISTS (
                SELECT FROM public.broker_observations confirmation
                JOIN public.broker_assessments assessment
                    ON assessment.scope_id = confirmation.scope_id
                    AND assessment.intent_id = confirmation.intent_id
                WHERE confirmation.id = NEW.confirmation_id
                    AND confirmation.scope_id = NEW.scope_id
                    AND confirmation.intent_id = NEW.intent_id
                    AND confirmation.kind = 'CONFIRMATION'
                    AND assessment.id = NEW.assessment_id
                    AND assessment.positions_id = NEW.positions_id
                    AND assessment.orders_id = NEW.orders_id
                    AND assessment.status = 'MATCHED'
                    AND assessment.reason = 'OPEN_POSITION_MATCHED'
                    AND (
                        (NEW.acknowledgement_id IS NULL
                            AND assessment.transaction_count = 1
                            AND NOT EXISTS (
                                SELECT FROM public.broker_assessment_inputs input
                                JOIN public.broker_observations ack
                                    ON ack.id = input.observation_id
                                WHERE input.assessment_id = assessment.id
                                    AND ack.kind = 'ACKNOWLEDGEMENT'
                            ))
                        OR (NEW.acknowledgement_id IS NOT NULL
                            AND assessment.transaction_count = 2
                            AND EXISTS (
                                SELECT FROM public.broker_observations ack
                                WHERE ack.id = NEW.acknowledgement_id
                                    AND ack.scope_id = NEW.scope_id
                                    AND ack.intent_id = NEW.intent_id
                                    AND ack.kind = 'ACKNOWLEDGEMENT'
                            ))
                    )
                    AND EXISTS (
                        SELECT FROM public.broker_assessment_inputs input
                        WHERE input.assessment_id = assessment.id
                            AND input.observation_id = confirmation.id
                    )
            ) THEN
                RAISE EXCEPTION 'Empirical successor gate replay is unavailable';
            END IF;
            RETURN NEW;
        END;
        $$;
        REVOKE ALL ON FUNCTION
            mrml_authority.bind_empirical_open_reconciliation_result() FROM PUBLIC;

        CREATE OR REPLACE FUNCTION
        mrml_authority.bind_empirical_reconciliation_inputs()
        RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            IF NEW.transition_id IS NOT NULL AND NOT EXISTS (
                SELECT FROM public.broker_assessments assessment
                WHERE assessment.id = NEW.assessment_id
                    AND assessment.scope_id = NEW.scope_id
                    AND assessment.intent_id = NEW.intent_id
                    AND assessment.transaction_count =
                        CASE WHEN NEW.acknowledgement_id IS NULL THEN 1 ELSE 2 END
                    AND (
                        SELECT count(*)
                        FROM public.broker_assessment_inputs input
                        WHERE input.assessment_id = assessment.id
                            AND input.scope_id = assessment.scope_id
                            AND input.intent_id = assessment.intent_id
                            AND input.observation_id IN (
                                NEW.acknowledgement_id, NEW.confirmation_id
                            )
                    ) = assessment.transaction_count
                    AND EXISTS (
                        SELECT FROM public.broker_assessment_inputs input
                        WHERE input.assessment_id = assessment.id
                            AND input.observation_id = NEW.confirmation_id
                    )
                    AND (
                        NEW.acknowledgement_id IS NULL
                        OR EXISTS (
                            SELECT FROM public.broker_assessment_inputs input
                            WHERE input.assessment_id = assessment.id
                                AND input.observation_id =
                                    NEW.acknowledgement_id
                        )
                    )
            ) THEN
                RAISE EXCEPTION
                    'Empirical reconciliation evidence is not bound to its assessment';
            END IF;
            RETURN NEW;
        END;
        $$;
        REVOKE ALL ON FUNCTION
            mrml_authority.bind_empirical_reconciliation_inputs() FROM PUBLIC;

        CREATE FUNCTION mrml_acquisition_api.record_empirical_open_attribution(
            wanted_attempt uuid, wanted_principal uuid, wanted_account text,
            source text, attribution_document text
        ) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        DECLARE evidence jsonb; attribution jsonb; scope uuid;
            intent uuid; decision uuid; claim uuid; hold uuid; original xid8;
        BEGIN
            IF session_user <> 'mrml_admission_service' THEN
                RAISE EXCEPTION 'Protected empirical reconciliation service required';
            END IF;
            PERFORM mrml_authority.require_recovery_transaction(true);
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
            IF attribution->>'outcome' IS NULL
                OR attribution->>'outcome' NOT IN ('abnormal', 'rejected') THEN
                RAISE EXCEPTION 'Non-success empirical attribution required';
            END IF;
            IF attribution->>'outcome' = 'rejected' AND NOT (
                EXISTS (
                    SELECT FROM jsonb_array_elements(evidence->'observations') item
                    WHERE (item->>'canonical')::jsonb->'value'->>'deal_status'
                            = 'REJECTED'
                        AND (item->>'canonical')::jsonb
                            ->'value'->>'definitive_rejection'
                            = 'true'
                )
                AND EXISTS (
                    SELECT FROM jsonb_array_elements(evidence->'observations') item
                    WHERE (item->>'canonical')::jsonb->'value'->'positions'
                            = '[]'::jsonb
                        AND (item->>'canonical')::jsonb
                            ->'value'->'working_orders' = '[]'::jsonb
                )
            ) THEN
                RAISE EXCEPTION
                    'Independent definitive rejection evidence is required';
            END IF;
            IF attribution->>'outcome' = 'abnormal'
                AND attribution->>'deal_id' IS NOT NULL
                AND NOT EXISTS (
                    SELECT FROM jsonb_array_elements(evidence->'observations') item
                    CROSS JOIN LATERAL jsonb_array_elements(
                        (item->>'canonical')::jsonb->'value'->'positions'
                    ) position
                    WHERE position->>'deal_id' = attribution->>'deal_id'
                        AND (position->>'size')::numeric =
                            (attribution->>'quantity')::numeric
                ) THEN
                RAISE EXCEPTION
                    'Abnormal attribution differs from independent inventory';
            END IF;
            intent := (evidence->>'intent')::uuid;
            decision := (evidence->>'decision')::uuid;
            claim := (evidence->>'claim')::uuid;
            hold := (evidence->>'hold')::uuid;
            original := (evidence->>'original_xid')::xid8;
            INSERT INTO mrml_authority.empirical_open_reconciliation_results (
                attempt_id, scope_id, intent_id, decision_id, claim_id, hold_id,
                original_xid, source_sha256, attribution, attribution_sha256,
                outcome, deal_id, quantity
            ) VALUES (
                wanted_attempt, scope, intent, decision, claim, hold, original,
                source, attribution_document,
                mrml_authority.acquisition_digest(attribution_document),
                attribution->>'outcome', attribution->>'deal_id',
                (attribution->>'quantity')::numeric
            );
        END;
        $$;
        REVOKE ALL ON FUNCTION
            mrml_acquisition_api.record_empirical_open_attribution(
                uuid,uuid,text,text,text
            ) FROM PUBLIC;
    """)


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("""
        DO $migration$
        DECLARE definition text;
        BEGIN
            IF EXISTS (
                SELECT FROM mrml_authority.empirical_open_reconciliation_results
            ) THEN
                RAISE EXCEPTION
                    'Cannot discard uncertain empirical reconciliation records';
            END IF;
            SELECT pg_get_functiondef(
                'mrml_acquisition_api.record_empirical_open_reconciliation(
                    uuid,uuid,text,text,text,uuid,integer,uuid,uuid,uuid,uuid,uuid,
                    timestamptz,timestamptz,jsonb,jsonb
                )'::regprocedure
            ) INTO STRICT definition;
            definition := replace(
                definition,
                $before$transport_outcome' NOT IN (
                    'acknowledged', 'timeout', 'lost_response', 'malformed',
                    'reference_mismatch', 'unknown'
                )$before$,
                $after$transport_outcome' <> 'acknowledged'$after$
            );
            definition := replace(
                definition,
                $before$SELECT FROM public.broker_observations confirmation
                LEFT JOIN public.broker_observations ack
                    ON ack.scope_id = scope AND ack.intent_id = intent
                WHERE confirmation.id = confirmation_id
                    AND confirmation.scope_id = scope
                    AND confirmation.intent_id = intent
                    AND confirmation.kind = 'CONFIRMATION'
                    AND (
                        (acknowledgement_id IS NULL AND NOT EXISTS (
                            SELECT FROM public.broker_observations any_ack
                            WHERE any_ack.scope_id = scope
                                AND any_ack.intent_id = intent
                                AND any_ack.kind = 'ACKNOWLEDGEMENT'
                        ))
                        OR (ack.id = acknowledgement_id
                            AND ack.kind = 'ACKNOWLEDGEMENT')
                    )$before$,
                $after$SELECT FROM public.broker_observations ack
                JOIN public.broker_observations confirmation
                    ON confirmation.scope_id = ack.scope_id
                    AND confirmation.intent_id = ack.intent_id
                WHERE ack.id = acknowledgement_id AND ack.scope_id = scope
                    AND ack.intent_id = intent AND ack.kind = 'ACKNOWLEDGEMENT'
                    AND confirmation.id = confirmation_id
                    AND confirmation.intent_id = intent
                    AND confirmation.kind = 'CONFIRMATION'$after$
            );
            EXECUTE definition;
        END;
        $migration$;
        DO $migration$
        DECLARE definition text;
        BEGIN
            SELECT pg_get_functiondef(
                'mrml_acquisition_api.read_empirical_open_reconciliation(
                    uuid,uuid,text
                )'::regprocedure
            ) INTO STRICT definition;
            definition := replace(
                definition,
                $before$'transport_outcome', (
                    SELECT dispatch.outcome
                    FROM mrml_authority.empirical_dispatch_outcomes dispatch
                    WHERE dispatch.attempt_id = r.attempt_id
                ),$before$,
                $after$$after$
            );
            EXECUTE definition;
        END;
        $migration$;
        DROP FUNCTION mrml_acquisition_api.record_empirical_open_attribution(
            uuid,uuid,text,text,text
        );
        ALTER TABLE mrml_authority.empirical_open_reconciliation_results
            DROP CONSTRAINT empirical_open_reconciliation_evidence_shape,
            ADD CONSTRAINT empirical_open_reconciliation_evidence_shape_legacy
            CHECK (
                (
                    transition_id IS NULL AND successor_revision IS NULL
                    AND assessment_id IS NULL AND acknowledgement_id IS NULL
                    AND confirmation_id IS NULL AND positions_id IS NULL
                    AND orders_id IS NULL
                ) OR (
                    transition_id IS NOT NULL AND successor_revision > 0
                    AND assessment_id IS NOT NULL
                    AND acknowledgement_id IS NOT NULL
                    AND confirmation_id IS NOT NULL
                    AND positions_id IS NOT NULL AND orders_id IS NOT NULL
                )
            );
        CREATE OR REPLACE FUNCTION
        mrml_authority.bind_empirical_open_reconciliation_result()
        RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            IF NOT EXISTS (
                SELECT FROM mrml_authority.dispatch_attempts a
                JOIN mrml_authority.empirical_open_decisions d
                    ON (d.scope_id, d.id, d.intent_id, d.claim_id, d.hold_id,
                        d.original_xid) =
                       (a.scope_id, a.empirical_decision_id, a.intent_id, a.claim_id,
                        a.admission_hold_id, a.admission_xid)
                JOIN mrml_authority.native_recovery_holds h
                    ON (h.scope_id, h.id, h.original_xid) =
                       (d.scope_id, d.hold_id, d.original_xid)
                JOIN mrml_authority.empirical_open_evidence e
                    ON (e.scope_id, e.id, e.digest, e.hold_id, e.original_xid) =
                       (d.scope_id, d.acquisition_id, a.evidence_digest, d.hold_id,
                        d.original_xid)
                JOIN mrml_authority.empirical_dispatch_outcomes outcome
                    ON outcome.attempt_id = a.id
                WHERE a.id = NEW.attempt_id AND a.scope_id = NEW.scope_id
                    AND d.intent_id = NEW.intent_id AND d.id = NEW.decision_id
                    AND d.claim_id = NEW.claim_id AND d.hold_id = NEW.hold_id
                    AND d.original_xid = NEW.original_xid
                    AND e.digest = NEW.source_sha256
                    AND outcome.outcome = 'acknowledged'
                    AND h.request_context->>'decision' = d.id::text
                    AND h.request_context->>'claim' = d.claim_id::text
                    AND h.request_context->>'intent' = d.intent_id::text
                    AND mrml_authority.native_hold_state(h.id) = 'pending'
                    AND pg_xact_status(d.original_xid) = 'committed'
            ) THEN
                RAISE EXCEPTION 'Exact empirical OPEN reconciliation required';
            END IF;
            IF NEW.transition_id IS NOT NULL
                AND NEW.outcome IN ('expected', 'abnormal')
                AND NOT EXISTS (
                SELECT FROM public.broker_observations ack
                JOIN public.broker_observations confirmation
                    ON confirmation.scope_id = ack.scope_id
                    AND confirmation.intent_id = ack.intent_id
                JOIN public.broker_assessments assessment
                    ON assessment.scope_id = ack.scope_id
                    AND assessment.intent_id = ack.intent_id
                WHERE ack.id = NEW.acknowledgement_id
                    AND confirmation.id = NEW.confirmation_id
                    AND assessment.id = NEW.assessment_id
                    AND ack.kind = 'ACKNOWLEDGEMENT'
                    AND confirmation.kind = 'CONFIRMATION'
                    AND assessment.positions_id = NEW.positions_id
                    AND assessment.orders_id = NEW.orders_id
                    AND assessment.status = 'MATCHED'
                    AND assessment.reason = 'OPEN_POSITION_MATCHED'
            ) THEN
                RAISE EXCEPTION 'Empirical successor gate replay is unavailable';
            END IF;
            RETURN NEW;
        END;
        $$;
        CREATE OR REPLACE FUNCTION
        mrml_authority.bind_empirical_reconciliation_inputs()
        RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            IF NEW.transition_id IS NOT NULL AND NOT EXISTS (
                SELECT FROM public.broker_assessments assessment
                WHERE assessment.id = NEW.assessment_id
                    AND assessment.scope_id = NEW.scope_id
                    AND assessment.intent_id = NEW.intent_id
                    AND assessment.transaction_count = 2
                    AND (
                        SELECT count(*)
                        FROM public.broker_assessment_inputs input
                        WHERE input.assessment_id = assessment.id
                            AND input.scope_id = assessment.scope_id
                            AND input.intent_id = assessment.intent_id
                            AND input.observation_id IN (
                                NEW.acknowledgement_id, NEW.confirmation_id
                            )
                    ) = 2
            ) THEN
                RAISE EXCEPTION
                    'Empirical reconciliation evidence is not bound to its assessment';
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
