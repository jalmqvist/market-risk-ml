"""Bind immediate identity to login entitlement and resolve a proven unsent OPEN."""

from alembic import op

revision = "0039_empirical_pretransport"
down_revision = "0038_empirical_unused_approval"

_PHASE = "mrml_acquisition_api.empirical_dispatch_phase(jsonb,text,jsonb)"
_STATUS = "mrml_acquisition_api.actual_demo_status(uuid,uuid,text,uuid)"
_LOGIN = "AND payload#>'{0,dealing_enabled}' = 'true'::jsonb"
_REFUSAL = """THEN
                RAISE EXCEPTION 'Empirical hold requires protected reconciliation';"""
_PATCHES = (
    (
        "mrml_authority.require_empirical_hold_resolution()",
        _REFUSAL,
        """AND NOT EXISTS (
                SELECT FROM mrml_authority.empirical_non_execution n
                JOIN mrml_authority.dispatch_attempts a ON a.id = n.attempt_id
                WHERE n.hold_id = NEW.hold_id AND a.admission_hold_id = n.hold_id
                    AND a.evidence_digest = n.source_digest
                    AND session_user = 'mrml_reconciliation_service'
                    AND NEW.original_xact_status = 'committed'
                    AND NEW.primary_snapshot_sha256 = n.source_digest
                    AND NEW.marker_snapshot_sha256 = n.source_digest
            ) """
        + _REFUSAL,
    ),
    (
        _PHASE,
        _LOGIN,
        _LOGIN
        + """
                    AND payload#>>'{0,entitlement_source}' = 'login_v2'
                    AND payload#>>'{0,identity_source}' = 'session_v1'
                    AND evidence.canonical::jsonb#>'{capture,session,dealing_enabled}'
                        = 'true'::jsonb
                    AND evidence.canonical::jsonb
                        #>'{capture,session,dealing_enabled_malformed}' = 'false'::jsonb
                    AND evidence.canonical::jsonb#>>'{capture,session,generation}'
                        = evidence.session_id::text
                    AND evidence.canonical::jsonb#>>'{capture,exposure,account,status}'
                        = 'ENABLED'
                    AND evidence.canonical::jsonb
                        #>>'{capture,exposure,account,account_type}' = 'CFD'""",
    ),
    (
        _STATUS,
        "'hold', mrml_authority.native_hold_state(a.admission_hold_id),",
        """'hold', mrml_authority.native_hold_state(a.admission_hold_id),
                'preflight_committed', EXISTS (SELECT FROM
                    mrml_authority.empirical_dispatch_preflights f
                    WHERE f.attempt_id = a.id),""",
    ),
    (
        _STATUS,
        "ELSE r.outcome END",
        """WHEN EXISTS (SELECT FROM mrml_authority.empirical_non_execution n
                        WHERE n.attempt_id = a.id AND n.hold_id = a.admission_hold_id)
                    THEN 'pre_transport_non_execution' ELSE r.outcome END""",
    ),
    (
        _STATUS,
        "OR EXISTS (SELECT FROM mrml_authority.empirical_close_results r",
        """OR EXISTS (SELECT FROM mrml_authority.empirical_non_execution n
                            WHERE n.hold_id = h.id)
                    OR EXISTS (SELECT FROM mrml_authority.empirical_close_results r""",
    ),
)


def _patch(*, undo: bool) -> None:
    for name, old, new in _PATCHES:
        if undo:
            old, new = new, old
        op.execute(f"""
            DO $patch$
            DECLARE body text := pg_get_functiondef('{name}'::regprocedure);
            BEGIN
                IF array_length(string_to_array(body, $old${old}$old$), 1) <> 2 THEN
                    RAISE EXCEPTION 'Unexpected empirical definition';
                END IF;
                EXECUTE replace(body, $old${old}$old$, $new${new}$new$);
            END;
            $patch$;
        """)


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("""
        CREATE TABLE mrml_authority.empirical_non_execution (
            attempt_id uuid PRIMARY KEY REFERENCES mrml_authority.dispatch_markers,
            hold_id uuid UNIQUE NOT NULL
                REFERENCES mrml_authority.native_recovery_holds,
            source_digest text NOT NULL,
            marker_xid xid8 NOT NULL,
            principal_id uuid NOT NULL,
            recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            actor name NOT NULL DEFAULT session_user
                CHECK (actor = 'mrml_reconciliation_service')
        );
        REVOKE ALL ON mrml_authority.empirical_non_execution FROM PUBLIC;
        CREATE TRIGGER immutable_empirical_non_execution
            BEFORE UPDATE OR DELETE OR TRUNCATE
            ON mrml_authority.empirical_non_execution
            FOR EACH STATEMENT EXECUTE FUNCTION public.mrml_execution_immutable();

        CREATE FUNCTION mrml_acquisition_api.finalize_empirical_non_execution(
            target uuid, principal uuid, wanted_scope uuid, account text
        ) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        DECLARE proof record; checked timestamptz;
        BEGIN
            IF session_user <> 'mrml_reconciliation_service'
                OR wanted_scope IS NULL THEN
                RAISE EXCEPTION 'Restricted recovery required';
            END IF;
            PERFORM mrml_authority.require_recovery_transaction(true);
            -- Dispatch takes this same lock before checking pending hold state
            -- in every phase. Read a fresh snapshot after any in-flight writer.
            PERFORM mrml_authority.lock_account(wanted_scope);
            checked := clock_timestamp();
            SELECT h.id AS hold, e.digest, m.original_xid AS marker_xid
            INTO STRICT proof
            FROM mrml_authority.dispatch_attempts a
            JOIN public.execution_accounts s ON s.id = a.scope_id
            JOIN mrml_authority.operator_principals p
                ON (p.scope_id,p.principal_id) = (s.id,a.principal_id)
            JOIN mrml_authority.acquisition_service_scope svc ON svc.scope_id = s.id
            JOIN mrml_authority.empirical_open_decisions d
                ON (d.scope_id,d.id,d.original_xid,d.intent_id,d.authorization_id,
                    d.principal_id,d.hold_id,d.claim_id,d.reservation_id,d.gate_revision,
                    d.decided_at,d.expires_at,d.operation,d.evidence_lane) =
                   (s.id,a.empirical_decision_id,a.admission_xid,a.intent_id,
                    a.authorization_id,a.principal_id,a.admission_hold_id,a.claim_id,
                    a.reservation_id,a.gate_revision,a.decided_at,a.dispatch_before,
                    a.operation,a.purpose)
            JOIN public.execution_claims c
                ON (c.id,c.empirical_decision_id) = (a.claim_id,d.id)
            JOIN public.execution_reservations r
                ON (r.id,r.empirical_decision_id) = (a.reservation_id,d.id)
            JOIN mrml_authority.empirical_open_approvals b
                ON (b.authorization_id,b.scope_id,b.intent_id,b.principal_id,
                    b.policy_id,b.policy_digest,b.policy_approved_at,b.fingerprint,
                    b.wire_digest,b.operation,b.evidence_lane) =
                   (a.authorization_id,s.id,a.intent_id,a.principal_id,a.policy_id,
                    a.policy_digest,a.policy_approved_at,a.fingerprint,a.wire_sha256,
                    a.operation,a.purpose)
            JOIN mrml_authority.empirical_open_evidence e
                ON (e.id,e.session_id,e.digest,e.original_xid,e.attestation_id,
                    e.hold_id,e.authorization_id,e.evidence_lane) =
                   (d.acquisition_id,a.session_id,a.evidence_digest,a.admission_xid,
                    d.attestation_id,d.hold_id,b.authorization_id,a.purpose)
            JOIN mrml_authority.native_recovery_holds h
                ON (h.scope_id,h.id,h.original_xid) = (s.id,d.hold_id,d.original_xid)
            JOIN mrml_authority.dispatch_markers m
                ON (m.scope_id,m.attempt_id) = (s.id,a.id)
            WHERE a.id = target AND s.id = wanted_scope AND s.account_id = account
                AND s.provider = 'IG' AND s.environment = 'demo'
                AND a.principal_id = principal AND p.active
                AND svc.service_name = 'mrml_admission_service'
                AND h.service_name = svc.service_name
                AND a.operation = 'OPEN' AND a.purpose = 'connected-demo-actual'
                AND a.gate_revision = 0 AND m.reserved_reads = 1
                AND a.broker_reference = b.canonical::jsonb->>'request_reference'
                AND h.request_context = (e.canonical::jsonb->'manifest')
                    || jsonb_build_object('sha256',e.digest)
                AND h.request_context->'version' = '5'::jsonb
                AND h.request_context->>'lane' = a.purpose
                AND h.request_context->>'decision' = d.id::text
                AND h.request_context->>'claim' = c.id::text
                AND h.request_context->>'reservation' = r.id::text
                AND e.digest = mrml_authority.acquisition_digest(e.canonical)
                AND b.issued_at <= d.decided_at AND d.decided_at <= a.recorded_at
                AND a.recorded_at <= m.recorded_at AND m.recorded_at <= checked
                AND d.expires_at <= b.expires_at AND d.expires_at <= checked
                AND pg_xact_status(a.admission_xid) = 'committed'
                AND pg_xact_status(a.original_xid) = 'committed'
                AND pg_xact_status(m.original_xid) = 'committed'
                AND NOT EXISTS (SELECT FROM mrml_authority.empirical_actual_demo_enabled
                    WHERE scope_id = s.id)
                AND NOT EXISTS (SELECT FROM mrml_authority.empirical_dispatch_preflights
                    WHERE attempt_id = a.id)
                AND NOT EXISTS (SELECT FROM mrml_authority.empirical_dispatch_outcomes
                    WHERE attempt_id = a.id)
                -- Every observation has a non-null FK to a read reservation.
                AND NOT EXISTS (SELECT FROM
                    mrml_authority.empirical_reconciliation_reads
                    WHERE scope_id = s.id)
                AND NOT EXISTS (SELECT FROM
                    mrml_authority.empirical_open_reconciliation_results
                    WHERE scope_id = s.id)
                AND NOT EXISTS (SELECT FROM public.broker_gate_transitions
                    WHERE scope_id = s.id)
                AND NOT EXISTS (SELECT FROM mrml_authority.native_recovery_holds other
                    WHERE other.scope_id = s.id AND other.id <> h.id
                    AND mrml_authority.native_hold_state(other.id) <> 'cleared');

            IF EXISTS (SELECT FROM mrml_authority.empirical_non_execution n
                WHERE n.attempt_id = target AND n.hold_id = proof.hold
                AND n.source_digest = proof.digest AND n.marker_xid = proof.marker_xid
                AND n.principal_id = principal) THEN
                RETURN mrml_authority.native_hold_state(proof.hold) = 'committed';
            END IF;
            IF mrml_authority.native_hold_state(proof.hold) IS DISTINCT FROM 'pending'
                THEN RAISE EXCEPTION 'Pending original hold required';
            END IF;
            INSERT INTO mrml_authority.empirical_non_execution
                (attempt_id, hold_id, source_digest, marker_xid, principal_id)
            VALUES (target, proof.hold, proof.digest, proof.marker_xid, principal);
            INSERT INTO mrml_authority.native_recovery_events
                (hold_id, revision, state, original_xact_status,
                    primary_snapshot_sha256, marker_snapshot_sha256)
            VALUES (proof.hold, 1, 'committed', 'committed',
                    proof.digest, proof.digest);
            RETURN true;
        END;
        $$;
        REVOKE ALL ON FUNCTION mrml_acquisition_api.finalize_empirical_non_execution(
            uuid,uuid,uuid,text) FROM PUBLIC;
    """)
    _patch(undo=False)


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("""
        LOCK TABLE mrml_authority.empirical_non_execution IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (SELECT FROM mrml_authority.empirical_non_execution) THEN
                RAISE EXCEPTION 'Preserve terminal non-execution evidence';
            END IF;
        END $$;
    """)
    _patch(undo=True)
    op.execute("""
        DROP FUNCTION mrml_acquisition_api.finalize_empirical_non_execution(
            uuid,uuid,uuid,text);
        DROP TABLE mrml_authority.empirical_non_execution;
    """)
