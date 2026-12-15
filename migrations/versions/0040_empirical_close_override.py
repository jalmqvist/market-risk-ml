"""Recognize the inactive successor in the immutable policy catalog."""

from alembic import op

revision = "0040_empirical_close_override"
down_revision = "0039_empirical_pretransport"

_TABLE = "mrml_authority.mini_policy_definitions"
_CONSTRAINT = "mini_policy_definitions_reviewed_contract"
_ORIGINAL = "e51321b71a560724414884791164b24e05f1fe95e3cdd7f3d3a8913649ef53b5"
_SUCCESSOR = "22f5e2ccd65f11b352e0691c225afe5cd9ae630337abe8e86fc47b5472ca502c"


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
    op.execute("DROP FUNCTION mrml_authority.empirical_close_wire(text,text,text,text)")
    _replace_constraint(successor=False)
