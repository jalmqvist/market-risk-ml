"""Pure rc1 eligibility for synthetic inputs. Protected execution is separate."""

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import ROUND_HALF_EVEN, Context, Decimal, localcontext
from typing import ClassVar
from uuid import UUID

from mrml.broker.evidence import AffectedDeal, Confirmation, Position, Scope
from mrml.broker.journal import _request_from_canonical
from mrml.data._ig_dispatch import DispatchRefused, _freeze_request
from mrml.data.ig import IGNativeExposure
from mrml.data.ig_broker_state import IGSessionObservation
from mrml.data.ig_empirical_policy import APPROVED, SHA256, decode_empirical_policy
from mrml.data.ig_mini_risk import (
    Issues,
    MiniCandidateConversion,
    MiniCandidateEconomics,
    _account_funds,
    _convert_candidate,
    _dealing,
    _decimal,
    _economics,
    _margin_metadata,
    _prices,
    _quote_age,
    _tick,
    _usd_rate,
    _utc,
)
from mrml.data.ig_native_market import (
    IGNativeAccountScope,
    IGNativeMarket,
    IGReadTiming,
)
from mrml.data.protected_native_evidence import restricted_intent

_ZERO = timedelta(0)
_MICROSECOND = timedelta(microseconds=1)


@dataclass(frozen=True, repr=False)
class ObservationBinding:
    kind: str
    receipt_id: UUID
    scope: Scope
    session: UUID
    timing: IGReadTiming


@dataclass(frozen=True, repr=False)
class EmpiricalCapture:
    scope: Scope
    session: IGSessionObservation
    acquisition: IGReadTiming
    market_v2: IGNativeMarket | None
    quote: IGNativeMarket | None
    fx: IGNativeMarket | None
    exposure: IGNativeExposure | None
    observations: tuple[ObservationBinding, ...]
    previous_quote: IGNativeMarket | None = None
    previous_binding: ObservationBinding | None = None
    authentication_rejected: bool = False


@dataclass(frozen=True, repr=False)
class ActionTerms:
    """Synthetic approval projection for pure evaluation."""

    scope: Scope
    authorization: UUID
    canonical: str
    fingerprint: str
    wire_sha256: str
    policy_sha256: str
    issued_at: datetime
    expires_at: datetime
    consumed: bool = False


@dataclass(frozen=True, repr=False)
class SyntheticOpening:
    """Earlier synthetic confirmation. Protected replay is a future prerequisite."""

    authorization: UUID
    confirmation: Confirmation


@dataclass(frozen=True)
class Eligibility:
    dispatch_authorized: ClassVar[bool] = False
    evidence_lane: ClassVar[str] = "synthetic-policy-evaluation"
    source_freshness_verified: ClassVar[bool] = False
    policy_sha256: ClassVar[str] = SHA256
    refusals: tuple[tuple[str, str], ...]
    uncertainties: tuple[tuple[str, str], ...]
    valid_before: datetime | None = None
    monotonic_before: Decimal | None = None
    economics: MiniCandidateEconomics | None = None
    conversion: MiniCandidateConversion | None = None
    available_sek: Decimal | None = None
    required_sek: Decimal | None = None
    headroom_sek: Decimal | None = None

    @property
    def eligible(self) -> bool:
        return not self.refusals and self.valid_before is not None


def _seconds(window: timedelta) -> Decimal:
    return Decimal(window // _MICROSECOND).scaleb(-6)


def _ordered(frame: IGReadTiming) -> bool:
    return (
        _utc(frame.started_at)
        and _utc(frame.received_at)
        and _tick(frame.started_tick)
        and _tick(frame.received_tick)
        and frame.started_at <= frame.received_at
        and frame.started_tick <= frame.received_tick
    )


def _readings(capture: EmpiricalCapture) -> dict[str, IGReadTiming | None]:
    exposure = capture.exposure
    return {
        "market_v2": capture.market_v2.timing if capture.market_v2 else None,
        "quote": capture.quote.timing if capture.quote else None,
        "fx": capture.fx.timing if capture.fx else None,
        "account": exposure.account_timing if exposure else None,
        "positions": exposure.positions_timing if exposure else None,
        "orders": exposure.working_orders_timing if exposure else None,
    }


def _timing(
    capture: EmpiricalCapture,
    action: ActionTerms,
    now: datetime,
    tick: float,
    database_before: datetime,
    issues: Issues,
) -> tuple[datetime, Decimal] | None:
    limits = APPROVED.timing
    session = capture.session
    frame = capture.acquisition
    if (
        not _ordered(frame)
        or not _utc(now)
        or not _tick(tick)
        or not _utc(database_before)
        or not _utc(session.authenticated_at)
        or not _tick(session.authenticated_tick)
        or not _utc(action.issued_at)
        or not _utc(action.expires_at)
    ):
        issues.append(("time_evidence", "malformed"))
        return None
    if (
        not session.authenticated_at <= frame.started_at <= frame.received_at <= now
        or not session.authenticated_tick
        <= frame.started_tick
        <= frame.received_tick
        <= tick
        or not action.issued_at <= now < action.expires_at
    ):
        issues.append(("time_chronology", "conflict"))
        return None
    if not _ZERO < action.expires_at - action.issued_at < limits.approval:
        issues.append(("approval_lifetime", "policy"))

    clocks = [(tick, now), (session.authenticated_tick, session.authenticated_at)]
    deadlines = [
        (
            label,
            wall,
            Decimal(str(frame.started_tick)) + _seconds(wall - frame.started_at),
        )
        for label, wall in (
            ("approval_expiry", action.expires_at),
            ("database_validity", database_before),
        )
    ]

    def deadline(label: str, wall: datetime, ticks: float, limit: timedelta) -> None:
        deadlines.append((label, wall + limit, Decimal(str(ticks)) + _seconds(limit)))

    def bracket(interval: IGReadTiming, upper: timedelta, label: str) -> None:
        clocks.extend(
            (
                (interval.started_tick, interval.started_at),
                (interval.received_tick, interval.received_at),
            )
        )
        if interval.received_at - interval.started_at >= upper or Decimal(
            str(interval.received_tick)
        ) - Decimal(str(interval.started_tick)) >= _seconds(upper):
            issues.append((label, "policy"))

    bracket(frame, limits.acquisition, "acquisition_span")
    deadline(
        "dispatch_ttl", frame.received_at, frame.received_tick, limits.dispatch_ttl
    )
    deadline(
        "session_elapsed",
        session.authenticated_at,
        session.authenticated_tick,
        limits.session,
    )
    readings = _readings(capture)
    by_kind = {item.kind: item for item in capture.observations}
    if (
        len(by_kind) != len(capture.observations)
        or len({item.receipt_id for item in capture.observations}) != len(by_kind)
        or set(by_kind) - readings.keys()
    ):
        issues.append(("observation_identity", "conflict"))
    for kind, observed in readings.items():
        binding = by_kind.get(kind)
        if observed is None or binding is None:
            issues.append((f"{kind}_receipt", "missing"))
            continue
        if (
            binding.scope != capture.scope
            or binding.session != session.generation
            or binding.timing != observed
        ):
            issues.append((f"{kind}_receipt", "conflict"))
            continue
        if not _ordered(observed):
            issues.append((f"{kind}_bracket", "malformed"))
            continue
        if (
            not frame.started_at
            <= observed.started_at
            <= observed.received_at
            <= frame.received_at
            or not frame.started_tick
            <= observed.started_tick
            <= observed.received_tick
            <= frame.received_tick
        ):
            issues.append((f"{kind}_chronology", "conflict"))
            continue
        bracket(observed, limits.request, f"{kind}_request_duration")
        # Acquisition span and TTL also bound the age of the v2 metadata read.
        if kind != "market_v2":
            age = (
                limits.quote_receipt
                if kind == "quote"
                else limits.fx_receipt
                if kind == "fx"
                else limits.account_exposure_receipt
            )
            deadline(
                f"{kind}_receipt_age", observed.received_at, observed.received_tick, age
            )
    ordered_clocks = sorted(clocks)
    if any(
        left[1] > right[1]
        for left, right in zip(ordered_clocks, ordered_clocks[1:], strict=False)
    ):
        issues.append(("wall_monotonic_order", "conflict"))
    offsets = [
        _seconds(wall - frame.started_at) - Decimal(str(ticks))
        for ticks, wall in clocks
    ]
    if max(offsets) - min(offsets) >= _seconds(limits.elapsed_disagreement):
        issues.append(("local_elapsed_disagreement", "policy"))

    quote = capture.quote
    if quote is not None and quote.v4_quote is not None:
        apparent = _quote_age(quote, issues)
        if apparent is not None:
            if apparent >= limits.apparent_receipt:
                issues.append(("apparent_age_at_receipt", "policy"))
            deadline(
                "apparent_age_at_dispatch",
                quote.timing.received_at,
                quote.timing.received_tick,
                limits.apparent_dispatch - apparent,
            )
        previous, binding = capture.previous_quote, capture.previous_binding
        if previous is None and binding is not None:
            issues.append(("previous_quote", "missing"))
        if previous is not None:
            if (
                binding is None
                or binding.scope != capture.scope
                or binding.session != session.generation
                or binding.kind != "quote"
                or binding.timing != previous.timing
                or binding.receipt_id
                in {item.receipt_id for item in capture.observations}
                or previous.account_scope != quote.account_scope
                or previous.epic != quote.epic
                or previous.version != quote.version
                or previous.v4_quote is None
                or not _ordered(previous.timing)
                or previous.timing.received_at > quote.timing.received_at
                or previous.timing.received_tick > quote.timing.received_tick
            ):
                issues.append(("previous_quote_provenance", "conflict"))
            elif _quote_age(previous, issues) is not None:
                old, new = previous.v4_quote, quote.v4_quote
                if old.timestamp.utc > new.timestamp.utc or (
                    old.timestamp.utc == new.timestamp.utc
                    and old.price_ladder != new.price_ladder
                ):
                    issues.append(("quote_series", "conflict"))

    for label, wall, ticks in deadlines:
        if now >= wall or Decimal(str(tick)) >= ticks:
            issues.append((label, "policy"))
    return min(wall for _, wall, _ in deadlines), min(
        ticks for _, _, ticks in deadlines
    )


def _closing_position(
    capture: EmpiricalCapture,
    predecessor: SyntheticOpening | None,
    action: ActionTerms,
    issues: Issues,
) -> Position | None:
    exposure = capture.exposure
    if predecessor is None or exposure is None:
        issues.append(("attributed_open_and_exposure", "missing"))
        return None
    if (
        not isinstance(exposure.positions, tuple)
        or len(exposure.positions) != 1
        or exposure.working_orders != ()
    ):
        issues.append(("exact_residual_exposure", "policy"))
        return None
    (row,) = exposure.positions
    original = predecessor.confirmation
    terms = row.booked_terms
    if (
        original.provenance.scope != capture.scope
        or not _utc(original.provenance.observed_at)
        or not _utc(action.issued_at)
        or original.provenance.observed_at >= action.issued_at
        or predecessor.authorization == action.authorization
        or original.outcome != "ACCEPTED"
        or original.definitive_rejection
        or original.object_status != "OPEN"
        or not original.returned_reference
        or original.returned_reference != row.deal_reference
        or original.transaction_deal_id != row.deal_id
        or original.affected_deals != (AffectedDeal(row.deal_id, "OPENED"),)
        or (original.instrument, row.epic) != (APPROVED.epic, APPROVED.epic)
        or original.side != row.direction
        or row.direction not in {"BUY", "SELL"}
        or row.status not in {"OPEN", None}
        or not _decimal(row.size)
        or not _decimal(original.quantity)
        or row.size != APPROVED.quantity
        or row.size != original.quantity
        or not _decimal(row.open_level)
        or not _decimal(original.level)
        or row.open_level != original.level
    ):
        issues.append(("attributed_open_terms", "conflict"))
        return None
    if terms is None or terms.stop_level.status != "available":
        issues.append(("current_protection", "missing"))
        return None
    level, stop = row.open_level, terms.stop_level.value
    if (
        level is None
        or stop is None
        or not _decimal(stop)
        or not _decimal(original.stop_level)
        or original.stop_level != stop
        or not (level > 0 and stop > 0)
        or abs(level - stop) != APPROVED.conventional_stop_pips
        or (stop < level) != (row.direction == "BUY")
        or original.limit_level is not None
        or terms.controlled_risk.status != "available"
        or terms.controlled_risk.value is not False
        or any(
            field.status != "missing" or field.value is not None
            for field in (
                terms.limit_level,
                terms.trailing_step,
                terms.trailing_stop_distance,
            )
        )
    ):
        issues.append(("unchanged_ordinary_protection", "conflict"))
        return None
    return Position(row.deal_id, row.epic, row.direction, row.size)


def evaluate_empirical(
    *,
    canonical_policy: str,
    action: ActionTerms | None,
    expected_scope: Scope,
    capture: EmpiricalCapture,
    now: datetime,
    tick: float,
    database_before: datetime,
    predecessor: SyntheticOpening | None = None,
    blockers: tuple[str, ...] = (),
) -> Eligibility:
    """Evaluate synthetic inputs without publication or execution side effects."""
    issues: Issues = []
    observed_unknowns = dict(APPROVED.dispositions)
    for blocker in blockers:
        if blocker not in observed_unknowns:
            issues.append(("unexpected_blocker", "unsupported"))
    uncertainty = APPROVED.dispositions
    if action is None:
        return Eligibility(
            tuple(issues) + (("action_approval", "missing"),), uncertainty
        )
    try:
        decode_empirical_policy(canonical_policy, action.policy_sha256)
        version = json.loads(action.canonical)["version"]
        intent = _request_from_canonical(action.canonical, version=version)
    except (ValueError, KeyError, TypeError, RecursionError):
        return Eligibility(
            tuple(issues) + (("policy_or_action", "malformed"),), uncertainty
        )

    if (
        capture.scope != expected_scope
        or action.scope != expected_scope
        or expected_scope.provider != APPROVED.provider
        or expected_scope.environment != APPROVED.environment
        or not expected_scope.account_id.strip()
    ):
        issues.append(("account_scope", "conflict"))
    if not isinstance(action.authorization, UUID):
        issues.append(("approval_identity", "malformed"))
    if action.consumed is not False:
        issues.append(("approval_consumed", "policy"))
    if (
        not isinstance(capture.session.generation, UUID)
        or capture.session.dealing_enabled is not True
        or capture.session.dealing_enabled_malformed
        or capture.authentication_rejected
    ):
        issues.append(("session_dealing", "policy"))

    opening = intent.operation == "OPEN"
    native_scope = IGNativeAccountScope(expected_scope, APPROVED.account_currency)
    risk = APPROVED.risk
    economics = conversion = None
    required = headroom = None
    with localcontext(Context(prec=1024, rounding=ROUND_HALF_EVEN)):
        _prices(capture.market_v2, 2, native_scope, issues)
        prices = _prices(capture.quote, 4, native_scope, issues)
        available = _account_funds(
            capture.exposure,
            native_scope,
            risk.balance_tolerance_sek,
            issues,
            require_flat=opening,
        )
        position = (
            None if opening else _closing_position(capture, predecessor, action, issues)
        )
        try:
            if opening and (predecessor is not None or version != 2):
                raise DispatchRefused("Only bounded empirical OPEN v2 is supported")
            wire = _freeze_request(
                expected_scope,
                expected_scope.account_id,
                action.canonical,
                action.fingerprint,
                predecessor=position,
            )
            terms = APPROVED.opening_wire if opening else APPROVED.closing_wire
            values = {
                "approved_side": intent.side,
                "allocated_reference": intent.request_reference,
                "opposite_side": intent.side,
                "protected_open_deal": intent.target_deal_id,
            }
            expected = dict(terms.static_body) | {
                key: values[source] for key, source in terms.action_fields
            }
            prefix = json.dumps(expected, sort_keys=True, separators=(",", ":"))[:-1]
            reviewed_body = (prefix + f',"size":{APPROVED.quantity_token}}}').encode(
                "ascii"
            )
            if (
                wire.body != reviewed_body
                or wire.method != terms.method
                or wire.url != APPROVED.gateway + APPROVED.path
                or wire.headers != APPROVED.headers + (("VERSION", terms.version),)
                or wire.digest != action.wire_sha256
            ):
                issues.append(("approved_wire_binding", "conflict"))
        except (ValueError, AttributeError):
            issues.append(("candidate_wire_terms", "unsupported"))

        if prices is not None:
            ceiling = risk.opening_spread if opening else risk.closing_spread
            if prices.ask - prices.bid > ceiling:
                issues.append(("spread_limit", "policy"))
        rate = None
        if capture.fx is None:
            issues.append(("usd_fx_observation", "missing"))
        elif _prices(capture.fx, 4, native_scope, issues) is not None:
            rate = _usd_rate(capture.fx, issues, require_rate=True)
        if opening and capture.market_v2 is not None:
            details = capture.market_v2.v2_details
            if details is not None:
                _dealing(details, issues)
                _usd_rate(capture.market_v2, issues, require_rate=False)
                supported_margin = _margin_metadata(details, issues)
                if prices is not None:
                    try:
                        proposal = restricted_intent(action.canonical).proposal
                    except ValueError:
                        issues.append(("opening_terms", "unsupported"))
                    else:
                        economics = _economics(proposal, prices, supported_margin)
                        if (
                            economics.gross_eur > risk.gross_eur
                            or economics.candidate_native_stop_level <= 0
                        ):
                            issues.append(("opening_exposure_or_stop", "policy"))
                        if rate is not None:
                            conversion = _convert_candidate(
                                economics, rate, risk.price_stress, risk.fx_stress
                            )
                            margin = conversion.stressed_margin_sek
                            if (
                                economics.nominal_stop_usd
                                > risk.nominal_loss_sek * rate
                            ):
                                issues.append(("nominal_loss_limit", "policy"))
                            if conversion.stressed_stop_sek > risk.stressed_loss_sek:
                                issues.append(("stressed_loss_limit", "policy"))
                            if margin is not None:
                                if margin > risk.stressed_margin_sek:
                                    issues.append(("stressed_margin_limit", "policy"))
                                required = (
                                    margin
                                    + conversion.stressed_stop_sek
                                    + risk.reserve_sek
                                )
                                if available is not None:
                                    headroom = available - required
                                    if headroom < 0:
                                        issues.append(
                                            ("insufficient_available_funds", "policy")
                                        )
        try:
            validity = _timing(capture, action, now, tick, database_before, issues)
        except OverflowError:
            issues.append(("time_evidence_range", "malformed"))
            validity = None
    valid_before, mono_before = validity if validity and not issues else (None, None)
    return Eligibility(
        tuple(issues),
        uncertainty,
        valid_before,
        mono_before,
        economics,
        conversion,
        available,
        required,
        headroom,
    )
