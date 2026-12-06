"""Parked native OPEN composition. No launcher or production writer grants."""

from datetime import datetime, timedelta
from math import nextafter
from typing import Any
from uuid import UUID, uuid4

import psycopg
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from mrml.broker.approval import _clock, _verified_request
from mrml.broker.gate import Blocker, GateJournal
from mrml.broker.operational_admission import _approval, _normalized_exposure_window
from mrml.data._admission_recovery import (
    NATIVE_SNAPSHOT,
    establish_pending,
    readback,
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

_BINDINGS = text("""
    SELECT d.id AS policy, p.digest, d.canonical, b.confirmation_started_at,
        p.approved_at, d.published_at
    FROM mrml_authority.approval_mini_policies b
    JOIN mrml_authority.approval_principals a
        ON (a.scope_id, a.authorization_id, a.principal_id)
            = (b.scope_id, b.authorization_id, b.principal_id)
    JOIN mrml_authority.operator_principals o
        ON (o.scope_id, o.principal_id) = (b.scope_id, b.principal_id)
    JOIN mrml_authority.acquisition_service_scope m ON m.scope_id = b.scope_id
    JOIN mrml_authority.mini_policy_approvals p
        ON (p.scope_id, p.policy_id, p.digest, p.approved_at)
            = (b.scope_id, b.policy_id, b.digest, b.policy_approved_at)
    JOIN mrml_authority.mini_policy_definitions d ON d.id = p.policy_id
    WHERE b.scope_id = :scope AND b.authorization_id = :authorization
        AND b.principal_id = :principal AND o.active AND o.issuer_operator = :operator
        AND m.service_name = :service AND p.retired_at IS NULL
        AND d.profile = 'ig-demo-sek-eurusd-mini-open-v2'
        AND d.encoding = 'mini-diagnostic-policy-v1'
        AND d.assessment_contract = 'mini-diagnostic-risk-v1'
        AND b.issued_at = :issued AND b.expires_at = :expires
        AND (SELECT count(*) FROM mrml_authority.mini_policy_approvals active
            WHERE active.scope_id = b.scope_id AND active.profile = d.profile
                AND active.retired_at IS NULL) = 1
""")

_DECISION = text("""
    INSERT INTO mrml_authority.native_open_decisions (
        id, scope_id, intent_id, authorization_id, principal_id, policy_id,
        policy_digest, fingerprint, native_id, native_digest, native_recorded_at,
        native_record_before, claim_id, reservation_id, gate_revision,
        approval_issued_at, approval_expires_at, positions_id, positions_digest,
        orders_id, orders_digest, decided_at, expires_at, exposure_valid_until,
        monotonic_valid_until, risk_evaluated_at, risk_context
    ) VALUES (
        :decision, :scope, :intent, :authorization, :principal, :policy,
        :digest, :fingerprint, :attestation, :sha256, :recorded,
        :record_before, :claim, :decision, :revision,
        :issued, :expires, :positions, :positions_digest,
        :orders, :orders_digest, :decided, :deadline, :exposure_deadline,
        :monotonic_deadline, :evaluated, :risk_context
    )
""")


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
    """Isolated internal worker. Only the disposable rehearsal bridges DB roles."""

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
            "version": 2,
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
        marker = {
            key: str(value) if isinstance(value, UUID) else value
            for key, value in params.items()
        }
        establish_pending(self._pending, marker)
        with self._primary.connect() as conn:
            transaction = conn.begin()
            conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
            conn.exec_driver_sql("SET LOCAL lock_timeout = '2s'")
            conn.exec_driver_sql("SET LOCAL statement_timeout = '4s'")
            conn.exec_driver_sql("SET LOCAL synchronous_commit = on")
            conn.exec_driver_sql("SET LOCAL timezone = 'UTC'")
            with Session(conn) as session:
                self._stage(conn, session, evidence, lifetime, params)
            conn.exec_driver_sql("""
                SET CONSTRAINTS public.fk_claim_native_decision,
                    public.fk_reservation_native_decision,
                    mrml_authority.fk_native_decision_claim
                    IMMEDIATE
            """)
            snapshot = conn.scalar(NATIVE_SNAPSHOT, params)
            if snapshot is None:
                raise AcquisitionRefused("Incomplete native write set")
            db_before_marker = _database_time(
                conn, params["decided"], params["deadline"]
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
        readback(self._primary, self._pending, operator, version=2)
        return AcquisitionIdentity(
            identity.acquisition_id,
            identity.request_id,
            identity.session_id,
            identity.attestation_id,
        )

    def _stage(
        self,
        conn: Connection,
        session: Session,
        evidence: NativeEvidence,
        lifetime: _Lifetime,
        params: dict[str, Any],
    ) -> None:
        journal = GateJournal(self._primary)
        identity = evidence.identity
        scope = identity.scope
        if scope.account_id != self._config.account_id:
            raise AcquisitionRefused("Native account mismatch")
        conn.execute(text("SELECT mrml_authority.lock_account(:scope)"), params)
        at = _clock(session)
        row = journal._scoped_intent(session, scope, identity.intent_id)
        canonical = _verified_request(row, version=2)
        if (
            row.scope_id != identity.scope_id
            or row.fingerprint != identity.intent_sha256
            or canonical != evidence.canonical_intent
            or restricted_intent(canonical) != evidence.intent
        ):
            raise AcquisitionRefused("Exact native intent mismatch")
        approval, issue = _approval(session, row, scope, canonical)
        if (
            issue
            or approval is None
            or not row.created_at <= approval.issued_at <= at < approval.expires_at
        ):
            raise AcquisitionRefused("Exact unexpired unused approval required")
        params.update(
            authorization=approval.authorization_id,
            operator=approval.operator,
            issued=approval.issued_at,
            expires=approval.expires_at,
            fingerprint=row.fingerprint,
        )
        binding = conn.execute(_BINDINGS, params).mappings().one_or_none()
        if binding is None or not (
            binding["published_at"]
            <= binding["approved_at"]
            <= binding["confirmation_started_at"]
            <= approval.issued_at
        ):
            raise AcquisitionRefused("Exact applicable policy and principal required")
        policy = decode_policy(binding["canonical"], binding["digest"])
        if policy != evidence.policy or binding["digest"] != evidence.policy_sha256:
            raise AcquisitionRefused("Native capture used a different policy")
        lifetime.check(policy)
        if _empirical_refusals(evidence):
            raise AcquisitionRefused("Unresolved broker evidence blockers")
        state = journal._recover(session, scope, row.scope_id, at)
        if state.claims or set(state.blockers) != {Blocker.IDENTITY_UNVERIFIED}:
            raise AcquisitionRefused("Existing account claim or gate blocker")
        if conn.scalar(
            text("""
            SELECT EXISTS (
                SELECT FROM public.execution_reservations WHERE scope_id = :scope
            )
        """),
            params,
        ):
            raise AcquisitionRefused("Existing account reservation")
        params.update(
            revision=state.revision, policy=binding["policy"], digest=binding["digest"]
        )
        exposure_deadline, issue = _normalized_exposure_window(state)
        if exposure_deadline is None or issue is not None:
            raise AcquisitionRefused(issue or "Normalized flat exposure required")
        for label, read in (("positions", state.positions), ("orders", state.orders)):
            assert read is not None
            params[label] = read.id
            params[f"{label}_digest"] = conn.scalar(
                text("SELECT digest FROM public.broker_observations WHERE id = :id"),
                {"id": read.id},
            )
        params["exposure_deadline"] = exposure_deadline
        lifetime.wall_deadline = min(
            lifetime.wall_deadline, approval.expires_at, exposure_deadline
        )
        lifetime.check()
        lifetime.advance(
            _record_protected(conn, evidence, lifetime.origin, lifetime.previous)
        )
        params.update(
            conn.execute(
                text("""
            SELECT attested_at AS attested, recorded_at AS recorded, record_before
            FROM mrml_authority.native_evidence WHERE id = :attestation
        """),
                params,
            )
            .mappings()
            .one()
        )
        params["decided"] = conn.scalar(
            text("""
            INSERT INTO public.execution_reservations
                (id, scope_id, authorization_id, gate_revision, decided_at,
                    native_decision_id)
            VALUES (:decision, :scope, :authorization, :revision,
                clock_timestamp(), :decision)
            RETURNING decided_at
        """),
            params,
        )
        local_now = lifetime.check(policy)
        params["monotonic_deadline"] = (
            local_now
            + timedelta(seconds=lifetime.tick_deadline - lifetime.previous[0])
            - timedelta(microseconds=1)
        )
        params["deadline"] = min(lifetime.wall_deadline, params["monotonic_deadline"])
        params.update(evaluated=local_now, risk_context=lifetime.risk_context)
        if not (
            at
            <= params["attested"]
            <= params["recorded"]
            <= params["decided"]
            < params["deadline"]
        ):
            raise AcquisitionRefused("Native locked chronology or deadline refused")
        conn.execute(
            text("""
            INSERT INTO public.execution_evidence (
                id, scope_id, intent_id, deduplication_key, kind, reason,
                observed_at, recorded_at
            ) VALUES (
                :claim, :scope, :intent, 'operational:' || CAST(:claim AS text),
                'DISPATCH_CLAIM', 'NATIVE_ATOMIC_OPEN', :decided, :decided
            )
        """),
            params,
        )
        conn.execute(
            text("""
            INSERT INTO public.execution_claims
                (id, scope_id, intent_id, claimed_at, native_decision_id)
            VALUES (:claim, :scope, :intent, :decided, :decision)
        """),
            params,
        )
        conn.execute(_DECISION, params)
