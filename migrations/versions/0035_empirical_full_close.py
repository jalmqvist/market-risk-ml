"""Connect the two permanent empirical action slots to the existing ledger."""

from alembic import op

revision = "0035_empirical_full_close"
down_revision = "0034_empirical_open_atomic"

_SCHEMA = """
    ALTER TABLE mrml_authority.empirical_open_reconciliation_results
        ADD CONSTRAINT uq_empirical_close_predecessor
            UNIQUE (scope_id, attempt_id, successor_revision);
    ALTER TABLE mrml_authority.empirical_open_approvals
        DROP CONSTRAINT empirical_open_approvals_scope_id_key,
        ADD operation text NOT NULL DEFAULT 'OPEN',
        ADD predecessor_attempt uuid,
        ADD predecessor_revision integer,
        ADD UNIQUE (scope_id, operation),
        ADD UNIQUE (scope_id, authorization_id, operation),
        ADD UNIQUE (scope_id, authorization_id, predecessor_attempt,
            predecessor_revision),
        ADD FOREIGN KEY (scope_id, predecessor_attempt, predecessor_revision)
            REFERENCES mrml_authority.empirical_open_reconciliation_results
                (scope_id, attempt_id, successor_revision),
        ADD CHECK (
            (operation = 'OPEN' AND predecessor_attempt IS NULL
                AND predecessor_revision IS NULL)
            OR (operation = 'CLOSE' AND predecessor_attempt IS NOT NULL
                AND predecessor_revision IS NOT NULL)
        ),
        ADD CHECK (canonical::jsonb->>'operation' IS NOT DISTINCT FROM operation);
    ALTER TABLE mrml_authority.empirical_open_decisions
        DROP CONSTRAINT empirical_open_decisions_scope_id_key,
        DROP CONSTRAINT empirical_open_decisions_gate_revision_check,
        ADD operation text NOT NULL DEFAULT 'OPEN',
        ADD predecessor_attempt uuid,
        ADD UNIQUE (scope_id, operation),
        ADD UNIQUE (scope_id, id, operation),
        ADD FOREIGN KEY (scope_id, authorization_id, operation)
            REFERENCES mrml_authority.empirical_open_approvals
                (scope_id, authorization_id, operation),
        ADD FOREIGN KEY (scope_id, authorization_id, predecessor_attempt, gate_revision)
            REFERENCES mrml_authority.empirical_open_approvals
                (scope_id, authorization_id, predecessor_attempt, predecessor_revision),
        ADD CHECK (
            (operation = 'OPEN' AND gate_revision = 0 AND predecessor_attempt IS NULL)
            OR (operation = 'CLOSE' AND gate_revision > 0
                AND predecessor_attempt IS NOT NULL)
        );
    ALTER TABLE mrml_authority.dispatch_attempts
        DROP CONSTRAINT dispatch_actual_authority_disabled,
        ADD CONSTRAINT dispatch_actual_authority_disabled CHECK (
            native_decision_id IS NULL AND (
                (purpose = 'offline-rehearsal' AND empirical_decision_id IS NULL
                    AND admission_xid IS NULL AND admission_hold_id IS NULL
                    AND evidence_digest IS NULL)
                OR (purpose = 'connected-synthetic'
                    AND empirical_decision_id IS NOT NULL
                    AND admission_xid IS NOT NULL AND admission_hold_id IS NOT NULL
                    AND evidence_digest IS NOT NULL)
            )
        ),
        ADD CONSTRAINT fk_empirical_attempt_operation
            FOREIGN KEY (scope_id, empirical_decision_id, operation)
            REFERENCES mrml_authority.empirical_open_decisions
                (scope_id, id, operation);
    DROP INDEX mrml_authority.empirical_open_hold_once;
    CREATE UNIQUE INDEX empirical_open_hold_once
        ON mrml_authority.native_recovery_holds (scope_id)
        WHERE request_context->'version' = '5'::jsonb
            AND coalesce(request_context->>'operation', 'OPEN') = 'OPEN';
    CREATE UNIQUE INDEX empirical_close_hold_once
        ON mrml_authority.native_recovery_holds (scope_id)
        WHERE request_context->'version' = '5'::jsonb
            AND request_context->>'operation' = 'CLOSE';
"""

_PREDECESSOR = """
    CREATE FUNCTION mrml_authority.empirical_close_predecessor(wanted_scope uuid)
    RETURNS jsonb LANGUAGE sql SECURITY DEFINER
    SET search_path = pg_catalog, pg_temp SET jit = off AS $$
        SELECT jsonb_build_object(
            'scope', result.scope_id, 'account', account.account_id,
            'attempt', result.attempt_id, 'intent', result.intent_id,
            'decision', result.decision_id, 'claim', result.claim_id,
            'reservation', attempt.reservation_id,
            'hold', result.hold_id, 'transition', result.transition_id,
            'state_device', hold.request_context->'state_device',
            'state_inode', hold.request_context->'state_inode',
            'revision', result.successor_revision, 'source', result.source_sha256,
            'lineage', native.source_sha256, 'result', result.attribution_sha256,
            'recorded_at',
                mrml_authority.empirical_projection_timestamp(result.recorded_at),
            'authorization', attempt.authorization_id, 'deal', result.deal_id,
            'instrument', confirmation.payload->>'instrument',
            'side', confirmation.payload->>'side', 'quantity', result.quantity::text,
            'confirmation', confirmation.payload || jsonb_build_object(
                'quantity', confirmation.payload->>'quantity',
                'level', confirmation.payload->>'level',
                'stop_level', confirmation.payload->>'stop_level',
                'limit_level', confirmation.payload->>'limit_level',
                'provenance', jsonb_build_object(
                    'evidence_id', confirmation.original_id,
                    'scope', jsonb_build_object('provider', 'IG', 'environment', 'demo',
                        'account_id', account.account_id),
                    'observed_at', mrml_authority.empirical_projection_timestamp(
                        confirmation.observed_at),
                    'source', confirmation.source
                )
            )
        )
        FROM mrml_authority.empirical_open_reconciliation_results result
        JOIN mrml_authority.dispatch_attempts attempt ON attempt.id = result.attempt_id
        JOIN mrml_authority.native_recovery_holds hold ON hold.id = result.hold_id
        JOIN mrml_authority.empirical_native_reconciliation_lineage native
            ON native.attempt_id = attempt.id AND native.scope_id = result.scope_id
        JOIN mrml_authority.empirical_native_projection_lineage line
            ON line.attempt_id = attempt.id AND line.projection_role = 'confirmation'
        JOIN public.broker_observations confirmation
            ON confirmation.id = result.confirmation_id
            AND confirmation.id = line.projection_id
            AND confirmation.digest = line.projection_sha256
            AND confirmation.scope_id = result.scope_id
        JOIN public.execution_accounts account ON account.id = result.scope_id
        WHERE result.scope_id = wanted_scope AND attempt.operation = 'OPEN'
            AND result.outcome = 'expected' AND attempt.purpose = 'connected-synthetic'
            AND result.quantity = 0.10 AND result.deal_id ~ '^[A-Za-z0-9]{1,30}$'
            AND account.provider = 'IG' AND account.environment = 'demo'
            AND native.account_id = account.account_id
            AND confirmation.payload->>'instrument' = 'CS.D.EURUSD.CEEM.IP'
            AND confirmation.payload->>'side' IN ('BUY', 'SELL')
            AND mrml_authority.empirical_open_gate_replay(
                result.claim_id, result.transition_id
            ) IS NOT NULL
            AND confirmation.digest = mrml_authority.empirical_observation_digest(
                confirmation.id, confirmation.scope_id, confirmation.intent_id,
                confirmation.original_id, confirmation.kind, confirmation.source,
                confirmation.observed_at, confirmation.started_at,
                confirmation.ended_at,
                confirmation.collection_status, confirmation.target_deal_id,
                confirmation.member_count, confirmation.schema_version,
                confirmation.payload
            )
    $$;

    CREATE FUNCTION mrml_authority.empirical_close_gate(
        wanted_scope uuid, predecessor jsonb, own_hold uuid
    ) RETURNS boolean LANGUAGE sql
    SET search_path = pg_catalog, pg_temp AS $$
        SELECT coalesce(
            predecessor->>'scope' = wanted_scope::text
            AND NOT EXISTS (
                SELECT FROM public.broker_gate_transitions t
                WHERE t.scope_id = wanted_scope AND (
                    t.revision > (predecessor->>'revision')::integer
                    OR t.reason = 'OPERATIONAL_RESTRICTION'
                )
            )
            AND NOT EXISTS (
                SELECT FROM mrml_authority.native_recovery_holds h
                WHERE h.scope_id = wanted_scope
                    AND h.id IS DISTINCT FROM own_hold
                    AND h.id <> (predecessor->>'hold')::uuid
                    AND mrml_authority.native_hold_state(h.id) <> 'cleared'
            )
            AND NOT EXISTS (
                SELECT FROM public.execution_claims c
                WHERE c.scope_id = wanted_scope
                    AND c.id <> (predecessor->>'claim')::uuid
                    AND NOT EXISTS (
                        SELECT FROM mrml_authority.empirical_open_decisions d
                        WHERE d.claim_id = c.id AND d.hold_id = own_hold
                            AND d.operation = 'CLOSE'
                    )
            )
            AND NOT EXISTS (
                SELECT FROM public.execution_reservations r
                WHERE r.scope_id = wanted_scope
                    AND r.id <> (predecessor->>'reservation')::uuid
                    AND NOT EXISTS (
                        SELECT FROM mrml_authority.empirical_open_decisions d
                        WHERE d.reservation_id = r.id AND d.hold_id = own_hold
                            AND d.operation = 'CLOSE'
                    )
            ), false)
    $$;
"""

_AUTHORITY = r"""
    CREATE FUNCTION public.mrml_present_empirical_close(
        target uuid, account text, issuer text
    ) RETURNS TABLE (
        scope_id uuid, authorization_id uuid, principal_id uuid, policy_id uuid,
        policy_digest text, approved_at timestamptz, canonical text,
        fingerprint text, wire_digest text, predecessor jsonb
    ) LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
        SELECT a.id, i.authorization_id::uuid, o.principal_id, p.policy_id,
            p.digest, p.approved_at, rendered.canonical, i.fingerprint,
            mrml_authority.acquisition_digest(rendered.wire), prior.binding
        FROM public.execution_intents i
        JOIN public.execution_accounts a ON a.id = i.scope_id
        JOIN mrml_authority.acquisition_service_scope m ON m.scope_id = a.id
        JOIN mrml_authority.operator_principals o ON o.scope_id = a.id
        JOIN mrml_authority.mini_policy_approvals p ON p.scope_id = a.id
        CROSS JOIN LATERAL (
            SELECT mrml_authority.empirical_close_predecessor(a.id) AS binding
        ) prior
        CROSS JOIN LATERAL (
            SELECT to_json(prior.binding->>'deal')::text AS deal,
                CASE prior.binding->>'side' WHEN 'BUY' THEN '"SELL"'
                    WHEN 'SELL' THEN '"BUY"' END AS direction
        ) terms
        CROSS JOIN LATERAL (
            SELECT concat(
                '{"currency"\:null,"expiry":"-","force_open"\:null,',
                '"guaranteed_stop"\:null,"instrument":"CS.D.EURUSD.CEEM.IP",',
                '"level"\:null,"limit_distance"\:null,"limit_level"\:null,',
                '"operation":"CLOSE","order_type":"MARKET","quantity":"0.1",',
                '"request_reference"\:null,"side":', terms.direction,
                ',"stop_distance"\:null,"stop_level"\:null,"target_deal_id":',
                terms.deal, ',"time_in_force"\:null,"version"\:1}'
            ) AS canonical, concat(
                '["IG","demo",', to_json(a.account_id)::text,
                ',"DELETE","https://demo-api.ig.com/gateway/deal/positions/otc",',
                '[["Accept","application/json"],["Content-Type","application/json"],',
                '["VERSION","1"]],"',
                encode(convert_to(concat(
                    '{"dealId":', terms.deal, ',"direction":', terms.direction,
                    ',"orderType":"MARKET","timeInForce":"FILL_OR_KILL","size"\:0.10}'
                ), 'UTF8'), 'hex'), '"]'
            ) AS wire
        ) rendered
        WHERE session_user = 'mrml_issuer' AND NOT pg_is_in_recovery() AND i.id = target
            AND a.account_id = account AND account ~ '^[A-Za-z0-9_-]+$'
            AND m.service_name = 'mrml_admission_service'
            AND o.active AND o.issuer_operator = issuer
            AND p.profile = 'ig-demo-sek-eurusd-mini-rc1' AND p.retired_at IS NULL
            AND i.operation = 'CLOSE' AND i.quantity = 0.10
            AND i.request::text IS JSON OBJECT WITH UNIQUE KEYS
            AND i.request::jsonb = rendered.canonical::jsonb
            AND i.fingerprint = mrml_authority.acquisition_digest(rendered.canonical)
            AND mrml_authority.empirical_close_gate(a.id, prior.binding, NULL)
            AND NOT EXISTS (
                SELECT FROM mrml_authority.empirical_open_approvals approval
                WHERE approval.scope_id = a.id AND approval.operation = 'CLOSE'
            )
    $$;

    CREATE FUNCTION mrml_acquisition_api.archive_empirical_open_marker(
        target uuid, principal uuid, manifest jsonb, ownership jsonb
    ) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER
    SET search_path = pg_catalog, pg_temp AS $$
    DECLARE scope uuid; prior jsonb;
    BEGIN
        IF session_user <> 'mrml_admission_service' THEN RETURN false; END IF;
        PERFORM mrml_authority.require_recovery_transaction(false);
        SELECT a.scope_id INTO STRICT scope
        FROM mrml_authority.empirical_open_approvals a
        WHERE a.intent_id = target AND a.principal_id = principal
            AND a.operation = 'CLOSE';
        PERFORM mrml_authority.lock_account(scope);
        prior := mrml_authority.empirical_close_predecessor(scope);
        RETURN EXISTS (
            SELECT FROM mrml_authority.empirical_open_approvals close_approval
            JOIN mrml_authority.dispatch_attempts attempt
                ON attempt.id = close_approval.predecessor_attempt
            JOIN mrml_authority.native_recovery_holds hold
                ON hold.id = attempt.admission_hold_id
            WHERE close_approval.intent_id = target
                AND attempt.id::text = prior->>'attempt'
                AND hold.request_context = manifest
                AND manifest->>'sha256' = prior->>'source'
                AND ownership->'admission_marker' = manifest
                AND ownership->>'scope' = scope::text
                AND ownership->>'attempt' = attempt.id::text
                AND ownership->>'decision' = attempt.empirical_decision_id::text
                AND ownership->>'claim' = attempt.claim_id::text
                AND ownership->>'reservation' = attempt.reservation_id::text
                AND ownership->>'approval' = attempt.authorization_id::text
                AND ownership->>'worker' = attempt.worker_id::text
                AND ownership->>'session' = attempt.session_id::text
                AND ownership->>'hold' = hold.id::text
                AND ownership->>'intent' = attempt.intent_id::text
                AND ownership->>'wire' = attempt.wire_sha256
                AND ownership->>'principal' = attempt.principal_id::text
                AND ownership->>'admission_xid' = attempt.admission_xid::text
                AND ownership->'state_device' = manifest->'state_device'
                AND ownership->'state_inode' = manifest->'state_inode'
                AND ownership->'acquisition' = manifest->'acquisition'
                AND ownership->'attestation' = manifest->'attestation'
                AND ownership->>'policy' = attempt.policy_id::text
                AND ownership->>'policy_digest' = attempt.policy_digest
                AND ownership->>'fingerprint' = attempt.fingerprint
                AND ownership->>'account' = prior->>'account'
                AND (ownership->>'deadline')::timestamptz = attempt.dispatch_before
        );
    END;
    $$;
"""

_READ_PREDECESSOR = """
    CREATE FUNCTION mrml_acquisition_api.read_empirical_close_predecessor(
        target uuid, principal uuid
    ) RETURNS jsonb LANGUAGE sql SECURITY DEFINER
    SET search_path = pg_catalog, pg_temp AS $$
        SELECT prior.binding
        FROM mrml_authority.empirical_open_approvals a
        CROSS JOIN LATERAL (
            SELECT mrml_authority.empirical_close_predecessor(a.scope_id) AS binding
        ) prior
        WHERE session_user = 'mrml_admission_service' AND NOT pg_is_in_recovery()
            AND a.intent_id = target AND a.principal_id = principal
            AND a.operation = 'CLOSE'
            AND a.predecessor_attempt::text = prior.binding->>'attempt'
            AND a.predecessor_revision::text = prior.binding->>'revision'
            AND EXISTS (
                SELECT FROM mrml_acquisition_api.read_empirical_open(target, principal)
            )
    $$;
"""

_READ = "mrml_acquisition_api.read_empirical_open(uuid,uuid)"
_HOLD = (
    "mrml_acquisition_api.establish_empirical_hold"
    "(uuid,uuid,uuid,uuid,xid8,integer,jsonb)"
)
_WRITE = "mrml_acquisition_api.write_empirical_open(uuid,text,timestamptz)"
_PHASE = "mrml_acquisition_api.empirical_dispatch_phase(jsonb,text,jsonb)"
_SNAPSHOT = "mrml_acquisition_api.empirical_reconciliation_snapshot(uuid,uuid,text)"
_RESERVE = (
    "mrml_acquisition_api.reserve_empirical_reconciliation_read"
    "(uuid,uuid,text,uuid,text)"
)
_ISSUE = (
    "public.mrml_issue_empirical_open"
    "(uuid,text,text,uuid,uuid,uuid,text,text,timestamptz,timestamptz)"
)
_CLOSE_ISSUE = _ISSUE.replace("empirical_open", "empirical_close")

_OPEN_READ_GATE = """AND NOT EXISTS (
                    SELECT FROM mrml_authority.native_recovery_holds h
                    WHERE h.scope_id = e.scope_id
                        AND mrml_authority.native_hold_state(h.id) <> 'cleared'
                )"""
_OPEN_WRITE_GATE = """AND NOT EXISTS (SELECT FROM mrml_authority.native_recovery_holds x
                    WHERE x.scope_id = h.scope_id AND x.id <> h.id
                    AND mrml_authority.native_hold_state(x.id) <> 'cleared')
                AND NOT EXISTS (SELECT FROM public.execution_claims
                    WHERE scope_id = h.scope_id)
                AND NOT EXISTS (SELECT FROM public.execution_reservations
                    WHERE scope_id = h.scope_id)
                AND NOT EXISTS (SELECT FROM public.broker_gate_transitions
                    WHERE scope_id = h.scope_id)"""
_OPEN_DISPATCH_GATE = """AND NOT EXISTS (SELECT FROM public.broker_gate_transitions g
                    WHERE g.scope_id = scope)
                AND NOT EXISTS (SELECT FROM mrml_authority.native_recovery_holds h
                    WHERE h.scope_id = scope AND h.id <> decision.hold_id
                        AND mrml_authority.native_hold_state(h.id) <> 'cleared')"""

_READ_BUDGET = """
    CREATE TABLE mrml_authority.empirical_close_capture_credits (
        id uuid PRIMARY KEY,
        scope_id uuid NOT NULL REFERENCES public.execution_accounts(id),
        authorization_id uuid NOT NULL REFERENCES
            mrml_authority.empirical_open_approvals(authorization_id),
        reserved_at timestamptz NOT NULL,
        usable_before timestamptz NOT NULL,
        CHECK (usable_before = reserved_at + interval '20 seconds')
    );
    CREATE INDEX empirical_close_capture_credit_window
        ON mrml_authority.empirical_close_capture_credits (scope_id, usable_before);
    CREATE TRIGGER immutable_empirical_close_capture_credit
    BEFORE UPDATE OR DELETE OR TRUNCATE
    ON mrml_authority.empirical_close_capture_credits
    FOR EACH STATEMENT EXECUTE FUNCTION public.mrml_execution_immutable();
    REVOKE ALL ON mrml_authority.empirical_close_capture_credits FROM PUBLIC;

    CREATE FUNCTION mrml_authority.empirical_account_read_count(
        wanted_scope uuid, checked timestamptz
    ) RETURNS bigint LANGUAGE sql
    SET search_path = pg_catalog, pg_temp AS $$
        SELECT
            (SELECT count(*) FROM mrml_authority.empirical_open_evidence e
                JOIN mrml_authority.empirical_open_decisions d
                    ON d.acquisition_id = e.id
                CROSS JOIN LATERAL
                    jsonb_array_elements(e.canonical::jsonb->'physical_reads') r
                WHERE e.scope_id = wanted_scope AND d.operation = 'OPEN'
                    AND r->>'kind' <> 'authentication'
                    AND (r#>>'{timing,started_at}')::timestamptz
                        > checked - interval '60 seconds')
            + (SELECT count(*) FROM mrml_authority.dispatch_attempts a
                JOIN mrml_authority.empirical_dispatch_preflights p
                    ON p.attempt_id = a.id
                WHERE a.scope_id = wanted_scope AND a.operation = 'OPEN'
                    AND p.recorded_at > checked - interval '60 seconds')
            + (SELECT count(*) FROM mrml_authority.empirical_reconciliation_reads r
                LEFT JOIN mrml_authority.empirical_open_reconciliation_results result
                    ON (result.scope_id, result.attempt_id) = (r.scope_id, r.attempt_id)
                WHERE r.scope_id = wanted_scope
                    AND coalesce(result.recorded_at,
                        r.reserved_at + interval '20 seconds')
                        > checked - interval '60 seconds')
            + (SELECT 8 * count(*) FROM mrml_authority.empirical_close_capture_credits c
                WHERE c.scope_id = wanted_scope
                    AND c.usable_before > checked - interval '60 seconds')
    $$;

    CREATE FUNCTION mrml_acquisition_api.reserve_empirical_close_capture(
        target uuid, principal uuid, credit uuid
    ) RETURNS timestamptz LANGUAGE plpgsql SECURITY DEFINER
    SET search_path = pg_catalog, pg_temp AS $$
    DECLARE approval record; checked timestamptz;
    BEGIN
        PERFORM mrml_authority.require_recovery_transaction(true);
        IF session_user <> 'mrml_admission_service' THEN
            RAISE EXCEPTION 'Protected empirical CLOSE acquisition required';
        END IF;
        SELECT scope_id, authorization_id, expires_at INTO STRICT approval
        FROM mrml_acquisition_api.read_empirical_open(target, principal);
        PERFORM mrml_authority.lock_account(approval.scope_id);
        IF mrml_acquisition_api.read_empirical_close_predecessor(target, principal)
            IS NULL THEN
            RAISE EXCEPTION 'Exact empirical CLOSE capture authority unavailable';
        END IF;
        checked := clock_timestamp();
        IF checked >= approval.expires_at THEN
            RAISE EXCEPTION 'Original empirical CLOSE approval expired';
        END IF;
        -- Charge the complete capture and preflight before any synthetic GET.
        IF mrml_authority.empirical_account_read_count(approval.scope_id, checked)
            + 8 > 20 THEN
            RAISE EXCEPTION 'Frozen empirical lifecycle read budget refused';
        END IF;
        INSERT INTO mrml_authority.empirical_close_capture_credits
        VALUES (credit, approval.scope_id, approval.authorization_id,
            checked, checked + interval '20 seconds');
        RETURN checked + interval '20 seconds';
    END;
    $$;
"""


_PATCHES = {
    _READ: [
        (
            _OPEN_READ_GATE,
            f"""AND CASE e.operation WHEN 'OPEN' THEN (
                    true {_OPEN_READ_GATE}
                ) ELSE EXISTS (
                    SELECT FROM
                        mrml_authority.empirical_close_predecessor(e.scope_id) prior
                    WHERE e.predecessor_attempt::text = prior->>'attempt'
                        AND e.predecessor_revision::text = prior->>'revision'
                        AND mrml_authority.empirical_close_gate(e.scope_id, prior, NULL)
                ) END""",
        ),
    ],
    _HOLD: [
        (
            "AND manifest->'version' = '5'::jsonb, false)",
            """AND manifest->'version' = '5'::jsonb
                AND coalesce(manifest->>'operation', 'OPEN') = (
                    SELECT a.operation FROM mrml_authority.empirical_open_approvals a
                    WHERE a.intent_id = target AND a.scope_id = wanted_scope
                ), false)""",
        ),
    ],
    _WRITE: [
        (
            "reservation uuid;",
            "reservation uuid; prior jsonb; revision integer; position jsonb;",
        ),
        (
            "checked := clock_timestamp();",
            """revision := coalesce(a.predecessor_revision, 0);
            IF a.operation = 'CLOSE' THEN
                prior := mrml_authority.empirical_close_predecessor(h.scope_id);
                position := evidence#>'{capture,exposure,positions,0}';
            END IF;
            checked := clock_timestamp();""",
        ),
        (
            "AND evidence#>'{capture,exposure,positions}' = '[]'::jsonb",
            """AND CASE a.operation WHEN 'OPEN' THEN (
                    evidence->>'contract' = 'protected-empirical-open-v1'
                    AND evidence#>'{capture,exposure,positions}' = '[]'::jsonb
                ) ELSE (
                    evidence->>'contract' = 'protected-empirical-close-v1'
                    AND evidence->'predecessor' = prior
                    AND m->'state_device' = prior->'state_device'
                    AND m->'state_inode' = prior->'state_inode'
                    AND EXISTS (
                        SELECT FROM
                            mrml_authority.empirical_close_capture_credits credit
                        WHERE credit.id::text = m->>'read_credit'
                            AND credit.scope_id = a.scope_id
                            AND credit.authorization_id = a.authorization_id
                            AND credit.reserved_at <=
                                (evidence#>>'{capture,acquisition,started_at}')::timestamptz
                            AND checked < credit.usable_before
                    )
                    AND jsonb_array_length(evidence#>'{capture,exposure,positions}') = 1
                    AND position->>'deal_id' = prior->>'deal'
                    AND position->>'epic' = prior->>'instrument'
                    AND position->>'direction' = prior->>'side'
                    AND (position->>'size')::numeric = 0.10
                    AND position->>'deal_reference'
                        = prior#>>'{confirmation,returned_reference}'
                    AND (position->>'open_level')::numeric
                        = (prior#>>'{confirmation,level}')::numeric
                    AND position#>>'{booked_terms,stop_level,status}'
                        = 'available'
                    AND (position#>>'{booked_terms,stop_level,value}')::numeric
                        = (prior#>>'{confirmation,stop_level}')::numeric
                    AND position#>'{booked_terms,controlled_risk}'
                        = jsonb_build_object('status', 'available', 'value', false)
                    AND NOT EXISTS (
                        SELECT FROM unnest(ARRAY['limit_level', 'trailing_step',
                            'trailing_stop_distance']) field
                        WHERE position#>ARRAY['booked_terms',field] IS DISTINCT FROM
                            jsonb_build_object('status', 'missing', 'value', NULL)
                    )
                ) END""",
        ),
        (
            _OPEN_WRITE_GATE,
            f"""AND coalesce(m->>'operation', 'OPEN') = a.operation
                AND CASE a.operation WHEN 'OPEN' THEN (
                    true {_OPEN_WRITE_GATE}
                ) ELSE (
                    a.predecessor_attempt::text = prior->>'attempt'
                    AND revision::text = prior->>'revision'
                    AND mrml_authority.empirical_close_gate(h.scope_id, prior, h.id)
                ) END""",
        ),
        (
            "gate_revision, decided_at, expires_at",
            """gate_revision, decided_at, expires_at, operation, predecessor_attempt""",
        ),
        (
            "claim, reservation, 0, checked, deadline",
            "claim, reservation, revision, checked, deadline, "
            "a.operation, a.predecessor_attempt",
        ),
        (
            "h.scope_id, a.authorization_id, 0, checked",
            "h.scope_id, a.authorization_id, revision, checked",
        ),
        (
            "'DISPATCH_CLAIM', 'EMPIRICAL_SYNTHETIC_OPEN', checked, checked",
            "'DISPATCH_CLAIM', 'EMPIRICAL_SYNTHETIC_' || a.operation, checked, checked",
        ),
        (
            "id, scope_id, intent_id, claimed_at, empirical_decision_id",
            "id, scope_id, intent_id, claimed_at, empirical_decision_id, claim_number",
        ),
        (
            "VALUES (claim, h.scope_id, a.intent_id, checked, decision)",
            """VALUES (claim, h.scope_id, a.intent_id, checked, decision,
                CASE a.operation WHEN 'CLOSE' THEN 2 ELSE 1 END)""",
        ),
    ],
    "public.mrml_require_claim_admission()": [
        (
            "IF current_setting('transaction_isolation') <> 'read committed'",
            """IF session_user = 'mrml_admission_service'
                    AND current_setting('transaction_isolation') = 'read committed'
                    AND operation = 'CLOSE' AND NEW.claim_number = 2
                    AND NEW.empirical_decision_id IS NOT NULL THEN
                    IF EXISTS (
                        SELECT FROM mrml_authority.empirical_open_decisions d
                        WHERE (d.scope_id, d.intent_id, d.claim_id, d.id) =
                            (NEW.scope_id, NEW.intent_id, NEW.id,
                                NEW.empirical_decision_id)
                            AND d.operation = 'CLOSE'
                            AND d.original_xid = pg_current_xact_id()
                    ) THEN
                        RETURN NEW;
                    END IF;
                END IF;
                IF current_setting('transaction_isolation') <> 'read committed'""",
        ),
    ],
    _PHASE: [
        ("reference text;", "reference text; prior jsonb;"),
        (
            "checked := clock_timestamp();",
            """IF decision.operation = 'CLOSE' THEN
                prior := evidence.canonical::jsonb->'predecessor';
            END IF;
            checked := clock_timestamp();""",
        ),
        (
            _OPEN_DISPATCH_GATE,
            f"""AND CASE decision.operation WHEN 'OPEN' THEN (
                    true {_OPEN_DISPATCH_GATE}
                ) ELSE (
                    decision.predecessor_attempt::text = prior->>'attempt'
                    AND decision.gate_revision::text = prior->>'revision'
                    AND EXISTS (
                        SELECT FROM
                            mrml_authority.empirical_open_reconciliation_results r
                        JOIN public.broker_gate_transitions t ON t.id = r.transition_id
                        WHERE r.scope_id = scope
                            AND r.attempt_id = decision.predecessor_attempt
                            AND r.successor_revision = decision.gate_revision
                            AND r.outcome = 'expected'
                            AND r.attribution_sha256 = prior->>'result'
                            AND r.source_sha256 = prior->>'source'
                            AND r.transition_id::text = prior->>'transition'
                            AND r.hold_id::text = prior->>'hold'
                            AND mrml_authority.native_hold_state(r.hold_id)
                                = 'committed'
                            AND t.scope_id = scope
                            AND t.revision = decision.gate_revision
                            AND t.reason = 'OPENING_RESOLVED'
                    )
                    AND mrml_authority.empirical_close_gate(
                        scope, prior, decision.hold_id)
                ) END""",
        ),
        (
            "'connected-synthetic', 'OPEN',",
            "'connected-synthetic', decision.operation,",
        ),
        (
            "CASE WHEN payload->>'reference' = reference THEN reference END",
            """CASE WHEN decision.operation = 'OPEN'
                        AND payload->>'reference' = reference THEN reference
                    WHEN decision.operation = 'CLOSE'
                        AND payload->>'outcome' = 'acknowledged'
                        AND payload->>'reference' ~ '^[A-Za-z0-9_-]{1,30}$'
                        AND payload->>'reference' <> evidence.canonical::jsonb
                            #>>'{predecessor,confirmation,returned_reference}'
                    THEN payload->>'reference' END""",
        ),
    ],
    _RESERVE: [
        (
            "IF earlier >= 20 OR",
            """IF kind = 'confirmation' AND evidence->>'operation' = 'CLOSE'
                AND evidence->>'reference' IS NULL THEN
                RAISE EXCEPTION 'CLOSE acknowledgement reference unavailable';
            END IF;
            IF greatest(
                CASE WHEN evidence->>'operation' = 'CLOSE' THEN 0 ELSE earlier END,
                mrml_authority.empirical_account_read_count(scope, checked)
            ) >= 20 OR""",
        ),
        (
            "count(*) FILTER (WHERE rr.kind = 'confirmation')",
            """count(*) FILTER (WHERE rr.kind = 'confirmation'
                    AND rr.attempt_id = wanted_attempt)""",
        ),
        (
            "max(reserved_at) FILTER (WHERE rr.kind = 'confirmation')",
            """max(reserved_at) FILTER (WHERE rr.kind = 'confirmation'
                    AND rr.attempt_id = wanted_attempt)""",
        ),
    ],
    (
        "mrml_acquisition_api.record_empirical_reconciliation_observation"
        "(uuid,uuid,text,uuid,text)"
    ): [
        (
            "IF value->>'contract' IS DISTINCT FROM 'empirical-open-observation-v1'",
            """IF value->>'contract' IS DISTINCT FROM (CASE historical->>'operation'
                    WHEN 'CLOSE' THEN 'empirical-close-observation-v1'
                    ELSE 'empirical-open-observation-v1' END)
                OR (historical->>'operation' = 'CLOSE'
                    AND historical->>'reference' IS NULL)""",
        ),
    ],
    _SNAPSHOT: [
        (
            "'wire', a.wire_sha256, 'reference', a.broker_reference,",
            """'wire', a.wire_sha256, 'reference', CASE a.operation WHEN 'CLOSE'
                    THEN outcome.acknowledgement ELSE a.broker_reference END,
                'operation', a.operation,""",
        ),
        (
            "AND a.broker_reference = approval.canonical::jsonb->>'request_reference'",
            """AND a.operation = approval.operation
                AND (a.operation = 'CLOSE'
                    OR a.broker_reference =
                        approval.canonical::jsonb->>'request_reference')""",
        ),
    ],
}


def _change(signature: str, changes: list[tuple[str, str]]) -> None:
    replacements = "\n".join(
        f"""IF strpos(definition, $before${before}$before$) = 0 THEN
                RAISE EXCEPTION 'Unexpected protected function definition';
            END IF;
            definition := replace(definition,
                $before${before}$before$, $after${after}$after$);"""
        for before, after in changes
    )
    op.execute(f"""
        DO $migration$
        DECLARE definition text;
        BEGIN
            SELECT pg_get_functiondef('{signature}'::regprocedure)
                INTO STRICT definition;
            {replacements}
            EXECUTE definition;
        END;
        $migration$;
    """)


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute(_SCHEMA)
    op.execute(_PREDECESSOR)
    op.execute(_AUTHORITY)
    op.execute(_READ_PREDECESSOR)
    op.execute(_READ_BUDGET)
    for signature, changes in _PATCHES.items():
        _change(signature, changes)
    _change(
        _ISSUE,
        [
            ("mrml_issue_empirical_open", "mrml_issue_empirical_close"),
            ("mrml_present_empirical_open", "mrml_present_empirical_close"),
            (
                "binding.approved_at <= started",
                """binding.approved_at <= started
                    AND (binding.predecessor->>'recorded_at')::timestamptz
                        <= started""",
            ),
            (
                "Exact empirical OPEN approval refused",
                "Exact empirical CLOSE approval refused",
            ),
            (
                "fingerprint, wire_digest, started_at, issued_at, expires_at",
                """fingerprint, wire_digest, started_at, issued_at, expires_at,
                operation, predecessor_attempt, predecessor_revision""",
            ),
            (
                "binding.fingerprint, expected_wire, started, issued, expiry",
                """binding.fingerprint, expected_wire, started, issued, expiry, 'CLOSE',
                (binding.predecessor->>'attempt')::uuid,
                (binding.predecessor->>'revision')::integer""",
            ),
        ],
    )
    op.execute(f"""
        REVOKE ALL ON FUNCTION
            mrml_authority.empirical_close_predecessor(uuid),
            mrml_authority.empirical_close_gate(uuid,jsonb,uuid),
            public.mrml_present_empirical_close(uuid,text,text),
            {_CLOSE_ISSUE},
            mrml_acquisition_api.read_empirical_close_predecessor(uuid,uuid),
            mrml_acquisition_api.archive_empirical_open_marker(uuid,uuid,jsonb,jsonb),
            mrml_acquisition_api.reserve_empirical_close_capture(uuid,uuid,uuid),
            mrml_authority.empirical_account_read_count(uuid,timestamptz)
        FROM PUBLIC;
    """)


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("""
        LOCK TABLE mrml_authority.empirical_open_approvals,
            mrml_authority.empirical_open_decisions,
            mrml_authority.native_recovery_holds IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (
                SELECT FROM mrml_authority.empirical_open_approvals
                WHERE operation = 'CLOSE'
            ) OR EXISTS (
                SELECT FROM mrml_authority.native_recovery_holds
                WHERE request_context->>'operation' = 'CLOSE'
            ) OR EXISTS (
                SELECT FROM mrml_authority.empirical_close_capture_credits
            ) THEN
                RAISE EXCEPTION 'Cannot discard protected empirical CLOSE history';
            END IF;
        END $$;
    """)
    op.execute(f"DROP FUNCTION {_CLOSE_ISSUE}")
    op.execute("""
        DROP FUNCTION
            mrml_acquisition_api.reserve_empirical_close_capture(uuid,uuid,uuid),
            mrml_acquisition_api.read_empirical_close_predecessor(uuid,uuid),
            mrml_acquisition_api.archive_empirical_open_marker(uuid,uuid,jsonb,jsonb),
            public.mrml_present_empirical_close(uuid,text,text);
    """)
    for signature, changes in reversed(_PATCHES.items()):
        _change(signature, [(after, before) for before, after in reversed(changes)])
    op.execute("""
        DROP TABLE mrml_authority.empirical_close_capture_credits;
        DROP FUNCTION mrml_authority.empirical_account_read_count(uuid,timestamptz),
            mrml_authority.empirical_close_predecessor(uuid),
            mrml_authority.empirical_close_gate(uuid,jsonb,uuid);
        ALTER TABLE mrml_authority.dispatch_attempts
            DROP CONSTRAINT fk_empirical_attempt_operation,
            DROP CONSTRAINT dispatch_actual_authority_disabled,
            ADD CONSTRAINT dispatch_actual_authority_disabled CHECK (
                native_decision_id IS NULL AND (
                    (purpose = 'offline-rehearsal' AND empirical_decision_id IS NULL
                        AND admission_xid IS NULL AND admission_hold_id IS NULL
                        AND evidence_digest IS NULL)
                    OR (purpose = 'connected-synthetic' AND operation = 'OPEN'
                        AND empirical_decision_id IS NOT NULL
                        AND admission_xid IS NOT NULL
                        AND admission_hold_id IS NOT NULL
                        AND evidence_digest IS NOT NULL)
                )
            );
        ALTER TABLE mrml_authority.empirical_open_decisions
            DROP COLUMN predecessor_attempt, DROP COLUMN operation,
            ADD UNIQUE (scope_id), ADD CHECK (gate_revision = 0);
        ALTER TABLE mrml_authority.empirical_open_approvals
            DROP COLUMN predecessor_attempt, DROP COLUMN predecessor_revision,
            DROP COLUMN operation, ADD UNIQUE (scope_id);
        ALTER TABLE mrml_authority.empirical_open_reconciliation_results
            DROP CONSTRAINT uq_empirical_close_predecessor;
        DROP INDEX mrml_authority.empirical_open_hold_once,
            mrml_authority.empirical_close_hold_once;
        CREATE UNIQUE INDEX empirical_open_hold_once
            ON mrml_authority.native_recovery_holds (scope_id)
            WHERE request_context->'version' = '5'::jsonb;
    """)
