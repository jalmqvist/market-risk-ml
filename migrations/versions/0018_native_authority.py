"""Delegate parked native admission through a narrowly scoped service API."""

from alembic import context, op

revision = "0018_native_authority"
down_revision = "0017_native_admission"
branch_labels = None
depends_on = None

_API = (
    "native_open_inputs(uuid, uuid)",
    "write_native_open(uuid, uuid, uuid, uuid, uuid, uuid, text, uuid, uuid, "
    "timestamptz, timestamptz, timestamptz, text)",
    "read_native_open(uuid, uuid, uuid, uuid, uuid, uuid, uuid, uuid, uuid, text)",
)

_RESERVATION = """
    CREATE OR REPLACE FUNCTION mrml_authority.prepare_native_reservation()
    RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
    BEGIN
        PERFORM mrml_authority.lock_account(NEW.scope_id);
        IF NEW.gate_revision IS DISTINCT FROM (
            SELECT coalesce(max(revision), 0) FROM public.broker_gate_transitions
            WHERE scope_id = NEW.scope_id
        ) THEN
            RAISE EXCEPTION 'Native reservation gate revision changed';
        END IF;
        {stamp}
        RETURN NEW;
    END;
    $$;
"""


_DECISION_WINDOW = """
    CREATE OR REPLACE FUNCTION mrml_authority.native_decision_commit_window()
    RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
    BEGIN
        IF NOT ({earliest} <= clock_timestamp()
            AND clock_timestamp() < NEW.expires_at) THEN
            RAISE EXCEPTION 'Native admission commit deadline reached';
        END IF;
        RETURN NEW;
    END;
    $$;
"""


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("""
        ALTER TABLE mrml_authority.native_open_decisions
            ADD COLUMN guarded_write_at timestamptz,
            ADD CONSTRAINT ck_native_guarded_write_at CHECK (
                guarded_write_at IS NULL OR (
                    isfinite(guarded_write_at)
                    AND risk_evaluated_at <= guarded_write_at
                    AND guarded_write_at < expires_at
                )
            )
    """)
    op.execute(
        _DECISION_WINDOW.format(
            earliest="coalesce(NEW.guarded_write_at, NEW.decided_at)"
        )
    )
    op.execute(
        _RESERVATION.format(
            stamp="""
        -- The protected function derives the original decision anchor from the
        -- same-transaction native record. Only its definer may supply it.
        IF session_user <> 'mrml_admission_service'
            OR current_user <> 'mrml_admission_owner' THEN
            NEW.decided_at := clock_timestamp();
        END IF;
    """
        )
    )
    op.execute("""
        CREATE FUNCTION mrml_acquisition_api.native_open_inputs(
            target uuid, principal uuid
        ) RETURNS text LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        DECLARE
            scope uuid;
            checked timestamptz;
            result jsonb;
        BEGIN
            SELECT a.id INTO STRICT scope
            FROM mrml_authority.acquisition_service_scope m
            JOIN public.execution_accounts a ON a.id = m.scope_id
            JOIN public.execution_intents i ON (i.scope_id, i.id) = (a.id, target)
            WHERE session_user = 'mrml_admission_service'
                AND m.service_name = session_user
                AND a.provider = 'IG' AND a.environment = 'demo';
            PERFORM mrml_authority.lock_account(scope);

            -- These statements use fresh READ COMMITTED snapshots after the wait.
            PERFORM * FROM mrml_acquisition_api.resolve_native_intent(
                target, principal
            );
            checked := clock_timestamp();
            SELECT jsonb_build_object(
                'scope', scope, 'account', s.account_id, 'checked', checked,
                'intent', to_jsonb(i), 'approval', to_jsonb(a),
                'policy', d.id, 'digest', d.digest, 'canonical', d.canonical,
                'positions', to_jsonb(pos), 'orders', to_jsonb(ord),
                'revision', 0,
                'exposure_deadline', least(pos.started_at, ord.started_at)
                    + interval '30 seconds'
            ) INTO result
            FROM public.execution_intents i
            JOIN public.execution_accounts s ON s.id = i.scope_id
            JOIN public.execution_approvals a
                ON (a.scope_id, a.intent_id, a.authorization_id::text)
                    = (i.scope_id, i.id, i.authorization_id)
            JOIN mrml_authority.approval_mini_policies b
                ON (b.scope_id, b.authorization_id, b.issued_at, b.expires_at)
                    = (a.scope_id, a.authorization_id, a.issued_at, a.expires_at)
            JOIN mrml_authority.approval_principals ap
                ON (ap.scope_id, ap.authorization_id, ap.principal_id)
                    = (b.scope_id, b.authorization_id, b.principal_id)
            JOIN mrml_authority.operator_principals o
                ON (o.scope_id, o.principal_id) = (b.scope_id, b.principal_id)
            JOIN mrml_authority.mini_policy_approvals p
                ON (p.scope_id, p.policy_id, p.digest, p.approved_at)
                    = (b.scope_id, b.policy_id, b.digest, b.policy_approved_at)
            JOIN mrml_authority.mini_policy_definitions d ON d.id = p.policy_id
            LEFT JOIN LATERAL (
                SELECT * FROM public.broker_observations x
                WHERE x.scope_id = scope AND x.kind = 'POSITIONS'
                ORDER BY x.observed_at DESC, x.recorded_at DESC, x.id DESC LIMIT 1
            ) pos ON true
            LEFT JOIN LATERAL (
                SELECT * FROM public.broker_observations x
                WHERE x.scope_id = scope AND x.kind = 'WORKING_ORDERS'
                ORDER BY x.observed_at DESC, x.recorded_at DESC, x.id DESC LIMIT 1
            ) ord ON true
            WHERE i.id = target AND i.scope_id = scope AND a.account_id = s.account_id
                AND a.operation = 'OPEN' AND a.confirmation = 'CONFIRMED'
                AND a.canonical_request::jsonb = i.request::jsonb
                AND a.fingerprint = i.fingerprint
                AND a.fingerprint =
                    mrml_authority.acquisition_digest(a.canonical_request)
                AND i.created_at <= a.issued_at AND a.issued_at <= checked
                AND checked < a.expires_at
                AND b.principal_id = principal AND o.active
                AND o.issuer_operator = a.operator AND p.retired_at IS NULL
                AND d.profile = 'ig-demo-sek-eurusd-mini-open-v2'
                AND d.encoding = 'mini-diagnostic-policy-v1'
                AND d.assessment_contract = 'mini-diagnostic-risk-v1'
                AND d.published_at <= p.approved_at
                AND p.approved_at <= b.confirmation_started_at
                AND b.confirmation_started_at <= a.issued_at
                AND (SELECT count(*) FROM mrml_authority.mini_policy_approvals active
                    WHERE active.scope_id = scope AND active.profile = d.profile
                        AND active.retired_at IS NULL) = 1;

            IF result IS NULL THEN
                RAISE EXCEPTION 'Exact applicable policy and principal refused';
            END IF;
            IF EXISTS (SELECT FROM public.execution_claims WHERE scope_id = scope)
                OR EXISTS (SELECT FROM public.broker_gate_transitions
                    WHERE scope_id = scope) THEN
                RAISE EXCEPTION 'Existing account claim or gate blocker';
            END IF;
            IF EXISTS (SELECT FROM public.execution_reservations
                WHERE scope_id = scope) THEN
                RAISE EXCEPTION 'Existing account reservation';
            END IF;
            RETURN result::text;
        END;
        $$;

        CREATE FUNCTION mrml_acquisition_api.write_native_open(
            target uuid, principal uuid, wanted_scope uuid, capture_id uuid,
            decision uuid, claim uuid, capture_digest text, positions uuid, orders uuid,
            evaluated timestamptz, deadline timestamptz, monotonic_deadline timestamptz,
            risk_context text
        ) RETURNS TABLE (
            attested timestamptz, recorded timestamptz, checked_at timestamptz
        )
        LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        DECLARE
            facts jsonb;
            capture mrml_authority.native_evidence%ROWTYPE;
            pos public.broker_observations%ROWTYPE;
            ord public.broker_observations%ROWTYPE;
            approval jsonb;
            locked_at timestamptz;
            decided timestamptz;
            guarded_at timestamptz;
            written_at timestamptz;
        BEGIN
            -- The write can be called without a previous read. Re-resolve and
            -- lock through the same narrow boundary before checking any write facts.
            facts := mrml_acquisition_api.native_open_inputs(target, principal)::jsonb;
            IF (facts->>'scope')::uuid IS DISTINCT FROM wanted_scope THEN
                RAISE EXCEPTION 'Native admission scope mismatch';
            END IF;
            SELECT * INTO STRICT capture FROM mrml_authority.native_evidence n
            WHERE (n.scope_id, n.intent_id, n.id, n.operator_id)
                = (wanted_scope, target, capture_id, principal)
                AND n.service_name = session_user
                AND n.recording_transaction = pg_current_xact_id()
                AND n.evidence_sha256 = capture_digest
                AND n.policy_sha256 = facts->>'digest'
                AND n.intent_sha256 = facts#>>'{approval,fingerprint}'
                AND n.canonical_evidence::jsonb#>>'{canonical_intent}'
                    = facts#>>'{approval,canonical_request}';

            SELECT * INTO STRICT pos FROM public.broker_observations
                WHERE id = positions AND id = (facts#>>'{positions,id}')::uuid;
            SELECT * INTO STRICT ord FROM public.broker_observations
                WHERE id = orders AND id = (facts#>>'{orders,id}')::uuid;
            locked_at := clock_timestamp();
            approval := facts->'approval';
            IF NOT coalesce(
                pos.collection_status = 'COMPLETE'
                AND ord.collection_status = 'COMPLETE'
                AND pos.target_deal_id IS NULL AND ord.target_deal_id IS NULL
                AND pos.started_at IS NOT NULL AND ord.started_at IS NOT NULL
                AND pos.member_count = 0 AND ord.member_count = 0
                AND pos.payload = '[]'::jsonb AND ord.payload = '[]'::jsonb
                -- The interval constraint already supplies start <= end <= observed
                -- for each row with a non-null start. Check the combined interval
                -- and independently require both observations to remain fresh.
                AND greatest(pos.observed_at, ord.observed_at)
                    BETWEEN least(pos.started_at, ord.started_at)
                        AND (least(pos.started_at, ord.started_at)
                            + interval '10 seconds')
                AND greatest(pos.observed_at, ord.observed_at) <= locked_at
                AND locked_at < pos.started_at + interval '30 seconds'
                AND locked_at < ord.started_at + interval '30 seconds'
                AND capture.canonical_evidence::jsonb#>'{capture,positions}'
                    = jsonb_build_object('status', 'available', 'value', '[]'::jsonb)
                AND capture.canonical_evidence::jsonb#>'{capture,working_orders}'
                    = jsonb_build_object('status', 'available', 'value', '[]'::jsonb)
                AND capture.canonical_evidence::jsonb#>'{capture,dealing_enabled}'
                    = jsonb_build_object('status', 'available', 'value', true)
                AND (approval->>'issued_at')::timestamptz <= capture.recorded_at
                AND capture.recorded_at <= evaluated AND evaluated <= locked_at
                AND (facts->>'checked')::timestamptz <= locked_at
                AND locked_at < deadline
                AND deadline <= least(
                    (facts->>'exposure_deadline')::timestamptz,
                    (approval->>'expires_at')::timestamptz, capture.record_before,
                    monotonic_deadline
                ) AND isfinite(monotonic_deadline), false
            ) THEN
                RAISE EXCEPTION 'Native authority exposure or deadline refused';
            END IF;

            -- The canonical record's DB timestamp is the decision anchor.
            -- It precedes the post-record risk evaluation and remains immutable.
            INSERT INTO public.execution_reservations (
                id, scope_id, authorization_id, gate_revision, decided_at,
                native_decision_id
            ) VALUES (decision, wanted_scope, (approval->>'authorization_id')::uuid,
                0, capture.recorded_at, decision)
            RETURNING decided_at INTO decided;
            INSERT INTO public.execution_evidence (
                id, scope_id, intent_id, deduplication_key, kind, reason,
                observed_at, recorded_at
            ) VALUES (claim, wanted_scope, target, 'operational:' || claim::text,
                'DISPATCH_CLAIM', 'NATIVE_ATOMIC_OPEN', decided, decided);
            INSERT INTO public.execution_claims (
                id, scope_id, intent_id, claimed_at, native_decision_id
            ) VALUES (claim, wanted_scope, target, decided, decision);
            guarded_at := clock_timestamp();
            IF NOT locked_at <= guarded_at OR guarded_at >= deadline THEN
                RAISE EXCEPTION 'Native write clock or deadline refused';
            END IF;
            INSERT INTO mrml_authority.native_open_decisions (
                id, scope_id, intent_id, authorization_id, principal_id, policy_id,
                policy_digest, fingerprint, native_id, native_digest,
                native_recorded_at,
                native_record_before, claim_id, reservation_id, gate_revision,
                approval_issued_at, approval_expires_at, positions_id, positions_digest,
                orders_id, orders_digest, decided_at, expires_at, exposure_valid_until,
                monotonic_valid_until, risk_evaluated_at, risk_context, guarded_write_at
            ) VALUES (
                decision, wanted_scope, target, (approval->>'authorization_id')::uuid,
                principal, (facts->>'policy')::uuid, facts->>'digest',
                approval->>'fingerprint', capture_id, capture_digest,
                capture.recorded_at, capture.record_before, claim, decision, 0,
                (approval->>'issued_at')::timestamptz,
                (approval->>'expires_at')::timestamptz, pos.id, pos.digest,
                ord.id, ord.digest, decided, deadline,
                (facts->>'exposure_deadline')::timestamptz, monotonic_deadline,
                evaluated, risk_context, guarded_at
            );
            SET CONSTRAINTS public.fk_claim_native_decision,
                public.fk_reservation_native_decision,
                mrml_authority.fk_native_decision_claim IMMEDIATE;
            written_at := clock_timestamp();
            IF NOT guarded_at <= written_at OR written_at >= deadline THEN
                RAISE EXCEPTION 'Native write clock or deadline refused';
            END IF;
            RETURN QUERY SELECT capture.attested_at, capture.recorded_at, written_at;
        END;
        $$;

        CREATE FUNCTION mrml_authority.refuse_runtime_native_claim_event()
        RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            IF session_user = 'mrml_runtime' AND (
                NEW.reason = 'NATIVE_ATOMIC_OPEN'
                OR NEW.deduplication_key LIKE 'operational:%'
            ) THEN
                RAISE EXCEPTION 'Protected claim event provenance required'
                    USING ERRCODE = '42501';
            END IF;
            RETURN NEW;
        END;
        $$;
        CREATE TRIGGER protect_native_claim_event BEFORE INSERT
        ON public.execution_evidence
        FOR EACH ROW
        EXECUTE FUNCTION mrml_authority.refuse_runtime_native_claim_event();
        REVOKE ALL ON FUNCTION mrml_authority.refuse_runtime_native_claim_event()
            FROM PUBLIC;
    """)
    op.execute("""
        CREATE FUNCTION mrml_acquisition_api.read_native_open(
            p_decision uuid, p_scope uuid, p_intent uuid, p_principal uuid,
            p_claim uuid, p_attestation uuid, p_acquisition uuid, p_request uuid,
            p_session uuid, p_sha256 text
        ) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp SET timezone = 'UTC' AS $$

        SELECT jsonb_build_array(
            to_jsonb(d), to_jsonb(n), to_jsonb(r), to_jsonb(j), to_jsonb(e),
            to_jsonb(a), to_jsonb(b), to_jsonb(i), to_jsonb(p), to_jsonb(o),
            to_jsonb(s), to_jsonb(u) - 'active', to_jsonb(ap), to_jsonb(pd),
            to_jsonb(pa) - 'retired_at' - 'retired_by'
        )::text
        FROM mrml_authority.native_open_decisions d
        JOIN mrml_authority.native_evidence n ON n.id = d.native_id
        JOIN public.execution_reservations r ON r.id = d.reservation_id
        JOIN public.execution_claims j ON j.id = d.claim_id
        JOIN public.execution_evidence e ON e.id = j.id
        JOIN public.execution_approvals a ON a.authorization_id = d.authorization_id
        JOIN mrml_authority.approval_principals b
            ON b.authorization_id = d.authorization_id
        JOIN mrml_authority.operator_principals u
            ON u.scope_id = d.scope_id AND u.principal_id = b.principal_id
        JOIN public.execution_intents i ON i.id = d.intent_id
        JOIN public.broker_observations p ON p.id = d.positions_id
        JOIN public.broker_observations o ON o.id = d.orders_id
        JOIN public.execution_accounts s ON s.id = d.scope_id
        JOIN mrml_authority.approval_mini_policies ap
            ON ap.authorization_id = d.authorization_id
        JOIN mrml_authority.mini_policy_definitions pd ON pd.id = d.policy_id
        JOIN mrml_authority.mini_policy_approvals pa ON pa.policy_id = pd.id
        JOIN mrml_authority.acquisition_service_scope m ON m.scope_id = d.scope_id
        WHERE session_user = 'mrml_admission_service' AND m.service_name = session_user
            AND NOT pg_is_in_recovery()
            AND d.id = p_decision AND d.scope_id = p_scope AND d.intent_id = p_intent
            AND d.principal_id = p_principal AND j.id = p_claim AND n.id = p_attestation
            AND n.acquisition_id = p_acquisition AND n.request_id = p_request
            AND n.session_id = p_session AND n.evidence_sha256 = p_sha256
        $$;
    """)
    for signature in _API:
        op.execute(
            f"REVOKE ALL ON FUNCTION mrml_acquisition_api.{signature} FROM PUBLIC"
        )


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    if context.is_offline_mode():
        raise RuntimeError(
            "Protected authority downgrade requires an online history check"
        )
    op.execute("""
        LOCK TABLE mrml_authority.native_open_decisions IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (SELECT FROM mrml_authority.native_open_decisions) THEN
                RAISE EXCEPTION 'Cannot downgrade with native authority history';
            END IF;
        END $$;
        DROP TRIGGER protect_native_claim_event ON public.execution_evidence;
        DROP FUNCTION mrml_authority.refuse_runtime_native_claim_event();
    """)
    for signature in reversed(_API):
        op.execute(f"DROP FUNCTION mrml_acquisition_api.{signature}")
    op.execute(_RESERVATION.format(stamp="NEW.decided_at := clock_timestamp();"))
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'mrml_admission_owner') THEN
                REVOKE UPDATE (id) ON public.execution_accounts
                    FROM mrml_admission_owner;
                REVOKE EXECUTE ON FUNCTION mrml_authority.lock_account(uuid)
                    FROM mrml_admission_owner;
                REVOKE SELECT ON public.execution_accounts, public.execution_intents,
                    public.execution_approvals, public.execution_claims,
                    public.execution_evidence, public.broker_observations,
                    public.execution_reservations, mrml_authority.approval_principals,
                    mrml_authority.operator_principals,
                    mrml_authority.approval_mini_policies,
                    mrml_authority.mini_policy_definitions,
                    mrml_authority.mini_policy_approvals,
                    mrml_authority.native_evidence, mrml_authority.native_open_decisions
                    FROM mrml_admission_owner;
                REVOKE SELECT (scope_id, revision, reason)
                    ON public.broker_gate_transitions
                    FROM mrml_admission_owner;
                REVOKE INSERT (id, scope_id, authorization_id, gate_revision,
                    decided_at, native_decision_id) ON public.execution_reservations
                    FROM mrml_admission_owner;
                REVOKE INSERT (id, scope_id, intent_id, deduplication_key, kind, reason,
                    observed_at, recorded_at) ON public.execution_evidence
                    FROM mrml_admission_owner;
                REVOKE INSERT (id, scope_id, intent_id, claimed_at, native_decision_id)
                    ON public.execution_claims FROM mrml_admission_owner;
                REVOKE INSERT (id, scope_id, intent_id, authorization_id, principal_id,
                    policy_id, policy_digest, fingerprint, native_id, native_digest,
                    native_recorded_at, native_record_before, claim_id, reservation_id,
                    gate_revision, approval_issued_at, approval_expires_at,
                    positions_id, positions_digest, orders_id, orders_digest,
                    decided_at, expires_at,
                    exposure_valid_until, monotonic_valid_until, risk_evaluated_at,
                    risk_context, guarded_write_at)
                    ON mrml_authority.native_open_decisions
                    FROM mrml_admission_owner;
                GRANT SELECT (id, provider, environment, account_id)
                    ON public.execution_accounts TO mrml_admission_owner;
                GRANT SELECT (id, scope_id, request, operation, fingerprint,
                    request_reference, quantity, level, stop_level, stop_distance,
                    limit_level, limit_distance) ON public.execution_intents
                    TO mrml_admission_owner;
                GRANT SELECT (scope_id, principal_id, active)
                    ON mrml_authority.operator_principals TO mrml_admission_owner;
            END IF;
        END $$;
    """)
    op.execute(_DECISION_WINDOW.format(earliest="NEW.decided_at"))
    op.execute("""
        ALTER TABLE mrml_authority.native_open_decisions
            DROP COLUMN guarded_write_at
    """)
