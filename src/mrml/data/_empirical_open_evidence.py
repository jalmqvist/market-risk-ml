"""Versioned replay for the protected empirical OPEN transcript."""

import json
from dataclasses import dataclass, fields, is_dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from functools import cache
from math import isfinite
from types import UnionType
from typing import Any, Literal, get_args, get_origin, get_type_hints
from uuid import UUID

from mrml.broker.evidence import AffectedDeal, Confirmation, Provenance
from mrml.data.ig import IGNativeExposure
from mrml.data.ig_broker_state import (
    IGAffectedDeal,
    IGConfirmation,
    IGSessionObservation,
)
from mrml.data.ig_empirical_eligibility import (
    ActionTerms,
    Eligibility,
    EmpiricalCapture,
    ObservationBinding,
    SyntheticOpening,
    evaluate_empirical,
)
from mrml.data.ig_execution_market import NativeField
from mrml.data.ig_native_market import IGReadTiming
from mrml.data.protected_acquisition import AcquisitionRefused
from mrml.data.protected_native_evidence import _SCHEMAS, _unique_pairs, digest

_KINDS = (
    "authentication",
    "session_before",
    "account",
    "market_v2",
    "quote",
    "positions",
    "orders",
    "session_after",
)


@dataclass(frozen=True)
class PhysicalRead:
    kind: str
    request_id: UUID
    receipt_id: UUID
    timing: IGReadTiming


def canonical(value: Any) -> str:
    def encode(item: Any) -> Any:
        if is_dataclass(item):
            return {field.name: getattr(item, field.name) for field in fields(item)}
        if isinstance(item, (datetime, Decimal, UUID)):
            return str(item)
        if isinstance(item, timedelta):
            return item // timedelta(microseconds=1)
        raise TypeError("Unsupported empirical evidence")

    return json.dumps(
        value, default=encode, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


@cache
def _hints(model: type) -> dict[str, Any]:
    if model in _SCHEMAS:
        return _SCHEMAS[model]
    if model in (
        PhysicalRead,
        AffectedDeal,
        Confirmation,
        Provenance,
        ActionTerms,
        EmpiricalCapture,
        Eligibility,
        ObservationBinding,
        SyntheticOpening,
        IGNativeExposure,
        IGAffectedDeal,
        IGConfirmation,
        IGSessionObservation,
    ):
        hints = get_type_hints(model)
        return {field.name: hints[field.name] for field in fields(model)}
    raise ValueError("Unsupported empirical evidence shape")


def _decode(value: Any, model: Any) -> Any:
    origin, args = get_origin(model), get_args(model)
    if origin is UnionType:
        for option in args:
            try:
                return _decode(value, option)
            except ValueError:
                continue
    elif origin is Literal:
        if any(type(value) is type(item) and value == item for item in args):
            return value
    elif origin is tuple and type(value) is list and len(value) <= 100:
        if args[1:] == (Ellipsis,):
            return tuple(_decode(item, args[0]) for item in value)
        if len(args) == len(value):
            return tuple(_decode(item, t) for item, t in zip(value, args, strict=True))
    elif model in (bool, int, str, type(None)) and type(value) is model:
        return value
    elif model is float and type(value) is float and isfinite(value):
        return value
    elif model is timedelta and type(value) is int:
        return timedelta(microseconds=value)
    elif type(value) is str and model in (datetime, UUID, Decimal):
        if model is datetime:
            parsed = datetime.fromisoformat(value)
            if parsed.utcoffset() == timedelta(0):
                return parsed
        if model is UUID:
            parsed_uuid = UUID(value)
            if parsed_uuid.int:
                return parsed_uuid
        if model is Decimal:
            number = Decimal(value)
            if number.is_finite():
                return number
    elif type(value) is dict:
        record = origin or model
        hints = _hints(record)
        if value.keys() == hints.keys():
            if record is NativeField:
                status = _decode(value["status"], hints["status"])
                present = value["value"] is not None
                if (status == "available" and not present) or (
                    present and status not in ("available", "ambiguous")
                ):
                    raise ValueError("Inconsistent empirical native field")
                return NativeField(
                    status, _decode(value["value"], args[0]) if present else None
                )
            return record(
                **{key: _decode(value[key], hint) for key, hint in hints.items()}
            )
    raise ValueError("Malformed empirical evidence field")


def _ordered(timing: IGReadTiming) -> bool:
    return timing.started_at <= timing.received_at and (
        0 <= timing.started_tick <= timing.received_tick
    )


def _contains(frame: IGReadTiming, read: IGReadTiming) -> bool:
    return (
        frame.started_at <= read.started_at <= read.received_at <= frame.received_at
        and frame.started_tick
        <= read.started_tick
        <= read.received_tick
        <= frame.received_tick
    )


def _provenance(capture: EmpiricalCapture, reads: tuple[PhysicalRead, ...]) -> None:
    if (
        tuple(read.kind for read in reads) != _KINDS
        or len({read.receipt_id for read in reads}) != len(reads)
        or len({read.request_id for read in reads}) != len(reads)
        or any(not _ordered(read.timing) for read in reads)
        or any(
            a.timing.received_at > b.timing.started_at
            or a.timing.received_tick > b.timing.started_tick
            for a, b in zip(reads, reads[1:], strict=False)
        )
        or not _contains(capture.acquisition, reads[-1].timing)
        or capture.previous_quote is not None
        or capture.previous_binding is not None
        or capture.quote != capture.fx
    ):
        raise ValueError("Physical empirical provenance refused")
    actual = {read.kind: read for read in reads}
    if sorted(binding.kind for binding in capture.observations) != [
        "account",
        "fx",
        "market_v2",
        "orders",
        "positions",
        "quote",
    ]:
        raise ValueError("Empirical observation coverage refused")
    for binding in capture.observations:
        source = actual["quote" if binding.kind == "fx" else binding.kind]
        if binding.receipt_id != source.receipt_id or not _contains(
            binding.timing, source.timing
        ):
            raise ValueError("Empirical observation receipt binding refused")


def decode_close_predecessor(binding: dict[str, Any]) -> SyntheticOpening:
    try:
        confirmation = _decode(binding["confirmation"], Confirmation)
        return SyntheticOpening(UUID(binding["authorization"]), confirmation)
    except (ValueError, KeyError, TypeError, ArithmeticError):
        raise AcquisitionRefused(
            "Protected empirical CLOSE predecessor refused"
        ) from None


def replay_empirical_open(
    document: str,
    sha256: str,
    *,
    expected_action: ActionTerms,
    capture: EmpiricalCapture | None = None,
    reads: tuple[PhysicalRead, ...] | None = None,
    predecessor: dict[str, Any] | None = None,
    lane: str = "connected-synthetic",
) -> Eligibility:
    try:
        if not 0 < len(document) <= 130000 or digest(document) != sha256:
            raise ValueError("Empirical evidence digest mismatch")
        data = json.loads(document, object_pairs_hook=_unique_pairs)
        if (
            type(data) is not dict
            or set(data)
            != {
                "contract",
                "manifest",
                "purpose",
                "lane",
                "evaluator",
                "action",
                "policy_id",
                "policy_approved_at",
                "policy_canonical",
                "capture",
                "physical_reads",
                "true_source_age_verified",
                "broker_relative_utc_error_bound",
                "evaluated_at",
                "evaluated_tick",
                "effective_before",
                "database_before",
                "eligibility",
            }
            | ({"predecessor"} if predecessor is not None else set())
            or canonical(data) != document
            or data["contract"]
            != (
                "protected-empirical-close-v1"
                if predecessor is not None
                else "protected-empirical-open-v1"
            )
            or data.get("predecessor") != predecessor
            or data["purpose"] != "BOUNDED_DEMO_LIFECYCLE"
            or data["lane"] != lane
            or data["manifest"].get("lane", "connected-synthetic") != lane
            or data["evaluator"] != "mini-empirical-eligibility-v1"
            or data["true_source_age_verified"] is not False
            or data["broker_relative_utc_error_bound"] is not None
        ):
            raise ValueError("Empirical evidence contract mismatch")
        action = _decode(data["action"], ActionTerms)
        source = _decode(data["capture"], EmpiricalCapture)
        physical = _decode(data["physical_reads"], tuple[PhysicalRead, ...])
        if (
            action != expected_action
            or source.scope != action.scope
            or str(source.session.generation) != data["manifest"]["session"]
            or (capture is not None and canonical(source) != canonical(capture))
            or (reads is not None and physical != reads)
        ):
            raise ValueError("Original empirical evidence mismatch")
        _provenance(source, physical)
        now = _decode(data["evaluated_at"], datetime)
        tick = _decode(data["evaluated_tick"], float)
        database_before = _decode(data["database_before"], datetime)
        if database_before != action.expires_at:
            raise ValueError("Original database deadline mismatch")
        result = evaluate_empirical(
            canonical_policy=data["policy_canonical"],
            action=action,
            expected_scope=expected_action.scope,
            capture=source,
            now=now,
            tick=tick,
            database_before=database_before,
            predecessor=decode_close_predecessor(predecessor) if predecessor else None,
        )
        if (
            not result.eligible
            or result.policy_sha256 != action.policy_sha256
            or result.valid_before is None
            or result.monotonic_before is None
            or canonical(result) != canonical(data["eligibility"])
        ):
            raise ValueError("Empirical evaluation replay mismatch")
        remaining = result.monotonic_before - Decimal(str(tick))
        before = min(
            result.valid_before,
            now + timedelta(microseconds=int(remaining * 1_000_000)),
        )
        if before != _decode(data["effective_before"], datetime):
            raise ValueError("Original effective deadline mismatch")
        return result
    except (ValueError, KeyError, TypeError, ArithmeticError, IndexError):
        raise AcquisitionRefused(
            "Protected empirical evidence replay refused"
        ) from None
