"""Independent issuer projection for protected empirical actions."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection

from mrml.broker.approval import ApprovalRefused
from mrml.broker.evidence import Position, Scope
from mrml.data._ig_dispatch import _freeze_request, _FrozenRequest
from mrml.data.ig_empirical_policy import empirical_policy_for_digest


@dataclass(frozen=True, repr=False)
class EmpiricalOpenPresentation:
    intent_id: UUID
    scope_id: UUID
    authorization_id: UUID
    principal_id: UUID
    policy_id: UUID
    policy_digest: str
    operator: str
    wire: _FrozenRequest
    started_at: datetime
    actual: bool = False

    @property
    def effective_terms(self) -> str:
        """Render the actual request body, including FILL_OR_KILL and stop units."""
        return self.wire.body.decode("ascii")


def present_empirical_open(
    db: Connection, scope: Scope, intent: UUID, operator: str, *, actual: bool = False
) -> EmpiricalOpenPresentation:
    return _present_empirical(db, scope, intent, operator, close=False, actual=actual)


def present_empirical_close(
    db: Connection, scope: Scope, intent: UUID, operator: str, *, actual: bool = False
) -> EmpiricalOpenPresentation:
    return _present_empirical(db, scope, intent, operator, close=True, actual=actual)


def _present_empirical(
    db: Connection,
    scope: Scope,
    intent: UUID,
    operator: str,
    *,
    close: bool,
    actual: bool,
) -> EmpiricalOpenPresentation:
    operation = "close" if close else "open"
    suffix = "_actual" if actual else ""
    row = db.execute(
        text(f"""
            SELECT p.*, statement_timestamp() AS started_at
            FROM public.mrml_present_empirical_{operation}{suffix}
                (:intent, :account, :operator) p
        """),
        {"intent": intent, "account": scope.account_id, "operator": operator},
    ).one_or_none()
    if row is None or row.approved_at > row.started_at:
        raise ApprovalRefused("Empirical action presentation unavailable")
    predecessor = row.predecessor if close else None
    position = (
        Position(
            predecessor["deal"],
            predecessor["instrument"],
            predecessor["side"],
            Decimal(predecessor["quantity"]),
        )
        if predecessor is not None
        else None
    )
    try:
        policy = empirical_policy_for_digest(row.policy_digest)
        wire = _freeze_request(
            scope,
            scope.account_id,
            row.canonical,
            row.fingerprint,
            predecessor=position,
            policy_version=policy.version,
        )
    except ValueError:
        raise ApprovalRefused("Unrecognized empirical policy or wire") from None
    if wire.digest != row.wire_digest:
        raise ApprovalRefused("Protected and rendered empirical wire digests differ")
    return EmpiricalOpenPresentation(
        intent,
        row.scope_id,
        row.authorization_id,
        row.principal_id,
        row.policy_id,
        row.policy_digest,
        operator,
        wire,
        row.started_at,
        actual,
    )


def issue_empirical_open(
    db: Connection, presentation: EmpiricalOpenPresentation, expires_at: datetime
) -> datetime:
    """Issue after independent confirmation using a caller-owned transaction."""
    return _issue_empirical(db, presentation, expires_at, close=False)


def issue_empirical_close(
    db: Connection, presentation: EmpiricalOpenPresentation, expires_at: datetime
) -> datetime:
    return _issue_empirical(db, presentation, expires_at, close=True)


def _issue_empirical(
    db: Connection,
    presentation: EmpiricalOpenPresentation,
    expires_at: datetime,
    *,
    close: bool,
) -> datetime:
    operation = "close" if close else "open"
    suffix = "_actual" if presentation.actual else ""
    issued: datetime = db.execute(
        text(f"""
            SELECT public.mrml_issue_empirical_{operation}{suffix}(
                :intent, :account, :operator, :authorization, :principal,
                :policy, :digest, :wire, :started, :expiry
            )
        """),
        {
            "intent": presentation.intent_id,
            "account": presentation.wire.scope.account_id,
            "operator": presentation.operator,
            "authorization": presentation.authorization_id,
            "principal": presentation.principal_id,
            "policy": presentation.policy_id,
            "digest": presentation.policy_digest,
            "wire": presentation.wire.digest,
            "started": presentation.started_at,
            "expiry": expires_at,
        },
    ).scalar_one()
    return issued
