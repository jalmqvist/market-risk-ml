from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from mrml.data.ig_eurusd_mini import MINI
from mrml.data.ig_eurusd_mini_assessment import (
    MiniMarketObservation,
    MiniOpenProposal,
    UsdSekRate,
    assess_open,
    convert_margin_formula_to_sek,
)
from mrml.data.ig_execution_market import parse_market_fields

D = Decimal
NOW = datetime(2026, 11, 30, 12, tzinfo=UTC)
WINDOW = timedelta(seconds=30)
PROPOSAL = MiniOpenProposal(
    "demo", MINI.epic, "BUY", D("0.101"), "distance_pips", D(10)
)


def observation(bid="10900.7", offer="10902.0", status="TRADEABLE"):
    market = parse_market_fields(
        MINI.epic,
        {
            "instrument": {"slippageFactor": {"unit": "pct", "value": "50.0"}},
            "snapshot": {"bid": bid, "offer": offer, "marketStatus": status},
        },
        D,
    )
    return MiniMarketObservation("demo", NOW - WINDOW, market)


def assess(proposal=PROPOSAL, market=None):
    return assess_open(
        proposal, as_of=NOW, max_observation_age=WINDOW, observation=market
    )


@pytest.mark.parametrize(
    ("direction", "side", "quote"),
    [("BUY", "offer", D("10902.0")), ("SELL", "bid", D("10900.7"))],
)
def test_native_side_keeps_exact_observed_value(direction, side, quote):
    observed = observation()
    result = assess(replace(PROPOSAL, direction=direction), observed)
    assert result.reference_side == side
    assert result.native_reference_quote.as_tuple() == quote.as_tuple()
    assert result.observation is observed
    assert "native_quote_scaling_and_tick_precision_unverified" in result.blockers
    assert "broker_price_update_freshness_unverified" in result.blockers
    assert "mini_size_increment_and_precision_unverified" in result.blockers
    assert "execution_account_currency_margin_unverified" in result.blockers
    assert "native_market_observation_outside_window" not in result.blockers


@pytest.mark.parametrize(
    ("bid", "offer"),
    [(None, "2"), ("0", "2"), ("-1", "2"), ("3", "2"), ("1", "Infinity"), ("NaN", "2")],
)
def test_unavailable_native_pair(bid, offer):
    def decimal(value):
        parsed = D(value)
        if not parsed.is_finite():
            raise ValueError("Expected finite native price")
        return parsed

    market = parse_market_fields(
        MINI.epic,
        {"instrument": {}, "snapshot": {"bid": bid, "offer": offer}},
        decimal,
    )
    result = assess(market=MiniMarketObservation("demo", NOW, market))
    assert result.native_reference_quote is None
    assert "native_bid_offer_unavailable" in result.blockers


@pytest.mark.parametrize(
    "offset", [timedelta(seconds=1), -WINDOW - timedelta(seconds=1)]
)
def test_future_or_stale_receipt_and_nontradeable_status(offset):
    observed = replace(observation(status="EDITS_ONLY"), observed_at=NOW + offset)
    result = assess(market=observed)
    assert "native_market_observation_outside_window" in result.blockers
    assert "market_not_tradeable_at_observation" in result.blockers


@pytest.mark.parametrize(
    "changes",
    [
        {"environment": "live"},
        {"epic": "CS.D.EURUSD.CEE.IP"},
        {"direction": "buy"},
        {"guaranteed_stop": True},
        {"guaranteed_stop": 0},
        {"stop_mode": "points"},
    ],
)
def test_invalid_proposal_terms(changes):
    with pytest.raises(ValueError):
        assess(replace(PROPOSAL, **changes))


def test_observation_must_match_proposal_scope():
    observed = observation()
    standard = replace(observed.market, epic="CS.D.EURUSD.CEE.IP")
    for mismatch in (
        replace(observed, market=standard),
        replace(observed, market=replace(observed.market, instrument_type="INDICES")),
        replace(observed, environment="live"),
    ):
        with pytest.raises(ValueError, match="observation must match"):
            assess(market=mismatch)


@pytest.mark.parametrize("field", ["contracts", "stop_value"])
@pytest.mark.parametrize(
    "invalid", [D(0), D(-1), D("NaN"), D("sNaN"), D("Inf"), "1", 1.0, True]
)
def test_decimal_inputs_must_be_positive_exact_and_finite(field, invalid):
    with pytest.raises(ValueError):
        assess(replace(PROPOSAL, **{field: invalid}))


def test_rest_quantity_precision_and_stop_value_check_never_round():
    with pytest.raises(ValueError, match="12 decimal places"):
        assess(replace(PROPOSAL, contracts=D("0.1000000000001")))
    proposal = replace(
        PROPOSAL, contracts=D("0.1234567890120"), stop_value=D("2.001001001001000")
    )
    result = assess(proposal)
    assert result.proposal is proposal
    assert "native_market_observation_missing" in result.blockers


@pytest.mark.parametrize(
    ("mode", "blocker"),
    [
        ("distance_pips", "rest_stop_distance_conversion_unverified"),
        ("level_usd_per_eur", "rest_stop_level_conversion_unverified"),
    ],
)
def test_assessment_cannot_produce_broker_request(mode, blocker):
    observed = observation()
    assert observed.market.slippage_factor.value.unit.value == "pct"
    result = assess(replace(PROPOSAL, stop_mode=mode), observed)
    assert "execution_account_currency_margin_unverified" in result.blockers
    assert blocker in result.blockers
    assert "mini_stop_constraints_and_rounding_unverified" in result.blockers
    assert "market_order_and_force_open_eligibility_unverified" in result.blockers
    assert set(vars(result)) == {
        "proposal",
        "observation",
        "reference_side",
        "native_reference_quote",
        "blockers",
    }


def test_sek_conversion_is_only_supplied_arithmetic():
    rate = UsdSekRate(D("10.125"), "SEK/USD", "Synthetic fixture", NOW)
    assert convert_margin_formula_to_sek(D("28.15183"), rate=rate, as_of=NOW) == D(
        "285.03727875"
    )
    for invalid in (
        None,
        replace(rate, unit="USD/SEK"),
        replace(rate, source=" "),
        replace(rate, value=D(0)),
        replace(rate, observed_at=NOW.replace(tzinfo=None)),
        replace(rate, observed_at=NOW + timedelta(seconds=1)),
    ):
        with pytest.raises(ValueError):
            convert_margin_formula_to_sek(D("28.15183"), rate=invalid, as_of=NOW)
    assert "execution_account_currency_margin_unverified" in assess().blockers
