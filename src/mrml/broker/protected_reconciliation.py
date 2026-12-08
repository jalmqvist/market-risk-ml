"""Offline rc1 reconciliation against the protected native authority journal.

The caller supplies independently collected synthetic facts. This module has
no broker client or service endpoint. All protected reads and writes require
the database owner of the rehearsal database.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Engine, RowMapping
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
    Blocker,
    GateEvidenceError,
    GateJournal,
    GateState,
    GateTransition,
    TransitionReason,
    _fresh,
    _full,
)
from mrml.broker.journal import _validate_scope
from mrml.broker.observations import Collection, ReplayUnavailable, StoredObservation
from mrml.broker.operational_admission import _approval, _normalized_exposure_window
from mrml.data.ig_eurusd_mini import MINI
from mrml.data.protected_native_evidence import restricted_intent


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

    def __init__(self, engine: Engine, scope: Scope) -> None:
        _validate_scope(scope)
        if engine.dialect.name != "postgresql" or scope.provider != "IG":
            raise ValueError("Protected reconciliation requires PostgreSQL and IG demo")
        self._scope = scope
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
            SELECT * FROM mrml_authority.synthetic_open_attempts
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
            decision = self._predecessor(session, scope_id, attempt.decision_id)
            proof = (
                session.execute(
                    text("""
                SELECT proof.*, gate.id AS transition_id
                FROM mrml_authority.synthetic_open_resolutions proof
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
