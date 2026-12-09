"""Bind empirical reconciliation readback to its exact protected predecessor."""

from alembic import op

revision = "0031_empirical_recon_readback"
down_revision = "0030_empirical_recon_service"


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
                definition,
                $before$assessment.positions_id = positions_id$before$
            ) = 0 OR strpos(
                definition,
                $before$assessment.orders_id = orders_id$before$
            ) = 0 THEN
                RAISE EXCEPTION 'Unexpected empirical reconciliation writer';
            END IF;
            definition := replace(
                definition,
                $before$assessment.positions_id = positions_id$before$,
                $after$assessment.positions_id = $11$after$
            );
            definition := replace(
                definition,
                $before$assessment.orders_id = orders_id$before$,
                $after$assessment.orders_id = $12$after$
            );
            EXECUTE definition;
        END;
        $migration$;

        CREATE OR REPLACE FUNCTION
        mrml_acquisition_api.read_empirical_open_reconciliation(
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
            JOIN LATERAL
                mrml_acquisition_api.empirical_reconciliation_snapshot(
                    wanted_attempt, wanted_principal, wanted_account
                ) AS snapshot(evidence) ON true
            WHERE session_user = 'mrml_admission_service'
                AND mrml_acquisition_api.empirical_reconciliation_scope_allowed(
                    r.scope_id
                )
                AND r.attempt_id = wanted_attempt
                AND snapshot.evidence->>'scope' = r.scope_id::text
                AND snapshot.evidence->>'attempt' = r.attempt_id::text
                AND snapshot.evidence->>'intent' = r.intent_id::text
                AND snapshot.evidence->>'decision' = r.decision_id::text
                AND snapshot.evidence->>'claim' = r.claim_id::text
                AND snapshot.evidence->>'hold' = r.hold_id::text
                AND snapshot.evidence->>'digest' = r.source_sha256
        $$;

        CREATE FUNCTION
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
        REVOKE ALL ON FUNCTION
            mrml_authority.bind_empirical_reconciliation_inputs() FROM PUBLIC;
        CREATE TRIGGER bind_empirical_reconciliation_inputs
        BEFORE INSERT ON mrml_authority.empirical_open_reconciliation_results
        FOR EACH ROW EXECUTE FUNCTION
            mrml_authority.bind_empirical_reconciliation_inputs();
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
                    'Cannot discard protected empirical reconciliation bindings';
            END IF;
        END $$;
        DROP TRIGGER bind_empirical_reconciliation_inputs
            ON mrml_authority.empirical_open_reconciliation_results;
        DROP FUNCTION mrml_authority.bind_empirical_reconciliation_inputs();
        CREATE OR REPLACE FUNCTION
        mrml_acquisition_api.read_empirical_open_reconciliation(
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
        DO $migration$
        DECLARE definition text;
        BEGIN
            SELECT pg_get_functiondef(
                'mrml_acquisition_api.record_empirical_open_reconciliation(
                    uuid,uuid,text,text,text,uuid,integer,uuid,uuid,uuid,uuid,uuid,
                    timestamptz,timestamptz,jsonb,jsonb
                )'::regprocedure
            ) INTO STRICT definition;
            definition := replace(
                definition,
                $before$assessment.positions_id = $11$before$,
                $after$assessment.positions_id = positions_id$after$
            );
            definition := replace(
                definition,
                $before$assessment.orders_id = $12$before$,
                $after$assessment.orders_id = orders_id$after$
            );
            EXECUTE definition;
        END;
        $migration$;
    """)
