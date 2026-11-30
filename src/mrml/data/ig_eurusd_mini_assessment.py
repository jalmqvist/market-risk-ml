"""Assess Mini opening terms offline against IG REST and read-only evidence."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import ClassVar, Literal

from mrml.data.ig_eurusd_arithmetic import _nonnegative, _product
from mrml.data.ig_eurusd_mini import MINI
from mrml.data.ig_execution_market import IGExecutionMarket

_SIZE_DECIMAL_PLACES = 12


@dataclass(frozen=True)
class MiniOpenProposal:
    environment: Literal["demo"]
    epic: str
    direction: Literal["BUY", "SELL"]
    contracts: Decimal
    stop_mode: Literal["distance_pips", "level_usd_per_eur"]
    stop_value: Decimal
    guaranteed_stop: Literal[False] = False


@dataclass(frozen=True)
class MiniMarketObservation:
    """Native fields from GET /markets/{epic} v2 and their local receipt time."""

    rest_reference: ClassVar[str] = "https://labs.ig.com/reference/markets-epic.html"
    environment: Literal["demo"]
    observed_at: datetime
    market: IGExecutionMarket


@dataclass(frozen=True)
class MiniOpenAssessment:
    """Diagnostic results. The source quote is never an order-entry level."""

    rest_reference: ClassVar[str] = "https://labs.ig.com/reference/positions-otc.html"
    proposal: MiniOpenProposal
    observation: MiniMarketObservation | None
    reference_side: Literal["bid", "offer"]
    native_reference_quote: Decimal | None
    blockers: tuple[str, ...]


@dataclass(frozen=True)
class UsdSekRate:
    value: Decimal
    unit: Literal["SEK/USD"]
    source: str
    observed_at: datetime


def _positive(value: Decimal, name: str) -> None:
    if _nonnegative(value, name) == 0:
        raise ValueError(f"{name} must be positive")


def _require_aware(value: datetime) -> None:
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("Evidence times must be timezone-aware")


def convert_margin_formula_to_sek(
    margin_usd: Decimal, *, rate: UsdSekRate | None, as_of: datetime
) -> Decimal:
    """Convert caller-supplied formula arithmetic using a dated USD/SEK rate."""
    _nonnegative(margin_usd, "USD margin formula value")
    _require_aware(as_of)
    if rate is None:
        raise ValueError("A sourced SEK/USD rate is required")
    if (
        rate.unit != "SEK/USD"
        or not isinstance(rate.source, str)
        or not rate.source.strip()
    ):
        raise ValueError("Expected a sourced SEK/USD rate")
    _positive(rate.value, "SEK/USD rate")
    _require_aware(rate.observed_at)
    if rate.observed_at > as_of:
        raise ValueError("SEK/USD rate must be observed by the assessment time")
    return _product(margin_usd, rate.value)


def assess_open(
    proposal: MiniOpenProposal,
    *,
    as_of: datetime,
    max_observation_age: timedelta,
    observation: MiniMarketObservation | None = None,
) -> MiniOpenAssessment:
    """Validate terms and report native observations and unresolved mappings."""
    if proposal.environment != "demo" or proposal.epic != MINI.epic:
        raise ValueError("Opening requires the reviewed IG demo EUR/USD Mini identity")
    if proposal.direction not in ("BUY", "SELL"):
        raise ValueError("Opening direction must be BUY or SELL")
    if proposal.guaranteed_stop is not False:
        raise ValueError("Opening requires an ordinary stop")
    if proposal.stop_mode not in ("distance_pips", "level_usd_per_eur"):
        raise ValueError("Select a stop distance in pips or a stop level in USD/EUR")
    _positive(proposal.contracts, "contracts")
    _positive(proposal.stop_value, "stop value")
    # Test exact representability without changing the supplied Decimal or its scale.
    _, digits, exponent = proposal.contracts.as_tuple()
    if isinstance(exponent, int) and exponent < -_SIZE_DECIMAL_PLACES:
        excess = -exponent - _SIZE_DECIMAL_PLACES
        if any(digits[-excess:]):
            raise ValueError("REST v2 size exceeds 12 decimal places")

    _require_aware(as_of)
    if max_observation_age <= timedelta(0):
        raise ValueError("Maximum observation age must be positive")

    blockers = [
        "mini_size_increment_and_precision_unverified",
        "native_quote_scaling_and_tick_precision_unverified",
        "broker_price_update_freshness_unverified",
        (
            "rest_stop_distance_conversion_unverified"
            if proposal.stop_mode == "distance_pips"
            else "rest_stop_level_conversion_unverified"
        ),
        "mini_stop_constraints_and_rounding_unverified",
        "market_order_and_force_open_eligibility_unverified",
        "execution_account_currency_margin_unverified",
    ]
    side: Literal["bid", "offer"] = "offer" if proposal.direction == "BUY" else "bid"
    quote = None
    if observation is None:
        blockers.append("native_market_observation_missing")
    else:
        _require_aware(observation.observed_at)
        market = observation.market
        if (
            observation.environment != "demo"
            or market.epic != MINI.epic
            or market.instrument_type != MINI.instrument_type
        ):
            raise ValueError("Market observation must match the IG demo Mini identity")
        if not timedelta(0) <= as_of - observation.observed_at <= max_observation_age:
            blockers.append("native_market_observation_outside_window")
        if (
            market.market_status.status != "available"
            or market.market_status.value != "TRADEABLE"
        ):
            blockers.append("market_not_tradeable_at_observation")
        bid, offer = market.native_bid, market.native_offer
        if (
            bid.status == offer.status == "available"
            and isinstance(bid.value, Decimal)
            and isinstance(offer.value, Decimal)
            and bid.value.is_finite()
            and offer.value.is_finite()
            and 0 < bid.value <= offer.value
        ):
            quote = offer.value if side == "offer" else bid.value
        else:
            blockers.append("native_bid_offer_unavailable")

    return MiniOpenAssessment(proposal, observation, side, quote, tuple(blockers))
