"""Private IG demo acquisition boundary for a separately deployed OS service."""

from __future__ import annotations

import json
import os
import re
import socket
import stat
import struct
from collections.abc import Callable, Mapping
from dataclasses import dataclass, fields, is_dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from threading import Lock
from time import monotonic
from typing import TypeVar
from uuid import UUID, uuid4

import psycopg
from requests.exceptions import RequestException

from mrml.broker.gate import MAX_AGE
from mrml.data.ig import (
    IGError,
    IGExecutionCapture,
    validate_deal_id,
    validate_deal_reference,
)
from mrml.data.ig_broker_state import IGAccountBalance, IGPosition, IGWorkingOrder
from mrml.data.ig_demo_execution_evidence import (
    _DemoExecutionEvidence,
    acquire_demo_execution_evidence,
)
from mrml.data.ig_eurusd_mini import MINI
from mrml.data.ig_execution_market import (
    IGExecutionMarket,
    MarginBand,
    NativeField,
    NativeRule,
    OrderCurrency,
)

_WriteResult = TypeVar("_WriteResult")


class AcquisitionRefused(RuntimeError):
    """The protected request could not collect admissible evidence."""


@dataclass(frozen=True)
class AcquisitionIdentity:
    acquisition: UUID
    request: UUID
    session: UUID
    attestation: UUID


class AcquisitionWriteUnconfirmed(RuntimeError):
    """A persistence attempt must be reconciled before another is allowed."""

    def __init__(self, identity: AcquisitionIdentity) -> None:
        super().__init__("Protected acquisition write unconfirmed")
        self.identity = identity


@dataclass(frozen=True, repr=False)
class ProtectedAcquisitionConfig:
    """Loaded only by the trusted service bootstrap, outside the request path."""

    database_dsn: str
    account_id: str
    api_key: str
    username: str
    password: str
    operators: Mapping[int, UUID]
    state_directory: Path


def _operator(peer: socket.socket, operators: Mapping[int, UUID]) -> UUID:
    try:
        if type(peer) is not socket.socket or peer.family != socket.AF_UNIX:
            raise OSError
        peer.getpeername()
        credentials = peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        _, uid, _ = struct.unpack("=iII", credentials)
        principal = operators[uid]
        if type(principal) is UUID and principal.int:
            return principal
    except (AttributeError, KeyError, OSError, struct.error):
        pass
    raise AcquisitionRefused("Protected operator identity unavailable")


class ProtectedAcquisitionService:
    """Use only inside the isolated process. The dispatcher supplies its OS peer."""

    def __init__(self, config: ProtectedAcquisitionConfig) -> None:
        self._config = config
        self._operators = dict(config.operators)
        self._pending = config.state_directory / "pending-acquisition.json"
        self._lock = Lock()
        self._unconfirmed: AcquisitionIdentity | None = None

    def acquire(self, intent: UUID, peer: socket.socket) -> AcquisitionIdentity:
        if type(intent) is not UUID:
            raise AcquisitionRefused("Protected acquisition requires an intent UUID")
        operator = _operator(peer, self._operators)
        with self._lock:
            if self._unconfirmed is not None:
                raise AcquisitionWriteUnconfirmed(self._unconfirmed)
            self._require_clear_state()
            return self._acquire(intent, operator)

    def _require_clear_state(self) -> None:
        try:
            directory = self._pending.parent.stat()
            if (
                stat.S_ISDIR(directory.st_mode)
                and directory.st_uid == os.geteuid()
                and not (directory.st_mode & 0o077)
            ):
                try:
                    record = json.loads(self._pending.read_bytes())
                except FileNotFoundError:
                    return
                identity = AcquisitionIdentity(
                    UUID(record["acquisition"]),
                    UUID(record["request"]),
                    UUID(record["session"]),
                    UUID(record["attestation"]),
                )
                raise AcquisitionWriteUnconfirmed(identity)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
        raise AcquisitionRefused("Protected acquisition recovery state unavailable")

    def _acquire(self, intent: UUID, operator: UUID) -> AcquisitionIdentity:
        config = self._config
        try:
            with psycopg.connect(config.database_dsn, autocommit=True) as db:
                row = db.execute(
                    "SELECT account_id FROM mrml_acquisition_api.resolve_intent(%s)",
                    (intent,),
                ).fetchone()
            if row is None or row[0] != config.account_id:
                raise AcquisitionRefused("Protected acquisition account refused")
            identity = AcquisitionIdentity(uuid4(), uuid4(), uuid4(), uuid4())
            capture = acquire_demo_execution_evidence(
                environment="demo",
                account_id=config.account_id,
                api_key=config.api_key,
                username=config.username,
                password=config.password,
            )
            evidence = _canonical_evidence(capture, intent, operator, identity)
        except (
            psycopg.Error,
            IGError,
            RequestException,
            ValueError,
            AcquisitionRefused,
        ):
            # Leave the exception handler before raising. Even the exception
            # context should not retain a payload or connection diagnostics.
            pass
        else:
            return self._persist(intent, operator, identity, capture.capture, evidence)
        raise AcquisitionRefused("Protected acquisition refused")

    def _persist(
        self,
        intent: UUID,
        operator: UUID,
        identity: AcquisitionIdentity,
        capture: IGExecutionCapture,
        evidence: str,
    ) -> AcquisitionIdentity:
        def write() -> bool:
            with psycopg.connect(self._config.database_dsn) as db:
                db.execute("SET LOCAL synchronous_commit = on")
                fresh = _fresh_for_write(capture)
                if fresh:
                    _record_capture(db, intent, operator, identity, evidence)
            return fresh

        if not self._write_with_marker(intent, identity, write):
            raise AcquisitionRefused("Protected acquisition capture is stale")
        return identity

    def _write_with_marker(
        self,
        intent: UUID,
        identity: AcquisitionIdentity,
        write: Callable[[], _WriteResult],
        *,
        contract: str | None = None,
        evidence_digest: str | None = None,
    ) -> _WriteResult:
        try:
            with self._pending.open("x", encoding="ascii") as marker:
                json.dump(
                    {
                        "intent": str(intent),
                        **(
                            {"contract": contract, "sha256": evidence_digest}
                            if contract is not None
                            else {}
                        ),
                        **{
                            field.name: str(getattr(identity, field.name))
                            for field in fields(identity)
                        },
                    },
                    marker,
                )
                marker.flush()
                os.fsync(marker.fileno())
            self._sync_state_directory()
        except FileExistsError:
            self._require_clear_state()
            raise AcquisitionRefused(
                "Protected acquisition recovery state conflicted"
            ) from None
        except OSError:
            self._unconfirmed = identity
        else:
            try:
                result = write()
                self._pending.unlink()
                self._sync_state_directory()
            except (OSError, psycopg.Error, AcquisitionRefused):
                self._unconfirmed = identity
            else:
                return result
        raise AcquisitionWriteUnconfirmed(identity)

    def _sync_state_directory(self) -> None:
        directory = os.open(self._pending.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)


def _record_capture(
    db: psycopg.Connection,
    intent: UUID,
    operator: UUID,
    identity: AcquisitionIdentity,
    evidence: str,
) -> None:
    """Persist through the protected function in the caller's transaction."""
    if db.autocommit:
        raise AcquisitionRefused("Protected capture requires an owned transaction")
    db.execute(
        "SELECT mrml_acquisition_api.record_capture(%s,%s,%s,%s,%s,%s,%s)",
        (
            intent,
            identity.acquisition,
            identity.request,
            identity.session,
            identity.attestation,
            operator,
            evidence,
        ),
    )


def _local_deadline(capture: IGExecutionCapture) -> datetime:
    return min(
        capture.session.authenticated_at + MAX_AGE,
        capture.finished_at
        + MAX_AGE
        - timedelta(microseconds=int(capture.session_age_seconds * 1_000_000 + 1)),
    )


def _fresh_for_write(capture: IGExecutionCapture) -> bool:
    return _remaining_capture_age(capture) is not None


def _remaining_capture_age(
    capture: IGExecutionCapture, *, tick: float | None = None
) -> timedelta | None:
    elapsed = (
        monotonic() if tick is None else tick
    ) - capture.session.authenticated_tick
    now = datetime.now(UTC)
    if (
        capture.session.authenticated_at
        <= capture.finished_at
        <= now
        < _local_deadline(capture)
        and 0 <= capture.session_age_seconds <= elapsed < MAX_AGE.total_seconds()
    ):
        return MAX_AGE - timedelta(microseconds=int(elapsed * 1_000_000 + 1))
    return None


# Version 1 accepts only fields reviewed against the E2A typed parsers.
_REVIEWED_FIELDS: dict[type, tuple[str, ...]] = {
    IGAccountBalance: ("balance", "available", "deposit", "profit_loss"),
    NativeField: ("status", "value"),
    NativeRule: ("value", "unit"),
    MarginBand: ("currency", "margin_percent", "minimum", "maximum"),
    OrderCurrency: ("code", "default"),
    IGExecutionMarket: (
        "epic",
        "instrument_type",
        "expiry",
        "size_unit",
        "size_increment",
        "size_precision",
        "contract_size",
        "lot_size",
        "currencies",
        "market_status",
        "native_bid",
        "native_offer",
        "native_update_time",
        "native_delay",
        "market_order_preference",
        "force_open_allowed",
        "stops_limits_allowed",
        "controlled_risk_allowed",
        "minimum_deal_size",
        "minimum_normal_stop_or_limit",
        "minimum_controlled_risk_stop",
        "maximum_stop_or_limit",
        "minimum_step_distance",
        "limited_risk_premium",
        "slippage_factor",
        "margin_factor",
        "margin_factor_unit",
        "margin_bands",
        "quote_decimal_places_factor",
        "scaling_factor",
        "one_pip_means",
        "value_of_one_pip",
    ),
}


def _reviewed_value(value: object) -> object:
    if type(value) in (str, bool, int, Decimal, type(None)):
        return value
    if isinstance(value, tuple):
        return [_reviewed_value(item) for item in value]
    model = type(value)
    expected = _REVIEWED_FIELDS.get(model)
    if (
        expected is None
        or not is_dataclass(model)
        or tuple(field.name for field in fields(model)) != expected
    ):
        raise AcquisitionRefused("Unreviewed acquisition evidence schema")
    return {key: _reviewed_value(getattr(value, key)) for key in expected}


def _timestamp(value: datetime) -> str:
    if value.tzinfo is None:
        raise ValueError("Missing timezone")
    return (
        value.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")
    )


def _json_value(value: object) -> str:
    """Canonical JSON with exact fixed-point numeric tokens and sorted keys."""
    if isinstance(value, Decimal):
        if not value.is_finite() or abs(value.adjusted()) > 1000:
            raise ValueError("Invalid acquisition decimal")
        return format(value.copy_abs() if value.is_zero() else value, "f")
    if isinstance(value, dict):
        return (
            "{"
            + ",".join(
                _json_value(key) + ":" + _json_value(value[key])
                for key in sorted(value)
            )
            + "}"
        )
    if isinstance(value, (tuple, list)):
        return "[" + ",".join(map(_json_value, value)) + "]"
    return json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(",", ":"))


def _broker_date(value: str | None) -> str | None:
    if (
        value is None
        or re.fullmatch(
            r"\d{4}[-/]\d{2}[-/]\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z)?",
            value,
            flags=re.ASCII,
        )
        is None
    ):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("/", "-"))
    except ValueError:
        return None
    return parsed.isoformat(timespec="microseconds").replace("+00:00", "Z")


def _exposure(row: IGPosition | IGWorkingOrder) -> dict[str, object]:
    validate_deal_id(row.deal_id)
    reference = row.deal_reference
    if reference is not None:
        try:
            validate_deal_reference(reference)
        except ValueError:
            reference = None
    result = {
        "deal_id": row.deal_id,
        "epic": row.epic,
        "side": row.direction,
        "quantity": row.size,
        "deal_reference": reference,
        "status": row.status if row.status in {"OPEN", "WORKING", "ACTIVE"} else None,
        "created_date": _broker_date(row.created_date),
        "created_date_utc": _broker_date(row.created_date_utc),
    }
    if isinstance(row, IGPosition):
        return dict(result, open_level=row.open_level)
    return dict(
        result,
        order_level=row.order_level,
        order_type=row.order_type if row.order_type in {"STOP", "LIMIT"} else None,
        time_in_force=row.time_in_force
        if row.time_in_force
        in {
            "GOOD_TILL_CANCELLED",
            "GOOD_TILL_DATE",
        }
        else None,
        good_till_date=_broker_date(row.good_till_date),
    )


def _canonical_evidence(
    evidence: _DemoExecutionEvidence,
    intent: UUID,
    operator: UUID,
    identity: AcquisitionIdentity,
) -> str:
    capture = evidence.capture
    account, session = capture.account, capture.session
    positions, orders = capture.positions, capture.working_orders
    if (
        evidence.scope.provider != "IG"
        or evidence.scope.environment != "demo"
        or account.account_id != evidence.scope.account_id
        or account.active is not True
        or account.account_type != "CFD"
        or account.currency != MINI.account_currency
        or capture.market.epic != MINI.epic
        or len(capture.position_rows) != positions.count
        or len(capture.working_order_rows) != orders.count
    ):
        raise AcquisitionRefused("Protected acquisition capture binding refused")
    local_deadline = _local_deadline(capture)
    if not capture.finished_at < local_deadline:
        raise AcquisitionRefused("Protected acquisition capture is stale")
    return _json_value(
        {
            "version": 1,
            "collector": "E2A-1",
            "profile": "EURUSD-MINI-DIAGNOSTIC-1",
            "identity": {
                "provider": "IG",
                "environment": "demo",
                "account": account.account_id,
                "epic": MINI.epic,
                "intent": str(intent),
                "operator": str(operator),
                "acquisition": str(identity.acquisition),
                "request": str(identity.request),
                "session": str(identity.session),
            },
            "local_session_closed": True,
            "dealing_entitlement": (
                "MALFORMED"
                if session.dealing_enabled_malformed
                else {None: "MISSING", True: "ENABLED", False: "DISABLED"}[
                    session.dealing_enabled
                ]
            ),
            "account": {
                "active": True,
                "status": account.status
                if account.status
                in {
                    "ENABLED",
                    "DISABLED",
                    "SUSPENDED",
                }
                else None,
                "currency": account.currency,
                "type": account.account_type,
                "balances": _reviewed_value(account.balances),
            },
            "timing": {
                "authenticated": _timestamp(session.authenticated_at),
                "started": _timestamp(capture.started_at),
                "account_started": _timestamp(capture.account_started_at),
                "account_received": _timestamp(capture.account_observed_at),
                "market_started": _timestamp(capture.market_started_at),
                "market_received": _timestamp(capture.market_observed_at),
                "positions_started": _timestamp(positions.started_at),
                "positions_received": _timestamp(positions.observed_at),
                "orders_started": _timestamp(orders.started_at),
                "orders_received": _timestamp(orders.observed_at),
                "captured": _timestamp(capture.finished_at),
                "local_valid_until": _timestamp(local_deadline),
                "broker_quote_at": None,
            },
            "monotonic_elapsed_seconds": {
                "positions": Decimal(str(positions.elapsed_seconds)),
                "orders": Decimal(str(orders.elapsed_seconds)),
                "exposure_span": Decimal(str(capture.exposure_span_seconds)),
                "exposure_age": Decimal(str(capture.exposure_age_seconds)),
                "session_age": Decimal(str(capture.session_age_seconds)),
            },
            "coverage": "ACCOUNT_WIDE_SEQUENTIAL",
            "positions_count": positions.count,
            "orders_count": orders.count,
            "positions": [_exposure(row) for row in capture.position_rows],
            "working_orders": [_exposure(row) for row in capture.working_order_rows],
            "market": _reviewed_value(capture.market),
            "limitations": [
                *evidence.blockers,
                "sequential_non_atomic_exposure",
                "broker_timestamps_unverified",
                "local_session_closed_at_collection_completion",
                "unrecognized_optional_exposure_fields_omitted",
                "execution_readiness_not_evaluated",
                "native_execution_terms_unverified",
                "non_dispatchable",
            ],
        }
    )
