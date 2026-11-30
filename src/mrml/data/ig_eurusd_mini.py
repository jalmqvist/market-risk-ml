"""Reviewed EUR/USD Mini economics and offline opening preflight."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Never

from mrml.data import ig_eurusd_arithmetic as arithmetic
from mrml.data.ig_eurusd_arithmetic import (
    OrdinaryStopMarginUSD,
    QuoteAmount,
    _nonnegative,
    _product,
    _quote,
)


@dataclass(frozen=True, init=False)
class EurUsdMini:
    """Fixed product observations from the C3B API and web-ticket review."""

    epic: str = "CS.D.EURUSD.CEEM.IP"
    instrument: str = "EUR/USD Mini CFD"
    instrument_type: str = "CURRENCIES"
    size_unit: str = "CONTRACTS"
    contract_size_eur: Decimal = Decimal("10000")
    pip_usd_per_eur: Decimal = Decimal("0.0001")
    pip_value_usd_per_contract: Decimal = Decimal("1")
    web_ticket_minimum_contracts: Decimal = Decimal("0.10")
    order_currency: str = "USD"
    account_currency: str = "SEK"
    web_ticket_ordinary_stop_supported: bool = True
    guaranteed_stop_supported: bool = False


MINI = EurUsdMini()


def pip_value_usd(contracts: Decimal) -> Decimal:
    """USD per conventional pip for an already established contract count."""
    return arithmetic.pip_value_usd(contracts, contract_size_eur=MINI.contract_size_eur)


def gross_exposure_eur(contracts: Decimal) -> Decimal:
    return _product(_nonnegative(contracts, "contracts"), MINI.contract_size_eur)


def nominal_loss_usd(contracts: Decimal, conventional_pips: Decimal) -> Decimal:
    """Gross loss magnitude, before costs and account-currency conversion."""
    return _product(
        pip_value_usd(contracts), _nonnegative(conventional_pips, "conventional pips")
    )


def notional_usd(contracts: Decimal, quote: QuoteAmount) -> Decimal:
    return _product(
        gross_exposure_eur(contracts), _quote(quote, "quote", positive=True)
    )


def no_stop_margin_usd(
    *, contracts: Decimal, quote: QuoteAmount, margin_rate: Decimal
) -> Decimal:
    """USD formula value for the caller's conventional quote and rate fraction."""
    return arithmetic.no_stop_margin_usd(
        contracts=contracts,
        quote=quote,
        margin_rate=margin_rate,
        contract_size_eur=MINI.contract_size_eur,
    )


def ordinary_stop_margin_usd(
    *,
    contracts: Decimal,
    quote: QuoteAmount,
    margin_rate: Decimal,
    slippage_factor: Decimal,
    stop_distance: QuoteAmount,
    tier: int,
) -> OrdinaryStopMarginUSD:
    """Compare USD formulas with independently established Tier 1 and units."""
    return arithmetic.ordinary_stop_margin_usd(
        contracts=contracts,
        quote=quote,
        margin_rate=margin_rate,
        slippage_factor=slippage_factor,
        stop_distance=stop_distance,
        tier=tier,
        contract_size_eur=MINI.contract_size_eur,
    )


class MiniNormalizationIncomplete(ValueError):
    blockers = (
        "Verified API order-size increment or accepted precision",
        "Verified native API quote and stop-distance conversion",
        "Current executable bid/offer and dealing status",
        "Verified SEK conversion and account-currency margin estimate",
        "Fresh authenticated account-wide exposure",
        "Authenticated operator approval",
    )

    def __init__(self) -> None:
        super().__init__(
            "Mini opening normalization requires " + ", ".join(self.blockers)
        )


def normalize_open(
    *,
    epic: str,
    instrument_type: str,
    contracts: Decimal,
    stop_pips: Decimal,
    guaranteed_stop: bool,
) -> Never:
    """Validate offline terms and refuse normalization with unverified API units."""
    if epic != MINI.epic or instrument_type != MINI.instrument_type:
        raise ValueError("Opening requires the reviewed EUR/USD Mini identity")
    if guaranteed_stop is not False:
        raise ValueError("Opening requires an ordinary stop")
    if _nonnegative(contracts, "contracts") == 0:
        raise ValueError("Opening contracts must be positive")
    if _nonnegative(stop_pips, "conventional stop pips") == 0:
        raise ValueError("Opening stop distance must be positive")
    raise MiniNormalizationIncomplete()
