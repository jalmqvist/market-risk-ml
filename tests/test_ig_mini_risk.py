"""Deterministic E2C-2C.2B tests using synthetic, offline evidence."""

from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import ROUND_DOWN, Decimal, localcontext

import pytest
from test_ig_native_evidence import V2, v4

from mrml.broker.evidence import Scope
from mrml.data.ig import IGAccount, IGNativeExposure, _broker_decimal
from mrml.data.ig_broker_state import IGAccountBalance
from mrml.data.ig_eurusd_mini import MINI, MiniNormalizationIncomplete, normalize_open
from mrml.data.ig_eurusd_mini_assessment import MiniOpenProposal
from mrml.data.ig_execution_market import NativeField
from mrml.data.ig_mini_risk import (
    MiniDiagnosticClock,
    MiniRiskPolicy,
    RestrictedMiniIntent,
    assess_restricted_mini_open,
)
from mrml.data.ig_native_market import (
    IGNativeAccountScope,
    IGReadTiming,
    parse_native_market,
)

D = Decimal
BASE = datetime(2026, 12, 3, 17, 42, 28, tzinfo=UTC)
SCOPE = Scope("IG", "demo", "private-synthetic-account")
NATIVE_SCOPE = IGNativeAccountScope(SCOPE, "SEK")
POLICY = MiniRiskPolicy(
    policy_id="test-v1",
    max_gross_eur=D("1000"),
    max_margin_sek=D("450"),
    max_stressed_stop_sek=D("150"),
    max_spread_points=D("2"),
    price_stress_points=D("10"),
    fx_stress_fraction=D(".02"),
    reserve_sek=D("50"),
    balance_tolerance_sek=D(".01"),
    max_quote_age=timedelta(seconds=5),
    max_receipt_age=timedelta(seconds=8),
    max_fx_receipt_age=timedelta(seconds=6),
    max_acquisition_span=timedelta(seconds=5),
    max_clock_error=timedelta(milliseconds=100),
)
CLOCK = MiniDiagnosticClock(
    BASE + timedelta(seconds=5), 105.0, timedelta(milliseconds=50)
)
INTENT = RestrictedMiniIntent(
    MiniOpenProposal("demo", MINI.epic, "BUY", D(".10"), "distance_pips", D("100.00")),
    "OPEN",
    "MARKET",
    "USD",
    False,
    None,
)


def timing(start, end):
    return IGReadTiming(
        BASE + timedelta(seconds=start),
        BASE + timedelta(seconds=end),
        100.0 + start,
        100.0 + end,
    )


def native_v2_payload(
    factor="3.3300000000000000710542735760100185871124267578125",
    *,
    instrument=None,
    rules=None,
):
    payload = deepcopy(V2)
    payload["instrument"].update(
        expiry="-",
        onePipMeans="0.0001 USD/EUR",
        valueOfOnePip="1.00",
        stopsLimitsAllowed=True,
        forceOpenAllowed=True,
        marginFactor=factor,
        marginFactorUnit="PERCENTAGE",
        marginDepositBands=[
            {"currency": "USD", "min": lo, "max": hi, "margin": pct}
            for lo, hi, pct in [
                (0, 578, "3.33"),
                (578, 2890, "3.33"),
                (2890, 4624, "3.33"),
                (4624, None, "15"),
            ]
        ],
        slippageFactor={"unit": "pct", "value": "50"},
    )
    payload["dealingRules"] = {
        "marketOrderPreference": "AVAILABLE_DEFAULT_OFF",
        "minDealSize": {"value": "0.1", "unit": "POINTS"},
        "minNormalStopOrLimitDistance": {"unit": "POINTS", "value": 2},
        "minStepDistance": {"unit": "POINTS", "value": 5},
        "maxStopOrLimitDistance": {"unit": "PERCENTAGE", "value": 75},
    }
    payload["instrument"].update(instrument or {})
    payload["dealingRules"].update(rules or {})
    return payload


def native_v2(factor="3.3300000000000000710542735760100185871124267578125", **kwargs):
    return parse_native_market(
        MINI.epic,
        2,
        timing(0, 0.5),
        NATIVE_SCOPE,
        native_v2_payload(factor, **kwargs),
        _broker_decimal,
    )


def native_v4(*, broker_second=1, start=1.5, end=2, rate="0.09651783"):
    stamp = int(BASE.timestamp()) * 1000 + int(broker_second * 1000)
    payload = v4(stamp=stamp, rate=rate)
    payload["snapshot"].update(
        scalingFactor=1,
        decimalPlacesFactor=1,
        priceLadder=[
            {"bid": "10813.1", "ask": "10814.4"},
            {"bid": "10813", "ask": "10814.5"},
        ],
    )
    return parse_native_market(
        MINI.epic, 4, timing(start, end), NATIVE_SCOPE, payload, _broker_decimal
    )


def exposure(funds="600"):
    account = IGAccount(
        SCOPE.account_id,
        "SEK",
        "CFD",
        "ENABLED",
        IGAccountBalance(D(funds), D(funds), D(0), D(0)),
        True,
    )
    return IGNativeExposure(
        account,
        NATIVE_SCOPE,
        timing(2.5, 3),
        (),
        (),
        timing(3.25, 3.5),
        timing(3.75, 4),
    )


def assess(**changes):
    inputs = dict(
        intent=INTENT,
        expected_scope=SCOPE,
        policy=POLICY,
        clock=CLOCK,
        market_v2=native_v2(),
        market_v4=native_v4(),
        exposure=exposure(),
    )
    return assess_restricted_mini_open(**(inputs | changes))


def reasons(result):
    return {reason for reason, _ in result.refusals}


def test_candidate_booked_margin_and_independent_risk():
    result = assess()
    assert result.diagnostic_policy_outcome == "within_policy", result.refusals
    assert result.operational_authorization is None
    assert SCOPE.account_id not in repr(result)
    assert result.intent.proposal.stop_value.as_tuple() == D("100.00").as_tuple()
    e = result.economics
    assert (e.reference_side, e.native_reference, e.conventional_usd_per_eur) == (
        "ask",
        D("10814.4"),
        D("1.08144"),
    )
    assert (e.gross_eur, e.pip_value_usd, e.notional_usd, e.spread_points) == (
        D("1000"),
        D("0.10"),
        D("1081.44"),
        D("1.3"),
    )
    assert e.candidate_native_stop_level == D("10714.4")
    assert e.margin_usd == D("36.011952")
    assert e.nominal_stop_usd == D("10")
    fx = result.conversion
    assert fx.usd_base_exchange_rate == D("0.09651783")
    assert fx.margin_sek.quantize(D(".01")) == D("373.11")
    assert str(fx.sek_per_usd).startswith("10.360779")
    assert fx.stressed_margin_sek == D("380.93")
    assert fx.stressed_stop_sek == D("117.63")
    assert result.required_sek == D("548.56")
    assert result.headroom_sek == D("51.44")
    assert result.remaining_validity == timedelta(milliseconds=950)
    assert (
        result.market_v4.currencies.received_at
        != result.market_v4.v4_quote.timestamp.utc
    )
    assert result.market_v2.compare_top_prices(result.market_v4) == "differed"
    assert "ordinary_stop_gap_and_slippage_can_exceed_scenario" in result.limitations
    with pytest.raises(MiniNormalizationIncomplete):
        normalize_open(
            epic=MINI.epic,
            instrument_type=MINI.instrument_type,
            contracts=D(".10"),
            stop_pips=D(100),
            guaranteed_stop=False,
        )


def test_sell_and_context_independence():
    sell = replace(INTENT, proposal=replace(INTENT.proposal, direction="SELL"))
    normal = assess(intent=sell, market_v2=native_v2("3.33"))
    with localcontext() as context:
        context.prec = 3
        context.rounding = ROUND_DOWN
        context.Emax = 2
        stressed = assess(intent=sell, market_v2=native_v2("3.33"))
    assert stressed == normal
    assert normal.economics.native_reference == D("10813.1")
    assert normal.economics.reference_side == "bid"
    assert normal.economics.candidate_native_stop_level == D("10913.1")


@pytest.mark.parametrize(
    "changes,reason",
    [
        ({"contracts": D("0.10000001")}, "contracts_outside_profile"),
        ({"contracts": D("NaN")}, "intent_quantity_or_distance"),
        ({"stop_value": D("1.9")}, "stop_below_observed_minimum"),
        ({"stop_value": D("2")}, "stop_constraints_unresolved_for_distance"),
        ({"stop_value": D("100.0001")}, "stop_constraints_unresolved_for_distance"),
        ({"stop_mode": "level_usd_per_eur"}, "intent_terms"),
        ({"guaranteed_stop": True}, "intent_terms"),
        ({"epic": "CS.D.EURUSD.CEE.IP"}, "intent_terms"),
    ],
)
def test_unsupported_proposal_preserved(changes, reason):
    proposal = replace(INTENT.proposal, **changes)
    result = assess(intent=replace(INTENT, proposal=proposal))
    assert reason in reasons(result)
    assert result.intent.proposal is proposal
    assert result.economics is None


@pytest.mark.parametrize(
    "changes",
    [
        {"action": "CLOSE"},
        {"order_type": "LIMIT"},
        {"order_currency": "SEK"},
        {"trailing_stop": True},
        {"take_profit": D("11100")},
    ],
)
def test_unsupported_extended_terms(changes):
    assert "intent_terms" in reasons(assess(intent=replace(INTENT, **changes)))


@pytest.mark.parametrize("status", ["missing", "malformed", "unsupported", "ambiguous"])
def test_native_field_states_refused(status):
    market = replace(native_v4(), scaling_factor=NativeField(status, D(1)))
    assert ("market_v4_scaling", status) in assess(market_v4=market).refusals


def test_scope_and_units_are_independent_of_price_match():
    market = native_v4()
    for scope in (
        IGNativeAccountScope(Scope("IG", "demo", "other"), "SEK"),
        IGNativeAccountScope(SCOPE, "USD"),
    ):
        wrong = replace(
            market, currencies=replace(market.currencies, account_scope=scope)
        )
        assert wrong.compare_top_prices(market) == "matched"
        assert "market_v4_identity" in reasons(assess(market_v4=wrong))
    assert "configured_scope" in reasons(
        assess(expected_scope=Scope("IG", "live", SCOPE.account_id))
    )
    assert "market_v4_identity" in reasons(
        assess(market_v4=replace(market, instrument_type="SHARES"))
    )
    assert "market_v4_scaling" in reasons(
        assess(
            market_v4=replace(market, scaling_factor=NativeField("available", D(10)))
        )
    )
    assert "market_v4_delay" in reasons(
        assess(market_v4=replace(market, delay=NativeField("available", D(1))))
    )
    assert "account_exposure_identity" in reasons(
        assess(exposure=replace(exposure(), account_scope=scope))
    )


@pytest.mark.parametrize("rate", [None, "0", "-1", "NaN"])
def test_rate_required_and_margin_math_retained(rate):
    result = assess(market_v4=native_v4(rate=rate))
    assert "usd_base_exchange_rate" in reasons(result)
    assert result.economics.margin_usd == D("36.011952")
    assert result.conversion is None


def test_unsupported_factor_and_unit_do_not_produce_margin():
    market = native_v2("3.33000000001")
    result = assess(market_v2=market)
    assert "margin_factor" in reasons(result)
    assert result.economics.margin_usd is None
    assert result.conversion.nominal_stop_sek > 0
    details = replace(
        market.v2_details, margin_factor_unit=NativeField("available", "POINTS")
    )
    assert "margin_factor_unit" in reasons(
        assess(market_v2=replace(market, v2_details=details))
    )


@pytest.mark.parametrize(
    "field,reason",
    [
        ("positions", "positions_not_empty"),
        ("working_orders", "working_orders_not_empty"),
    ],
)
def test_inventory_read_nonempty_or_incomplete(field, reason):
    assert reason in reasons(
        assess(exposure=replace(exposure(), **{field: (object(),)}))
    )
    assert field + "_coverage" in reasons(
        assess(exposure=replace(exposure(), **{field: None}))
    )


def test_funds_policy_boundaries_and_balance_identity():
    assert assess(exposure=exposure("548.56")).headroom_sek == 0
    short = assess(exposure=exposure("548.55"))
    assert short.headroom_sek == D("-.01")
    assert "insufficient_available_funds" in reasons(short)
    for field, equal, reason in [
        ("max_gross_eur", D("1000"), "gross_exposure_limit"),
        ("max_spread_points", D("1.30"), "spread_limit"),
        ("max_margin_sek", D("380.93"), "stressed_margin_limit"),
        ("max_stressed_stop_sek", D("117.63"), "stressed_stop_limit"),
    ]:
        assert (
            assess(policy=replace(POLICY, **{field: equal})).diagnostic_policy_outcome
            == "within_policy"
        )
        assert reason in reasons(
            assess(policy=replace(POLICY, **{field: equal - D(".01")}))
        )
    ex = exposure()
    discrepancy = replace(ex.account.balances, available=D(599))
    result = assess(
        exposure=replace(ex, account=replace(ex.account, balances=discrepancy))
    )
    assert "available_funds_identity" in reasons(result)
    assert result.available_sek == D(599)


def test_stale_repeated_future_and_regressing_quote():
    assert "broker_quote_stale" in reasons(
        assess(market_v4=native_v4(broker_second=-100))
    )
    future = assess(market_v4=native_v4(broker_second=3))
    assert "broker_quote_future_at_receipt" in reasons(future)
    prior = native_v4(broker_second=1, start=0.75, end=1.25)
    assert assess(previous_v4=prior).remaining_validity == assess().remaining_validity
    invalid_prior = replace(
        prior,
        v4_quote=replace(
            prior.v4_quote,
            price_ladder=(replace(prior.v4_quote.price_ladder[0], bid=D("sNaN")),),
        ),
    )
    assert ("previous_v4_prices", "malformed") in assess(
        previous_v4=invalid_prior
    ).refusals
    assert "successive_v4_quotes" in reasons(
        assess(previous_v4=prior, market_v4=native_v4(broker_second=0.9))
    )
    assert "broker_quote_stale" in reasons(
        assess(
            previous_v4=replace(
                prior,
                v4_quote=native_v4(broker_second=0, start=0.75, end=1.25).v4_quote,
            ),
            market_v4=native_v4(broker_second=0),
        )
    )


def test_read_intervals_span_and_independent_receipt_ages():
    strict = replace(
        POLICY,
        max_receipt_age=timedelta(milliseconds=500),
        max_fx_receipt_age=timedelta(seconds=1),
        max_acquisition_span=timedelta(seconds=3),
    )
    result = assess(policy=strict)
    assert {
        "account_receipt_stale",
        "positions_receipt_stale",
        "working_orders_receipt_stale",
        "v4_currency_receipt_stale",
        "acquisition_span",
    } <= reasons(result)
    assert result.economics is not None
    assert result.remaining_validity is None
    assert assess(
        policy=replace(POLICY, max_fx_receipt_age=timedelta(seconds=5))
    ).remaining_validity == timedelta(milliseconds=500)
    mismatched = native_v4()
    mismatched = replace(
        mismatched, currencies=replace(mismatched.currencies, received_at=BASE)
    )
    assert "currency_receipt_provenance" in reasons(assess(market_v4=mismatched))


@pytest.mark.parametrize(
    "bad,reason",
    [
        (replace(timing(2.5, 3), received_tick=float("nan")), "account_chronology"),
        (replace(timing(2.5, 3), started_tick=-1), "account_chronology"),
        (replace(timing(2.5, 3), started_tick=103.1), "account_chronology"),
        (replace(timing(2.5, 3), received_at=BASE), "account_chronology"),
        (replace(timing(2.5, 3), received_tick=103.2), "wall_monotonic_disagreement"),
        (timing(3, 3.5), "exposure_read_order"),
    ],
)
def test_invalid_wall_and_monotonic_chronology(bad, reason):
    assert reason in reasons(assess(exposure=replace(exposure(), account_timing=bad)))


def test_clock_assumptions_and_policy_validation():
    assert ("clock_quality", "missing") in assess(
        clock=replace(CLOCK, relative_utc_error=None)
    ).refusals
    assert ("clock_quality", "unsupported") in assess(
        clock=replace(CLOCK, relative_utc_error=timedelta(seconds=1))
    ).refusals
    with pytest.raises(ValueError):
        replace(POLICY, fx_stress_fraction=D("NaN"))
    with pytest.raises(ValueError):
        replace(POLICY, max_clock_error=timedelta(days=2))
    with pytest.raises(TypeError):
        MiniRiskPolicy(policy_id="missing_required_parameters")


@pytest.mark.parametrize(
    "field,wire_value,refusal",
    [
        (
            "minDealSize",
            {"value": "0.2", "unit": "POINTS"},
            ("minimum_deal_size_value", "unsupported"),
        ),
        (
            "minDealSize",
            {"value": "0.01", "unit": "POINTS"},
            ("minimum_deal_size_value", "unsupported"),
        ),
        (
            "minDealSize",
            {"value": "0.1", "unit": "PERCENTAGE"},
            ("minimum_deal_size_unit", "unsupported"),
        ),
        ("minDealSize", None, ("minimum_deal_size", "missing")),
        ("minDealSize", ["0.1"], ("minimum_deal_size", "malformed")),
        (
            "minDealSize",
            {"value": "NaN", "unit": "POINTS"},
            ("minimum_deal_size_value", "malformed"),
        ),
        (
            "minStepDistance",
            {"value": 4, "unit": "POINTS"},
            ("stop_step_value", "unsupported"),
        ),
        (
            "minStepDistance",
            {"value": 5, "unit": "PERCENTAGE"},
            ("stop_step_unit", "unsupported"),
        ),
        (
            "maxStopOrLimitDistance",
            {"value": 74, "unit": "PERCENTAGE"},
            ("stop_maximum_value", "unsupported"),
        ),
        (
            "maxStopOrLimitDistance",
            {"value": 75, "unit": "POINTS"},
            ("stop_maximum_unit", "unsupported"),
        ),
        (
            "maxStopOrLimitDistance",
            {"value": 75, "unit": "OTHER"},
            ("stop_maximum_unit", "unsupported"),
        ),
    ],
)
def test_incompatible_native_dealing_rules_refuse_with_candidate_arithmetic(
    field, wire_value, refusal
):
    result = assess(market_v2=native_v2(rules={field: wire_value}))
    assert refusal in result.refusals
    assert result.diagnostic_policy_outcome == "refused"
    assert result.remaining_validity is None
    assert result.economics == assess().economics


@pytest.mark.parametrize(
    "field,label",
    [
        ("minimum_normal_stop_or_limit", "ordinary_stop_minimum"),
        ("minimum_step_distance", "stop_step"),
        ("maximum_stop_or_limit", "stop_maximum"),
    ],
)
@pytest.mark.parametrize("status", ["missing", "malformed", "unsupported", "ambiguous"])
def test_unavailable_native_stop_rule_refuses(field, label, status):
    market = native_v2()
    details = replace(market.v2_details, **{field: NativeField(status)})
    result = assess(market_v2=replace(market, v2_details=details))
    assert (label, status) in result.refusals
    assert result.diagnostic_policy_outcome == "refused"
    assert result.remaining_validity is None


@pytest.mark.parametrize(
    "field,wire_value,refusal",
    [
        ("onePipMeans", "0.001 USD/EUR", ("one_pip_means", "unsupported")),
        ("onePipMeans", "0.000100 USD/EUR", ("one_pip_means", "unsupported")),
        ("onePipMeans", None, ("one_pip_means", "missing")),
        ("onePipMeans", "anything", ("one_pip_means", "malformed")),
        ("valueOfOnePip", "1.01", ("value_of_one_pip", "unsupported")),
        ("valueOfOnePip", None, ("value_of_one_pip", "missing")),
        ("valueOfOnePip", "NaN", ("value_of_one_pip", "malformed")),
    ],
)
def test_incompatible_pip_metadata_refuses_with_candidate_arithmetic(
    field, wire_value, refusal
):
    result = assess(market_v2=native_v2(instrument={field: wire_value}))
    assert refusal in result.refusals
    assert result.diagnostic_policy_outcome == "refused"
    assert result.remaining_validity is None
    assert result.economics == assess().economics


def test_observed_terms_accept_equivalent_decimal_encodings():
    market = native_v2(
        instrument={"valueOfOnePip": "1"},
        rules={
            "minDealSize": {"value": "0.10", "unit": "POINTS"},
            "minStepDistance": {"value": "5.0", "unit": "POINTS"},
            "maxStopOrLimitDistance": {"value": "75.00", "unit": "PERCENTAGE"},
        },
    )
    result = assess(market_v2=market)
    baseline = assess()
    assert result.diagnostic_policy_outcome == "within_policy"
    assert result.economics == baseline.economics
    assert result.conversion == baseline.conversion
    assert result.remaining_validity == baseline.remaining_validity
