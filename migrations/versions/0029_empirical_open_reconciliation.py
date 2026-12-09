"""Persist protected empirical OPEN attribution and gate replay."""

from alembic import op

revision = "0029_empirical_open_recon"
down_revision = "0028_empirical_recon_integrity"

_OUTCOME = "'transport_outcome', outcome.outcome,"
_OUTCOME_TIME = (
    "'transport_outcome', outcome.outcome, 'outcome_recorded_at', outcome.recorded_at,"
)


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute(f"""
        DO $migration$
        DECLARE definition text;
        BEGIN
            SELECT pg_get_functiondef(
                'mrml_acquisition_api.empirical_reconciliation_snapshot(uuid,uuid,text)'
                    ::regprocedure
            ) INTO STRICT definition;
            IF strpos(definition, $before${_OUTCOME}$before$) = 0 THEN
                RAISE EXCEPTION 'Unexpected empirical snapshot definition';
            END IF;
            EXECUTE replace(definition, $before${_OUTCOME}$before$,
                $after${_OUTCOME_TIME}$after$);
        END;
        $migration$;
    """)
    op.execute("""
        CREATE TABLE mrml_authority.empirical_open_reconciliation_results (
            attempt_id uuid PRIMARY KEY,
            scope_id uuid NOT NULL,
            intent_id uuid NOT NULL,
            decision_id uuid NOT NULL,
            claim_id uuid NOT NULL,
            hold_id uuid NOT NULL,
            original_xid xid8 NOT NULL,
            source_sha256 text NOT NULL CHECK (
                source_sha256 ~ '^[0-9a-f]{64}$'
            ),
            attribution text NOT NULL CHECK (
                octet_length(attribution) BETWEEN 1 AND 16000
                AND attribution IS JSON OBJECT WITH UNIQUE KEYS
            ),
            attribution_sha256 text NOT NULL CHECK (
                attribution_sha256 = mrml_authority.acquisition_digest(attribution)
            ),
            outcome text NOT NULL CHECK (
                outcome IN ('expected', 'abnormal', 'rejected')
            ),
            deal_id text,
            quantity numeric,
            transition_id uuid,
            successor_revision integer,
            assessment_id uuid,
            acknowledgement_id uuid,
            confirmation_id uuid,
            positions_id uuid,
            orders_id uuid,
            recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            UNIQUE (scope_id, successor_revision),
            FOREIGN KEY (scope_id, attempt_id)
                REFERENCES mrml_authority.dispatch_attempts (scope_id, id),
            FOREIGN KEY (scope_id, intent_id, claim_id, decision_id)
                REFERENCES mrml_authority.empirical_open_decisions
                    (scope_id, intent_id, claim_id, id),
            FOREIGN KEY (scope_id, hold_id, original_xid)
                REFERENCES mrml_authority.native_recovery_holds
                    (scope_id, id, original_xid),
            FOREIGN KEY (scope_id, successor_revision)
                REFERENCES public.broker_gate_transitions (scope_id, revision)
                DEFERRABLE INITIALLY DEFERRED,
            FOREIGN KEY (scope_id, intent_id, assessment_id)
                REFERENCES public.broker_assessments (scope_id, intent_id, id),
            FOREIGN KEY (scope_id, intent_id, acknowledgement_id)
                REFERENCES public.broker_observations (scope_id, intent_id, id),
            FOREIGN KEY (scope_id, intent_id, confirmation_id)
                REFERENCES public.broker_observations (scope_id, intent_id, id),
            FOREIGN KEY (scope_id, positions_id, positions_kind)
                REFERENCES public.broker_observations (scope_id, id, kind)
                DEFERRABLE INITIALLY DEFERRED,
            FOREIGN KEY (scope_id, orders_id, orders_kind)
                REFERENCES public.broker_observations (scope_id, id, kind)
                DEFERRABLE INITIALLY DEFERRED,
            CHECK (
                (deal_id IS NULL) = (quantity IS NULL)
                AND (outcome <> 'expected' OR deal_id IS NOT NULL)
                AND (outcome <> 'rejected' OR deal_id IS NULL)
            ),
            CHECK (
                (transition_id IS NULL AND successor_revision IS NULL
                    AND assessment_id IS NULL AND acknowledgement_id IS NULL
                    AND confirmation_id IS NULL AND positions_id IS NULL
                    AND orders_id IS NULL)
                OR
                (transition_id IS NOT NULL AND successor_revision > 0
                    AND assessment_id IS NOT NULL AND acknowledgement_id IS NOT NULL
                    AND confirmation_id IS NOT NULL AND positions_id IS NOT NULL
                    AND orders_id IS NOT NULL)
            ),
            CHECK (outcome <> 'rejected' OR transition_id IS NULL),
            positions_kind text GENERATED ALWAYS AS ('POSITIONS') STORED,
            orders_kind text GENERATED ALWAYS AS ('WORKING_ORDERS') STORED
        );
        CREATE TRIGGER immutable_empirical_open_reconciliation_results
        BEFORE UPDATE OR DELETE OR TRUNCATE
        ON mrml_authority.empirical_open_reconciliation_results FOR EACH STATEMENT
        EXECUTE FUNCTION public.mrml_execution_immutable();
        REVOKE ALL ON mrml_authority.empirical_open_reconciliation_results FROM PUBLIC;

        CREATE FUNCTION mrml_authority.bind_empirical_open_reconciliation_result()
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
        REVOKE ALL ON FUNCTION
            mrml_authority.bind_empirical_open_reconciliation_result() FROM PUBLIC;
        CREATE TRIGGER bind_empirical_open_reconciliation_result
        BEFORE INSERT ON mrml_authority.empirical_open_reconciliation_results
        FOR EACH ROW EXECUTE FUNCTION
            mrml_authority.bind_empirical_open_reconciliation_result();

        CREATE OR REPLACE FUNCTION mrml_authority.refuse_empirical_legacy_resolution()
        RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            IF NEW.reason IN ('OPENING_RESOLVED', 'REJECTION_RESOLVED') AND EXISTS (
                SELECT FROM public.execution_claims c
                WHERE c.id = NEW.claim_id AND c.scope_id = NEW.scope_id
                    AND c.empirical_decision_id IS NOT NULL
            ) AND NOT EXISTS (
                SELECT FROM mrml_authority.empirical_open_reconciliation_results r
                WHERE r.scope_id = NEW.scope_id AND r.claim_id = NEW.claim_id
                    AND r.intent_id = NEW.intent_id
                    AND r.transition_id = NEW.id
                    AND r.successor_revision = NEW.revision
                    AND r.assessment_id = NEW.assessment_id
                    AND r.positions_id = NEW.positions_id
                    AND r.orders_id = NEW.orders_id
                    AND r.outcome IN ('expected', 'abnormal')
                    AND NEW.reason = 'OPENING_RESOLVED'
            ) THEN
                RAISE EXCEPTION 'Empirical claim requires protected reconciliation';
            END IF;
            RETURN NEW;
        END;
        $$;

        CREATE OR REPLACE FUNCTION mrml_authority.require_empirical_hold_resolution()
        RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            IF NEW.state = 'committed' AND EXISTS (
                SELECT FROM mrml_authority.native_recovery_holds h
                WHERE h.id = NEW.hold_id
                    AND h.request_context->'version' = '5'::jsonb
            ) AND NOT EXISTS (
                SELECT FROM mrml_authority.empirical_open_reconciliation_results r
                WHERE r.hold_id = NEW.hold_id
                    AND r.original_xid = (
                        SELECT original_xid FROM mrml_authority.native_recovery_holds
                        WHERE id = NEW.hold_id
                    )
                    AND r.source_sha256 = (
                        SELECT e.digest FROM mrml_authority.empirical_open_decisions d
                        JOIN mrml_authority.empirical_open_evidence e
                            ON e.id = d.acquisition_id
                        WHERE d.hold_id = NEW.hold_id
                    )
                    AND r.outcome IN ('expected', 'abnormal')
                    AND r.transition_id IS NOT NULL
                    AND NEW.original_xact_status = 'committed'
                    AND NEW.primary_snapshot_sha256 = NEW.marker_snapshot_sha256
                    AND NEW.primary_snapshot_sha256 = r.source_sha256
            ) THEN
                RAISE EXCEPTION 'Empirical hold requires protected reconciliation';
            END IF;
            RETURN NEW;
        END;
        $$;
        REVOKE ALL ON FUNCTION
            mrml_authority.require_empirical_hold_resolution() FROM PUBLIC;
        CREATE TRIGGER require_empirical_hold_resolution
        BEFORE INSERT ON mrml_authority.native_recovery_events
        FOR EACH ROW EXECUTE FUNCTION
            mrml_authority.require_empirical_hold_resolution();
    """)


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute(f"""
        DROP TRIGGER require_empirical_hold_resolution
            ON mrml_authority.native_recovery_events;
        DROP FUNCTION mrml_authority.require_empirical_hold_resolution();
        DROP TRIGGER bind_empirical_open_reconciliation_result
            ON mrml_authority.empirical_open_reconciliation_results;
        DROP FUNCTION mrml_authority.bind_empirical_open_reconciliation_result();
        CREATE OR REPLACE FUNCTION mrml_authority.refuse_empirical_legacy_resolution()
        RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            IF NEW.reason IN ('OPENING_RESOLVED', 'REJECTION_RESOLVED') AND EXISTS (
                SELECT FROM public.execution_claims c
                WHERE c.id = NEW.claim_id AND c.scope_id = NEW.scope_id
                    AND c.empirical_decision_id IS NOT NULL
            ) THEN
                RAISE EXCEPTION 'Empirical claim requires protected reconciliation';
            END IF;
            RETURN NEW;
        END;
        $$;
        DO $$ BEGIN
            IF EXISTS (
                SELECT FROM mrml_authority.empirical_open_reconciliation_results
            ) THEN
                RAISE EXCEPTION
                    'Cannot discard empirical OPEN reconciliation history';
            END IF;
        END $$;
        DROP TABLE mrml_authority.empirical_open_reconciliation_results;
        DO $migration$
        DECLARE definition text;
        BEGIN
            SELECT pg_get_functiondef(
                'mrml_acquisition_api.empirical_reconciliation_snapshot(uuid,uuid,text)'
                    ::regprocedure
            ) INTO STRICT definition;
            IF strpos(definition, $before${_OUTCOME_TIME}$before$) = 0 THEN
                RAISE EXCEPTION 'Unexpected empirical snapshot definition';
            END IF;
            EXECUTE replace(definition, $before${_OUTCOME_TIME}$before$,
                $after${_OUTCOME}$after$);
        END;
        $migration$;
    """)
