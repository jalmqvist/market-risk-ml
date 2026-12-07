"""Parked native OPEN composition through the staged protected service API."""

import json
from datetime import datetime, timedelta
from decimal import Decimal
from math import nextafter
from typing import Any
from uuid import UUID, uuid4

import psycopg
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError, SQLAlchemyError

from mrml.broker.approval import _verified_request
from mrml.broker.gate import GateState, _fresh
from mrml.broker.journal_models import IntentRow
from mrml.broker.observation_models import ObservationRow
from mrml.broker.observations import StoredObservation, _decode
from mrml.broker.operational_admission import _normalized_exposure_window
from mrml.data._admission_recovery import (
    PROTECTED_NATIVE_SNAPSHOT,
    AdmissionRecoveryPending,
    establish_account_hold,
    establish_pending,
    recover_account_hold,
    recover_locked_account_hold,
    retain_expected,
)
from mrml.data.ig_mini_risk import MiniDiagnosticClock, MiniRiskPolicy
from mrml.data.protected_acquisition import AcquisitionIdentity, AcquisitionRefused
from mrml.data.protected_native_acquisition import (
    ProtectedNativeAcquisitionConfig,
    ProtectedNativeAcquisitionService,
    _check_record_window,
    _record_native_capture,
)
from mrml.data.protected_native_evidence import (
    NativeEvidence,
    _encode,
    decode_native_evidence,
    decode_policy,
    diagnostic_result,
    digest,
    encode_native_evidence,
    restricted_intent,
)

_INPUTS = text("""
    SELECT mrml_acquisition_api.native_open_inputs(:intent, :principal)
""")

_WRITE = text("""
    SELECT * FROM mrml_acquisition_api.write_native_open(
        :intent, :principal, :scope, :attestation, :decision, :claim, :sha256,
        :positions, :orders, :evaluated, :deadline, :monotonic_deadline, :risk_context
    )
""")


def _observation(data: dict[str, Any], evidence: NativeEvidence) -> StoredObservation:
    fields = dict(data)
    payload = fields.pop("payload")
    for key in ("id", "scope_id"):
        fields[key] = UUID(fields[key])
    for key in ("observed_at", "recorded_at", "started_at", "ended_at"):
        if fields[key] is not None:
            fields[key] = datetime.fromisoformat(fields[key])
    return _decode(ObservationRow(**fields), payload, evidence.identity.scope)


def _clock_error() -> timedelta | None:
    # Production has no reviewed relative broker/local UTC error bound.
    return None


def _empirical_refusals(evidence: NativeEvidence) -> tuple[str, ...]:
    return evidence.blockers


def _record_protected(
    conn: Connection,
    evidence: NativeEvidence,
    origin: float,
    previous: tuple[float, datetime],
) -> tuple[float, datetime]:
    # A connection must already be in the protected recorder's identity.
    db = conn.connection.driver_connection
    if not isinstance(db, psycopg.Connection):
        raise AcquisitionRefused("Protected PostgreSQL connection required")
    return _record_native_capture(db, evidence, origin, previous)


class _Lifetime:
    def __init__(self, evidence: NativeEvidence, origin: float) -> None:
        self.evidence = evidence
        self.origin = origin
        self.previous = (evidence.clock.evaluated_tick, evidence.assessed_at)
        self.tick_deadline = 30.0
        self.wall_deadline = evidence.record_before
        self.clock_error = _clock_error()
        self.risk_context: str | None = None

    def advance(self, sample: tuple[float, datetime]) -> None:
        elapsed, wall = sample
        previous_elapsed, previous_wall = self.previous
        if elapsed < previous_elapsed or wall < previous_wall:
            raise AcquisitionRefused(
                "Protected native capture recording clock regressed"
            )
        if (
            self.clock_error is not None
            and abs(
                (elapsed - previous_elapsed) - (wall - previous_wall).total_seconds()
            )
            > (2 * self.clock_error).total_seconds()
        ):
            raise AcquisitionRefused("Native wall and monotonic progression disagree")
        self.previous = elapsed, wall
        if not (elapsed < self.tick_deadline and wall < self.wall_deadline):
            raise AcquisitionRefused("Original admission deadline reached")

    def check(self, policy: MiniRiskPolicy | None = None) -> datetime:
        sample = _check_record_window(self.evidence, self.origin, self.previous)
        self.advance(sample)
        elapsed, wall = sample
        if policy is not None:
            clock = MiniDiagnosticClock(wall, elapsed, self.clock_error)
            result = diagnostic_result(
                self.evidence.capture, self.evidence.intent, policy, clock
            )
            remaining = result.remaining_validity
            if (
                result.refusals
                or remaining is None
                or remaining <= timedelta(microseconds=1)
            ):
                raise AcquisitionRefused(f"Current risk refused: {result.refusals}")
            self.risk_context = _encode((clock, result))
            # Never extend a prior bound. Round down before projecting duration.
            remaining -= timedelta(microseconds=1)
            self.wall_deadline = min(self.wall_deadline, wall + remaining)
            self.tick_deadline = min(
                self.tick_deadline,
                nextafter(elapsed + remaining.total_seconds(), float("-inf")),
            )
        return wall


def _database_time(
    conn: Connection, previous: datetime, deadline: datetime
) -> datetime:
    now: datetime | None = conn.scalar(text("SELECT clock_timestamp()"))
    if now is None or not previous <= now < deadline:
        raise AcquisitionRefused("Native database deadline or clock regression")
    return now


class ParkedNativeAdmission(ProtectedNativeAcquisitionService):
    """Isolated internal worker using one protected PostgreSQL service identity."""

    def __init__(
        self, config: ProtectedNativeAcquisitionConfig, primary: Engine
    ) -> None:
        super().__init__(config)
        self._primary = primary

    def _collect_and_record(self, intent: UUID, operator: UUID) -> AcquisitionIdentity:
        # Inherited acquire authenticates the Unix peer and the native worker
        # holds the exclusive directory lock throughout collection and recovery.
        captured, origin = self._collect_native(intent, operator)
        canonical = encode_native_evidence(captured)
        sha256 = digest(canonical)
        evidence = decode_native_evidence(canonical, sha256)
        identity = evidence.identity
        if identity.intent_id != intent or identity.operator_id != operator:
            raise AcquisitionRefused("Native request identity mismatch")
        if (
            evidence.capture.positions.value != ()
            or evidence.capture.working_orders.value != ()
        ):
            raise AcquisitionRefused("Complete flat native inventory required")
        lifetime = _Lifetime(evidence, origin)
        lifetime.check()
        params: dict[str, Any] = {
            "version": 4,
            "hold": uuid4(),
            "intent": intent,
            "principal": operator,
            "scope": identity.scope_id,
            "decision": uuid4(),
            "claim": uuid4(),
            "acquisition": identity.acquisition_id,
            "request": identity.request_id,
            "session": identity.session_id,
            "attestation": identity.attestation_id,
            "sha256": sha256,
            "service": identity.service,
        }
        with self._primary.connect() as conn:
            transaction = conn.begin()
            conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
            conn.exec_driver_sql("SET LOCAL lock_timeout = '2s'")
            conn.exec_driver_sql("SET LOCAL statement_timeout = '4s'")
            conn.exec_driver_sql("SET LOCAL synchronous_commit = on")
            conn.exec_driver_sql("SET LOCAL timezone = 'UTC'")
            original = conn.exec_driver_sql(
                "SELECT pg_current_xact_id()::text, pg_backend_pid()"
            ).one()
            params["xid"] = original[0]
            marker = {
                key: str(value) if isinstance(value, UUID) else value
                for key, value in params.items()
            }
            establish_pending(self._pending, marker)
            establish_account_hold(self._primary, marker, original[1])
            lifetime.check()
            self._stage(conn, evidence, lifetime, params)
            snapshot = conn.scalar(PROTECTED_NATIVE_SNAPSHOT, params)
            if snapshot is None:
                raise AcquisitionRefused("Incomplete native write set")
            db_before_marker = _database_time(
                conn, params["write_checked"], params["deadline"]
            )
            lifetime.check()
            retain_expected(self._pending, marker | {"snapshot": snapshot})
            _database_time(conn, db_before_marker, params["deadline"])
            if lifetime.check() >= params["deadline"]:
                raise AcquisitionRefused("Native precommit deadline reached")
            try:
                transaction.commit()
            except (OSError, SQLAlchemyError, psycopg.Error):
                conn.invalidate()
        if self._recover_original(identity.scope_id) != "committed":
            raise AdmissionRecoveryPending("Native admission requires account recovery")
        return AcquisitionIdentity(
            identity.acquisition_id,
            identity.request_id,
            identity.session_id,
            identity.attestation_id,
        )

    def _recover_original(self, scope: UUID) -> str:
        return recover_locked_account_hold(
            self._primary, self._pending, scope, require_snapshot=True
        )

    def recover(self, scope: UUID) -> str:
        return recover_account_hold(self._primary, self._pending, scope)

    def _stage(
        self,
        conn: Connection,
        evidence: NativeEvidence,
        lifetime: _Lifetime,
        params: dict[str, Any],
    ) -> None:
        identity = evidence.identity
        scope = identity.scope
        try:
            document = conn.scalar(_INPUTS, params)
        except DBAPIError as error:
            diagnostic = getattr(error.orig, "diag", None)
            reason = getattr(diagnostic, "message_primary", None)
            raise AcquisitionRefused(
                reason or "Protected admission inputs refused"
            ) from None
        if not isinstance(document, str):
            raise AcquisitionRefused("Protected admission inputs unavailable")
        facts = json.loads(document, parse_float=Decimal)
        if (
            facts["scope"] != str(identity.scope_id)
            or facts["account"] != self._config.account_id
        ):
            raise AcquisitionRefused("Native account mismatch")
        committed = facts["intent"]
        checked = datetime.fromisoformat(facts["checked"])
        for identity_key in ("id", "scope_id"):
            committed[identity_key] = UUID(committed[identity_key])
        for key in (
            "quantity",
            "level",
            "stop_level",
            "stop_distance",
            "limit_level",
            "limit_distance",
        ):
            if committed[key] is not None:
                committed[key] = Decimal(committed[key])
        row = IntentRow(**committed)
        canonical = _verified_request(row, version=2)
        approval = facts["approval"]
        issued = datetime.fromisoformat(approval["issued_at"])
        expires = datetime.fromisoformat(approval["expires_at"])
        if (
            scope.account_id != facts["account"]
            or row.id != identity.intent_id
            or row.scope_id != identity.scope_id
            or row.fingerprint != identity.intent_sha256
            or canonical != evidence.canonical_intent
            or restricted_intent(canonical) != evidence.intent
            or approval["canonical_request"] != canonical
            or approval["fingerprint"] != identity.intent_sha256
            or approval["authorization_id"] != row.authorization_id
            or not datetime.fromisoformat(committed["created_at"])
            <= issued
            <= checked
            < expires
        ):
            raise AcquisitionRefused("Exact native intent mismatch")
        policy = decode_policy(facts["canonical"], facts["digest"])
        if policy != evidence.policy or facts["digest"] != evidence.policy_sha256:
            raise AcquisitionRefused("Native capture used a different policy")
        lifetime.check(policy)
        if _empirical_refusals(evidence):
            raise AcquisitionRefused("Unresolved broker evidence blockers")

        # Existing claims or transitions already refuse at the scoped boundary.
        # With no history to replay, reconstruct and verify the exact two latest
        # normalized observations with the same decoder and window as the gate.
        reads = []
        for label in ("positions", "orders"):
            data = facts[label]
            if data is None:
                raise AcquisitionRefused("Normalized flat exposure required")
            read = _observation(data, evidence)
            if data["member_count"] != 0 or not _fresh(read, checked):
                raise AcquisitionRefused("Normalized flat exposure required")
            params[label] = read.id
            reads.append(read)
        state = GateState(scope, (), None, (), reads[0], reads[1], None)
        exposure_deadline, issue = _normalized_exposure_window(state)
        if exposure_deadline is None or issue is not None:
            raise AcquisitionRefused(issue or "Normalized flat exposure required")
        lifetime.wall_deadline = min(
            lifetime.wall_deadline,
            expires,
            exposure_deadline,
        )
        lifetime.check()
        lifetime.advance(
            _record_protected(conn, evidence, lifetime.origin, lifetime.previous)
        )
        local_now = lifetime.check(policy)
        params["monotonic_deadline"] = (
            local_now
            + timedelta(seconds=lifetime.tick_deadline - lifetime.previous[0])
            - timedelta(microseconds=1)
        )
        params["deadline"] = min(lifetime.wall_deadline, params["monotonic_deadline"])
        params.update(evaluated=local_now, risk_context=lifetime.risk_context)
        timing = conn.execute(_WRITE, params).one()
        if (
            not checked
            <= timing.attested
            <= timing.recorded
            <= timing.checked_at
            < params["deadline"]
        ):
            raise AcquisitionRefused("Native locked chronology or deadline refused")
        params["write_checked"] = timing.checked_at
