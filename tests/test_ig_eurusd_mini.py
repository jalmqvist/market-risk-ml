from dataclasses import FrozenInstanceError
from decimal import Decimal, localcontext

import pytest

from mrml.data import ig_eurusd_arithmetic as standard
from mrml.data import ig_eurusd_mini as mini
from mrml.data.ig_eurusd_arithmetic import QuoteAmount

D = Decimal
AMOUNT = D("0.10")
QUOTE = QuoteAmount(D("1.09020"), "USD/EUR")
MARGIN = {"contracts": AMOUNT, "quote": QUOTE, "margin_rate": D("0.0333")}
STOP = {
    **MARGIN,
    "slippage_factor": D("0.50"),
    "stop_distance": QuoteAmount(D("0.0100"), "USD/EUR"),
    "tier": 1,
}
OPEN = {
    "epic": "CS.D.EURUSD.CEEM.IP",
    "instrument_type": "CURRENCIES",
    "contracts": AMOUNT,
    "stop_pips": D("100"),
    "guaranteed_stop": False,
}


def test_reviewed_mini_profile():
    profile = mini.MINI
    assert profile.epic == "CS.D.EURUSD.CEEM.IP"
    assert profile.instrument == "EUR/USD Mini CFD"
    assert profile.size_unit == "CONTRACTS"
    assert profile.contract_size_eur == D("10000")
    assert profile.pip_usd_per_eur == D("0.0001")
    assert profile.pip_value_usd_per_contract == mini.pip_value_usd(D(1)) == D("1")
    assert profile.web_ticket_minimum_contracts == AMOUNT
    assert (profile.order_currency, profile.account_currency) == ("USD", "SEK")
    assert profile.web_ticket_ordinary_stop_supported
    assert not profile.guaranteed_stop_supported
    with pytest.raises(FrozenInstanceError):
        profile.contract_size_eur = D("100000")


def test_ticket_economics_and_standard_separation():
    with localcontext() as context:
        context.prec = 3
        assert mini.gross_exposure_eur(AMOUNT) == D("1000")
        assert mini.pip_value_usd(AMOUNT) == D("0.10")
        assert mini.nominal_loss_usd(AMOUNT, D("100")) == D("10")
        assert mini.notional_usd(AMOUNT, QUOTE) == D("1090.20")
        assert mini.no_stop_margin_usd(**MARGIN) == D("36.30366")
        assert standard.pip_value_usd(AMOUNT) == D("1")
        assert standard.no_stop_margin_usd(**MARGIN) == D("363.0366")

        result = mini.ordinary_stop_margin_usd(**STOP)
        assert result.no_stop_usd == D("36.30366")
        assert result.stop_formula_usd == result.lower_usd == D("28.15183")


def test_zero_economic_quantities():
    assert mini.pip_value_usd(D(0)) == 0
    assert mini.gross_exposure_eur(D(0)) == 0
    assert mini.nominal_loss_usd(AMOUNT, D(0)) == 0
    assert mini.notional_usd(D(0), QUOTE) == 0
    assert mini.no_stop_margin_usd(**{**MARGIN, "margin_rate": D(0)}) == 0


@pytest.mark.parametrize("invalid", [D("-1"), "0.10", D("NaN"), D("sNaN"), D("Inf")])
def test_reject_invalid_economic_inputs(invalid):
    for calculate in (mini.pip_value_usd, mini.gross_exposure_eur):
        with pytest.raises(ValueError):
            calculate(invalid)
    with pytest.raises(ValueError):
        mini.nominal_loss_usd(AMOUNT, invalid)
    with pytest.raises(ValueError):
        mini.notional_usd(AMOUNT, QuoteAmount(invalid, "USD/EUR"))
    with pytest.raises(ValueError):
        mini.no_stop_margin_usd(**{**MARGIN, "margin_rate": invalid})


@pytest.mark.parametrize(
    "changes",
    [
        {"quote": None},
        {"quote": QuoteAmount(D("10902"), "POINTS")},
        {"quote": QuoteAmount(D(0), "USD/EUR")},
        {"stop_distance": None},
        {"stop_distance": QuoteAmount(D("100"), "POINTS")},
        {"slippage_factor": D("50")},
        {"margin_rate": D("3.33")},
        {"tier": None},
        {"tier": 2},
    ],
)
def test_ordinary_stop_requires_compatible_supplied_units_and_tier(changes):
    with pytest.raises(ValueError):
        mini.ordinary_stop_margin_usd(**{**STOP, **changes})


@pytest.mark.parametrize("contracts", [AMOUNT, D("0.11"), D("0.101")])
def test_opening_normalization_reports_all_unverified_requirements(contracts):
    with pytest.raises(mini.MiniNormalizationIncomplete) as error:
        mini.normalize_open(**{**OPEN, "contracts": contracts})
    assert error.value.blockers == (
        "Verified API order-size increment or accepted precision",
        "Verified native API quote and stop-distance conversion",
        "Current executable bid/offer and dealing status",
        "Verified SEK conversion and account-currency margin estimate",
        "Fresh authenticated account-wide exposure",
        "Authenticated operator approval",
    )


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"epic": "CS.D.EURUSD.CEE.IP"}, "Mini identity"),
        ({"instrument_type": "INDICES"}, "Mini identity"),
        ({"guaranteed_stop": True}, "ordinary stop"),
        ({"guaranteed_stop": None}, "ordinary stop"),
        ({"contracts": D(0)}, "contracts must be positive"),
        ({"stop_pips": D(0)}, "stop distance must be positive"),
        ({"stop_pips": QuoteAmount(D("100"), "POINTS")}, "conventional stop pips"),
    ],
)
def test_normalization_refuses_invalid_opening_terms(changes, message):
    with pytest.raises(ValueError, match=message) as error:
        mini.normalize_open(**{**OPEN, **changes})
    assert type(error.value) is ValueError
