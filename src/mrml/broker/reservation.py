"""Owner-only approval reservation transactions with no dispatch authority."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.orm import Session

from mrml.broker.approval import ApprovalRefused, _verified_request
from mrml.broker.approval_models import ApprovalRow
from mrml.broker.evidence import Scope
from mrml.broker.journal import ExecutionJournal, JournalConflict, JournalStorageError
from mrml.broker.journal_models import IntentRow
from mrml.broker.reservation_models import ReservationRow


@dataclass(frozen=True)
class ReservationBinding:
    id: UUID
    authorization_id: UUID
    intent_id: UUID
    scope: Scope
    operation: str
    canonical_request: str
    fingerprint: str
    operator: str
    gate_revision: int


@dataclass(frozen=True)
class RecordedReservation:
    """Historical approval consumption with an empty trusted evidence set."""

    binding: ReservationBinding
    decided_at: datetime
    approval_issued_at: datetime
    approval_expires_at: datetime


class ReservationUncertain(JournalStorageError):
    """Requires operator review before any further action."""


class ReservationJournal:
    """Persist only the approval-to-reservation relationship."""

    def __init__(self, engine: Engine) -> None:
        if engine.dialect.name != "postgresql":
            raise ValueError("Execution reservation requires PostgreSQL")
        self._engine = engine

    def reserve(self, binding: ReservationBinding) -> RecordedReservation:
        try:
            with Session(self._engine) as session:
                scope_id, approval = self._approval(session, binding, lock=True)
                row = self._find(session, binding.authorization_id)
                if row is not None:
                    return self._record(row, binding, scope_id, approval)
                row = ReservationRow(
                    id=binding.id,
                    scope_id=scope_id,
                    authorization_id=binding.authorization_id,
                    gate_revision=binding.gate_revision,
                )
                session.add(row)
                session.flush()
                session.refresh(row)
                expected = self._record(row, binding, scope_id, approval)
                try:
                    session.commit()
                except SQLAlchemyError:
                    session.invalidate()
                else:
                    return expected
        except DBAPIError as error:
            state = getattr(error.orig, "sqlstate", None)
            if state in {"22023", "23505"}:
                raise JournalConflict("Reservation refused by PostgreSQL") from None
            raise JournalStorageError("Reservation transaction failed") from None
        except SQLAlchemyError:
            raise JournalStorageError("Reservation transaction failed") from None

        # The original connection is discarded. Recovery only reads.
        try:
            with Session(self._engine) as session:
                recovered_scope, approval = self._approval(session, binding, lock=False)
                row = self._find(session, binding.authorization_id)
                if row is not None and recovered_scope == scope_id:
                    if (
                        self._record(row, binding, recovered_scope, approval)
                        == expected
                    ):
                        return expected
        except (SQLAlchemyError, JournalConflict):
            pass
        raise ReservationUncertain("Reservation outcome unverified. Stop for review.")

    @staticmethod
    def _approval(
        session: Session, binding: ReservationBinding, *, lock: bool
    ) -> tuple[UUID, ApprovalRow]:
        scope = binding.scope
        if (scope.provider, scope.environment) != ("IG", "demo"):
            raise JournalConflict("Reservation requires IG demo scope")
        account = ExecutionJournal._account(session, scope, lock=lock)
        approval = session.get(ApprovalRow, binding.authorization_id)
        if (
            account is None
            or approval is None
            or approval.scope_id != account.id
            or approval.account_id != scope.account_id
            or approval.intent_id != binding.intent_id
            or approval.operation != binding.operation
            or approval.canonical_request != binding.canonical_request
            or approval.fingerprint != binding.fingerprint
            or approval.operator != binding.operator
            or approval.confirmation != "CONFIRMED"
        ):
            raise JournalConflict("Exact approval binding unavailable")
        intent = session.get(IntentRow, binding.intent_id)
        try:
            if (
                intent is None
                or intent.scope_id != account.id
                or intent.authorization_id != str(binding.authorization_id)
                or intent.operation != binding.operation
                or intent.fingerprint != binding.fingerprint
                or _verified_request(intent) != binding.canonical_request
            ):
                raise JournalConflict("Exact intent binding unavailable")
        except ApprovalRefused:
            raise JournalConflict("Exact intent binding unavailable") from None
        return account.id, approval

    @staticmethod
    def _find(session: Session, authorization_id: UUID) -> ReservationRow | None:
        return session.scalar(
            select(ReservationRow).where(
                ReservationRow.authorization_id == authorization_id
            )
        )

    @staticmethod
    def _record(
        row: ReservationRow,
        binding: ReservationBinding,
        scope_id: UUID,
        approval: ApprovalRow,
    ) -> RecordedReservation:
        if (
            row.id != binding.id
            or row.scope_id != scope_id
            or row.authorization_id != binding.authorization_id
            or row.gate_revision != binding.gate_revision
            or not approval.issued_at <= row.decided_at < approval.expires_at
        ):
            raise JournalConflict("Conflicting reservation binding")
        return RecordedReservation(
            binding, row.decided_at, approval.issued_at, approval.expires_at
        )
