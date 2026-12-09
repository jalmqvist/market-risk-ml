"""Connect the shared attempt journal to the protected empirical OPEN decision."""

from alembic import op

revision = "0025_empirical_open_dispatch"
down_revision = "0024_empirical_open_admission"


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("""
        ALTER TABLE mrml_authority.empirical_open_decisions
            ADD CONSTRAINT uq_empirical_dispatch_decision UNIQUE (
                scope_id, intent_id, claim_id, id, reservation_id, authorization_id,
                principal_id, hold_id, original_xid
            );
        ALTER TABLE mrml_authority.dispatch_attempts
            DROP CONSTRAINT dispatch_actual_authority_disabled,
            DROP CONSTRAINT
                dispatch_attempts_scope_id_intent_id_authorization_id_oper_fkey,
            DROP CONSTRAINT
                dispatch_attempts_scope_id_authorization_id_principal_id_fkey,
            ADD COLUMN empirical_decision_id uuid UNIQUE,
            ADD COLUMN admission_xid xid8,
            ADD COLUMN admission_hold_id uuid REFERENCES
                mrml_authority.native_recovery_holds,
            ADD COLUMN evidence_digest text,
            ADD COLUMN original_xid xid8 NOT NULL DEFAULT pg_current_xact_id(),
            ADD COLUMN legacy_authorization_id uuid GENERATED ALWAYS AS (
                CASE WHEN empirical_decision_id IS NULL THEN authorization_id END
            ) STORED,
            ADD CONSTRAINT dispatch_actual_authority_disabled CHECK (
                native_decision_id IS NULL AND (
                    (purpose = 'offline-rehearsal' AND empirical_decision_id IS NULL
                        AND admission_xid IS NULL AND admission_hold_id IS NULL
                        AND evidence_digest IS NULL)
                    OR (purpose = 'connected-synthetic' AND operation = 'OPEN'
                        AND empirical_decision_id IS NOT NULL AND admission_xid IS
                            NOT NULL
                        AND admission_hold_id IS NOT NULL AND evidence_digest IS
                            NOT NULL)
                )
            ),
            ADD CONSTRAINT fk_dispatch_legacy_action FOREIGN KEY
                (scope_id, intent_id, legacy_authorization_id, operation,
                fingerprint) REFERENCES public.execution_approvals
                    (scope_id, intent_id, authorization_id, operation, fingerprint),
            ADD CONSTRAINT fk_dispatch_legacy_principal
                FOREIGN KEY (scope_id, legacy_authorization_id, principal_id)
                REFERENCES mrml_authority.approval_principals
                    (scope_id, authorization_id, principal_id),
            ADD CONSTRAINT fk_dispatch_empirical_decision
                FOREIGN KEY (
                    scope_id, intent_id, claim_id, empirical_decision_id,
                    reservation_id, authorization_id, principal_id,
                    admission_hold_id, admission_xid
                ) REFERENCES mrml_authority.empirical_open_decisions (
                    scope_id, intent_id, claim_id, id, reservation_id,
                    authorization_id, principal_id, hold_id, original_xid
                );
        ALTER TABLE mrml_authority.dispatch_markers ADD COLUMN
            reserved_reads integer NOT NULL DEFAULT 0 CHECK (reserved_reads IN (0, 1));
        CREATE TABLE mrml_authority.empirical_dispatch_outcomes (
            attempt_id uuid PRIMARY KEY REFERENCES mrml_authority.dispatch_markers,
            outcome text NOT NULL CHECK (outcome IN (
                'acknowledged', 'refused', 'timeout', 'lost_response',
                'malformed', 'reference_mismatch', 'unknown'
            )),
            acknowledgement text,
            response_status integer,
            response_sha256 text CHECK (response_sha256 ~ '^[0-9a-f]{64}$'),
            CHECK ((response_status IS NULL) = (response_sha256 IS NULL)),
            recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            CHECK ((outcome = 'acknowledged') = (acknowledgement IS NOT NULL))
        );
        CREATE TABLE mrml_authority.empirical_dispatch_preflights (
            attempt_id uuid PRIMARY KEY REFERENCES mrml_authority.dispatch_markers,
            reads jsonb NOT NULL CHECK (jsonb_typeof(reads) = 'array'),
            recorded_at timestamptz NOT NULL DEFAULT clock_timestamp()
        );
        CREATE TRIGGER immutable_empirical_dispatch_outcome
        BEFORE UPDATE OR DELETE OR TRUNCATE ON
            mrml_authority.empirical_dispatch_outcomes
        FOR EACH STATEMENT EXECUTE FUNCTION public.mrml_execution_immutable();
        CREATE TRIGGER immutable_empirical_dispatch_preflight
        BEFORE UPDATE OR DELETE OR TRUNCATE ON
            mrml_authority.empirical_dispatch_preflights
        FOR EACH STATEMENT EXECUTE FUNCTION public.mrml_execution_immutable();
        REVOKE ALL ON mrml_authority.empirical_dispatch_outcomes,
            mrml_authority.empirical_dispatch_preflights FROM PUBLIC;
    """)
    op.execute("""
        CREATE FUNCTION mrml_acquisition_api.empirical_dispatch_phase(
            binding jsonb, stage text, payload jsonb
        ) RETURNS text LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        DECLARE
            scope uuid := (binding->>'scope')::uuid;
            attempt uuid := (binding->>'attempt')::uuid;
            decision mrml_authority.empirical_open_decisions%ROWTYPE;
            approval mrml_authority.empirical_open_approvals%ROWTYPE;
            evidence mrml_authority.empirical_open_evidence%ROWTYPE;
            fence mrml_authority.dispatch_attempts%ROWTYPE;
            marker mrml_authority.dispatch_markers%ROWTYPE;
            checked timestamptz;
            reference text;
        BEGIN
            PERFORM mrml_authority.require_recovery_transaction(true);
            IF session_user <> 'mrml_admission_service' THEN
                RAISE EXCEPTION 'Protected dispatch service required';
            END IF;
            PERFORM mrml_authority.lock_account(scope);
            SELECT d.* INTO STRICT decision
            FROM mrml_authority.empirical_open_decisions d
            JOIN mrml_authority.native_recovery_holds h ON h.id = d.hold_id
            JOIN mrml_authority.acquisition_service_scope s ON s.scope_id = d.scope_id
            JOIN public.execution_claims c ON c.empirical_decision_id = d.id
            JOIN public.execution_reservations r ON r.empirical_decision_id = d.id
            WHERE d.scope_id = scope AND d.id = (binding->>'decision')::uuid
                AND d.intent_id = (binding->>'intent')::uuid
                AND d.authorization_id = (binding->>'approval')::uuid
                AND d.principal_id = (binding->>'principal')::uuid
                AND d.acquisition_id = (binding->>'acquisition')::uuid
                AND d.attestation_id = (binding->>'attestation')::uuid
                AND d.claim_id = (binding->>'claim')::uuid
                AND d.reservation_id = (binding->>'reservation')::uuid
                AND d.hold_id = (binding->>'hold')::uuid
                AND d.original_xid = (binding->>'admission_xid')::xid8
                AND h.original_xid = d.original_xid AND h.service_name = session_user
                AND pg_xact_status(d.original_xid) = 'committed'
                AND h.request_context = binding->'admission_marker'
                AND h.request_context->'state_device' = binding->'state_device'
                AND h.request_context->'state_inode' = binding->'state_inode'
                AND h.request_context->'version' = '5'::jsonb
                AND mrml_authority.native_hold_state(h.id) = 'pending'
                AND s.service_name = session_user
                AND c.id = d.claim_id AND r.id = d.reservation_id
                AND d.evidence_lane = 'connected-synthetic'
                AND d.purpose = 'BOUNDED_DEMO_LIFECYCLE';
            SELECT a.* INTO STRICT approval
            FROM mrml_authority.empirical_open_approvals a
            JOIN mrml_authority.operator_principals p
                ON (p.scope_id, p.principal_id) = (a.scope_id, a.principal_id)
            JOIN mrml_authority.mini_policy_approvals pol
                ON (pol.scope_id, pol.policy_id, pol.digest, pol.approved_at) =
                    (a.scope_id, a.policy_id, a.policy_digest, a.policy_approved_at)
            JOIN public.execution_accounts account ON account.id = a.scope_id
            WHERE a.authorization_id = decision.authorization_id AND p.active
                AND p.issuer_operator = a.operator AND pol.retired_at IS NULL
                AND a.policy_id = (binding->>'policy')::uuid
                AND a.policy_digest = binding->>'policy_digest'
                AND a.fingerprint = binding->>'fingerprint'
                AND a.wire_digest = binding->>'wire'
                AND account.provider = 'IG' AND account.environment = 'demo'
                AND account.account_id = binding->>'account';
            SELECT * INTO STRICT evidence FROM mrml_authority.empirical_open_evidence e
            WHERE e.id = decision.acquisition_id
                AND e.session_id = (binding->>'session')::uuid
                AND e.digest = binding#>>'{admission_marker,sha256}';
            checked := clock_timestamp();
            IF stage <> 'outcome' AND NOT coalesce(
                decision.decided_at <= checked AND checked < decision.expires_at
                AND decision.expires_at = (binding->>'deadline')::timestamptz
                AND checked < approval.expires_at
                AND NOT EXISTS (SELECT FROM public.broker_gate_transitions g
                    WHERE g.scope_id = scope)
                AND NOT EXISTS (SELECT FROM mrml_authority.native_recovery_holds h
                    WHERE h.scope_id = scope AND h.id <> decision.hold_id
                        AND mrml_authority.native_hold_state(h.id) <> 'cleared'), false)
            THEN
                RAISE EXCEPTION 'Empirical dispatch gate or deadline refused';
            END IF;
            IF stage = 'verify' THEN
                RETURN evidence.canonical;
            END IF;
            reference := approval.canonical::jsonb->>'request_reference';
            IF stage = 'fence' THEN
                INSERT INTO mrml_authority.dispatch_attempts (
                    id, scope_id, intent_id, claim_id, reservation_id, authorization_id,
                    principal_id, policy_id, policy_digest, policy_approved_at, purpose,
                    operation, fingerprint, gate_revision, decided_at, wire_sha256,
                    broker_reference, worker_id, session_id, dispatch_before,
                    empirical_decision_id, admission_xid, admission_hold_id,
                        evidence_digest
                ) VALUES (
                    attempt, scope, decision.intent_id, decision.claim_id,
                    decision.reservation_id, decision.authorization_id,
                    decision.principal_id, approval.policy_id, approval.policy_digest,
                    approval.policy_approved_at, 'connected-synthetic', 'OPEN',
                    approval.fingerprint, decision.gate_revision, decision.decided_at,
                    approval.wire_digest, reference, (binding->>'worker')::uuid,
                    evidence.session_id, decision.expires_at, decision.id,
                    decision.original_xid, decision.hold_id, evidence.digest
                );
                RETURN pg_current_xact_id()::text;
            END IF;
            SELECT * INTO STRICT fence FROM mrml_authority.dispatch_attempts a
            WHERE a.id = attempt AND a.empirical_decision_id = decision.id
                AND a.scope_id = scope AND a.admission_xid = decision.original_xid
                AND a.worker_id = (binding->>'worker')::uuid
                AND a.session_id = evidence.session_id
                AND a.original_xid = (binding->>'fence_xid')::xid8
                AND a.wire_sha256 = approval.wire_digest;
            IF stage = 'mark' THEN
                INSERT INTO mrml_authority.dispatch_markers
                    (attempt_id, scope_id, reserved_reads) VALUES (attempt, scope, 1);
                RETURN pg_current_xact_id()::text;
            END IF;
            SELECT * INTO STRICT marker FROM mrml_authority.dispatch_markers m
            WHERE m.attempt_id = attempt AND m.scope_id = scope
                AND m.original_xid = (binding->>'marker_xid')::xid8;
            IF stage = 'preflight' THEN
                IF NOT coalesce(jsonb_array_length(payload) = marker.reserved_reads
                    AND payload#>>'{0,kind}' = 'preflight'
                    AND payload#>>'{0,session}' = evidence.session_id::text
                    AND payload#>>'{0,account}' = binding->>'account'
                    AND payload#>>'{0,currency}' = 'SEK'
                    AND payload#>'{0,dealing_enabled}' = 'true'::jsonb, false)
                THEN
                    RAISE EXCEPTION 'Empirical preflight binding refused';
                END IF;
                INSERT INTO mrml_authority.empirical_dispatch_preflights
                    (attempt_id, reads) VALUES (attempt, payload);
            ELSIF stage = 'send' AND EXISTS (
                SELECT FROM mrml_authority.empirical_dispatch_preflights f
                WHERE f.attempt_id = attempt
            ) AND NOT EXISTS (
                SELECT FROM mrml_authority.empirical_dispatch_outcomes o
                WHERE o.attempt_id = attempt
            ) THEN
                RETURN evidence.canonical;
            ELSIF stage = 'outcome' THEN
                INSERT INTO mrml_authority.empirical_dispatch_outcomes
                    (attempt_id, outcome, acknowledgement, response_status,
                        response_sha256)
                VALUES (attempt, payload->>'outcome',
                    CASE WHEN payload->>'reference' = reference THEN reference END,
                    (payload->>'status')::integer, payload->>'sha256');
            ELSE
                RAISE EXCEPTION 'Empirical dispatch phase refused';
            END IF;
            RETURN NULL;
        END;
        $$;
        REVOKE ALL ON FUNCTION mrml_acquisition_api.empirical_dispatch_phase(
            jsonb,text,jsonb
        ) FROM PUBLIC;
    """)


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("""
        LOCK TABLE mrml_authority.dispatch_attempts IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (
                SELECT FROM mrml_authority.dispatch_attempts
                WHERE empirical_decision_id IS NOT NULL
            ) THEN
                RAISE EXCEPTION 'Cannot discard protected empirical dispatch history';
            END IF;
        END $$;
        DROP FUNCTION mrml_acquisition_api.empirical_dispatch_phase(jsonb,text,jsonb);
        DROP TABLE mrml_authority.empirical_dispatch_preflights,
            mrml_authority.empirical_dispatch_outcomes;
        ALTER TABLE mrml_authority.dispatch_markers DROP COLUMN reserved_reads;
        ALTER TABLE mrml_authority.dispatch_attempts
            DROP CONSTRAINT dispatch_actual_authority_disabled,
            DROP CONSTRAINT fk_dispatch_legacy_action,
            DROP CONSTRAINT fk_dispatch_legacy_principal,
            DROP CONSTRAINT fk_dispatch_empirical_decision,
            DROP COLUMN legacy_authorization_id,
            DROP COLUMN empirical_decision_id,
            DROP COLUMN admission_xid, DROP COLUMN admission_hold_id,
            DROP COLUMN evidence_digest, DROP COLUMN original_xid,
            ADD CONSTRAINT dispatch_actual_authority_disabled
                CHECK (purpose = 'offline-rehearsal' AND native_decision_id IS NULL),
            ADD FOREIGN KEY (scope_id, intent_id, authorization_id, operation,
                fingerprint)
                REFERENCES public.execution_approvals
                    (scope_id, intent_id, authorization_id, operation, fingerprint),
            ADD FOREIGN KEY (scope_id, authorization_id, principal_id)
                REFERENCES mrml_authority.approval_principals
                    (scope_id, authorization_id, principal_id);
        ALTER TABLE mrml_authority.empirical_open_decisions
            DROP CONSTRAINT uq_empirical_dispatch_decision;
    """)
