"""Bind the real demo transport to the existing empirical lifecycle."""

from alembic import op

revision = "0037_empirical_actual_demo"
down_revision = "0036_empirical_close_terminal"

_ACTUAL = "connected-demo-actual"
_SYNTHETIC = "connected-synthetic"
_LANES = f"('{_SYNTHETIC}', '{_ACTUAL}')"
_API = "mrml_acquisition_api."
_AUTH = "mrml_authority."
_SWITCH = """
    CREATE TABLE mrml_authority.empirical_actual_demo_enabled (
        scope_id uuid PRIMARY KEY REFERENCES public.execution_accounts
    );
    REVOKE ALL ON mrml_authority.empirical_actual_demo_enabled FROM PUBLIC;
    CREATE FUNCTION mrml_authority.lock_empirical_actual_demo_switch()
    RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
    BEGIN
        PERFORM mrml_authority.lock_account(coalesce(NEW.scope_id, OLD.scope_id));
        RETURN coalesce(NEW, OLD);
    END;
    $$;
    REVOKE ALL ON FUNCTION mrml_authority.lock_empirical_actual_demo_switch()
    FROM PUBLIC;
    CREATE TRIGGER lock_empirical_actual_demo_switch
    BEFORE INSERT OR DELETE ON mrml_authority.empirical_actual_demo_enabled
    FOR EACH ROW EXECUTE FUNCTION mrml_authority.lock_empirical_actual_demo_switch();
    CREATE TRIGGER immutable_empirical_actual_demo_switch
    BEFORE UPDATE OR TRUNCATE ON mrml_authority.empirical_actual_demo_enabled
    FOR EACH STATEMENT EXECUTE FUNCTION public.mrml_execution_immutable();
"""

_OPERATOR_STATUS = """
    CREATE FUNCTION mrml_acquisition_api.actual_demo_status(
        wanted_scope uuid, actor uuid, account text, wanted_attempt uuid
    ) RETURNS jsonb
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
        SELECT jsonb_build_object(
            'scope', s.id, 'account', s.account_id, 'principal', o.principal_id,
            'active', EXISTS (
                SELECT FROM mrml_authority.empirical_actual_demo_enabled e
                WHERE e.scope_id = s.id),
            'checked_at', statement_timestamp(),
            'remaining_gets', greatest(0, 20 -
                mrml_authority.empirical_account_read_count(
                    s.id, statement_timestamp())),
            'slots', (SELECT coalesce(jsonb_object_agg(d.operation, true), '{}'::jsonb)
                FROM mrml_authority.empirical_open_decisions d WHERE d.scope_id = s.id),
            'attempts', (SELECT coalesce(jsonb_object_agg(
                a.operation, jsonb_build_object(
                'attempt', a.id, 'intent', a.intent_id,
                'authorization', a.authorization_id,
                'hold', mrml_authority.native_hold_state(a.admission_hold_id),
                'outcome', coalesce(outcome.outcome, 'unrecorded'),
                'final', CASE WHEN c.attempt_id IS NOT NULL THEN 'expected'
                    ELSE r.outcome END,
                'open_deal', CASE WHEN r.outcome = 'expected' THEN r.deal_id END
                )), '{}'::jsonb)
                FROM mrml_authority.dispatch_attempts a
                LEFT JOIN mrml_authority.empirical_dispatch_outcomes outcome
                    ON outcome.attempt_id = a.id
                LEFT JOIN mrml_authority.empirical_open_reconciliation_results r
                    ON r.attempt_id = a.id
                LEFT JOIN mrml_authority.empirical_close_results c
                    ON c.attempt_id = a.id
                WHERE a.scope_id = s.id AND a.principal_id = actor
                    AND a.purpose = 'connected-demo-actual'
                    AND (wanted_attempt IS NULL OR a.id = wanted_attempt)),
            'unresolved_hold', EXISTS (
                SELECT FROM mrml_authority.native_recovery_holds h
                WHERE h.scope_id = s.id
                    AND mrml_authority.native_hold_state(h.id) <> 'cleared'
                    AND NOT (
                        mrml_authority.native_hold_state(h.id) = 'committed'
                        AND (EXISTS (SELECT FROM
                            mrml_authority.empirical_open_reconciliation_results r
                            WHERE r.scope_id = h.scope_id AND r.hold_id = h.id)
                        OR EXISTS (SELECT FROM mrml_authority.empirical_close_results r
                            WHERE r.scope_id = h.scope_id AND r.hold_id = h.id))
                    )
            ))
        FROM public.execution_accounts s
        JOIN mrml_authority.acquisition_service_scope m ON m.scope_id = s.id
        JOIN mrml_authority.operator_principals o ON o.scope_id = s.id
        WHERE NOT pg_is_in_recovery() AND s.id = wanted_scope AND s.account_id = account
            AND s.provider = 'IG' AND s.environment = 'demo'
            AND m.service_name = 'mrml_admission_service' AND o.principal_id = actor
            AND o.active AND (
                (session_user = 'mrml_admission_service' AND wanted_attempt IS NULL)
                OR (session_user = 'mrml_reconciliation_service'
                    AND wanted_attempt IS NOT NULL)
            )
    $$;
    REVOKE ALL ON FUNCTION mrml_acquisition_api.actual_demo_status(uuid,uuid,text,uuid)
        FROM PUBLIC;
"""


_SCHEMA = f"""
    ALTER TABLE mrml_authority.empirical_open_approvals
        ALTER COLUMN evidence_lane DROP EXPRESSION,
        ALTER COLUMN evidence_lane SET DEFAULT '{_SYNTHETIC}',
        ADD CONSTRAINT ck_empirical_approval_lane CHECK (evidence_lane IN {_LANES}),
        ADD CONSTRAINT uq_empirical_approval_lane
            UNIQUE (authorization_id, evidence_lane);
    ALTER TABLE mrml_authority.empirical_open_evidence
        ADD COLUMN evidence_lane text NOT NULL DEFAULT '{_SYNTHETIC}',
        ADD CONSTRAINT uq_empirical_acquisition_lane UNIQUE (id, evidence_lane),
        ADD CONSTRAINT fk_empirical_acquisition_lane
            FOREIGN KEY (authorization_id, evidence_lane)
            REFERENCES mrml_authority.empirical_open_approvals
                (authorization_id, evidence_lane);
    ALTER TABLE mrml_authority.empirical_open_decisions
        ALTER COLUMN evidence_lane DROP EXPRESSION,
        ALTER COLUMN evidence_lane SET DEFAULT '{_SYNTHETIC}',
        ADD CONSTRAINT uq_empirical_decision_lane UNIQUE (id, evidence_lane),
        ADD CONSTRAINT fk_empirical_decision_lane
            FOREIGN KEY (acquisition_id, evidence_lane)
            REFERENCES mrml_authority.empirical_open_evidence (id, evidence_lane);
    ALTER TABLE mrml_authority.dispatch_attempts
        DROP CONSTRAINT dispatch_actual_authority_disabled,
        ADD CONSTRAINT dispatch_actual_authority_disabled CHECK (
            native_decision_id IS NULL AND (
                (purpose = 'offline-rehearsal' AND empirical_decision_id IS NULL
                    AND admission_xid IS NULL AND admission_hold_id IS NULL
                    AND evidence_digest IS NULL)
                OR (purpose IN {_LANES} AND empirical_decision_id IS NOT NULL
                    AND admission_xid IS NOT NULL AND admission_hold_id IS NOT NULL
                    AND evidence_digest IS NOT NULL)
            )
        ),
        ADD CONSTRAINT fk_empirical_attempt_lane
            FOREIGN KEY (empirical_decision_id, purpose)
            REFERENCES mrml_authority.empirical_open_decisions (id, evidence_lane),
        ADD CONSTRAINT uq_empirical_attempt_lane UNIQUE (id, purpose);
    ALTER TABLE mrml_authority.empirical_open_approvals
        ADD CONSTRAINT fk_empirical_predecessor_lane
            FOREIGN KEY (predecessor_attempt, evidence_lane)
            REFERENCES mrml_authority.dispatch_attempts (id, purpose);
"""

_PRESENT_CLOSE = "public.mrml_present_empirical_close(uuid,text,text)"
_OPEN_WIRE = "'connected-synthetic'"
_PRIOR = "prior.binding, NULL)"
_PRIOR_LANE = "coalesce(prior.binding->>'lane', 'connected-synthetic')"
_ACTIVE = """
    EXISTS (
        SELECT FROM mrml_authority.empirical_actual_demo_enabled enabled
        WHERE enabled.scope_id = {scope}
    )"""
_APPROVALS = """
    CREATE FUNCTION mrml_acquisition_api.empirical_dispatch_lane(
        target uuid, actor uuid
    )
    RETURNS text LANGUAGE sql SECURITY DEFINER
    SET search_path = pg_catalog, pg_temp AS $$
        SELECT a.evidence_lane
        FROM mrml_acquisition_api.read_empirical_open(target, actor) readable
        JOIN mrml_authority.empirical_open_approvals a
            ON a.authorization_id = readable.authorization_id
        WHERE session_user = 'mrml_admission_service'
    $$;
    REVOKE ALL ON FUNCTION mrml_acquisition_api.empirical_dispatch_lane(uuid,uuid)
        FROM PUBLIC;
"""

_PATCHES = {
    _API + "read_empirical_open(uuid,uuid)": [
        (
            "AND o.active AND o.issuer_operator = e.operator",
            f"""AND (e.evidence_lane = '{_SYNTHETIC}'
                    OR {_ACTIVE.format(scope="e.scope_id")})
                AND o.active AND o.issuer_operator = e.operator""",
        ),
        (
            "AND e.predecessor_revision::text = prior->>'revision'",
            f"""AND e.predecessor_revision::text = prior->>'revision'
                        AND e.evidence_lane =
                            coalesce(prior->>'lane', '{_SYNTHETIC}')""",
        ),
    ],
    _AUTH + "empirical_close_predecessor(uuid)": [
        (
            "AND result.outcome = 'expected' "
            "AND attempt.purpose = 'connected-synthetic'",
            f"AND result.outcome = 'expected' AND attempt.purpose IN {_LANES}",
        ),
        (
            "'source', confirmation.source\n"
            "                )\n            )\n        )",
            f"""'source', confirmation.source
                )
            )
        ) || CASE WHEN attempt.purpose = '{_ACTUAL}'
            THEN jsonb_build_object('lane', attempt.purpose) ELSE '{{}}'::jsonb END""",
        ),
    ],
    _PRESENT_CLOSE: [
        (_PRIOR, f"{_PRIOR} AND {_PRIOR_LANE} = '{_SYNTHETIC}'"),
    ],
    _API + "archive_empirical_open_marker(uuid,uuid,jsonb,jsonb)": [
        (
            "AND attempt.id::text = prior->>'attempt'",
            "AND close_approval.evidence_lane = attempt.purpose\n"
            "                AND attempt.id::text = prior->>'attempt'",
        ),
    ],
    _API + "reserve_empirical_close_capture(uuid,uuid,uuid)": [
        (
            "IF mrml_acquisition_api.read_empirical_close_predecessor"
            "(target, principal)\n"
            "            IS NULL THEN",
            """IF NOT EXISTS (
            SELECT FROM mrml_authority.empirical_open_approvals a
            WHERE a.authorization_id = approval.authorization_id
                AND mrml_acquisition_api.empirical_dispatch_lane(target, principal)
                    = a.evidence_lane
                AND (a.evidence_lane = 'connected-demo-actual' OR a.operation = 'CLOSE')
        ) THEN""",
        ),
    ],
    _AUTH + "empirical_account_read_count(uuid,timestamptz)": [
        (
            "WHERE e.scope_id = wanted_scope AND d.operation = 'OPEN'",
            "WHERE e.scope_id = wanted_scope AND d.operation = 'OPEN'\n"
            "                    AND d.evidence_lane = 'connected-synthetic'",
        ),
        (
            "WHERE a.scope_id = wanted_scope AND a.operation = 'OPEN'",
            "WHERE a.scope_id = wanted_scope AND a.operation = 'OPEN'\n"
            "                    AND a.purpose = 'connected-synthetic'",
        ),
    ],
    _API + "write_empirical_open(uuid,text,timestamptz)": [
        (
            "AND evidence->>'lane' = a.evidence_lane",
            f"""AND evidence->>'lane' = a.evidence_lane
                AND (a.evidence_lane = '{_SYNTHETIC}' OR (
                    {_ACTIVE.format(scope="a.scope_id")}
                    AND EXISTS (
                        SELECT FROM
                            mrml_authority.empirical_close_capture_credits credit
                        WHERE credit.id::text = m->>'read_credit'
                            AND credit.scope_id = a.scope_id
                            AND credit.authorization_id = a.authorization_id
                            AND credit.reserved_at <=
                                (evidence#>>'{{capture,acquisition,started_at}}')::timestamptz
                            AND deadline <= credit.usable_before
                    )
                ))
                AND coalesce(m->>'lane', '{_SYNTHETIC}') = a.evidence_lane""",
        ),
        (
            "AND evidence->'predecessor' = prior",
            f"""AND evidence->'predecessor' = prior
                    AND a.evidence_lane = coalesce(prior->>'lane', '{_SYNTHETIC}')""",
        ),
        (
            "attestation_id, hold_id, original_xid, canonical, digest\n",
            "attestation_id, hold_id, original_xid, canonical, digest, evidence_lane\n",
        ),
        (
            "mrml_authority.acquisition_digest(document)\n            );",
            "mrml_authority.acquisition_digest(document), "
            "a.evidence_lane\n            );",
        ),
        (
            "gate_revision, decided_at, expires_at, operation, predecessor_attempt",
            "gate_revision, decided_at, expires_at, operation, predecessor_attempt,\n"
            "                evidence_lane",
        ),
        (
            "a.operation, a.predecessor_attempt\n            );",
            "a.operation, a.predecessor_attempt, a.evidence_lane\n            );",
        ),
        (
            "'EMPIRICAL_SYNTHETIC_' || a.operation",
            f"""CASE a.evidence_lane WHEN '{_ACTUAL}' THEN 'EMPIRICAL_DEMO_ACTUAL_'
                    ELSE 'EMPIRICAL_SYNTHETIC_' END || a.operation""",
        ),
    ],
    _API + "empirical_dispatch_phase(jsonb,text,jsonb)": [
        (
            "AND d.evidence_lane = 'connected-synthetic'",
            f"""AND d.evidence_lane = coalesce(binding->>'lane', '{_SYNTHETIC}')
                AND d.evidence_lane =
                    coalesce(h.request_context->>'lane', '{_SYNTHETIC}')""",
        ),
        (
            "AND a.policy_id = (binding->>'policy')::uuid",
            "AND a.evidence_lane = decision.evidence_lane\n"
            "                AND a.policy_id = (binding->>'policy')::uuid",
        ),
        (
            "AND checked < approval.expires_at",
            f"""AND checked < approval.expires_at
                AND (decision.evidence_lane = '{_SYNTHETIC}'
                    OR {_ACTIVE.format(scope="decision.scope_id")})""",
        ),
        (
            "'connected-synthetic', decision.operation,",
            "decision.evidence_lane, decision.operation,",
        ),
    ],
    _API + "empirical_native_successor_predicate(uuid,uuid,text)": [
        (
            "OR opening->>'lane' IS DISTINCT FROM 'connected-synthetic'",
            f"OR opening->>'lane' IS DISTINCT FROM "
            f"coalesce(source->>'lane', '{_SYNTHETIC}')",
        ),
    ],
    _API + "finalize_empirical_open(uuid,uuid,text)": [
        (
            "AND a.purpose = 'connected-synthetic'\n"
            "                AND d.evidence_lane = 'connected-synthetic'",
            f"AND a.purpose IN {_LANES} AND a.purpose = d.evidence_lane",
        ),
        *[
            (
                f"'{_SYNTHETIC}-{suffix}'",
                f"(coalesce(source->>'lane', '{_SYNTHETIC}') || '-{suffix}')",
            )
            for suffix in ("dispatch", "confirmation", "positions", "working-orders")
        ],
    ],
    (
        _AUTH + "project_empirical_close_observation"
        "(uuid,uuid,uuid,text,jsonb,uuid,text,jsonb)"
    ): [
        (
            "label := 'connected-synthetic-close-' || role;",
            """SELECT a.purpose || '-close-' || role INTO STRICT label
        FROM mrml_authority.dispatch_attempts a WHERE a.id = attempt;""",
        ),
    ],
    _AUTH + "empirical_close_evidence(jsonb,text)": [
        (
            "AND document->'predecessor' = prior",
            f"""AND document->'predecessor' = prior
            AND document->>'lane' = coalesce(source->>'lane', '{_SYNTHETIC}')
            AND document->>'lane' = coalesce(prior->>'lane', '{_SYNTHETIC}')""",
        ),
    ],
}

for _reader in (
    _API + "empirical_reconciliation_snapshot(uuid,uuid,text)",
    _API + "read_empirical_reconciliation_source(uuid,uuid,text)",
    _AUTH + "empirical_close_source(uuid,uuid,text)",
):
    _PATCHES[_reader] = [
        (
            "AND a.purpose = 'connected-synthetic'\n"
            "                AND d.evidence_lane = 'connected-synthetic'",
            f"""AND a.purpose IN {_LANES} AND a.purpose = d.evidence_lane
                AND d.evidence_lane = approval.evidence_lane""",
        ),
        (
            ")\n            FROM mrml_authority.dispatch_attempts a",
            f""") || CASE WHEN a.purpose = '{_ACTUAL}'
                THEN jsonb_build_object('lane', a.purpose) ELSE '{{}}'::jsonb END
            FROM mrml_authority.dispatch_attempts a""",
        ),
    ]


def _change(signature: str, changes: list[tuple[str, str]]) -> None:
    substitutions = "\n".join(
        f"""IF strpos(definition, $before${before}$before$) = 0 THEN
                RAISE EXCEPTION 'Unexpected protected definition for {signature}';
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
            {substitutions}
            EXECUTE definition;
        END;
        $migration$;
    """)


_ISSUE_ARGS = "(uuid,text,text,uuid,uuid,uuid,text,text,timestamptz,timestamptz)"


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute(_SCHEMA)
    op.execute(_SWITCH)
    op.execute(_OPERATOR_STATUS)
    op.execute(_APPROVALS)
    for signature, changes in _PATCHES.items():
        _change(signature, changes)
    for action in ("open", "close"):
        present = f"mrml_present_empirical_{action}"
        issue = f"mrml_issue_empirical_{action}"
        signature = f"public.{present}(uuid,text,text)"
        changes = [(f"public.{present}(", f"public.{present}_actual(")]
        if action == "close":
            changes.append(
                (f"{_PRIOR_LANE} = '{_SYNTHETIC}'", f"{_PRIOR_LANE} = '{_ACTUAL}'")
            )
        _change(signature, changes)
        _change(
            f"public.{issue}{_ISSUE_ARGS}",
            [
                (f"public.{issue}(", f"public.{issue}_actual("),
                (f"public.{present}(", f"public.{present}_actual("),
                (
                    "fingerprint, wire_digest, started_at, issued_at, expires_at",
                    "fingerprint, wire_digest, started_at, issued_at, expires_at,\n"
                    "                evidence_lane",
                ),
                (
                    "binding.fingerprint, expected_wire, started, issued, expiry",
                    "binding.fingerprint, expected_wire, started, issued, expiry, "
                    f"'{_ACTUAL}'",
                ),
            ],
        )
        op.execute(f"""
            REVOKE ALL ON FUNCTION public.{present}_actual(uuid,text,text),
                public.{issue}_actual{_ISSUE_ARGS} FROM PUBLIC;
        """)


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("""
        LOCK TABLE mrml_authority.empirical_open_approvals,
            mrml_authority.empirical_actual_demo_enabled IN ACCESS EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (
                SELECT FROM mrml_authority.empirical_open_approvals
                WHERE evidence_lane = 'connected-demo-actual'
            ) OR EXISTS (SELECT FROM mrml_authority.empirical_actual_demo_enabled) THEN
                RAISE EXCEPTION 'Cannot remove actual demo authority or history';
            END IF;
        END $$;
    """)
    op.execute(
        "DROP FUNCTION mrml_acquisition_api.actual_demo_status(uuid,uuid,text,uuid)"
    )
    for action in ("close", "open"):
        op.execute(f"""
            DROP FUNCTION public.mrml_issue_empirical_{action}_actual{_ISSUE_ARGS},
                public.mrml_present_empirical_{action}_actual(uuid,text,text);
        """)
    for signature, changes in reversed(_PATCHES.items()):
        _change(signature, [(after, before) for before, after in reversed(changes)])
    op.execute(f"""
        DROP FUNCTION mrml_acquisition_api.empirical_dispatch_lane(uuid,uuid);
        DROP TABLE mrml_authority.empirical_actual_demo_enabled;
        DROP FUNCTION mrml_authority.lock_empirical_actual_demo_switch();
        ALTER TABLE mrml_authority.empirical_open_approvals
            DROP CONSTRAINT fk_empirical_predecessor_lane;
        ALTER TABLE mrml_authority.dispatch_attempts
            DROP CONSTRAINT uq_empirical_attempt_lane,
            DROP CONSTRAINT fk_empirical_attempt_lane,
            DROP CONSTRAINT dispatch_actual_authority_disabled,
            ADD CONSTRAINT dispatch_actual_authority_disabled CHECK (
                native_decision_id IS NULL AND (
                    (purpose = 'offline-rehearsal' AND empirical_decision_id IS NULL
                        AND admission_xid IS NULL AND admission_hold_id IS NULL
                        AND evidence_digest IS NULL)
                    OR (purpose = '{_SYNTHETIC}' AND empirical_decision_id IS NOT NULL
                        AND admission_xid IS NOT NULL AND admission_hold_id IS NOT NULL
                        AND evidence_digest IS NOT NULL)
                )
            );
        ALTER TABLE mrml_authority.empirical_open_decisions
            DROP CONSTRAINT fk_empirical_decision_lane,
            DROP CONSTRAINT uq_empirical_decision_lane;
        ALTER TABLE mrml_authority.empirical_open_evidence DROP COLUMN evidence_lane;
        ALTER TABLE mrml_authority.empirical_open_approvals
            DROP CONSTRAINT ck_empirical_approval_lane,
            DROP CONSTRAINT uq_empirical_approval_lane;
    """)
    for table in ("empirical_open_approvals", "empirical_open_decisions"):
        op.execute(f"""
            ALTER TABLE mrml_authority.{table} DROP COLUMN evidence_lane,
                ADD COLUMN evidence_lane text
                    GENERATED ALWAYS AS ('{_SYNTHETIC}') STORED;
        """)
