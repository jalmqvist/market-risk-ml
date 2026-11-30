"""Persistence for non-dispatchable approval consumption."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from mrml.broker.journal_models import ExecutionBase


class ReservationRow(ExecutionBase):
    __tablename__ = "execution_reservations"
    __table_args__ = (
        UniqueConstraint("scope_id", "gate_revision"),
        CheckConstraint("gate_revision >= 0", name="ck_execution_reservation_revision"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    authorization_id: Mapped[UUID] = mapped_column(
        ForeignKey("execution_approvals.authorization_id"), unique=True
    )
    scope_id: Mapped[UUID] = mapped_column(ForeignKey("execution_accounts.id"))
    gate_revision: Mapped[int]
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
