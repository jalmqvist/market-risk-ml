"""Storage for exact-action approvals, independent of dispatch and admission."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from mrml.broker.journal_models import ExecutionBase


class ApprovalRow(ExecutionBase):
    __tablename__ = "execution_approvals"
    __table_args__ = (
        Index(
            "uq_execution_approval_decision_binding",
            "scope_id",
            "intent_id",
            "authorization_id",
            "operation",
            "fingerprint",
            unique=True,
        ).ddl_if(dialect="postgresql"),
        ForeignKeyConstraint(
            ["scope_id", "intent_id"],
            ["execution_intents.scope_id", "execution_intents.id"],
        ),
        CheckConstraint("confirmation = 'CONFIRMED'", name="ck_approval_confirmation"),
        CheckConstraint("expires_at > issued_at", name="ck_approval_expiry"),
    )

    authorization_id: Mapped[UUID] = mapped_column(primary_key=True)
    intent_id: Mapped[UUID] = mapped_column(unique=True)
    scope_id: Mapped[UUID]
    account_id: Mapped[str] = mapped_column(String(128))
    operation: Mapped[str] = mapped_column(String(16))
    canonical_request: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(String(64))
    operator: Mapped[str] = mapped_column(String(128))
    confirmation: Mapped[str] = mapped_column(String(16))
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
