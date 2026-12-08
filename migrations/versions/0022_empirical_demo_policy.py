"""Allow exact rc1 empirical bytes in the existing immutable policy catalog."""

from alembic import op

revision = "0022_empirical_demo_policy"
down_revision = "0021_dispatch_attempt"

_TABLE = "mrml_authority.mini_policy_definitions"
# Migration literals preserve the reviewed identity independently of later code.
_EMPIRICAL = """
    profile = 'ig-demo-sek-eurusd-mini-rc1'
    AND encoding = 'mini-empirical-demo-policy-v1'
    AND assessment_contract = 'mini-empirical-eligibility-v1'
    AND digest = 'e51321b71a560724414884791164b24e05f1fe95e3cdd7f3d3a8913649ef53b5'
"""
_DIAGNOSTIC = {
    "profile_check": "profile = 'ig-demo-sek-eurusd-mini-open-v2'",
    "encoding_check": "encoding = 'mini-diagnostic-policy-v1'",
    "assessment_contract_check": "assessment_contract = 'mini-diagnostic-risk-v1'",
    "check": """
        octet_length(canonical) <= 4000000
        AND canonical IS JSON ARRAY WITH UNIQUE KEYS
        AND (canonical::jsonb->>0) IS NOT DISTINCT FROM encoding
        AND jsonb_array_length(canonical::jsonb) = 2
        AND mrml_authority.acquisition_keys(canonical::jsonb->1, ARRAY[
            'policy_id', 'max_gross_eur', 'max_margin_sek',
            'max_stressed_stop_sek', 'max_spread_points', 'price_stress_points',
            'fx_stress_fraction', 'reserve_sek', 'balance_tolerance_sek',
            'max_quote_age', 'max_receipt_age', 'max_fx_receipt_age',
            'max_acquisition_span', 'max_clock_error'
        ])
    """,
}


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    for field in _DIAGNOSTIC:
        op.execute(
            f"ALTER TABLE {_TABLE} DROP CONSTRAINT mini_policy_definitions_{field}"
        )
    # CASE preserves the original constraints' null semantics for diagnostic data.
    original = " AND ".join(f"({condition})" for condition in _DIAGNOSTIC.values())
    op.execute(f"""
        ALTER TABLE {_TABLE} ADD CONSTRAINT mini_policy_definitions_reviewed_contract
        CHECK (CASE WHEN profile = 'ig-demo-sek-eurusd-mini-open-v2'
                    THEN ({original}) ELSE ({_EMPIRICAL}) END)
    """)


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute(f"""
        DO $$ BEGIN
            IF EXISTS (
                SELECT FROM {_TABLE} WHERE profile = 'ig-demo-sek-eurusd-mini-rc1'
            ) THEN RAISE EXCEPTION 'Cannot discard empirical policy history';
            END IF;
        END $$;
        ALTER TABLE {_TABLE} DROP CONSTRAINT mini_policy_definitions_reviewed_contract
    """)
    for field, condition in _DIAGNOSTIC.items():
        op.execute(f"""
            ALTER TABLE {_TABLE} ADD CONSTRAINT mini_policy_definitions_{field}
            CHECK ({condition})
        """)
