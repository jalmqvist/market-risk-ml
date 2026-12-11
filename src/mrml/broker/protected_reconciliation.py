"""Offline rc1 reconciliation against the protected native authority journal.

The empirical OPEN path derives immutable observations and uses only restricted
service APIs for protected reconciliation. No broker client or mutation access
is present in this module.
"""

import json
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from socket import socket
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.engine import Engine, RowMapping
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from mrml.broker.approval import _clock, _verified_request
from mrml.broker.evidence import (
    Acknowledgement,
    Confirmation,
    Position,
    PositionRead,
    Scope,
    WorkingOrderRead,
)
from mrml.broker.gate import (
    POLICY,
    Blocker,
    GateEvidenceError,
    GateJournal,
    GateState,
    GateTransition,
    TransitionReason,
    _fresh,
    _full,
)
from mrml.broker.gate_models import GateTransitionRow
from mrml.broker.journal import (
    _PROTECTED_ACCOUNT_LOCK_SCOPE,
    JournalStorageError,
    _validate_scope,
)
from mrml.broker.observations import (
    Collection,
    ReplayUnavailable,
    StoredObservation,
)
from mrml.broker.operational_admission import _approval, _normalized_exposure_window
from mrml.data.ig_eurusd_mini import MINI
from mrml.data.protected_native_evidence import digest, restricted_intent


class ReconciliationRefused(ValueError):
    """Protected evidence or authority is unavailable."""


class OpeningOutcome(StrEnum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    UNKNOWN = "unknown"
    CONFLICTING_EVIDENCE = "conflicting_evidence"
    INCOMPLETE_EXPOSURE = "incomplete_exposure"
    UNEXPECTED_POSITION = "unexpected_position"
    CONTINGENT_EXPOSURE = "contingent_exposure"
    STOPPED_OR_CHANGED = "stopped_or_changed"


@dataclass(frozen=True, repr=False)
class ExposureReadback:
    positions: PositionRead
    positions_collection: Collection
    orders: WorkingOrderRead
    orders_collection: Collection

    def matches(self, positions: StoredObservation, orders: StoredObservation) -> bool:
        return (
            self.positions == positions.value
            and self.positions_collection == positions.collection
            and self.orders == orders.value
            and self.orders_collection == orders.collection
        )


@dataclass(frozen=True, repr=False)
class OpeningReadback:
    acknowledgement: Acknowledgement | None
    confirmation: Confirmation | None
    exposure: ExposureReadback | None


@dataclass(frozen=True, repr=False)
class StructuralClose:
    scope: Scope
    intent_id: UUID
    fingerprint: str
    attempt_id: UUID
    transition_id: UUID
    gate_revision: int
    authorization_id: UUID
    principal_id: UUID
    opening_policy_id: UUID
    opening_policy_digest: str
    positions_id: UUID
    orders_id: UUID
    deal_id: str
    quantity: Decimal
    valid_before: datetime
    dispatch_authorized: bool = field(default=False, init=False)
    prerequisites: tuple[str, ...] = field(
        default=(
            "applicable_empirical_close_policy_unapproved",
            "close_risk_applicability_and_limits_unresolved",
            "close_funds_applicability_and_limits_unresolved",
            "atomic_close_approval_consumption_and_claim_unimplemented",
        ),
        init=False,
    )


def _classify(
    scope: Scope,
    reference: str,
    side: str,
    quantity: Decimal,
    recorded_at: datetime,
    at: datetime,
    evidence: OpeningReadback,
) -> OpeningOutcome:
    ack, confirmation, exposure = (
        evidence.acknowledgement,
        evidence.confirmation,
        evidence.exposure,
    )
    if ack is None or confirmation is None:
        return OpeningOutcome.UNKNOWN
    if (
        ack.returned_reference != reference
        or confirmation.returned_reference != reference
        or ack.provenance.observed_at.utcoffset() is None
        or confirmation.provenance.observed_at.utcoffset() is None
        or ack.provenance.scope != scope
        or confirmation.provenance.scope != scope
        or not recorded_at
        <= ack.provenance.observed_at
        < confirmation.provenance.observed_at
        <= at
    ):
        return OpeningOutcome.CONFLICTING_EVIDENCE
    if confirmation.outcome not in {"ACCEPTED", "REJECTED"}:
        return OpeningOutcome.UNKNOWN
    if exposure is None:
        return OpeningOutcome.INCOMPLETE_EXPOSURE
    for value, collection in (
        (exposure.positions, exposure.positions_collection),
        (exposure.orders, exposure.orders_collection),
    ):
        read = StoredObservation(UUID(int=0), None, value, collection, recorded_at)
        if (
            value.provenance.scope != scope
            or not value.complete
            or not _full(read)
            or collection.started_at is None
            or collection.ended_at is None
            or collection.started_at.utcoffset() is None
            or collection.ended_at.utcoffset() is None
            or value.provenance.observed_at.utcoffset() is None
            or not confirmation.provenance.observed_at
            < collection.started_at
            <= collection.ended_at
            <= value.provenance.observed_at
            or not _fresh(read, at)
        ):
            return OpeningOutcome.INCOMPLETE_EXPOSURE
    if exposure.orders.orders:
        return OpeningOutcome.CONTINGENT_EXPOSURE
    if confirmation.outcome == "REJECTED":
        if not confirmation.definitive_rejection:
            return OpeningOutcome.UNKNOWN
        if exposure.positions.positions:
            return OpeningOutcome.UNEXPECTED_POSITION
        if confirmation.affected_deals:
            return OpeningOutcome.CONFLICTING_EVIDENCE
        return OpeningOutcome.REJECTED
    if (
        (confirmation.instrument, confirmation.side, confirmation.quantity)
        != (MINI.epic, side, quantity)
        or confirmation.object_status != "OPEN"
        or not confirmation.transaction_deal_id
        or confirmation.affected_deals is None
        or len(confirmation.affected_deals) != 1
        or confirmation.affected_deals[0].effect != "OPENED"
        or confirmation.affected_deals[0].deal_id != confirmation.transaction_deal_id
        or confirmation.level is None
        or not confirmation.level.is_finite()
        or confirmation.level <= 0
        or confirmation.stop_level is None
        or not confirmation.stop_level.is_finite()
        or confirmation.stop_level <= 0
        or confirmation.limit_level is not None
        # Synthetic observations use the exact candidate native-point distance.
        # The production REST conversion remains unverified.
        or confirmation.stop_level - confirmation.level
        != (Decimal("-100") if side == "BUY" else Decimal("100"))
    ):
        return OpeningOutcome.CONFLICTING_EVIDENCE
    if not exposure.positions.positions:
        return OpeningOutcome.STOPPED_OR_CHANGED
    if len(exposure.positions.positions) != 1:
        return OpeningOutcome.UNEXPECTED_POSITION
    [position] = exposure.positions.positions
    if (position.deal_id, position.instrument, position.side, position.quantity) != (
        confirmation.transaction_deal_id,
        MINI.epic,
        side,
        quantity,
    ):
        return OpeningOutcome.UNEXPECTED_POSITION
    if (
        position.reference != reference
        or position.status not in (None, "OPEN")
        or position.open_level != confirmation.level
        or position.stop_level != confirmation.stop_level
        or position.limit_level != confirmation.limit_level
    ):
        return OpeningOutcome.STOPPED_OR_CHANGED
    return OpeningOutcome.ACCEPTED


class ProtectedOpenReconciliation:
    """Bind synthetic terminal evidence to gate replay under the account lock."""

    def __init__(
        self,
        engine: Engine,
        scope: Scope,
        operators: Mapping[int, UUID] | None = None,
    ) -> None:
        _validate_scope(scope)
        if engine.dialect.name != "postgresql" or scope.provider != "IG":
            raise ValueError("Protected reconciliation requires PostgreSQL and IG demo")
        self._scope = scope
        self._operators = dict(operators or {})
        self._gate = GateJournal(engine)

    @contextmanager
    def _locked(self) -> Iterator[tuple[Session, UUID]]:
        with self._gate._transaction() as session:
            session.connection(execution_options={"isolation_level": "READ COMMITTED"})
            if not session.scalar(
                text("""
                SELECT session_user = current_user AND datdba = (
                    SELECT oid FROM pg_roles WHERE rolname = session_user
                )
                FROM pg_database WHERE datname = current_database()
            """)
            ):
                raise ReconciliationRefused(
                    "Database owner rehearsal boundary required"
                )
            session.execute(
                text("SELECT mrml_authority.require_recovery_transaction(true)")
            )
            account = self._gate._account(session, self._scope, lock=True)
            if account is None or not session.scalar(
                text("""
                SELECT EXISTS (
                    SELECT FROM mrml_authority.acquisition_service_scope
                    WHERE scope_id = :scope AND service_name = 'mrml_admission_service'
                )
            """),
                {"scope": account.id},
            ):
                raise ReconciliationRefused("Protected IG demo scope unavailable")
            yield session, account.id

    @contextmanager
    def _service_locked(
        self, attempt_id: UUID, principal_id: UUID
    ) -> Iterator[tuple[Session, UUID]]:
        with self._gate._transaction() as session:
            session.connection(execution_options={"isolation_level": "READ COMMITTED"})
            if (
                session.scalar(
                    text("SELECT session_user = 'mrml_reconciliation_service'")
                )
                is not True
            ):
                raise ReconciliationRefused(
                    "Restricted reconciliation service required"
                )
            scope_id = session.scalar(
                text("""
                SELECT mrml_acquisition_api
                    .lock_empirical_open_finalization_scope(
                    :attempt, :principal, :account
                )
            """),
                {
                    "attempt": attempt_id,
                    "principal": principal_id,
                    "account": self._scope.account_id,
                },
            )
            if scope_id is None:
                raise ReconciliationRefused("Protected IG demo scope unavailable")
            session.info[_PROTECTED_ACCOUNT_LOCK_SCOPE] = scope_id
            yield session, scope_id

    def _predecessor(
        self, session: Session, scope_id: UUID, decision_id: UUID
    ) -> RowMapping:
        decision = (
            session.execute(
                text("""
            SELECT d.intent_id, d.claim_id, d.reservation_id, d.fingerprint,
                d.gate_revision, d.decided_at, d.expires_at, d.policy_id,
                d.policy_digest
            FROM mrml_authority.native_open_decisions d
            JOIN public.execution_claims c
                ON (c.scope_id, c.intent_id, c.id, c.native_decision_id)
                = (d.scope_id, d.intent_id, d.claim_id, d.id)
            WHERE d.id = :decision AND d.scope_id = :scope AND c.claim_number = 1
            UNION ALL
            SELECT d.intent_id, d.claim_id, d.reservation_id, a.fingerprint,
                d.gate_revision, d.decided_at, d.expires_at, a.policy_id,
                a.policy_digest
            FROM mrml_authority.empirical_open_decisions d
            JOIN mrml_authority.dispatch_attempts a
                ON (a.scope_id, a.empirical_decision_id, a.claim_id,
                    a.reservation_id) =
                   (d.scope_id, d.id, d.claim_id, d.reservation_id)
            JOIN public.execution_claims c
                ON (c.scope_id, c.intent_id, c.id, c.empirical_decision_id)
                = (d.scope_id, d.intent_id, d.claim_id, d.id)
            WHERE d.id = :decision AND d.scope_id = :scope AND c.claim_number = 1
        """),
                {"scope": scope_id, "decision": decision_id},
            )
            .mappings()
            .one_or_none()
        )
        if decision is None:
            raise ReconciliationRefused("Exact native OPEN decision and claim required")
        holds = session.execute(
            text("""
            SELECT h.request_context->>'decision' AS decision,
                h.request_context->>'claim' AS claim,
                h.request_context->>'intent' AS intent,
                mrml_authority.native_hold_state(h.id) AS state
            FROM mrml_authority.native_recovery_holds h WHERE h.scope_id = :scope
        """),
            {"scope": scope_id},
        ).mappings()
        committed = False
        for hold in holds:
            if hold.state == "cleared":
                continue
            if (hold.state, hold.decision, hold.claim, hold.intent) != (
                "committed",
                str(decision_id),
                str(decision.claim_id),
                str(decision.intent_id),
            ):
                raise ReconciliationRefused("Unresolved admission recovery hold")
            committed = True
        if not committed:
            raise ReconciliationRefused("Verified admission commit required")
        return decision

    def record_synthetic_attempt(
        self, attempt_id: UUID, decision_id: UUID, request_sha256: str
    ) -> None:
        """Establish a durable synthetic-only identity before simulated observations."""
        with self._locked() as (session, scope_id):
            decision = self._predecessor(session, scope_id, decision_id)
            opening = self._gate._scoped_intent(
                session, self._scope, decision.intent_id
            )
            restricted_intent(_verified_request(opening, version=2))
            at = _clock(session)
            state = self._gate._recover(session, self._scope, scope_id, at)
            if (
                len(state.claims) != 1
                or state.outstanding_claims != state.claims
                or set(state.blockers)
                - {
                    Blocker.IDENTITY_UNVERIFIED,
                    Blocker.CLAIM_UNRESOLVED,
                    Blocker.CONFIRMATION_MISSING,
                }
                or state.revision != decision.gate_revision
                or not decision.decided_at <= at < decision.expires_at
                or opening.request_reference is None
                or request_sha256 != decision.fingerprint
            ):
                raise ReconciliationRefused("Synthetic attempt binding refused")
            session.execute(
                text("""
                INSERT INTO mrml_authority.synthetic_open_attempts
                    (id, scope_id, intent_id, decision_id, claim_id, request_sha256,
                        request_reference, recorded_at)
                VALUES (:id, :scope, :intent, :decision, :claim,
                        :digest, :reference, :at)
            """),
                {
                    "id": attempt_id,
                    "scope": scope_id,
                    "intent": decision.intent_id,
                    "decision": decision_id,
                    "claim": decision.claim_id,
                    "digest": request_sha256,
                    "reference": opening.request_reference,
                    "at": at,
                },
            )

    @staticmethod
    def _attempt(session: Session, scope_id: UUID, attempt_id: UUID) -> RowMapping:
        row = (
            session.execute(
                text("""
            SELECT id, scope_id, intent_id, decision_id, claim_id,
                request_sha256, request_reference, recorded_at
            FROM mrml_authority.synthetic_open_attempts
            WHERE scope_id = :scope AND id = :id
            UNION ALL
            SELECT id, scope_id, intent_id, empirical_decision_id, claim_id,
                fingerprint, broker_reference, recorded_at
            FROM mrml_authority.dispatch_attempts
            WHERE scope_id = :scope AND id = :id
        """),
                {"scope": scope_id, "id": attempt_id},
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise ReconciliationRefused("Exact scoped synthetic attempt required")
        return row

    def reconcile(
        self,
        attempt_id: UUID,
        transition_id: UUID,
        request_sha256: str,
        evidence: OpeningReadback,
    ) -> OpeningOutcome:
        """Attest replay against independent evidence. Keep uncertain attempts held."""
        with self._locked() as (session, scope_id):
            attempt = self._attempt(session, scope_id, attempt_id)
            decision = self._predecessor(session, scope_id, attempt.decision_id)
            opening = self._gate._scoped_intent(
                session, self._scope, decision.intent_id
            )
            side = opening.request["side"]
            assert isinstance(side, str)
            at = _clock(session)
            if (
                request_sha256 != attempt.request_sha256
                or request_sha256 != decision.fingerprint
            ):
                return OpeningOutcome.CONFLICTING_EVIDENCE
            outcome = _classify(
                self._scope,
                attempt.request_reference,
                side,
                opening.quantity,
                attempt.recorded_at,
                at,
                evidence,
            )
            if outcome not in {OpeningOutcome.ACCEPTED, OpeningOutcome.REJECTED}:
                return outcome
            try:
                state, transition = self._resolution(
                    session, scope_id, attempt, decision, transition_id, at, outcome
                )
                assert (
                    transition.positions_id is not None
                    and transition.orders_id is not None
                )
                assert state.latest_assessment is not None
                ids = state.latest_assessment.inputs.transaction_ids
                facts = {
                    self._gate._load(
                        session, self._scope, scope_id, identity
                    ).value: identity
                    for identity in ids
                }
                positions = self._gate._load(
                    session, self._scope, scope_id, transition.positions_id
                )
                orders = self._gate._load(
                    session, self._scope, scope_id, transition.orders_id
                )
                assert evidence.exposure is not None
                if (
                    len(ids) != 2
                    or evidence.acknowledgement not in facts
                    or evidence.confirmation not in facts
                    or not evidence.exposure.matches(positions, orders)
                    or state.positions != positions
                    or state.orders != orders
                    or _normalized_exposure_window(state)[1] is not None
                ):
                    return OpeningOutcome.CONFLICTING_EVIDENCE
                ack_id = facts[evidence.acknowledgement]
                confirmation_id = facts[evidence.confirmation]
            except (ReconciliationRefused, ReplayUnavailable, GateEvidenceError):
                return OpeningOutcome.CONFLICTING_EVIDENCE
            assert evidence.confirmation is not None
            session.execute(
                text("""
                INSERT INTO mrml_authority.synthetic_open_resolutions
                    (attempt_id, scope_id, intent_id, successor_revision,
                        acknowledgement_id, confirmation_id, positions_id, orders_id,
                        outcome, deal_id)
                VALUES (:attempt, :scope, :intent, :revision,
                    :ack, :confirmation, :positions, :orders, :outcome, :deal)
            """),
                {
                    "attempt": attempt_id,
                    "scope": scope_id,
                    "intent": opening.id,
                    "revision": transition.revision,
                    "ack": ack_id,
                    "confirmation": confirmation_id,
                    "positions": positions.id,
                    "orders": orders.id,
                    "outcome": outcome,
                    "deal": evidence.confirmation.transaction_deal_id
                    if outcome == OpeningOutcome.ACCEPTED
                    else None,
                },
            )
            return outcome

    def reconcile_empirical_open(
        self,
        attempt_id: UUID,
        peer: socket,
    ) -> str:
        """Finalize one native-evidence-backed empirical OPEN atomically."""
        from mrml.data.protected_acquisition import AcquisitionRefused, _operator

        if not self._operators:
            raise ReconciliationRefused("Protected empirical operator mapping required")
        try:
            principal_id = _operator(peer, self._operators)
        except AcquisitionRefused as error:
            raise ReconciliationRefused(str(error)) from None
        from mrml.data._empirical_open_evidence import (
            _decode,
            replay_empirical_open,
        )
        from mrml.data._empirical_open_reconciliation import (
            _replay_attribution,
        )
        from mrml.data.ig_empirical_eligibility import ActionTerms

        try:
            with self._service_locked(attempt_id, principal_id) as (session, _):
                snapshot = session.scalar(
                    text("""
                SELECT mrml_acquisition_api.read_empirical_reconciliation_source(
                    :attempt, :principal, :account
                )
            """),
                    {
                        "attempt": attempt_id,
                        "principal": principal_id,
                        "account": self._scope.account_id,
                    },
                )
                if not isinstance(snapshot, dict):
                    raise ReconciliationRefused(
                        "Exact empirical OPEN evidence unavailable"
                    )
                try:
                    opening = json.loads(snapshot["document"])
                    action = _decode(opening["action"], ActionTerms)
                except (AcquisitionRefused, ValueError):
                    return "unresolved"
                if action.scope != self._scope:
                    raise ReconciliationRefused("Empirical OPEN scope mismatch")
                try:
                    eligibility = replay_empirical_open(
                        snapshot["document"],
                        snapshot["digest"],
                        expected_action=action,
                        lane=snapshot.get("lane", "connected-synthetic"),
                    )
                    derived = _replay_attribution(snapshot, action, eligibility)
                except (AcquisitionRefused, ValueError):
                    return "unresolved"
                predicate = session.scalar(
                    text("""
                    SELECT mrml_acquisition_api
                        .empirical_native_successor_predicate(
                            :attempt, :principal, :account
                        )
                """),
                    {
                        "attempt": attempt_id,
                        "principal": principal_id,
                        "account": self._scope.account_id,
                    },
                )
                if not isinstance(predicate, dict):
                    raise ReconciliationRefused(
                        "Protected empirical predicate unavailable"
                    )
                predicate_outcome = predicate.get("outcome")
                findings = predicate.get("findings")
                if (
                    predicate_outcome
                    not in {
                        "expected",
                        "abnormal",
                        "rejected",
                        "unresolved",
                    }
                    or not isinstance(findings, list)
                    or any(not isinstance(item, str) for item in findings)
                ):
                    raise ReconciliationRefused(
                        "Protected empirical predicate schema refused"
                    )
                if predicate_outcome == "unresolved":
                    return "unresolved"
                expected_values = {
                    "outcome": derived.outcome,
                    "deal_id": derived.deal_id,
                    "quantity": derived.quantity,
                    "execution_level": derived.execution_level,
                    "reference_level": derived.reference_level,
                    "adverse_deviation": derived.adverse_deviation,
                    "account_margin_sek": derived.account_margin_sek,
                    "candidate_margin_sek": derived.candidate_margin_sek,
                    "stressed_margin_sek": derived.stressed_margin_sek,
                    "margin_difference_sek": derived.margin_difference_sek,
                    "stressed_margin_difference_sek": (
                        derived.stressed_margin_difference_sek
                    ),
                }
                for key, expected in expected_values.items():
                    actual = predicate.get(key)
                    if key.endswith("_id") or key == "outcome":
                        matches = actual == expected
                    elif expected is None:
                        matches = actual is None
                    elif isinstance(expected, Decimal):
                        try:
                            tolerance = (
                                Decimal("0.01") if key.endswith("_sek") else Decimal(0)
                            )
                            matches = abs(Decimal(str(actual)) - expected) <= tolerance
                        except (ArithmeticError, ValueError):
                            matches = False
                    else:
                        matches = False
                    if not matches:
                        return "unresolved"
                if sorted(findings) != sorted(derived.findings):
                    return "unresolved"
                result = session.scalar(
                    text("""
                    SELECT mrml_acquisition_api.finalize_empirical_open(
                        :attempt, :principal, :account
                    )
                """),
                    {
                        "attempt": attempt_id,
                        "principal": principal_id,
                        "account": self._scope.account_id,
                    },
                )
                return self._validate_empirical_finalization(
                    result,
                    attempt_id,
                    snapshot,
                    predicate_outcome,
                )
        except (JournalStorageError, SQLAlchemyError):
            recovered = self._read_empirical_finalization(
                attempt_id,
                principal_id,
                str(snapshot["digest"])
                if "snapshot" in locals() and isinstance(snapshot, dict)
                else None,
            )
            if recovered is not None:
                return recovered
            raise ReconciliationRefused(
                "Empirical reconciliation commit could not be verified"
            ) from None

    def reconcile_empirical_close(self, attempt_id: UUID, peer: socket) -> str:
        """Resolve the exact terminal CLOSE or read its committed result."""
        from mrml.data.protected_acquisition import AcquisitionRefused, _operator

        try:
            principal = _operator(peer, self._operators)
        except AcquisitionRefused as error:
            raise ReconciliationRefused(str(error)) from None
        params = {
            "attempt": attempt_id,
            "principal": principal,
            "account": self._scope.account_id,
        }
        original = None
        try:
            with self._gate._transaction() as session:
                session.connection(
                    execution_options={"isolation_level": "READ COMMITTED"}
                )
                session.execute(text("SET LOCAL synchronous_commit = on"))
                original = session.scalar(
                    text("""
                    SELECT mrml_acquisition_api.finalize_empirical_close(
                        :attempt, :principal, :account
                    )
                    """),
                    params,
                )
        except (JournalStorageError, SQLAlchemyError):
            try:
                with self._gate._transaction() as session:
                    recovered = session.scalar(
                        text("""
                        SELECT mrml_acquisition_api.read_empirical_close_finalization(
                            :attempt, :principal, :account
                        )
                        """),
                        params,
                    )
            except (JournalStorageError, SQLAlchemyError):
                recovered = None
            if recovered is None or (
                original is not None
                and recovered.get("source_digest") != original.get("source_digest")
            ):
                raise ReconciliationRefused(
                    "Empirical CLOSE reconciliation commit could not be verified"
                ) from None
            original = recovered
        if original is None:
            return "unresolved"
        if (
            original.get("attempt") != str(attempt_id)
            or original.get("outcome") != "expected"
        ):
            raise ReconciliationRefused(
                "Empirical CLOSE reconciliation readback refused"
            )
        return "expected"

    def _validate_empirical_finalization(
        self,
        result: object,
        attempt_id: UUID,
        snapshot: dict[str, object],
        outcome: str,
    ) -> str:
        if not isinstance(result, dict):
            raise ReconciliationRefused("Empirical finalization readback unavailable")
        if (
            result.get("attempt_id") != str(attempt_id)
            or result.get("source_sha256") != snapshot["digest"]
            or result.get("outcome") != outcome
            or result.get("transport_outcome") != snapshot["transport_outcome"]
        ):
            raise ReconciliationRefused("Empirical finalization source mismatch")
        if outcome != "expected":
            if (
                result.get("transition_id") is not None
                or result.get("assessment_id") is not None
                or result.get("hold_state") != "pending"
            ):
                raise ReconciliationRefused(
                    "Non-expected empirical outcome was resolved"
                )
            return outcome
        predecessor = result.get("close_predecessor")
        attribution = result.get("attribution")
        try:
            predecessor_quantity = (
                Decimal(str(predecessor.get("quantity")))
                if isinstance(predecessor, dict)
                else None
            )
        except ArithmeticError:
            predecessor_quantity = None
        if (
            not isinstance(predecessor, dict)
            or not isinstance(attribution, dict)
            or predecessor.get("deal_id") != attribution.get("deal_id")
            or predecessor_quantity != Decimal("0.10")
            or predecessor.get("side") not in {"BUY", "SELL"}
            or predecessor.get("instrument") != MINI.epic
            or predecessor.get("stop_status") != "available"
            or predecessor.get("limit_status") != "missing"
            or predecessor.get("confirmation_stop_level")
            != predecessor.get("stop_level")
            or result.get("transition_present") is not True
            or result.get("hold_event_present") is not True
            or result.get("hold_state") != "committed"
            or result.get("assessment_id") is None
        ):
            raise ReconciliationRefused(
                "Protected empirical CLOSE predecessor readback refused"
            )
        if (
            snapshot["transport_outcome"] != "acknowledged"
            and result.get("acknowledgement_id") is not None
        ):
            raise ReconciliationRefused(
                "Uncertain dispatch outcome cannot fabricate acknowledgement"
            )
        return "expected"

    def _read_empirical_finalization(
        self,
        attempt_id: UUID,
        principal_id: UUID,
        source_sha256: str | None,
    ) -> str | None:
        try:
            with self._service_locked(attempt_id, principal_id) as (session, _):
                snapshot = session.scalar(
                    text("""
                    SELECT mrml_acquisition_api.read_empirical_reconciliation_source(
                        :attempt, :principal, :account
                    )
                """),
                    {
                        "attempt": attempt_id,
                        "principal": principal_id,
                        "account": self._scope.account_id,
                    },
                )
                result = session.scalar(
                    text("""
                    SELECT mrml_acquisition_api.read_empirical_open_finalization(
                        :attempt, :principal, :account
                    )
                """),
                    {
                        "attempt": attempt_id,
                        "principal": principal_id,
                        "account": self._scope.account_id,
                    },
                )
                if result is None:
                    return None
                if (
                    not isinstance(snapshot, dict)
                    or not isinstance(result, dict)
                    or result.get("source_sha256") != source_sha256
                    or snapshot.get("digest") != source_sha256
                ):
                    raise ReconciliationRefused(
                        "Conflicting empirical finalization readback"
                    )
                return self._validate_empirical_finalization(
                    result,
                    attempt_id,
                    snapshot,
                    str(result.get("outcome")),
                )
        except (JournalStorageError, SQLAlchemyError):
            raise ReconciliationRefused(
                "Empirical finalization readback unavailable"
            ) from None

    def _reconcile_empirical_open_replayed(
        self,
        attempt_id: UUID,
        principal_id: UUID,
        snapshot: dict[str, object],
        attribution: dict[str, object],
        evidence: OpeningReadback,
        assessment_id: UUID | None,
    ) -> str:
        outcome = attribution.get("outcome")
        if outcome not in {"expected", "abnormal", "rejected"}:
            raise ReconciliationRefused("Terminal empirical attribution required")
        source_sha256 = str(snapshot["digest"])
        if len(source_sha256) != 64 or any(
            character not in "0123456789abcdef" for character in source_sha256
        ):
            raise ReconciliationRefused("Empirical source digest refused")
        attribution_document = json.dumps(
            attribution,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
            default=str,
        )
        attribution_digest = digest(attribution_document)
        deal_id = attribution.get("deal_id")
        quantity_value = attribution.get("quantity")
        quantity = Decimal(str(quantity_value)) if quantity_value is not None else None
        if outcome == "expected" and (
            not isinstance(deal_id, str)
            or quantity != Decimal("0.10")
            or attribution.get("findings") not in (None, [], ())
            or assessment_id is None
        ):
            raise ReconciliationRefused(
                "Expected empirical OPEN terms and gate assessment required"
            )
        if outcome == "abnormal" and (
            deal_id is not None and not isinstance(deal_id, str)
        ):
            raise ReconciliationRefused("Abnormal empirical attribution refused")

        try:
            with self._service_locked(attempt_id, principal_id) as (session, scope_id):
                existing = session.scalar(
                    text("""
                    SELECT mrml_acquisition_api.read_empirical_open_reconciliation(
                        :attempt, :principal, :account
                    )
                """),
                    {
                        "attempt": attempt_id,
                        "principal": principal_id,
                        "account": self._scope.account_id,
                    },
                )
                if existing is not None:
                    if (
                        existing["source_sha256"] != source_sha256
                        or existing["attribution"] != attribution_document
                        or existing["attribution_sha256"] != attribution_digest
                        or existing["outcome"] != outcome
                    ):
                        raise ReconciliationRefused(
                            "Conflicting empirical reconciliation replay"
                        )
                    resolved = outcome == "expected"
                    if (
                        (existing["transition_id"] is not None) != resolved
                        or (resolved and existing["transition_present"] is not True)
                        or existing["hold_state"]
                        != ("committed" if resolved else "pending")
                    ):
                        raise ReconciliationRefused(
                            "Empirical reconciliation readback conflicts"
                        )
                    return str(existing["outcome"])

                at = _clock(session)
                binding = session.scalar(
                    text("""
                    SELECT mrml_acquisition_api.empirical_reconciliation_context(
                        :attempt, :principal, :account
                    )
                """),
                    {
                        "attempt": attempt_id,
                        "principal": principal_id,
                        "account": self._scope.account_id,
                    },
                )
                if (
                    binding is None
                    or binding["digest"] != source_sha256
                    or binding["hold_state"] != "pending"
                    or (
                        binding["transport_outcome"] != "acknowledged"
                        and evidence.acknowledgement is not None
                    )
                    or binding["purpose"] != "connected-synthetic"
                    or binding["evidence_lane"] != "connected-synthetic"
                    or binding["unresolved_holds"] != 1
                    or binding["request_context"]["decision"] != binding["decision"]
                    or binding["request_context"]["claim"] != binding["claim"]
                    or binding["request_context"]["intent"] != binding["intent"]
                ):
                    raise ReconciliationRefused(
                        "Exact empirical OPEN recovery hold unavailable"
                    )
                if evidence.confirmation is None or evidence.exposure is None:
                    raise ReconciliationRefused(
                        "Complete empirical terminal evidence required"
                    )
                if outcome in {"abnormal", "rejected"}:
                    session.execute(
                        text("""
                        SELECT mrml_acquisition_api
                            .record_empirical_open_attribution(
                                :attempt, :principal, :account, :source,
                                :attribution
                            )
                    """),
                        {
                            "attempt": attempt_id,
                            "principal": principal_id,
                            "account": self._scope.account_id,
                            "source": source_sha256,
                            "attribution": attribution_document,
                        },
                    )
                    return str(outcome)
                if outcome in {"expected", "abnormal"} and deal_id is not None:
                    positions = evidence.exposure.positions.positions
                    matching = [row for row in positions if row.deal_id == deal_id]
                    if (
                        len(matching) != 1
                        or quantity != matching[0].quantity
                        or evidence.confirmation.transaction_deal_id != deal_id
                        or evidence.confirmation.outcome != "ACCEPTED"
                    ):
                        raise ReconciliationRefused(
                            "Empirical attribution and independent readback differ"
                        )

                transition = None
                resolution = None
                gate_state = None
                if outcome in {"expected", "abnormal"} and assessment_id is not None:
                    gate_state = self._gate._recover(session, self._scope, scope_id, at)
                    claim = gate_state.latest_claim
                    if (
                        claim is not None
                        and len(gate_state.claims) == 1
                        and gate_state.outstanding_claims == gate_state.claims
                        and str(claim.id) == binding["claim"]
                        and gate_state.revision == binding["gate_revision"]
                        and gate_state.latest_assessment is not None
                        and gate_state.latest_assessment.id == assessment_id
                        and gate_state.positions is not None
                        and gate_state.orders is not None
                        and len(gate_state.latest_assessment.inputs.transaction_ids)
                        == 2
                        and evidence.exposure.matches(
                            gate_state.positions, gate_state.orders
                        )
                    ):
                        try:
                            resolution = self._gate._verify(
                                session,
                                self._scope,
                                scope_id,
                                claim,
                                assessment_id,
                                at,
                            )
                        except (GateEvidenceError, ReplayUnavailable):
                            resolution = None
                        if (
                            resolution is not None
                            and resolution.reason == TransitionReason.OPENING_RESOLVED
                            and resolution.position_deal_id == deal_id
                        ):
                            facts = {
                                self._gate._load(
                                    session, self._scope, scope_id, identity
                                ).value: identity
                                for identity in (
                                    resolution.assessment.inputs.transaction_ids
                                )
                            }
                            if evidence.confirmation not in facts or (
                                evidence.acknowledgement is not None
                                and evidence.acknowledgement not in facts
                            ):
                                resolution = None
                        if (
                            resolution is not None
                            and resolution.reason == TransitionReason.OPENING_RESOLVED
                            and resolution.position_deal_id == deal_id
                        ):
                            transition_id = uuid4()
                            transition = GateTransitionRow(
                                id=transition_id,
                                scope_id=scope_id,
                                revision=gate_state.revision + 1,
                                previous_revision=gate_state.revision,
                                reason=resolution.reason,
                                actor="protected-empirical-open",
                                policy=POLICY,
                                claim_id=claim.id,
                                intent_id=claim.intent_id,
                                assessment_id=assessment_id,
                                positions_id=resolution.assessment.inputs.positions_id,
                                orders_id=resolution.assessment.inputs.orders_id,
                                decided_at=at,
                                recorded_at=datetime.now(UTC),
                                before_blockers=list(gate_state.blockers),
                                after_blockers=list(
                                    self._gate._after(gate_state, resolution)
                                ),
                            )
                            session.execute(
                                text("""
                                SELECT mrml_acquisition_api
                                    .record_empirical_open_reconciliation(
                                        :attempt, :principal, :account, :source,
                                        :attribution, :transition, :revision,
                                        :assessment, :ack, :confirmation, :positions,
                                        :orders, :decided, :recorded,
                                        CAST(:before AS jsonb), CAST(:after AS jsonb)
                                    )
                            """),
                                {
                                    "attempt": attempt_id,
                                    "principal": principal_id,
                                    "account": self._scope.account_id,
                                    "source": source_sha256,
                                    "attribution": attribution_document,
                                    "transition": transition.id,
                                    "revision": transition.revision,
                                    "assessment": assessment_id,
                                    "ack": (
                                        facts[evidence.acknowledgement]
                                        if evidence.acknowledgement is not None
                                        else None
                                    ),
                                    "confirmation": facts[evidence.confirmation],
                                    "positions": transition.positions_id,
                                    "orders": transition.orders_id,
                                    "decided": transition.decided_at,
                                    "recorded": transition.recorded_at,
                                    "before": json.dumps(transition.before_blockers),
                                    "after": json.dumps(transition.after_blockers),
                                },
                            )
                            return str(outcome)

                if outcome == "expected":
                    raise ReconciliationRefused(
                        "Protected empirical OPEN successor gate required"
                    )

                return str(outcome)
        except (JournalStorageError, SQLAlchemyError):
            recovered = self._read_empirical_reconciliation(
                attempt_id,
                principal_id,
                self._scope.account_id,
                source_sha256,
                attribution_document,
                attribution_digest,
                str(outcome),
                str(snapshot["transport_outcome"]),
            )
            if recovered is not None:
                return recovered
            raise ReconciliationRefused(
                "Empirical reconciliation commit could not be verified"
            ) from None

    def _read_empirical_reconciliation(
        self,
        attempt_id: UUID,
        principal_id: UUID,
        account_id: str,
        source_sha256: str,
        attribution: str,
        attribution_sha256: str,
        outcome: str,
        transport_outcome: str,
    ) -> str | None:
        try:
            with self._gate._transaction() as session:
                row = session.scalar(
                    text("""
                    SELECT mrml_acquisition_api.read_empirical_open_reconciliation(
                        :attempt, :principal, :account
                    )
                """),
                    {
                        "attempt": attempt_id,
                        "principal": principal_id,
                        "account": account_id,
                    },
                )
                if row is None:
                    return None
                resolved = outcome == "expected"
                if (
                    row["source_sha256"] != source_sha256
                    or row["attribution"] != attribution
                    or row["attribution_sha256"] != attribution_sha256
                    or row["outcome"] != outcome
                    or row["transport_outcome"] != transport_outcome
                    or (row["transition_id"] is not None) != resolved
                    or (resolved and row["transition_present"] is not True)
                    or row["hold_state"] != ("committed" if resolved else "pending")
                ):
                    raise ReconciliationRefused(
                        "Conflicting empirical reconciliation readback"
                    )
                return str(row["outcome"])
        except (JournalStorageError, SQLAlchemyError):
            raise ReconciliationRefused(
                "Empirical reconciliation readback unavailable"
            ) from None

    def _resolution(
        self,
        session: Session,
        scope_id: UUID,
        attempt: RowMapping,
        decision: RowMapping,
        transition_id: UUID,
        at: datetime,
        outcome: OpeningOutcome,
    ) -> tuple[GateState, GateTransition]:
        state = self._gate._recover(session, self._scope, scope_id, at)
        claim = state.latest_claim
        reason = (
            TransitionReason.OPENING_RESOLVED
            if outcome == OpeningOutcome.ACCEPTED
            else TransitionReason.REJECTION_RESOLVED
        )
        if (
            claim is None
            or len(state.claims) != 1
            or claim.id != decision.claim_id
            or state.outstanding_claims
            or set(state.blockers)
            - {
                Blocker.IDENTITY_UNVERIFIED,
                Blocker.KNOWN_POSITION,
                Blocker.EXPOSURE_STALE,
            }
            or not state.history
            or state.latest_assessment is None
        ):
            raise ReconciliationRefused("Unresolved or conflicting account history")
        transition = state.history[-1]
        if (
            transition.id != transition_id
            or transition.claim_id != claim.id
            or transition.reason != reason
            or transition.intent_id != decision.intent_id
            or transition.previous_revision != decision.gate_revision
            or transition.revision != decision.gate_revision + 1
            or transition.assessment_id != state.latest_assessment.id
            or not attempt.recorded_at
            <= transition.decided_at
            <= transition.recorded_at
            <= at
        ):
            raise ReconciliationRefused("Exact replayed successor revision required")
        self._gate._recover_resolution(
            session, self._scope, scope_id, claim, transition, at
        )
        return state, transition

    def evaluate_full_close(
        self, attempt_id: UUID, intent_id: UUID, exposure: ExposureReadback
    ) -> StructuralClose:
        """Check exact current CLOSE structure before any future atomic consumption."""
        with self._locked() as (session, scope_id):
            attempt = self._attempt(session, scope_id, attempt_id)
            if session.scalar(
                text("""
                SELECT EXISTS (
                    SELECT FROM mrml_authority.dispatch_attempts
                    WHERE scope_id = :scope AND id = :attempt
                        AND empirical_decision_id IS NOT NULL
                )
            """),
                {"scope": scope_id, "attempt": attempt_id},
            ):
                raise ReconciliationRefused(
                    "Independent protected empirical CLOSE acquisition required"
                )
            decision = self._predecessor(session, scope_id, attempt.decision_id)
            proof = (
                session.execute(
                    text("""
                SELECT proof.*, gate.id AS transition_id
                FROM (
                    SELECT attempt_id, scope_id, intent_id, successor_revision,
                        acknowledgement_id, confirmation_id, positions_id, orders_id,
                        outcome, deal_id, recorded_at
                    FROM mrml_authority.synthetic_open_resolutions
                    UNION ALL
                    SELECT attempt_id, scope_id, intent_id, successor_revision,
                        acknowledgement_id, confirmation_id, positions_id, orders_id,
                        'accepted' AS outcome, deal_id, recorded_at
                    FROM mrml_authority.empirical_open_reconciliation_results
                    WHERE outcome = 'expected' AND transition_id IS NOT NULL
                ) proof
                JOIN public.broker_gate_transitions gate
                    ON (gate.scope_id, gate.revision)
                    = (proof.scope_id, proof.successor_revision)
                WHERE proof.attempt_id = :id AND proof.scope_id = :scope
                    AND proof.outcome = 'accepted'
            """),
                    {"id": attempt_id, "scope": scope_id},
                )
                .mappings()
                .one_or_none()
            )
            if proof is None:
                raise ReconciliationRefused(
                    "Protected accepted OPEN attribution required"
                )
            at = _clock(session)
            state, transition = self._resolution(
                session,
                scope_id,
                attempt,
                decision,
                proof.transition_id,
                at,
                OpeningOutcome.ACCEPTED,
            )
            assert state.latest_assessment is not None
            if (
                set(state.latest_assessment.inputs.transaction_ids)
                != {proof.acknowledgement_id, proof.confirmation_id}
                or transition.revision != proof.successor_revision
                or (transition.positions_id, transition.orders_id)
                != (proof.positions_id, proof.orders_id)
                or state.positions is None
                or state.orders is None
                or not exposure.matches(state.positions, state.orders)
                or not isinstance(state.positions.value, PositionRead)
                or not isinstance(state.orders.value, WorkingOrderRead)
                or len(state.positions.value.positions) != 1
                or state.orders.value.orders
            ):
                raise ReconciliationRefused(
                    "Independent current exposure binding refused"
                )
            position: Position = state.positions.value.positions[0]
            deadline, issue = _normalized_exposure_window(state)
            closing = self._gate._scoped_intent(session, self._scope, intent_id)
            canonical = _verified_request(closing)
            if (
                issue is not None
                or deadline is None
                or at >= deadline
                or position.deal_id != proof.deal_id
                or position.instrument != MINI.epic
                or position.quantity != Decimal("0.10")
                or position.open_level is None
                or position.stop_level is None
                or position.limit_level is not None
                or not position.open_level.is_finite()
                or not position.stop_level.is_finite()
                or Decimal(1 if position.side == "BUY" else -1)
                * (position.open_level - position.stop_level)
                != Decimal("100")
                or closing.request["order_type"] != "MARKET"
                or closing.request["expiry"] != "-"
                or closing.request["time_in_force"] is not None
            ):
                raise ReconciliationRefused(
                    "Fresh exact Mini full CLOSE terms required"
                )
            self._gate._closing_preparation(session, closing, state, at)
            approval, refusal = _approval(session, closing, self._scope, canonical)
            if (
                refusal
                or approval is None
                or not max(proof.recorded_at, closing.created_at)
                <= approval.issued_at
                <= at
                < approval.expires_at
            ):
                raise ReconciliationRefused(
                    "Separate current unconsumed CLOSE approval required"
                )
            principal = session.scalar(
                text("""
                SELECT b.principal_id FROM mrml_authority.approval_principals b
                JOIN mrml_authority.operator_principals p USING (scope_id, principal_id)
                WHERE b.scope_id = :scope AND b.authorization_id = :authorization
                    AND p.active AND p.issuer_operator = :operator
                    AND NOT EXISTS (
                        SELECT FROM public.execution_approvals other
                        WHERE other.scope_id = :scope AND other.operation = 'CLOSE'
                            AND other.authorization_id <> :authorization
                            AND other.issued_at >= :resolution_at
                    )
                    AND NOT EXISTS (
                        SELECT FROM public.execution_reservations
                        WHERE scope_id = :scope AND id <> :opening_reservation
                    )
            """),
                {
                    "scope": scope_id,
                    "authorization": approval.authorization_id,
                    "operator": approval.operator,
                    "resolution_at": proof.recorded_at,
                    "opening_reservation": decision.reservation_id,
                },
            )
            if principal is None:
                raise ReconciliationRefused(
                    "CLOSE principal or successor authority conflict"
                )
            valid_before = min(deadline, approval.expires_at)
            if not at <= _clock(session) < valid_before:
                raise ReconciliationRefused("CLOSE evidence or approval window elapsed")
            return StructuralClose(
                self._scope,
                intent_id,
                closing.fingerprint,
                attempt.id,
                transition.id,
                state.revision,
                approval.authorization_id,
                principal,
                decision.policy_id,
                decision.policy_digest,
                state.positions.id,
                state.orders.id,
                position.deal_id,
                position.quantity,
                valid_before,
            )
