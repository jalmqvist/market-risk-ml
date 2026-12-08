"""Offline diagnostic policy for a restricted IG demo Mini market opening."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import ROUND_CEILING, ROUND_HALF_EVEN, Context, Decimal, localcontext
from math import isfinite
from typing import ClassVar, Literal, TypeVar, cast

from mrml.broker.evidence import Scope
from mrml.data.ig import IGNativeExposure
from mrml.data.ig_eurusd_arithmetic import QuoteAmount
from mrml.data.ig_eurusd_mini import (
    MINI,
    gross_exposure_eur,
    no_stop_margin_usd,
    nominal_loss_usd,
    notional_usd,
    pip_value_usd,
)
from mrml.data.ig_eurusd_mini_assessment import MiniOpenProposal
from mrml.data.ig_execution_market import IGExecutionMarket, NativeField
from mrml.data.ig_native_market import (
    IGNativeAccountScope,
    IGNativeMarket,
    IGPriceLevel,
    IGReadTiming,
    _timestamp,
)

_ZERO = timedelta()
_CENT = Decimal("0.01")
_STOP = Decimal("100")
_RATE = Decimal("0.0333")
_FACTORS = (
    Decimal("3.33"),
    Decimal("3.3300000000000000710542735760100185871124267578125"),
)
_BANDS = (
    ("USD", Decimal(0), Decimal(578), Decimal("3.33")),
    ("USD", Decimal(578), Decimal(2890), Decimal("3.33")),
    ("USD", Decimal(2890), Decimal(4624), Decimal("3.33")),
    ("USD", Decimal(4624), None, Decimal(15)),
)
T = TypeVar("T")
IssueKind = Literal[
    "missing", "malformed", "unsupported", "ambiguous", "conflict", "policy"
]
Issues = list[tuple[str, IssueKind]]


def _decimal(value: object) -> bool:
    return (
        isinstance(value, Decimal)
        and value.is_finite()
        and abs(value.adjusted()) <= 100
        and len(value.as_tuple().digits) <= 100
    )


@dataclass(frozen=True)
class MiniRiskPolicy:
    policy_id: str
    max_gross_eur: Decimal
    max_margin_sek: Decimal
    max_stressed_stop_sek: Decimal
    max_spread_points: Decimal
    price_stress_points: Decimal
    fx_stress_fraction: Decimal
    reserve_sek: Decimal
    balance_tolerance_sek: Decimal
    max_quote_age: timedelta
    max_receipt_age: timedelta
    max_fx_receipt_age: timedelta
    max_acquisition_span: timedelta
    max_clock_error: timedelta

    def __post_init__(self) -> None:
        if not isinstance(self.policy_id, str) or not self.policy_id.strip():
            raise ValueError("A diagnostic policy identifier is required")
        positive = (
            self.max_gross_eur,
            self.max_margin_sek,
            self.max_stressed_stop_sek,
            self.max_spread_points,
            self.price_stress_points,
            self.fx_stress_fraction,
            self.reserve_sek,
        )
        if any(not _decimal(value) or value <= 0 for value in positive):
            raise ValueError(
                "Risk limits, stress allowances and reserve must be positive"
            )
        if self.fx_stress_fraction > 1 or (
            not _decimal(self.balance_tolerance_sek)
            or not 0 <= self.balance_tolerance_sek <= _CENT
        ):
            raise ValueError("Unsupported FX stress or balance tolerance")
        windows = (
            self.max_quote_age,
            self.max_receipt_age,
            self.max_fx_receipt_age,
            self.max_acquisition_span,
        )
        if any(
            not isinstance(window, timedelta) or not _ZERO < window <= timedelta(days=1)
            for window in windows
        ):
            raise ValueError("Expected positive diagnostic windows of at most one day")
        if not isinstance(self.max_clock_error, timedelta) or not (
            _ZERO <= self.max_clock_error < min(windows)
        ):
            raise ValueError("Clock-error allowance must be smaller than every window")


@dataclass(frozen=True)
class MiniDiagnosticClock:
    """Caller-supplied bound on relative broker/local UTC error for the capture.

    The caller also asserts that all ticks share one local monotonic clock.
    No clock quality is inferred from HTTP success or NTP status.
    """

    evaluated_at: datetime
    evaluated_tick: float
    relative_utc_error: timedelta | None


@dataclass(frozen=True)
class RestrictedMiniIntent:
    proposal: MiniOpenProposal
    action: Literal["OPEN"]
    order_type: Literal["MARKET"]
    order_currency: Literal["USD"]
    trailing_stop: Literal[False]
    take_profit: None


@dataclass(frozen=True)
class MiniCandidateEconomics:
    reference_side: Literal["ask", "bid"]
    native_reference: Decimal
    conventional_usd_per_eur: Decimal
    stop_distance_points: Decimal
    candidate_native_stop_level: Decimal
    gross_eur: Decimal
    notional_usd: Decimal
    pip_value_usd: Decimal
    spread_points: Decimal
    margin_usd: Decimal | None
    nominal_stop_usd: Decimal


@dataclass(frozen=True)
class MiniCandidateConversion:
    usd_base_exchange_rate: Decimal
    sek_per_usd: Decimal
    margin_sek: Decimal | None
    nominal_stop_sek: Decimal
    stressed_margin_sek: Decimal | None
    stressed_stop_sek: Decimal


@dataclass(frozen=True, repr=False)
class MiniRiskAssessment:
    assessment_version: ClassVar[str] = "mini-diagnostic-risk-v1"
    profile_version: ClassVar[str] = "ig-demo-eurusd-mini-market-open-v1"
    operational_authorization: ClassVar[None] = None
    limitations: ClassVar[tuple[str, ...]] = (
        "candidate_native_scaling_and_stop_conversion",
        "rest_quantity_and_protection_acceptance_unverified",
        "ladder_price_and_liquidity_indicative",
        "candidate_margin_tier_and_fx_semantics",
        "ordinary_stop_gap_and_slippage_can_exceed_scenario",
        "sequential_diagnostic_evidence_and_unverified_session_lifetime",
    )

    intent: RestrictedMiniIntent
    policy: MiniRiskPolicy
    expected_scope: Scope
    clock: MiniDiagnosticClock
    market_v2: IGNativeMarket | None
    market_v4: IGNativeMarket | None
    exposure: IGNativeExposure | None
    previous_v4: IGNativeMarket | None
    economics: MiniCandidateEconomics | None
    conversion: MiniCandidateConversion | None
    available_sek: Decimal | None
    required_sek: Decimal | None
    headroom_sek: Decimal | None
    remaining_validity: timedelta | None
    refusals: tuple[tuple[str, IssueKind], ...]

    @property
    def diagnostic_policy_outcome(self) -> Literal["within_policy", "refused"]:
        return "refused" if self.refusals else "within_policy"


def _field(field: NativeField[T], label: str, issues: Issues) -> T | None:
    if field.status != "available":
        issues.append((label, field.status))
        return None
    if field.value is None or (
        isinstance(field.value, Decimal) and not _decimal(field.value)
    ):
        issues.append((label, "malformed"))
        return None
    return field.value


def _expect(
    field: NativeField[T], label: str, expected: object, issues: Issues
) -> None:
    value = _field(field, label, issues)
    if value is not None and (type(value) is not type(expected) or value != expected):
        issues.append((label, "unsupported"))


def _valid_prices(prices: IGPriceLevel) -> bool:
    return (
        _decimal(prices.bid) and _decimal(prices.ask) and 0 < prices.bid <= prices.ask
    )


def _prices(
    market: IGNativeMarket | None,
    version: int,
    scope: IGNativeAccountScope,
    issues: Issues,
) -> IGPriceLevel | None:
    label = f"market_v{version}"
    if market is None:
        issues.append((label, "missing"))
        return None
    if market.account_scope != scope or (
        market.epic,
        market.instrument_type,
        market.version,
    ) != (MINI.epic, MINI.instrument_type, version):
        issues.append((label + "_identity", "conflict"))
        return None

    for name, field, expected in (
        ("unit", market.size_unit, MINI.size_unit),
        ("contract_size", market.contract_size, MINI.contract_size_eur),
        ("lot_size", market.lot_size, Decimal(1)),
        ("scaling", market.scaling_factor, Decimal(1)),
        ("decimals", market.decimal_places_factor, Decimal(1)),
        ("status", market.market_status, "TRADEABLE"),
        ("delay", market.delay, Decimal(0)),
    ):
        _expect(cast(NativeField[object], field), f"{label}_{name}", expected, issues)
    if version == 2:
        details = market.v2_details
        if details is None:
            issues.append(("market_v2_details", "missing"))
            return None
        if (details.epic, details.instrument_type) != (MINI.epic, MINI.instrument_type):
            issues.append(("market_v2_details_identity", "conflict"))
            return None
        for name, outer, inner in (
            ("unit", market.size_unit, details.size_unit),
            ("contract_size", market.contract_size, details.contract_size),
            ("lot_size", market.lot_size, details.lot_size),
            ("scaling", market.scaling_factor, details.scaling_factor),
            (
                "decimals",
                market.decimal_places_factor,
                details.quote_decimal_places_factor,
            ),
            ("status", market.market_status, details.market_status),
            ("delay", market.delay, details.native_delay),
        ):
            label = f"market_v2_{name}_projection"
            outer_value = _field(
                cast(NativeField[object], outer), label, []
            )  # Outer status was reported above.
            inner_value = _field(cast(NativeField[object], inner), label, issues)
            if (
                outer_value is not None
                and inner_value is not None
                and (
                    type(outer_value) is not type(inner_value)
                    or outer_value != inner_value
                )
            ):
                issues.append((label, "conflict"))
        bid = _field(details.native_bid, "v2_bid", issues)
        ask = _field(details.native_offer, "v2_offer", issues)
        if bid is None or ask is None:
            return None
        prices = IGPriceLevel(bid, ask)
    elif market.v4_quote is None:
        issues.append(("market_v4_quote", "missing"))
        return None
    elif not market.v4_quote.price_ladder:
        issues.append(("market_v4_ladder", "malformed"))
        return None
    else:
        prices = market.v4_quote.price_ladder[0]
    if not _valid_prices(prices):
        issues.append((f"{label}_prices", "malformed"))
        return None
    return prices


def _intent(intent: RestrictedMiniIntent, issues: Issues) -> bool:
    p = intent.proposal
    if (
        (intent.action, intent.order_type, intent.order_currency)
        != ("OPEN", "MARKET", MINI.order_currency)
        or (p.environment, p.epic) != ("demo", MINI.epic)
        or p.direction not in ("BUY", "SELL")
        or p.stop_mode != "distance_pips"
        or p.guaranteed_stop is not False
        or intent.trailing_stop is not False
        or intent.take_profit is not None
    ):
        issues.append(("intent_terms", "unsupported"))
    if not _decimal(p.contracts) or not _decimal(p.stop_value) or p.stop_value <= 0:
        issues.append(("intent_quantity_or_distance", "malformed"))
    else:
        if p.contracts != MINI.web_ticket_minimum_contracts:
            issues.append(("contracts_outside_profile", "unsupported"))
        if p.stop_value < 2:
            issues.append(("stop_below_observed_minimum", "unsupported"))
        elif p.stop_value != _STOP:
            issues.append(("stop_constraints_unresolved_for_distance", "unsupported"))
    return not issues


def _dealing(market: IGExecutionMarket, issues: Issues) -> None:
    for label, field, expected in (
        ("stops_limits_allowed", market.stops_limits_allowed, True),
        ("force_open_allowed", market.force_open_allowed, True),
        (
            "market_order_preference",
            market.market_order_preference,
            "AVAILABLE_DEFAULT_OFF",
        ),
        ("expiry", market.expiry, "-"),
    ):
        _expect(cast(NativeField[object], field), label, expected, issues)
    _expect(market.one_pip_means, "one_pip_means", "0.0001 USD/EUR", issues)
    _expect(market.value_of_one_pip, "value_of_one_pip", Decimal("1.00"), issues)
    for label, rule_field, value, unit in (
        ("minimum_deal_size", market.minimum_deal_size, Decimal("0.1"), "POINTS"),
        (
            "ordinary_stop_minimum",
            market.minimum_normal_stop_or_limit,
            Decimal(2),
            "POINTS",
        ),
        ("stop_step", market.minimum_step_distance, Decimal(5), "POINTS"),
        ("stop_maximum", market.maximum_stop_or_limit, Decimal(75), "PERCENTAGE"),
    ):
        rule = _field(rule_field, label, issues)
        if rule is not None:
            _expect(rule.unit, label + "_unit", unit, issues)
            _expect(rule.value, label + "_value", value, issues)


def _margin_metadata(market: IGExecutionMarket, issues: Issues) -> bool:
    before = len(issues)
    factor = _field(market.margin_factor, "margin_factor", issues)
    unit = _field(market.margin_factor_unit, "margin_factor_unit", issues)
    if factor is not None and (not _decimal(factor) or factor not in _FACTORS):
        issues.append(("margin_factor", "unsupported"))
    if unit is not None and unit != "PERCENTAGE":
        issues.append(("margin_factor_unit", "unsupported"))
    bands = _field(market.margin_bands, "margin_bands", issues)
    if bands is not None:
        observed = []
        for band in bands:
            maximum = band.maximum
            observed.append(
                (
                    _field(band.currency, "band_currency", issues),
                    _field(band.minimum, "band_lower", issues),
                    None
                    if maximum == NativeField("missing")
                    else _field(maximum, "band_upper", issues),
                    _field(band.margin_percent, "band_rate", issues),
                )
            )
        if tuple(observed) != _BANDS:
            issues.append(("margin_band_schedule", "unsupported"))
    slippage = _field(market.slippage_factor, "slippage_factor", issues)
    if slippage is not None:
        _expect(slippage.unit, "slippage_factor_unit", "pct", issues)
        _expect(slippage.value, "slippage_factor_value", Decimal(50), issues)
    return len(issues) == before


def _usd_rate(
    market: IGNativeMarket, issues: Issues, *, require_rate: bool
) -> Decimal | None:
    if market.currencies.received_at != market.timing.received_at:
        issues.append(("currency_receipt_provenance", "conflict"))
        return None
    currencies = _field(
        market.currencies.currencies, f"v{market.version}_currencies", issues
    )
    if currencies is None:
        return None
    before = len(issues)
    rows = [
        row for row in currencies if _field(row.code, "currency_code", issues) == "USD"
    ]
    if len(issues) != before:
        return None
    if len(rows) != 1:
        issues.append(("usd_currency", "ambiguous" if rows else "missing"))
        return None
    if not require_rate:
        return None
    rate = _field(rows[0].base_exchange_rate, "usd_base_exchange_rate", issues)
    if rate is not None and (not _decimal(rate) or rate <= 0):
        issues.append(("usd_base_exchange_rate", "malformed"))
        return None
    return rate


def _funds(
    exposure: IGNativeExposure | None,
    scope: IGNativeAccountScope,
    policy: MiniRiskPolicy,
    issues: Issues,
) -> Decimal | None:
    return _account_funds(exposure, scope, policy.balance_tolerance_sek, issues)


def _account_funds(
    exposure: IGNativeExposure | None,
    scope: IGNativeAccountScope,
    tolerance: Decimal,
    issues: Issues,
    *,
    require_flat: bool = True,
) -> Decimal | None:
    if exposure is None:
        issues.append(("account_exposure", "missing"))
        return None
    account = exposure.account
    if (
        exposure.account_scope != scope
        or (account.account_id, account.currency, account.account_type, account.status)
        != (scope.scope.account_id, scope.currency, "CFD", "ENABLED")
        or account.active is not True
    ):
        issues.append(("account_exposure_identity", "conflict"))
        return None
    for label, rows in (
        ("positions", exposure.positions),
        ("working_orders", exposure.working_orders),
    ):
        if not isinstance(rows, tuple):
            issues.append((label + "_coverage", "missing"))
        elif require_flat and rows:
            issues.append((label + "_not_empty", "policy"))
    if account.balances is None:
        issues.append(("account_balances", "missing"))
        return None
    balance, pnl, deposit, available = (
        account.balances.balance,
        account.balances.profit_loss,
        account.balances.deposit,
        account.balances.available,
    )
    if balance is None or pnl is None or deposit is None or available is None:
        issues.append(("account_balance_field", "missing"))
        return None
    if not all(map(_decimal, (balance, pnl, deposit, available))) or deposit < 0:
        issues.append(("account_balance_field", "malformed"))
        return None
    if abs(available - (balance + pnl - deposit)) > tolerance:
        issues.append(("available_funds_identity", "conflict"))
    if require_flat and (deposit or pnl):
        issues.append(("account_not_financially_flat", "policy"))
    return available


def _utc(value: datetime) -> bool:
    return isinstance(value, datetime) and value.utcoffset() == _ZERO


def _tick(value: float) -> bool:
    return type(value) in (float, int) and 0 <= value < 2**53 and isfinite(value)


def _quote_age(market: IGNativeMarket, issues: Issues) -> timedelta | None:
    if market.v4_quote is None:
        return None
    stamp = market.v4_quote.timestamp
    if not _utc(stamp.utc) or not _utc(market.timing.received_at):
        issues.append(("broker_quote_timestamp", "malformed"))
        return None
    try:
        decoded = _timestamp(stamp.native_milliseconds, market.timing.received_at)
    except ValueError:
        issues.append(("broker_quote_timestamp", "malformed"))
        return None
    if decoded != stamp:
        issues.append(("broker_quote_timestamp", "conflict"))
        return None
    if decoded.future_at_receipt:
        issues.append(("broker_quote_future_at_receipt", "conflict"))
        return None
    return decoded.apparent_age


def _timing(
    v2: IGNativeMarket | None,
    v4: IGNativeMarket | None,
    exposure: IGNativeExposure | None,
    previous: IGNativeMarket | None,
    clock: MiniDiagnosticClock,
    policy: MiniRiskPolicy,
    issues: Issues,
) -> timedelta | None:
    before = len(issues)
    error = clock.relative_utc_error
    if error is None:
        issues.append(("clock_quality", "missing"))
    elif (
        not isinstance(error, timedelta) or not _ZERO <= error <= policy.max_clock_error
    ):
        issues.append(("clock_quality", "unsupported"))
    if not _utc(clock.evaluated_at) or not _tick(clock.evaluated_tick):
        issues.append(("evaluation_clock", "malformed"))
    if len(issues) != before or error is None:
        return None

    reads: list[tuple[str, IGReadTiming]] = []
    if v2 is not None:
        reads.append(("market_v2", v2.timing))
    if v4 is not None:
        reads.append(("market_v4", v4.timing))
    if exposure is not None:
        reads.extend(
            (
                ("account", exposure.account_timing),
                ("positions", exposure.positions_timing),
                ("working_orders", exposure.working_orders_timing),
            )
        )
    if previous is not None:
        reads.append(("previous_v4", previous.timing))
    for label, timing in reads:
        if (
            not isinstance(timing, IGReadTiming)
            or not _utc(timing.started_at)
            or not _utc(timing.received_at)
            or not _tick(timing.started_tick)
            or not _tick(timing.received_tick)
            or not timing.started_at <= timing.received_at <= clock.evaluated_at
            or not timing.started_tick <= timing.received_tick <= clock.evaluated_tick
        ):
            issues.append((label + "_chronology", "malformed"))
    if len(issues) != before:
        return None

    if exposure is not None:
        for first, second in (
            (exposure.account_timing, exposure.positions_timing),
            (exposure.positions_timing, exposure.working_orders_timing),
        ):
            if (
                first.received_at > second.started_at
                or first.received_tick > second.started_tick
            ):
                issues.append(("exposure_read_order", "conflict"))
                break
    ordered = sorted(reads, key=lambda read: (read[1].started_tick, read[1].started_at))
    for (_, first), (_, second) in zip(ordered, ordered[1:], strict=False):
        if (
            first.received_tick > second.started_tick
            or first.received_at > second.started_at
        ):
            issues.append(("sequential_read_order", "conflict"))
            break

    quote_age = _quote_age(v4, issues) if v4 is not None else None
    if previous is not None:
        prior_age = _quote_age(previous, issues)
        if (
            v4 is not None
            and prior_age is not None
            and quote_age is not None
            and previous.v4_quote
            and v4.v4_quote
        ):
            old, new = previous.v4_quote, v4.v4_quote
            if not old.price_ladder or not _valid_prices(old.price_ladder[0]):
                issues.append(("previous_v4_prices", "malformed"))
            elif (
                previous.account_scope != v4.account_scope
                or (previous.version, previous.epic, previous.instrument_type)
                != (4, v4.epic, v4.instrument_type)
                or previous.timing.received_tick > v4.timing.started_tick
                or previous.timing.received_at > v4.timing.started_at
                or new.timestamp.native_milliseconds < old.timestamp.native_milliseconds
                or (
                    new.timestamp.native_milliseconds
                    == old.timestamp.native_milliseconds
                    and new.price_ladder
                    and _valid_prices(new.price_ladder[0])
                    and old.price_ladder[0] != new.price_ladder[0]
                )
            ):
                issues.append(("successive_v4_quotes", "conflict"))
        elif prior_age is None and previous.v4_quote is None:
            issues.append(("previous_v4_quote", "missing"))

    def elapsed(wall: datetime, tick: float) -> timedelta | None:
        wall_age = clock.evaluated_at - wall
        seconds = clock.evaluated_tick - tick
        # Refuse inconsistencies before constructing a timedelta from an arbitrary tick.
        if abs(seconds - wall_age.total_seconds()) > (2 * error).total_seconds():
            issues.append(("wall_monotonic_disagreement", "conflict"))
            return None
        return max(wall_age, timedelta(seconds=seconds))

    if previous is not None:
        elapsed(previous.timing.started_at, previous.timing.started_tick)
        elapsed(previous.timing.received_at, previous.timing.received_tick)
    current = [(label, timing) for label, timing in reads if label != "previous_v4"]
    remaining = []
    for label, timing in current:
        # Use the same evaluation point for every clock pair, including request starts.
        age = elapsed(timing.received_at, timing.received_tick)
        elapsed(timing.started_at, timing.started_tick)
        if age is not None:
            budget = policy.max_receipt_age - age
            remaining.append(budget)
            if budget <= _ZERO:
                issues.append((label + "_receipt_stale", "policy"))
    if current:
        timings = [timing for _, timing in current]
        wall_span = max(t.received_at for t in timings) - min(
            t.started_at for t in timings
        )
        tick_span = max(t.received_tick for t in timings) - min(
            t.started_tick for t in timings
        )
        if (
            wall_span > policy.max_acquisition_span
            or tick_span > policy.max_acquisition_span.total_seconds()
        ):
            issues.append(("acquisition_span", "policy"))

    for market in (v2, v4):
        if market is None or market.currencies.received_at != market.timing.received_at:
            continue
        age = elapsed(market.currencies.received_at, market.timing.received_tick)
        if age is not None:
            budget = policy.max_fx_receipt_age - age
            remaining.append(budget)
            if budget <= _ZERO:
                issues.append((f"v{market.version}_currency_receipt_stale", "policy"))
    if v4 is not None:
        receipt_age = elapsed(v4.timing.received_at, v4.timing.received_tick)
        if quote_age is not None and receipt_age is not None:
            budget = policy.max_quote_age - (quote_age + receipt_age + error)
            remaining.append(budget)
            if budget <= _ZERO:
                issues.append(("broker_quote_stale", "policy"))
    return min(remaining) if len(issues) == before and remaining else None


def _economics(
    proposal: MiniOpenProposal,
    prices: IGPriceLevel,
    margin_supported: bool,
) -> MiniCandidateEconomics:
    side: Literal["ask", "bid"] = "ask" if proposal.direction == "BUY" else "bid"
    native = prices.ask if side == "ask" else prices.bid
    conventional = native * MINI.pip_usd_per_eur
    quote = QuoteAmount(conventional, "USD/EUR")
    quantity = proposal.contracts
    distance = proposal.stop_value
    return MiniCandidateEconomics(
        side,
        native,
        conventional,
        distance,
        native - distance if side == "ask" else native + distance,
        gross_exposure_eur(quantity),
        notional_usd(quantity, quote),
        pip_value_usd(quantity),
        prices.ask - prices.bid,
        no_stop_margin_usd(contracts=quantity, quote=quote, margin_rate=_RATE)
        if margin_supported
        else None,
        nominal_loss_usd(quantity, distance),
    )


def _conversion(
    e: MiniCandidateEconomics,
    rate: Decimal,
    policy: MiniRiskPolicy,
) -> MiniCandidateConversion:
    return _convert_candidate(
        e, rate, policy.price_stress_points, policy.fx_stress_fraction
    )


def _convert_candidate(
    e: MiniCandidateEconomics,
    rate: Decimal,
    price_stress: Decimal,
    fx_stress: Decimal,
) -> MiniCandidateConversion:
    stress = 1 + fx_stress
    stressed_usd = (
        e.nominal_stop_usd + (e.spread_points + price_stress) * e.pip_value_usd
    )
    with localcontext(Context(prec=1024, rounding=ROUND_CEILING)):
        stop = (stressed_usd * stress / rate).quantize(_CENT)
        margin = (
            (
                (e.margin_usd + price_stress * e.pip_value_usd * _RATE) * stress / rate
            ).quantize(_CENT)
            if e.margin_usd is not None
            else None
        )
    return MiniCandidateConversion(
        rate,
        Decimal(1) / rate,
        e.margin_usd / rate if e.margin_usd is not None else None,
        e.nominal_stop_usd / rate,
        margin,
        stop,
    )


def assess_restricted_mini_open_v1(
    intent: RestrictedMiniIntent,
    *,
    expected_scope: Scope,
    policy: MiniRiskPolicy,
    clock: MiniDiagnosticClock,
    market_v2: IGNativeMarket | None,
    market_v4: IGNativeMarket | None,
    exposure: IGNativeExposure | None,
    previous_v4: IGNativeMarket | None = None,
) -> MiniRiskAssessment:
    """Evaluate caller-supplied diagnostic evidence without operational authority."""
    issues: Issues = []
    supported = _intent(intent, issues)
    valid_scope = (
        (expected_scope.provider, expected_scope.environment) == ("IG", "demo")
        and isinstance(expected_scope.account_id, str)
        and bool(expected_scope.account_id.strip())
    )
    if not valid_scope:
        issues.append(("configured_scope", "unsupported"))
    scope = IGNativeAccountScope(expected_scope, MINI.account_currency)
    with localcontext(Context(prec=1024, rounding=ROUND_HALF_EVEN)):
        v2_before = len(issues)
        bid_offer = _prices(market_v2, 2, scope, issues)
        v2_ok = len(issues) == v2_before
        v4_before = len(issues)
        prices = _prices(market_v4, 4, scope, issues)
        v4_ok = len(issues) == v4_before
        margin_supported = False
        if (
            bid_offer is not None
            and market_v2 is not None
            and market_v2.v2_details is not None
        ):
            _dealing(market_v2.v2_details, issues)
            margin_supported = _margin_metadata(market_v2.v2_details, issues) and v2_ok
            _usd_rate(market_v2, issues, require_rate=False)
        rate = (
            _usd_rate(market_v4, issues, require_rate=True)
            if prices is not None and market_v4 is not None
            else None
        )
        available = _funds(exposure, scope, policy, issues)
        validity = _timing(
            market_v2, market_v4, exposure, previous_v4, clock, policy, issues
        )
        economics = (
            _economics(intent.proposal, prices, margin_supported)
            if supported and valid_scope and v2_ok and v4_ok and prices is not None
            else None
        )
        conversion = None
        required = headroom = None
        if economics is not None:
            if economics.candidate_native_stop_level <= 0:
                issues.append(("candidate_stop_level", "unsupported"))
            for label, actual, limit in (
                ("gross_exposure_limit", economics.gross_eur, policy.max_gross_eur),
                ("spread_limit", economics.spread_points, policy.max_spread_points),
            ):
                if actual > limit:
                    issues.append((label, "policy"))
            if rate is not None:
                conversion = _conversion(economics, rate, policy)
                if conversion.stressed_stop_sek > policy.max_stressed_stop_sek:
                    issues.append(("stressed_stop_limit", "policy"))
                if conversion.stressed_margin_sek is not None:
                    if conversion.stressed_margin_sek > policy.max_margin_sek:
                        issues.append(("stressed_margin_limit", "policy"))
                    required = (
                        conversion.stressed_margin_sek
                        + conversion.stressed_stop_sek
                        + policy.reserve_sek
                    )
                    if available is not None:
                        headroom = available - required
                        if headroom < 0:
                            issues.append(("insufficient_available_funds", "policy"))
    return MiniRiskAssessment(
        intent,
        policy,
        expected_scope,
        clock,
        market_v2,
        market_v4,
        exposure,
        previous_v4,
        economics,
        conversion,
        available,
        required,
        headroom,
        validity if not issues else None,
        tuple(issues),
    )


# Keep v1 and its calculation helpers stable for historical evidence replay.
assess_restricted_mini_open = assess_restricted_mini_open_v1
