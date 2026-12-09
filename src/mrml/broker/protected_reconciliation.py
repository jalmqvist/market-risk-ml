"""Offline rc1 reconciliation against the protected native authority journal.

The caller supplies independently collected synthetic facts. This module has
no broker client or service endpoint. All protected reads and writes require
the database owner of the rehearsal database.
"""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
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
from mrml.broker.journal import JournalStorageError, _validate_scope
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
        source_sha256: str,
        attribution: dict[str, object],
        evidence: OpeningReadback,
        assessment_id: UUID | None = None,
    ) -> str:
        """Persist replayed empirical attribution and its protected gate successor."""
        outcome = attribution.get("outcome")
        if outcome not in {"expected", "abnormal", "rejected"}:
            raise ReconciliationRefused("Terminal empirical attribution required")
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
            with self._locked() as (session, scope_id):
                attempt = self._attempt(session, scope_id, attempt_id)
                existing = (
                    session.execute(
                        text("""
                    SELECT * FROM mrml_authority.empirical_open_reconciliation_results
                    WHERE scope_id = :scope AND attempt_id = :attempt
                """),
                        {"scope": scope_id, "attempt": attempt_id},
                    )
                    .mappings()
                    .one_or_none()
                )
                if existing is not None:
                    if (
                        existing.source_sha256 != source_sha256
                        or existing.attribution != attribution_document
                        or existing.attribution_sha256 != attribution_digest
                        or existing.outcome != outcome
                    ):
                        raise ReconciliationRefused(
                            "Conflicting empirical reconciliation replay"
                        )
                    if (
                        existing.transition_id is not None
                        and session.scalar(
                            text("""
                        SELECT EXISTS (
                            SELECT FROM public.broker_gate_transitions g
                            WHERE g.id = :transition AND g.scope_id = :scope
                                AND g.revision = :revision
                                AND g.reason = 'OPENING_RESOLVED'
                                AND g.assessment_id = :assessment
                                AND g.positions_id = :positions
                                AND g.orders_id = :orders
                        ) AND mrml_authority.native_hold_state(:hold) = 'committed'
                    """),
                            {
                                "transition": existing.transition_id,
                                "scope": scope_id,
                                "revision": existing.successor_revision,
                                "assessment": existing.assessment_id,
                                "positions": existing.positions_id,
                                "orders": existing.orders_id,
                                "hold": existing.hold_id,
                            },
                        )
                        is not True
                    ):
                        raise ReconciliationRefused(
                            "Empirical reconciliation readback conflicts"
                        )
                    return str(existing.outcome)

                at = _clock(session)
                binding = (
                    session.execute(
                        text("""
                    SELECT d.id AS decision_id, d.claim_id, d.hold_id,
                        d.original_xid::text AS original_xid, d.gate_revision,
                        d.decided_at, d.expires_at, d.principal_id,
                        e.digest AS admission_digest, h.request_context,
                        mrml_authority.native_hold_state(h.id) AS hold_state,
                        outcome.outcome AS dispatch_outcome
                    FROM mrml_authority.empirical_open_decisions d
                    JOIN mrml_authority.dispatch_attempts a
                        ON (a.scope_id, a.empirical_decision_id, a.id,
                            a.intent_id, a.claim_id, a.admission_hold_id,
                            a.admission_xid) =
                           (d.scope_id, d.id, :attempt, d.intent_id, d.claim_id,
                            d.hold_id, d.original_xid)
                    JOIN mrml_authority.empirical_open_evidence e
                        ON (e.scope_id, e.id, e.hold_id, e.original_xid) =
                           (d.scope_id, d.acquisition_id, d.hold_id, d.original_xid)
                    JOIN mrml_authority.native_recovery_holds h
                        ON (h.scope_id, h.id, h.original_xid) =
                           (d.scope_id, d.hold_id, d.original_xid)
                    JOIN mrml_authority.empirical_dispatch_outcomes outcome
                        ON outcome.attempt_id = a.id
                    WHERE d.scope_id = :scope AND d.id = :decision
                        AND a.purpose = 'connected-synthetic'
                        AND d.evidence_lane = 'connected-synthetic'
                        AND d.purpose = 'BOUNDED_DEMO_LIFECYCLE'
                """),
                        {
                            "scope": scope_id,
                            "attempt": attempt_id,
                            "decision": attempt.decision_id,
                        },
                    )
                    .mappings()
                    .one_or_none()
                )
                if (
                    binding is None
                    or binding.admission_digest != source_sha256
                    or binding.hold_state != "pending"
                    or binding.dispatch_outcome != "acknowledged"
                    or not binding.decided_at <= at < binding.expires_at
                    or binding.request_context["decision"] != str(binding.decision_id)
                    or binding.request_context["claim"] != str(binding.claim_id)
                    or binding.request_context["intent"] != str(attempt.intent_id)
                    or session.scalar(
                        text("""
                        SELECT count(*) FROM mrml_authority.native_recovery_holds h
                        WHERE h.scope_id = :scope
                            AND mrml_authority.native_hold_state(h.id) <> 'cleared'
                    """),
                        {"scope": scope_id},
                    )
                    != 1
                ):
                    raise ReconciliationRefused(
                        "Exact empirical OPEN recovery hold unavailable"
                    )
                if not (
                    evidence.acknowledgement is not None
                    and evidence.confirmation is not None
                    and evidence.exposure is not None
                ):
                    raise ReconciliationRefused(
                        "Complete empirical terminal evidence required"
                    )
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
                        and claim.id == binding.claim_id
                        and gate_state.revision == binding.gate_revision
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
                            if (
                                evidence.acknowledgement not in facts
                                or evidence.confirmation not in facts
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
INSERT INTO
mrml_authority.empirical_open_reconciliation_results (
                                        attempt_id, scope_id, intent_id, decision_id,
                                        claim_id, hold_id, original_xid, source_sha256,
                                        attribution, attribution_sha256, outcome,
                                        deal_id,
                                        quantity, transition_id, successor_revision,
                                        assessment_id, acknowledgement_id,
                                        confirmation_id, positions_id, orders_id
                                    ) VALUES (
                                        :attempt, :scope, :intent, :decision, :claim,
                                        :hold, CAST(:xid AS xid8), :source,
                                        :attribution, :attribution_digest, :outcome,
                                        :deal, :quantity, :transition, :revision,
                                        :assessment, :ack, :confirmation, :positions,
                                        :orders
                                    )
                            """),
                                {
                                    "attempt": attempt_id,
                                    "scope": scope_id,
                                    "intent": attempt.intent_id,
                                    "decision": binding.decision_id,
                                    "claim": binding.claim_id,
                                    "hold": binding.hold_id,
                                    "xid": binding.original_xid,
                                    "source": source_sha256,
                                    "attribution": attribution_document,
                                    "attribution_digest": attribution_digest,
                                    "outcome": outcome,
                                    "deal": deal_id,
                                    "quantity": quantity,
                                    "transition": transition_id,
                                    "revision": transition.revision,
                                    "assessment": assessment_id,
                                    "ack": facts[evidence.acknowledgement],
                                    "confirmation": facts[evidence.confirmation],
                                    "positions": transition.positions_id,
                                    "orders": transition.orders_id,
                                },
                            )
                            session.add(transition)
                            session.flush()
                            session.execute(
                                text("""
                                INSERT INTO mrml_authority.native_recovery_events (
                                    hold_id, revision, state, original_xact_status,
                                    primary_snapshot_sha256, marker_snapshot_sha256
                                )
                                SELECT :hold, coalesce(max(revision), 0) + 1,
                                    'committed', 'committed', :digest, :digest
                                FROM mrml_authority.native_recovery_events
                                WHERE hold_id = :hold
                            """),
                                {
                                    "hold": binding.hold_id,
                                    "digest": source_sha256,
                                },
                            )
                            return str(outcome)

                if outcome == "expected":
                    raise ReconciliationRefused(
                        "Protected empirical OPEN successor gate required"
                    )

                session.execute(
                    text("""
                    INSERT INTO mrml_authority.empirical_open_reconciliation_results (
                        attempt_id, scope_id, intent_id, decision_id, claim_id,
                        hold_id, original_xid, source_sha256, attribution,
                        attribution_sha256, outcome, deal_id, quantity
                    ) VALUES (
                        :attempt, :scope, :intent, :decision, :claim, :hold,
                        CAST(:xid AS xid8), :source, :attribution,
                        :attribution_digest, :outcome, :deal, :quantity
                    )
                """),
                    {
                        "attempt": attempt_id,
                        "scope": scope_id,
                        "intent": attempt.intent_id,
                        "decision": binding.decision_id,
                        "claim": binding.claim_id,
                        "hold": binding.hold_id,
                        "xid": binding.original_xid,
                        "source": source_sha256,
                        "attribution": attribution_document,
                        "attribution_digest": attribution_digest,
                        "outcome": outcome,
                        "deal": deal_id,
                        "quantity": quantity,
                    },
                )
                return str(outcome)
        except (JournalStorageError, SQLAlchemyError):
            recovered = self._read_empirical_reconciliation(
                attempt_id,
                source_sha256,
                attribution_document,
                attribution_digest,
                str(outcome),
            )
            if recovered is not None:
                return recovered
            raise ReconciliationRefused(
                "Empirical reconciliation commit could not be verified"
            ) from None

    def _read_empirical_reconciliation(
        self,
        attempt_id: UUID,
        source_sha256: str,
        attribution: str,
        attribution_sha256: str,
        outcome: str,
    ) -> str | None:
        try:
            with self._locked() as (session, scope_id):
                row = (
                    session.execute(
                        text("""
                    SELECT r.*,
                        mrml_authority.native_hold_state(r.hold_id) AS hold_state
                    FROM mrml_authority.empirical_open_reconciliation_results r
                    WHERE r.scope_id = :scope AND r.attempt_id = :attempt
                """),
                        {"scope": scope_id, "attempt": attempt_id},
                    )
                    .mappings()
                    .one_or_none()
                )
                if row is None:
                    return None
                if (
                    row.source_sha256 != source_sha256
                    or row.attribution != attribution
                    or row.attribution_sha256 != attribution_sha256
                    or row.outcome != outcome
                ):
                    raise ReconciliationRefused(
                        "Conflicting empirical reconciliation readback"
                    )
                if row.transition_id is not None:
                    transition = session.execute(
                        text("""
                        SELECT id FROM public.broker_gate_transitions
                        WHERE scope_id = :scope AND id = :transition
                            AND revision = :revision
                    """),
                        {
                            "scope": scope_id,
                            "transition": row.transition_id,
                            "revision": row.successor_revision,
                        },
                    ).scalar_one_or_none()
                    if transition is None or row.hold_state != "committed":
                        return None
                return str(row.outcome)
        except (JournalStorageError, SQLAlchemyError, ValueError):
            return None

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
