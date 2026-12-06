"""Canonical contract for protected native IG demo observations."""

from __future__ import annotations

import hashlib
import json
import math
import types
from dataclasses import dataclass, fields
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Final, Literal, get_args, get_origin, get_type_hints
from uuid import UUID

from mrml.broker.evidence import Scope
from mrml.broker.journal import _request_from_canonical
from mrml.data.ig import IGAccount, IGNativeExposure
from mrml.data.ig_broker_state import (
    IGAccountBalance,
    IGBookedPositionTerms,
    IGEmbeddedMarket,
    IGPosition,
    IGWorkingOrder,
    IGWorkingOrderTerms,
)
from mrml.data.ig_eurusd_mini import MINI
from mrml.data.ig_eurusd_mini_assessment import MiniOpenProposal
from mrml.data.ig_execution_market import (
    IGExecutionMarket,
    MarginBand,
    NativeField,
    NativeRule,
    OrderCurrency,
)
from mrml.data.ig_mini_risk import (
    MiniCandidateConversion,
    MiniCandidateEconomics,
    MiniDiagnosticClock,
    MiniRiskPolicy,
    RestrictedMiniIntent,
    assess_restricted_mini_open_v1,
)
from mrml.data.ig_native_market import (
    IGCurrencyLadder,
    IGCurrencyObservation,
    IGMarketV4Quote,
    IGNativeAccountScope,
    IGNativeCurrency,
    IGNativeMarket,
    IGPriceLevel,
    IGQuoteTimestamp,
    IGReadTiming,
)
from mrml.data.protected_acquisition import _timestamp

CONTRACT: Final = "ig-demo-mini-native-evidence-v1"
POLICY_ENCODING: Final = "mini-diagnostic-policy-v1"
COLLECTOR: Final = "e2c-2c3a-v1"
MAX_BYTES = 4_000_000
BLOCKERS = (
    "broker_session_expiry_unknown",
    "mini_size_increment_unsupported",
    "mini_rest_size_acceptance_unverified",
    "native_quote_scaling_unverified",
    "broker_quote_update_freshness_unverified",
    "rest_protective_stop_conversion_unverified",
    "sek_execution_margin_unverified",
)


@dataclass(frozen=True, repr=False)
class NativeIdentity:
    scope_id: UUID
    scope: Scope
    intent_id: UUID
    intent_sha256: str
    operator_id: UUID
    service: Literal["mrml_admission_service"]
    acquisition_id: UUID
    request_id: UUID
    session_id: UUID
    attestation_id: UUID


@dataclass(frozen=True, repr=False)
class NativeCapture:
    authenticated_at: datetime
    started_at: datetime
    started_tick: float
    completed_at: datetime
    completed_tick: float
    dealing_enabled: NativeField[bool]
    account_scope: IGNativeAccountScope
    account: IGAccount
    account_timing: IGReadTiming
    market_v2: NativeField[IGNativeMarket]
    market_v2_timing: IGReadTiming
    market_v4: NativeField[IGNativeMarket]
    market_v4_timing: IGReadTiming
    positions: NativeField[tuple[IGPosition, ...]]
    positions_timing: IGReadTiming
    working_orders: NativeField[tuple[IGWorkingOrder, ...]]
    orders_timing: IGReadTiming
    coverage: Literal["ACCOUNT_WIDE_SEQUENTIAL"]


@dataclass(frozen=True, repr=False)
class DiagnosticResult:
    profile_version: str
    assessment_version: str
    limitations: tuple[str, ...]
    outcome: Literal["within_policy", "refused"]
    economics: MiniCandidateEconomics | None
    conversion: MiniCandidateConversion | None
    available_sek: Decimal | None
    required_sek: Decimal | None
    headroom_sek: Decimal | None
    remaining_validity: timedelta | None
    refusals: tuple[tuple[str, str], ...]
    operational_authorization: None


@dataclass(frozen=True, repr=False)
class NativeEvidence:
    contract: Literal["ig-demo-mini-native-evidence-v1"]
    collector: Literal["e2c-2c3a-v1"]
    identity: NativeIdentity
    canonical_intent: str
    intent: RestrictedMiniIntent
    policy_version: Literal["mini-diagnostic-policy-v1"]
    policy: MiniRiskPolicy
    policy_sha256: str
    capture: NativeCapture
    clock: MiniDiagnosticClock
    assessed_at: datetime
    record_before: datetime
    result: DiagnosticResult
    blockers: tuple[str, ...]


def restricted_intent(canonical: str) -> RestrictedMiniIntent:
    terms = _request_from_canonical(canonical, version=2)
    if (
        terms.side not in ("BUY", "SELL")
        or (
            terms.operation,
            terms.order_type,
            terms.instrument,
            terms.expiry,
            terms.currency,
            terms.quantity,
            terms.stop_distance,
            terms.stop_distance_unit,
        )
        != (
            "OPEN",
            "MARKET",
            MINI.epic,
            "-",
            "USD",
            Decimal("0.1"),
            Decimal(100),
            "CONVENTIONAL_PIPS",
        )
        or terms.guaranteed_stop is not False
        or terms.force_open is not True
        or any(
            value is not None
            for value in (
                terms.level,
                terms.stop_level,
                terms.limit_level,
                terms.limit_distance,
                terms.target_deal_id,
                terms.time_in_force,
            )
        )
    ):
        raise ValueError("Unsupported diagnostic intent")
    assert terms.stop_distance is not None
    direction: Literal["BUY", "SELL"] = "BUY" if terms.side == "BUY" else "SELL"
    return RestrictedMiniIntent(
        MiniOpenProposal(
            "demo",
            MINI.epic,
            direction,
            terms.quantity,
            "distance_pips",
            terms.stop_distance,
        ),
        "OPEN",
        "MARKET",
        "USD",
        False,
        None,
    )


def _validate_capture(evidence: NativeEvidence) -> None:
    capture, identity, clock = evidence.capture, evidence.identity, evidence.clock
    scope = IGNativeAccountScope(identity.scope, "SEK")
    if (
        capture.account_scope != scope
        or (scope.scope.provider, scope.scope.environment) != ("IG", "demo")
        or (
            capture.account.account_id,
            capture.account.currency,
            capture.account.account_type,
            capture.account.status,
            capture.account.active,
        )
        != (scope.scope.account_id, "SEK", "CFD", "ENABLED", True)
        or capture.account.active is not True
        or clock.relative_utc_error is not None
        or clock.evaluated_at != evidence.assessed_at
        or not capture.completed_at
        <= evidence.assessed_at
        < evidence.record_before
        <= capture.authenticated_at + timedelta(seconds=30)
        or not capture.completed_tick <= clock.evaluated_tick < 30
    ):
        raise ValueError("Native capture scope or assessment clock mismatch")
    wall, tick = capture.started_at, capture.started_tick
    if not capture.authenticated_at <= wall:
        raise ValueError("Native capture precedes authentication")
    for timing in (
        capture.account_timing,
        capture.market_v2_timing,
        capture.market_v4_timing,
        capture.positions_timing,
        capture.orders_timing,
    ):
        if not (
            wall <= timing.started_at <= timing.received_at <= capture.completed_at
            and tick
            <= timing.started_tick
            <= timing.received_tick
            <= capture.completed_tick
        ):
            raise ValueError("Invalid native capture chronology")
        wall, tick = timing.received_at, timing.received_tick
    for version, market, timing in (
        (2, capture.market_v2.value, capture.market_v2_timing),
        (4, capture.market_v4.value, capture.market_v4_timing),
    ):
        if market is None:
            continue
        if (
            (market.epic, market.instrument_type, market.version)
            != (MINI.epic, MINI.instrument_type, version)
            or market.timing != timing
            or market.account_scope != scope
            or market.currencies.received_at != timing.received_at
            or (market.v2_details is not None) != (version == 2)
            or (market.v4_quote is not None) != (version == 4)
        ):
            raise ValueError("Native market binding mismatch")
        if market.v4_quote is not None:
            stamp = market.v4_quote.timestamp
            if (
                not 10**12 <= stamp.native_milliseconds < 10**13
                or stamp.utc
                != datetime(1970, 1, 1, tzinfo=UTC)
                + timedelta(milliseconds=stamp.native_milliseconds)
                or stamp.apparent_age != timing.received_at - stamp.utc
            ):
                raise ValueError("Native quote timestamp binding mismatch")
    for inventory in (capture.positions, capture.working_orders):
        if inventory.value is not None and (
            inventory.status != "available"
            or len({row.deal_id for row in inventory.value}) != len(inventory.value)
        ):
            raise ValueError("Invalid native inventory coverage")


def diagnostic_result(
    capture: NativeCapture,
    intent: RestrictedMiniIntent,
    policy: MiniRiskPolicy,
    clock: MiniDiagnosticClock,
) -> DiagnosticResult:
    exposure = None
    if capture.positions.value is not None and capture.working_orders.value is not None:
        exposure = IGNativeExposure(
            capture.account,
            capture.account_scope,
            capture.account_timing,
            capture.positions.value,
            capture.working_orders.value,
            capture.positions_timing,
            capture.orders_timing,
        )
    result = assess_restricted_mini_open_v1(
        intent,
        expected_scope=capture.account_scope.scope,
        policy=policy,
        clock=clock,
        market_v2=capture.market_v2.value,
        market_v4=capture.market_v4.value,
        exposure=exposure,
    )
    entitlement = capture.dealing_enabled
    refusals: tuple[tuple[str, str], ...] = result.refusals
    if entitlement.status == "available" and entitlement.value is False:
        refusals += (("session_dealing_permission", "disabled"),)
    elif entitlement.status != "available" or entitlement.value is not True:
        reason = (
            entitlement.status
            if entitlement.status in ("missing", "malformed")
            else "unsupported"
        )
        refusals += (("session_dealing_permission", reason),)
    return DiagnosticResult(
        result.profile_version,
        result.assessment_version,
        result.limitations,
        "refused" if refusals else "within_policy",
        result.economics,
        result.conversion,
        result.available_sek,
        result.required_sek,
        result.headroom_sek,
        None if refusals else result.remaining_validity,
        refusals,
        None,
    )


# Exact field lists for native-v1. The shared v2 market subtree has the same
# reviewed field inventory as acquisition v1, with this contract's own codec.
_FIELDS = {
    NativeField: "status value",
    NativeRule: "value unit",
    MarginBand: "currency margin_percent minimum maximum",
    OrderCurrency: "code default",
    IGExecutionMarket: "epic instrument_type expiry size_unit size_increment "
    "size_precision "
    "contract_size lot_size currencies market_status native_bid native_offer "
    "native_update_time native_delay market_order_preference force_open_allowed "
    "stops_limits_allowed controlled_risk_allowed minimum_deal_size "
    "minimum_normal_stop_or_limit minimum_controlled_risk_stop maximum_stop_or_limit "
    "minimum_step_distance limited_risk_premium slippage_factor margin_factor "
    "margin_factor_unit margin_bands quote_decimal_places_factor scaling_factor "
    "one_pip_means value_of_one_pip",
    Scope: "provider environment account_id",
    NativeIdentity: "scope_id scope intent_id intent_sha256 operator_id service "
    "acquisition_id request_id session_id attestation_id",
    NativeCapture: "authenticated_at started_at started_tick completed_at "
    "completed_tick dealing_enabled account_scope account account_timing market_v2 "
    "market_v2_timing market_v4 market_v4_timing positions positions_timing "
    "working_orders orders_timing coverage",
    DiagnosticResult: "profile_version assessment_version limitations outcome "
    "economics conversion available_sek required_sek headroom_sek remaining_validity "
    "refusals operational_authorization",
    NativeEvidence: "contract collector identity canonical_intent intent "
    "policy_version policy policy_sha256 capture clock assessed_at record_before "
    "result blockers",
    IGAccount: "account_id currency account_type status balances active",
    IGAccountBalance: "balance available deposit profit_loss",
    IGNativeAccountScope: "scope currency",
    IGReadTiming: "started_at received_at started_tick received_tick",
    IGNativeMarket: "version timing epic instrument_name instrument_type size_unit "
    "contract_size lot_size currencies market_status delay scaling_factor "
    "decimal_places_factor v2_details v4_quote",
    IGCurrencyObservation: "account_scope received_at currencies",
    IGNativeCurrency: "code base_exchange_rate exchange_rate is_default symbol",
    IGMarketV4Quote: "timestamp price_ladder currency_ladders",
    IGQuoteTimestamp: "native_milliseconds utc apparent_age",
    IGPriceLevel: "bid ask",
    IGCurrencyLadder: "currency bid_sizes ask_sizes",
    IGPosition: "deal_id epic direction size deal_reference status open_level "
    "created_date created_date_utc booked_terms",
    IGBookedPositionTerms: "contract_size currency stop_level limit_level "
    "controlled_risk trailing_step trailing_stop_distance market",
    IGEmbeddedMarket: "bid offer market_status update_time delay scaling_factor "
    "instrument_name instrument_type",
    IGWorkingOrder: "deal_id epic direction size deal_reference status order_type "
    "time_in_force order_level created_date created_date_utc good_till_date "
    "attached_terms",
    IGWorkingOrderTerms: "currency_code guaranteed_stop stop_distance limit_distance "
    "good_till_date_iso",
    MiniRiskPolicy: "policy_id max_gross_eur max_margin_sek max_stressed_stop_sek "
    "max_spread_points price_stress_points fx_stress_fraction reserve_sek "
    "balance_tolerance_sek max_quote_age max_receipt_age max_fx_receipt_age "
    "max_acquisition_span max_clock_error",
    MiniDiagnosticClock: "evaluated_at evaluated_tick relative_utc_error",
    RestrictedMiniIntent: "proposal action order_type order_currency trailing_stop "
    "take_profit",
    MiniOpenProposal: "environment epic direction contracts stop_mode stop_value "
    "guaranteed_stop",
    MiniCandidateEconomics: "reference_side native_reference conventional_usd_per_eur "
    "stop_distance_points candidate_native_stop_level gross_eur notional_usd "
    "pip_value_usd spread_points margin_usd nominal_stop_usd",
    MiniCandidateConversion: "usd_base_exchange_rate sek_per_usd margin_sek "
    "nominal_stop_sek stressed_margin_sek stressed_stop_sek",
}


def _schema(model: type) -> dict[str, Any]:
    names = _FIELDS[model].split()
    if tuple(names) != tuple(field.name for field in fields(model)):
        raise ValueError("Unreviewed native evidence schema")
    hints = get_type_hints(model)
    return {name: hints[name] for name in names}


_SCHEMAS = {model: _schema(model) for model in _FIELDS}


def _schema_digest() -> str:
    fields_by_model = {
        model.__name__: {name: str(hint) for name, hint in schema.items()}
        for model, schema in _SCHEMAS.items()
    }
    encoded = json.dumps(fields_by_model, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("ascii")).hexdigest()


# Keep the reviewed runtime types stable as well as the field names.
# A changed shared model needs a compatible v1 projection before it can evolve.
if (
    _schema_digest()
    != "5aa6ef6678a3d89d4e0f83dc57ff71ee1312a163bf99a0d9a96394ca5dea501a"
):
    raise ValueError("Incompatible native-v1 evidence field types")


def _decimal(value: Decimal) -> str:
    if (
        not value.is_finite()
        or abs(value.adjusted()) > 1200
        or len(value.as_tuple().digits) > 1200
        or abs(int(value.as_tuple().exponent)) > 1200
    ):
        raise ValueError("Unsupported native evidence decimal")
    return str(value)


def _project(value: Any) -> Any:
    model = type(value)
    if model in (bool, type(None)):
        return value
    if model is str and len(value) <= 8192 and value.isprintable():
        return value
    if model is int and abs(value) < 10**17:
        return value
    if model is Decimal:
        return _decimal(value)
    if model is UUID and value.int:
        return str(value)
    if model is datetime and value.utcoffset() == timedelta(0):
        return _timestamp(value)
    if model is timedelta:
        return (value.days * 86400 + value.seconds) * 1_000_000 + value.microseconds
    if model is float and math.isfinite(value) and 0 <= value <= 30:
        return value.hex()
    if model is tuple and len(value) <= 100:
        return [_project(item) for item in value]
    if model in _FIELDS:
        return {key: _project(getattr(value, key)) for key in _SCHEMAS[model]}
    raise ValueError("Unsupported native evidence value")


def _restore(value: Any, model: Any) -> Any:
    origin, args = get_origin(model), get_args(model)
    if origin is types.UnionType:
        for option in args:
            try:
                return _restore(value, option)
            except ValueError:
                continue
        raise ValueError("Unsupported native evidence union")
    if origin is Literal:
        if any(type(value) is type(option) and value == option for option in args):
            return value
    elif origin is tuple and type(value) is list and len(value) <= 100:
        if args[1:] == (Ellipsis,):
            return tuple(_restore(item, args[0]) for item in value)
        if len(args) == len(value):
            return tuple(
                _restore(item, item_type)
                for item, item_type in zip(value, args, strict=True)
            )
    elif model in (str, bool, int, type(None)) and type(value) is model:
        return value
    elif model in (Decimal, UUID, datetime, float) and type(value) is str:
        try:
            if model is Decimal:
                return Decimal(value)
            if model is datetime:
                return datetime.fromisoformat(value)
            if model is float:
                return float.fromhex(value)
            return UUID(value)
        except (ArithmeticError, ValueError):
            raise ValueError("Invalid native evidence scalar") from None
    elif model is timedelta and type(value) is int and abs(value) < 10**17:
        return timedelta(microseconds=value)
    elif (record := origin or model) in _FIELDS and type(value) is dict:
        schema = _SCHEMAS[record]
        if value.keys() == schema.keys():
            if record is NativeField:
                status = _restore(value["status"], schema["status"])
                present = value["value"] is not None
                if (status == "available" and not present) or (
                    present and status not in ("available", "ambiguous")
                ):
                    raise ValueError("Inconsistent native field availability")
                return NativeField(
                    status, _restore(value["value"], args[0]) if present else None
                )
            return record(
                **{key: _restore(value[key], hint) for key, hint in schema.items()}
            )
    raise ValueError("Unsupported native evidence field")


def _encode(value: Any) -> str:
    return json.dumps(
        _project(value), sort_keys=True, separators=(",", ":"), ensure_ascii=True
    )


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def encode_policy(policy: MiniRiskPolicy) -> str:
    return f'["{POLICY_ENCODING}",{_encode(policy)}]'


def policy_digest(policy: MiniRiskPolicy) -> str:
    return digest(encode_policy(policy))


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate native evidence field")
    return result


def decode_policy(canonical: str, expected_digest: str) -> MiniRiskPolicy:
    """Decode the exact immutable bytes used by native evidence v1."""
    try:
        if len(canonical) > MAX_BYTES or digest(canonical) != expected_digest:
            raise ValueError
        version, data = json.loads(canonical, object_pairs_hook=_unique_pairs)
        if version != POLICY_ENCODING:
            raise ValueError
        policy: MiniRiskPolicy = _restore(data, MiniRiskPolicy)
        if encode_policy(policy) == canonical:
            return policy
    except (ArithmeticError, RecursionError, TypeError, ValueError):
        pass
    raise ValueError("Invalid canonical Mini risk policy")


def decode_native_evidence(canonical: str, expected_digest: str) -> NativeEvidence:
    """Verify immutable bytes and reproduce the historical diagnostic result."""
    if len(canonical) > MAX_BYTES or digest(canonical) != expected_digest:
        raise ValueError("Native evidence digest mismatch")
    try:
        evidence: NativeEvidence = _restore(
            json.loads(canonical, object_pairs_hook=_unique_pairs), NativeEvidence
        )
        _validate_capture(evidence)
        if (
            _encode(evidence) != canonical
            or evidence.policy_sha256 != policy_digest(evidence.policy)
            or evidence.identity.intent_sha256 != digest(evidence.canonical_intent)
            or _encode(evidence.intent)
            != _encode(restricted_intent(evidence.canonical_intent))
            or evidence.blockers != BLOCKERS
            or _encode(evidence.result)
            != _encode(
                diagnostic_result(
                    evidence.capture, evidence.intent, evidence.policy, evidence.clock
                )
            )
        ):
            raise ValueError("Native evidence binding mismatch")
    except (RecursionError, ArithmeticError, IndexError, KeyError, TypeError):
        raise ValueError("Invalid native evidence encoding") from None
    return evidence


def encode_native_evidence(evidence: NativeEvidence) -> str:
    canonical = _encode(evidence)
    decode_native_evidence(canonical, digest(canonical))
    return canonical
