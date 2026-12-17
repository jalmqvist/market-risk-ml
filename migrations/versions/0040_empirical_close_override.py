"""Recognize the inactive successor in the immutable policy catalog."""

from alembic import op

revision = "0040_empirical_close_override"
down_revision = "0039_empirical_pretransport"

_TABLE = "mrml_authority.mini_policy_definitions"
_CONSTRAINT = "mini_policy_definitions_reviewed_contract"
_ORIGINAL = "e51321b71a560724414884791164b24e05f1fe95e3cdd7f3d3a8913649ef53b5"
_SUCCESSOR = "22f5e2ccd65f11b352e0691c225afe5cd9ae630337abe8e86fc47b5472ca502c"

_PREDICATE = "mrml_acquisition_api.empirical_native_successor_predicate(uuid,uuid,text)"
_OLD_POLICY_CHECK = f"""opening->'action'->>'policy_sha256' IS DISTINCT FROM
                    '{_ORIGINAL}'"""
_POLICY_MATCH = f"""coalesce(
                    source->>'policy_digest' IN ('{_ORIGINAL}', '{_SUCCESSOR}')
                    AND opening->'action'->>'policy_sha256' = source->>'policy_digest'
                    AND opening->>'policy_id' = source->>'policy'
                    AND opening->'action'->>'authorization' = source->>'authorization'
                    AND mrml_authority.acquisition_digest(opening->>'policy_canonical')
                        = source->>'policy_digest'
                    AND CASE WHEN pg_input_is_valid(
                        opening->>'policy_approved_at', 'timestamp with time zone'
                    ) AND pg_input_is_valid(
                        source->>'policy_approved_at', 'timestamp with time zone'
                    ) THEN (opening->>'policy_approved_at')::timestamptz =
                        (source->>'policy_approved_at')::timestamptz
                    ELSE false END, false)"""
_NEW_POLICY_CHECK = "NOT " + _POLICY_MATCH


def _patch_policy_predicate(*, upgrade: bool) -> None:
    before, after = (
        (_OLD_POLICY_CHECK, _NEW_POLICY_CHECK)
        if upgrade
        else (_NEW_POLICY_CHECK, _OLD_POLICY_CHECK)
    )
    connection = op.get_bind()
    definition: str = connection.exec_driver_sql(
        "SELECT pg_get_functiondef(%s::regprocedure)", (_PREDICATE,)
    ).scalar_one()
    if definition.count(before) != 1:
        raise RuntimeError("Unexpected native successor policy definition")
    connection.exec_driver_sql(definition.replace(before, after))


_NATIVE_WIRE = """concat(
                '["IG","demo",', to_json(a.account_id)::text,
                ',"DELETE","https://demo-api.ig.com/gateway/deal/positions/otc",',
                '[["Accept","application/json"],["Content-Type","application/json"],',
                '["VERSION","1"]],"',
                encode(convert_to(concat(
                    '{"dealId":', terms.deal, ',"direction":', terms.direction,
                    ',"orderType":"MARKET","timeInForce":"FILL_OR_KILL","size":0.10}'
                ), 'UTF8'), 'hex'), '"]'
            )"""
_VERSIONED_WIRE = """CASE WHEN prior.binding IS NOT NULL THEN (
                SELECT w.wire FROM mrml_authority.empirical_close_wire(
                    p.digest, a.account_id, prior.binding->>'deal',
                    CASE prior.binding->>'side' WHEN 'BUY' THEN 'SELL'
                        WHEN 'SELL' THEN 'BUY' END
                ) w
            ) END"""
_PRESENT_POLICY = (
    "AND p.profile = 'ig-demo-sek-eurusd-mini-rc1' AND p.retired_at IS NULL"
)
_PRESENT_CONTINUITY = (
    _PRESENT_POLICY
    + """
            AND EXISTS (
                SELECT FROM mrml_authority.dispatch_attempts opening
                JOIN mrml_authority.empirical_open_approvals approval
                    ON (approval.scope_id, approval.intent_id,
                        approval.authorization_id, approval.principal_id,
                        approval.policy_id, approval.policy_digest,
                        approval.policy_approved_at, approval.fingerprint,
                        approval.wire_digest, approval.operation) =
                       (opening.scope_id, opening.intent_id, opening.authorization_id,
                        opening.principal_id, opening.policy_id, opening.policy_digest,
                        opening.policy_approved_at, opening.fingerprint,
                        opening.wire_sha256, opening.operation)
                WHERE opening.id::text = prior.binding->>'attempt'
                    AND opening.scope_id = a.id AND opening.operation = 'OPEN'
                    AND (opening.policy_id, opening.policy_digest,
                         opening.policy_approved_at) =
                        (p.policy_id, p.digest, p.approved_at)
                    AND opening.policy_digest IN (
                        'e51321b71a560724414884791164b24e05f1fe95e3cdd7f3d3a8913649ef53b5',
                        '22f5e2ccd65f11b352e0691c225afe5cd9ae630337abe8e86fc47b5472ca502c'
                    )
            )"""
)


def _opening_policy_match(
    attempt: str, scope: str, policy: str, digest: str, approved: str
) -> str:
    return f"""EXISTS (
                SELECT FROM mrml_authority.dispatch_attempts opening
                JOIN mrml_authority.empirical_open_approvals approval
                    ON (approval.scope_id, approval.intent_id,
                        approval.authorization_id, approval.principal_id,
                        approval.policy_id, approval.policy_digest,
                        approval.policy_approved_at, approval.fingerprint,
                        approval.wire_digest, approval.operation) =
                       (opening.scope_id, opening.intent_id, opening.authorization_id,
                        opening.principal_id, opening.policy_id, opening.policy_digest,
                        opening.policy_approved_at, opening.fingerprint,
                        opening.wire_sha256, opening.operation)
                WHERE opening.id::text = {attempt}
                    AND opening.scope_id::text = {scope}
                    AND opening.operation = 'OPEN'
                    AND opening.policy_id::text = {policy}
                    AND opening.policy_digest = {digest}
                    AND opening.policy_approved_at = {approved}
                    AND opening.policy_digest IN ('{_ORIGINAL}', '{_SUCCESSOR}')
            )"""


_READ_OLD = "AND a.predecessor_attempt::text = prior.binding->>'attempt'"
_READ_NEW = (
    _READ_OLD
    + "\n            AND "
    + _opening_policy_match(
        "prior.binding->>'attempt'",
        "a.scope_id::text",
        "a.policy_id::text",
        "a.policy_digest",
        "a.policy_approved_at",
    )
)
_REPLAY_OLD = "AND document->'predecessor' = prior"
_REPLAY_NEW = (
    _REPLAY_OLD
    + """
            AND document->>'policy_id' = source->>'policy'
            AND document#>>'{action,policy_sha256}' = source->>'policy_digest'
            AND document#>>'{action,authorization}' = source->>'authorization'
            AND mrml_authority.acquisition_digest(document->>'policy_canonical') =
                source->>'policy_digest'
            AND (document->>'policy_approved_at')::timestamptz =
                (source->>'policy_approved_at')::timestamptz"""
    + "\n            AND "
    + _opening_policy_match(
        "prior->>'attempt'",
        "source->>'scope'",
        "source->>'policy'",
        "source->>'policy_digest'",
        "(source->>'policy_approved_at')::timestamptz",
    )
)
_ADMISSION_OLD = "AND evidence->'predecessor' = prior"
_ADMISSION_NEW = (
    _ADMISSION_OLD
    + "\n                    AND "
    + _opening_policy_match(
        "prior->>'attempt'",
        "a.scope_id::text",
        "a.policy_id::text",
        "a.policy_digest",
        "a.policy_approved_at",
    )
)


def _patch_close_continuity(*, upgrade: bool) -> None:
    connection = op.get_bind()
    for signature, old, new in (
        (
            "mrml_acquisition_api.read_empirical_close_predecessor(uuid,uuid)",
            _READ_OLD,
            _READ_NEW,
        ),
        (
            "mrml_authority.empirical_close_evidence(jsonb,text)",
            _REPLAY_OLD,
            _REPLAY_NEW,
        ),
        (
            "mrml_acquisition_api.write_empirical_open(uuid,text,timestamptz)",
            _ADMISSION_OLD,
            _ADMISSION_NEW,
        ),
    ):
        before, after = (old, new) if upgrade else (new, old)
        definition: str = connection.exec_driver_sql(
            "SELECT pg_get_functiondef(%s::regprocedure)", (signature,)
        ).scalar_one()
        if definition.count(before) != 1:
            raise RuntimeError(f"Unexpected CLOSE continuity definition: {signature}")
        connection.exec_driver_sql(definition.replace(before, after).replace("%", "%%"))


_ISSUANCE_OLD = "OR NOT coalesce(binding.approved_at <= started"
_ISSUANCE_NEW = (
    f"OR binding.policy_digest IS DISTINCT FROM '{_SUCCESSOR}'\n                "
    + _ISSUANCE_OLD
)
_DISPATCH_OLD = "AND checked < approval.expires_at"
_DISPATCH_NEW = (
    _DISPATCH_OLD
    + f"""
                AND (decision.evidence_lane <> 'connected-demo-actual'
                    OR approval.policy_digest = '{_SUCCESSOR}')"""
)


def _patch_actual_authority(*, upgrade: bool) -> None:
    connection = op.get_bind()
    signatures = [
        (
            "public.mrml_issue_empirical_"
            f"{operation}_actual(uuid,text,text,uuid,uuid,uuid,text,text,"
            "timestamp with time zone,timestamp with time zone)",
            _ISSUANCE_OLD,
            _ISSUANCE_NEW,
        )
        for operation in ("open", "close")
    ]
    signatures.append(
        (
            "mrml_acquisition_api.empirical_dispatch_phase(jsonb,text,jsonb)",
            _DISPATCH_OLD,
            _DISPATCH_NEW,
        )
    )
    for signature, old, new in signatures:
        before, after = (old, new) if upgrade else (new, old)
        definition: str = connection.exec_driver_sql(
            "SELECT pg_get_functiondef(%s::regprocedure)", (signature,)
        ).scalar_one()
        if definition.count(before) != 1:
            raise RuntimeError(f"Unexpected actual authority definition: {signature}")
        connection.exec_driver_sql(definition.replace(before, after).replace("%", "%%"))


def _patch_presentations(*, upgrade: bool) -> None:
    before, after = (
        (_NATIVE_WIRE, _VERSIONED_WIRE) if upgrade else (_VERSIONED_WIRE, _NATIVE_WIRE)
    )
    connection = op.get_bind()
    for suffix in ("", "_actual"):
        signature = f"public.mrml_present_empirical_close{suffix}(uuid,text,text)"
        definition: str = connection.exec_driver_sql(
            "SELECT pg_get_functiondef(%s::regprocedure)", (signature,)
        ).scalar_one()
        if definition.count(before) != 1:
            raise RuntimeError(f"Unexpected CLOSE presentation definition: {signature}")
        policy_before, policy_after = (
            (_PRESENT_POLICY, _PRESENT_CONTINUITY)
            if upgrade
            else (_PRESENT_CONTINUITY, _PRESENT_POLICY)
        )
        if definition.count(policy_before) != 1:
            raise RuntimeError(f"Unexpected CLOSE presentation policy: {signature}")
        connection.exec_driver_sql(
            definition.replace(before, after).replace(policy_before, policy_after)
        )


def _replace_constraint(*, successor: bool) -> None:
    # The diagnostic branch and empirical identity checks reproduce 0022.
    digests = f"'{_ORIGINAL}', '{_SUCCESSOR}'" if successor else f"'{_ORIGINAL}'"
    op.execute(f"ALTER TABLE {_TABLE} DROP CONSTRAINT {_CONSTRAINT}")
    op.execute(f"""
        ALTER TABLE {_TABLE} ADD CONSTRAINT {_CONSTRAINT} CHECK (
            CASE WHEN profile = 'ig-demo-sek-eurusd-mini-open-v2' THEN (
                (profile = 'ig-demo-sek-eurusd-mini-open-v2')
                AND (encoding = 'mini-diagnostic-policy-v1')
                AND (assessment_contract = 'mini-diagnostic-risk-v1')
                AND (octet_length(canonical) <= 4000000
                    AND canonical IS JSON ARRAY WITH UNIQUE KEYS
                    AND (canonical::jsonb->>0) IS NOT DISTINCT FROM encoding
                    AND jsonb_array_length(canonical::jsonb) = 2
                    AND mrml_authority.acquisition_keys(canonical::jsonb->1, ARRAY[
                        'policy_id', 'max_gross_eur', 'max_margin_sek',
                        'max_stressed_stop_sek', 'max_spread_points',
                        'price_stress_points', 'fx_stress_fraction', 'reserve_sek',
                        'balance_tolerance_sek', 'max_quote_age', 'max_receipt_age',
                        'max_fx_receipt_age', 'max_acquisition_span', 'max_clock_error'
                    ]))
            ) ELSE (
                profile = 'ig-demo-sek-eurusd-mini-rc1'
                AND encoding = 'mini-empirical-demo-policy-v1'
                AND assessment_contract = 'mini-empirical-eligibility-v1'
                AND digest IN ({digests})
            ) END
        )
    """)


def upgrade() -> None:
    if op.get_context().dialect.name == "postgresql":
        _replace_constraint(successor=True)
        op.execute(f"""
            CREATE FUNCTION mrml_authority.empirical_close_wire(
                policy_digest text, account text, deal text, direction text
            ) RETURNS TABLE (wire text, wire_digest text)
            LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
            DECLARE body text; physical_method text; override_header text;
            BEGIN
                IF policy_digest IS NULL OR account IS NULL OR deal IS NULL
                    OR direction IS NULL
                    OR account COLLATE "C" !~ '^[A-Za-z0-9_-]+$'
                    OR deal COLLATE "C" !~ '^[A-Za-z0-9]{{1,30}}$'
                    OR direction NOT IN ('BUY', 'SELL') THEN
                    RAISE EXCEPTION 'Invalid empirical CLOSE wire input'
                        USING ERRCODE = '22023';
                END IF;
                IF policy_digest = '{_ORIGINAL}' THEN
                    physical_method := 'DELETE'; override_header := '';
                ELSIF policy_digest = '{_SUCCESSOR}' THEN
                    physical_method := 'POST';
                    override_header := ',["_method","DELETE"]';
                ELSE
                    RAISE EXCEPTION 'Unrecognized empirical policy digest'
                        USING ERRCODE = '22023';
                END IF;
                body := concat(
                    '{{"dealId":', to_json(deal)::text,
                    ',"direction":', to_json(direction)::text,
                    ',"orderType":"MARKET","timeInForce":"FILL_OR_KILL",',
                    '"size"', ':', '0.10}}'
                );
                wire := concat(
                    '["IG","demo",', to_json(account)::text, ',',
                    to_json(physical_method)::text,
                    ',"https://demo-api.ig.com/gateway/deal/positions/otc",',
                    '[["Accept","application/json"],',
                    '["Content-Type","application/json"],["VERSION","1"]',
                    override_header, '],"',
                    encode(convert_to(body, 'UTF8'), 'hex'), '"]'
                );
                wire_digest := mrml_authority.acquisition_digest(wire);
                RETURN NEXT;
            END;
            $$;
            REVOKE ALL ON FUNCTION
                mrml_authority.empirical_close_wire(text,text,text,text) FROM PUBLIC;
        """)

        op.execute("""
            DO $$ BEGIN
                IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'mrml_admission_owner')
                THEN
                    GRANT EXECUTE ON FUNCTION
                        mrml_authority.empirical_close_wire(text,text,text,text)
                        TO mrml_admission_owner;
                END IF;
            END $$
        """)
        _patch_presentations(upgrade=True)
        _patch_policy_predicate(upgrade=True)
        _patch_close_continuity(upgrade=True)
        _patch_actual_authority(upgrade=True)


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute(f"LOCK TABLE {_TABLE} IN ACCESS EXCLUSIVE MODE")
    op.execute(f"""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM {_TABLE} WHERE digest = '{_SUCCESSOR}') THEN
                RAISE EXCEPTION 'Cannot discard successor empirical policy history';
            END IF;
        END $$
    """)
    _patch_actual_authority(upgrade=False)
    _patch_close_continuity(upgrade=False)
    _patch_policy_predicate(upgrade=False)
    _patch_presentations(upgrade=False)
    op.execute("DROP FUNCTION mrml_authority.empirical_close_wire(text,text,text,text)")
    _replace_constraint(successor=False)
