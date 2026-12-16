"""Frozen IG request candidates and a private mocked one-shot rehearsal."""

import hashlib
import json
import math
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from threading import current_thread
from time import monotonic
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError

from mrml.broker.evidence import Position, Scope
from mrml.broker.gate import MAX_AGE
from mrml.broker.journal import _request_from_canonical
from mrml.data._admission_recovery import (
    AdmissionRecoveryPending,
    _locked_directory,
    establish_pending,
)
from mrml.data.ig import (
    DEMO_GATEWAY,
    IGClient,
    IGExecutionCapture,
    _native_wire_object,
    validate_deal_reference,
)
from mrml.data.ig_eurusd_mini import MINI

_PATH = "/positions/otc"
_SIZE = Decimal("0.10")
_STOP = Decimal("100")
WIRE_PREREQUISITES = (
    "mini_rest_size_acceptance_unverified",
    "rest_protective_stop_conversion_unverified",
    "rest_market_fill_or_kill_and_close_semantics_unverified",
    "empirical_dispatch_policy_unapproved",
)


class DispatchRefused(ValueError):
    """The rehearsal dispatch prerequisites are unavailable."""


@dataclass(frozen=True, repr=False)
class _FrozenRequest:
    scope: Scope
    method: str
    url: str
    headers: tuple[tuple[str, str], ...]
    body: bytes
    fingerprint: str
    broker_reference: str | None
    operation: str | None = None

    @property
    def digest(self) -> str:
        # The body representation is included byte-for-byte, not reparsed.
        envelope = json.dumps(
            (
                self.scope.provider,
                self.scope.environment,
                self.scope.account_id,
                self.method,
                self.url,
                self.headers,
                self.body.hex(),
            ),
            separators=(",", ":"),
        ).encode("ascii")
        return hashlib.sha256(envelope).hexdigest()


def _freeze_request(
    scope: Scope,
    configured_account: str,
    canonical: str,
    fingerprint: str,
    *,
    predecessor: Position | None = None,
    policy_version: str = "0.1.0",
) -> _FrozenRequest:
    if policy_version not in ("0.1.0", "0.1.1"):
        raise DispatchRefused("Unsupported empirical wire policy")
    if (
        scope != Scope("IG", "demo", configured_account)
        or not configured_account.strip()
        or hashlib.sha256(canonical.encode()).hexdigest() != fingerprint
    ):
        raise DispatchRefused("Canonical request or demo scope binding refused")
    try:
        version = json.loads(canonical)["version"]
        if type(version) is not int or version not in (1, 2):
            raise ValueError
        request = _request_from_canonical(canonical, version=version)
    except (ValueError, KeyError, TypeError):
        raise DispatchRefused("Unsupported canonical action") from None
    if (
        request.instrument != MINI.epic
        or request.quantity != _SIZE
        or request.order_type != "MARKET"
        or request.expiry != "-"
        or request.time_in_force is not None
        or request.level is not None
        or request.limit_level is not None
        or request.limit_distance is not None
    ):
        raise DispatchRefused("Unsupported EUR/USD Mini market terms")
    fields: dict[str, str | bool | int] = {
        "direction": request.side,
        "orderType": "MARKET",
        "timeInForce": "FILL_OR_KILL",
    }
    reference = request.request_reference
    if request.operation == "OPEN":
        if (
            predecessor is not None
            or reference is None
            or request.currency != "USD"
            or request.force_open is not True
            or request.guaranteed_stop is not False
            or request.stop_distance != _STOP
            or request.stop_level is not None
            or request.stop_distance_unit
            != (None if version == 1 else "CONVENTIONAL_PIPS")
        ):
            raise DispatchRefused("Unsupported protective stop or opening terms")
        validate_deal_reference(reference)
        method, api_version = "POST", "2"
        fields.update(
            epic=MINI.epic,
            expiry="-",
            currencyCode="USD",
            dealReference=reference,
            forceOpen=True,
            guaranteedStop=False,
            trailingStop=False,
            stopDistance=100,
        )
    else:
        if (
            version != 1
            or predecessor is None
            or predecessor.instrument != MINI.epic
            or predecessor.quantity != _SIZE
            or predecessor.deal_id != request.target_deal_id
            or not predecessor.deal_id.isascii()
            or not 1 <= len(predecessor.deal_id) <= 30
            or not predecessor.deal_id.isalnum()
            or (predecessor.side, request.side)
            not in {("BUY", "SELL"), ("SELL", "BUY")}
        ):
            raise DispatchRefused("Exact attributed full CLOSE required")
        method, api_version = ("DELETE" if policy_version == "0.1.0" else "POST"), "1"
        fields["dealId"] = predecessor.deal_id
    # The sole fractional JSON number is fixed to the reviewed candidate scale.
    fields_json = json.dumps(fields, sort_keys=True, separators=(",", ":"))
    body = (fields_json[:-1] + ',"size":0.10}').encode("ascii")
    headers: tuple[tuple[str, str], ...] = (
        ("Accept", "application/json"),
        ("Content-Type", "application/json"),
        ("VERSION", api_version),
    )
    if request.operation == "CLOSE" and policy_version == "0.1.1":
        headers += (("_method", "DELETE"),)
    return _FrozenRequest(
        scope,
        method,
        DEMO_GATEWAY + _PATH,
        headers,
        body,
        fingerprint,
        reference,
        request.operation,
    )


class DispatchState(StrEnum):
    REFUSED = "refused"
    ABORTED = "aborted"
    COMMIT_UNCERTAIN = "commit_uncertain"
    STOPPED = "stopped"
    ACKNOWLEDGED = "acknowledged"
    UNKNOWN = "unknown"


class DurableState(StrEnum):
    ABSENT = "absent"
    HELD = "held"
    MARKED = "marked"


@dataclass(frozen=True, repr=False)
class DispatchResult:
    state: DispatchState
    attempt_id: UUID
    broker_reference: str | None = None


@dataclass(frozen=True, repr=False)
class _FixtureReply:
    status: int
    body: bytes


class _Rehearsal:
    """A single owning worker. The only invocation seam accepts a fixture callback."""

    def __init__(
        self,
        engine: Engine,
        client: IGClient,
        capture: IGExecutionCapture,
        scope: Scope,
        deadline: datetime,
        elapsed_deadline: float,
        *,
        state_directory: Path,
    ) -> None:
        self._engine = engine
        self._state_directory = state_directory
        self._client = client
        self._capture = capture
        self._scope = scope
        self._deadline = deadline
        self._elapsed_deadline = elapsed_deadline
        self._last_tick = (
            capture.session.authenticated_tick + capture.session_age_seconds
        )
        self._last_wall = capture.finished_at
        self._worker = uuid4()
        self._process = os.getpid()
        self._thread = current_thread()
        self._used = False

    def _continuity(self, at: datetime) -> None:
        tick = monotonic()
        session, account = self._capture.session, self._capture.account
        if (
            self._process != os.getpid()
            or self._thread is not current_thread()
            or self._client._session_observation is not session
            or self._client._active_account_id != self._scope.account_id
            or not self._client._tokens
            or self._scope != Scope("IG", "demo", account.account_id)
            or not account.active
            or account.account_type != "CFD"
            or account.currency != "SEK"
            or account.status != "ENABLED"
            or session.dealing_enabled is not True
            or session.dealing_enabled_malformed
            or self._capture.market.epic != MINI.epic
            or self._capture.market.market_status.value != "TRADEABLE"
            or not math.isfinite(self._elapsed_deadline)
            or not session.authenticated_tick
            <= self._last_tick
            <= tick
            < self._elapsed_deadline
            or not session.authenticated_at
            <= self._capture.started_at
            <= self._capture.finished_at
            <= at
            < self._deadline
            or self._capture.position_rows
            or self._capture.working_order_rows
            or self._capture.positions.count != 0
            or self._capture.working_orders.count != 0
            or not self._last_wall <= at
            or not at < self._capture.started_at + MAX_AGE
            or not tick < session.authenticated_tick + MAX_AGE.total_seconds()
        ):
            raise DispatchRefused(
                "Original session or fresh flat preflight unavailable"
            )
        self._last_tick = tick
        self._last_wall = at

    @contextmanager
    def _locked(self) -> Iterator[tuple[Connection, UUID]]:
        with (
            self._engine.connect().execution_options(
                isolation_level="READ COMMITTED"
            ) as db,
            db.begin(),
        ):
            if not db.scalar(
                text("""
                SELECT session_user = current_user AND datdba = (
                    SELECT oid FROM pg_roles WHERE rolname = session_user
                ) FROM pg_database WHERE datname = current_database()
            """)
            ):
                raise DispatchRefused("Disposable database owner required")
            db.exec_driver_sql("SET LOCAL lock_timeout = '2s'")
            db.exec_driver_sql("SET LOCAL statement_timeout = '4s'")
            db.exec_driver_sql("SET LOCAL synchronous_commit = on")
            db.exec_driver_sql(
                "SELECT mrml_authority.require_recovery_transaction(true)"
            )
            scope_id = db.scalar(
                text("""
                SELECT a.id FROM execution_accounts a
                JOIN mrml_authority.acquisition_service_scope m ON m.scope_id = a.id
                WHERE a.provider = 'IG' AND a.environment = 'demo'
                    AND a.account_id = :account
                    AND m.service_name = 'mrml_admission_service'
            """),
                {"account": self._scope.account_id},
            )
            if scope_id is None:
                raise DispatchRefused("Configured scope unavailable")
            db.execute(
                text("SELECT mrml_authority.lock_account(:scope)"), {"scope": scope_id}
            )
            yield db, scope_id

    def inspect(self, attempt: UUID) -> DurableState:
        """Read committed rehearsal state without issuing a dispatch capability."""
        with self._locked() as (db, scope_id):
            row = db.execute(
                text("""
                    SELECT m.attempt_id
                    FROM mrml_authority.dispatch_attempts a
                    LEFT JOIN mrml_authority.dispatch_markers m
                        ON (m.scope_id, m.attempt_id) = (a.scope_id, a.id)
                    WHERE a.scope_id = :scope AND a.id = :attempt
                """),
                {"scope": scope_id, "attempt": attempt},
            ).one_or_none()
            if row is None:
                return DurableState.ABSENT
            return DurableState.MARKED if row.attempt_id else DurableState.HELD

    def _authority(
        self, db: Connection, scope_id: UUID, intent_id: UUID, wire: _FrozenRequest
    ) -> dict[str, object]:
        at: datetime = db.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
        self._continuity(at)
        row = (
            db.execute(
                text("""
            SELECT a.authorization_id, a.canonical_request, a.fingerprint,
                b.principal_id, c.id AS claim_id, r.id AS reservation_id,
                r.gate_revision, r.decided_at, policy.policy_id,
                policy.digest AS policy_digest, policy.approved_at AS policy_approved_at
            FROM execution_approvals a
            JOIN execution_intents i ON (i.scope_id, i.id) = (a.scope_id, a.intent_id)
            JOIN execution_claims c
                ON (c.scope_id, c.intent_id) = (a.scope_id, a.intent_id)
            JOIN execution_reservations r
                ON (r.scope_id, r.authorization_id) = (a.scope_id, a.authorization_id)
            JOIN mrml_authority.approval_principals b
                ON (b.scope_id, b.authorization_id) = (a.scope_id, a.authorization_id)
            JOIN mrml_authority.operator_principals p
                ON (p.scope_id, p.principal_id) = (b.scope_id, b.principal_id)
            JOIN mrml_authority.acquisition_service_scope m ON m.scope_id = a.scope_id
            JOIN mrml_authority.mini_policy_approvals policy
                ON policy.scope_id = a.scope_id
            WHERE (a.scope_id, a.intent_id) = (:scope, :intent)
                AND a.operation = 'OPEN' AND a.confirmation = 'CONFIRMED'
                AND a.account_id = :account AND p.active
                AND p.issuer_operator = a.operator
                AND policy.profile = 'ig-demo-sek-eurusd-mini-open-v2'
                AND policy.retired_at IS NULL AND policy.approved_at <= a.issued_at
                AND i.operation = a.operation
                AND i.authorization_id = a.authorization_id::text
                AND m.service_name = 'mrml_admission_service'
                AND i.request::jsonb = a.canonical_request::jsonb
                AND i.fingerprint = a.fingerprint AND a.fingerprint = :fingerprint
                AND i.created_at <= a.issued_at AND a.issued_at <= :at
                AND :at < :deadline AND :deadline <= a.expires_at
                AND c.claim_number = 1 AND c.native_decision_id IS NULL
                AND c.operational_decision_id IS NULL AND r.gate_revision = 0
                AND NOT EXISTS (
                    SELECT FROM broker_gate_transitions WHERE scope_id = :scope
                )
                AND NOT EXISTS (
                    SELECT FROM mrml_authority.native_recovery_holds
                    WHERE scope_id = :scope
                        AND mrml_authority.native_hold_state(id) <> 'cleared'
                )
        """),
                {
                    "scope": scope_id,
                    "intent": intent_id,
                    "account": self._scope.account_id,
                    "at": at,
                    "deadline": self._deadline,
                    "fingerprint": wire.fingerprint,
                },
            )
            .mappings()
            .one_or_none()
        )
        if row is None or wire != _freeze_request(
            self._scope, self._scope.account_id, row.canonical_request, row.fingerprint
        ):
            raise DispatchRefused(
                "Exact scoped rehearsal approval and claim unavailable"
            )
        return dict(row)

    def _establish_ownership(
        self,
        db: Connection,
        scope_id: UUID,
        intent_id: UUID,
        attempt: UUID,
        digest: str,
    ) -> None:
        # Burn this immutable intent before the first database write. The
        # directory was pinned independently and no worker can reopen this file
        # as authority, even after a confirmed rollback of the database fence.
        directory = self._state_directory
        with _locked_directory(directory):
            info = directory.lstat()
            if not db.scalar(
                text("""
                    SELECT EXISTS (
                        SELECT FROM mrml_authority.dispatch_rehearsal_contexts
                        WHERE scope_id = :scope AND state_device = :device
                            AND state_inode = :inode
                    )
                """),
                {"scope": scope_id, "device": info.st_dev, "inode": info.st_ino},
            ):
                raise DispatchRefused("Pinned rehearsal recovery directory unavailable")
            establish_pending(
                directory / f"dispatch-{intent_id}.json",
                {
                    "scope": str(scope_id),
                    "intent": str(intent_id),
                    "attempt": str(attempt),
                    "wire_sha256": digest,
                    "worker": str(self._worker),
                },
            )

    def invoke(
        self,
        intent_id: UUID,
        wire: _FrozenRequest,
        fixture: Callable[[_FrozenRequest], _FixtureReply],
    ) -> DispatchResult:
        attempt = uuid4()
        if (
            self._used
            or self._thread is not current_thread()
            or self._process != os.getpid()
        ):
            return DispatchResult(DispatchState.REFUSED, attempt)
        self._used = True
        digest = wire.digest
        phase = DispatchState.REFUSED
        try:
            with self._locked() as (db, scope_id):
                authority = self._authority(db, scope_id, intent_id, wire)
                self._establish_ownership(db, scope_id, intent_id, attempt, digest)
                db.execute(
                    text("""
                    INSERT INTO mrml_authority.dispatch_attempts (
                        id, scope_id, intent_id, claim_id, reservation_id,
                        authorization_id, principal_id, policy_id, policy_digest,
                        policy_approved_at, purpose, operation, fingerprint,
                        gate_revision, decided_at, wire_sha256, broker_reference,
                        worker_id, session_id,
                        dispatch_before
                    ) VALUES (
                        :attempt, :scope, :intent, :claim_id, :reservation_id,
                        :authorization_id, :principal_id, :policy_id, :policy_digest,
                        :policy_approved_at, 'offline-rehearsal', 'OPEN',
                        :fingerprint, :gate_revision, :decided_at, :digest, :reference,
                        :worker, :session, :deadline
                    )
                """),
                    authority
                    | {
                        "attempt": attempt,
                        "scope": scope_id,
                        "intent": intent_id,
                        "digest": digest,
                        "reference": wire.broker_reference,
                        "worker": self._worker,
                        "session": self._capture.session.generation,
                        "deadline": self._deadline,
                    },
                )
                phase = DispatchState.COMMIT_UNCERTAIN
            phase = DispatchState.ABORTED
            with self._locked() as (db, scope_id):
                if self._authority(db, scope_id, intent_id, wire) != authority:
                    raise DispatchRefused("Original authority changed")
                self._assert_fence(db, scope_id, attempt, wire)
                db.execute(
                    text("""
                    INSERT INTO mrml_authority.dispatch_markers (attempt_id, scope_id)
                    VALUES (:attempt, :scope)
                """),
                    {"attempt": attempt, "scope": scope_id},
                )
                phase = DispatchState.COMMIT_UNCERTAIN
            phase = DispatchState.STOPPED
            with self._locked() as (db, scope_id):
                if self._authority(db, scope_id, intent_id, wire) != authority:
                    raise DispatchRefused("Original authority changed")
                self._assert_fence(db, scope_id, attempt, wire)
                if wire.digest != digest or not db.scalar(
                    text("""
                    SELECT EXISTS (
                        SELECT FROM mrml_authority.dispatch_markers
                        WHERE attempt_id = :attempt AND scope_id = :scope
                    )
                """),
                    {"attempt": attempt, "scope": scope_id},
                ):
                    raise DispatchRefused("Original marker binding unavailable")
                self._continuity(
                    db.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
                )
                phase = DispatchState.UNKNOWN
                response = fixture(wire)
            reference = _acknowledgement(response, wire)
            if reference is not None:
                return DispatchResult(DispatchState.ACKNOWLEDGED, attempt, reference)
        except (AdmissionRecoveryPending, ValueError, SQLAlchemyError, OSError):
            pass
        return DispatchResult(phase, attempt)

    def _assert_fence(
        self, db: Connection, scope_id: UUID, attempt: UUID, wire: _FrozenRequest
    ) -> None:
        if not db.scalar(
            text("""
            SELECT EXISTS (
                SELECT FROM mrml_authority.dispatch_attempts
                WHERE id = :attempt AND scope_id = :scope AND wire_sha256 = :digest
                    AND worker_id = :worker AND session_id = :session
                    AND dispatch_before = :deadline
            )
        """),
            {
                "attempt": attempt,
                "scope": scope_id,
                "digest": wire.digest,
                "worker": self._worker,
                "session": self._capture.session.generation,
                "deadline": self._deadline,
            },
        ):
            raise DispatchRefused("Original attempt fence unavailable")


def _acknowledgement(reply: _FixtureReply, wire: _FrozenRequest) -> str | None:
    if reply.status != 200 or len(reply.body) > 1024:
        return None
    value = json.loads(reply.body, object_pairs_hook=_native_wire_object)
    if not isinstance(value, dict) or set(value) != {"dealReference"}:
        return None
    reference = value["dealReference"]
    return (
        reference
        if isinstance(reference, str) and reference == wire.broker_reference
        else None
    )
