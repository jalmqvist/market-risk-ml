"""Evaluate committed IG demo actions without recording or granting admission."""

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from enum import StrEnum
from time import monotonic
from uuid import UUID

from requests.exceptions import RequestException
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from mrml.broker.admission import MAX_COLLECTION_SPAN
from mrml.broker.approval import ApprovalRefused, _clock, _verified_request
from mrml.broker.approval_models import ApprovalRow
from mrml.broker.evidence import PositionRead, Scope, WorkingOrderRead
from mrml.broker.gate import (
    MAX_AGE,
    Blocker,
    GateEvidenceError,
    GateJournal,
    GateState,
    _full,
)
from mrml.broker.journal import JournalConflict, JournalStorageError, _validate_scope
from mrml.broker.journal_models import ClaimRow, IntentRow
from mrml.broker.observations import ReplayUnavailable
from mrml.broker.reservation_models import ReservationRow
from mrml.data.ig import IGError, IGExecutionCapture
from mrml.data.ig_broker_state import position_evidence, working_order_evidence
from mrml.data.ig_demo_execution_evidence import acquire_demo_execution_evidence
from mrml.data.ig_eurusd_mini import MINI


class OperationalOutcome(StrEnum):
    REFUSED = "REFUSED"
    INCOMPLETE = "INCOMPLETE"


@dataclass(frozen=True)
class OperationalEvaluation:
    scope: Scope = field(repr=False)
    intent_id: UUID
    operation: str | None = None
    fingerprint: str | None = None
    authorization_id: UUID | None = None
    gate_revision: int | None = None
    gate_blockers: tuple[Blocker, ...] = ()
    approval_verified: bool = False
    acquisition_status: str = "not_attempted"
    exposure_complete: bool = False
    exposure_fresh: bool = False
    native_findings: tuple[str, ...] = ()
    refusals: tuple[str, ...] = ()
    evaluated_at: datetime | None = None
    expires_at: datetime | None = None
    version: str = field(default="ig-demo-operational-evaluation-v1", init=False)
    contract_verified: bool = field(default=False, init=False)
    risk_verified: bool = field(default=False, init=False)
    margin_verified: bool = field(default=False, init=False)
    dispatch_authorized: bool = field(default=False, init=False)
    missing: tuple[str, ...] = field(
        default=(
            "native_quote_tick_unverified",
            "operational_risk_unverified",
            "sek_funds_coverage_unverified",
            "atomic_admission_unimplemented",
        ),
        init=False,
    )

    @property
    def outcome(self) -> OperationalOutcome:
        if self.refusals:
            return OperationalOutcome.REFUSED
        return OperationalOutcome.INCOMPLETE


class OperationalAdmissionEvaluator:
    """Own the E2A acquisition and evaluate within the journal's account lock."""

    def __init__(
        self,
        engine: Engine,
        *,
        account_id: str,
        api_key: str,
        username: str,
        password: str,
    ) -> None:
        if engine.dialect.name != "postgresql":
            raise ValueError("Operational evaluation requires PostgreSQL")
        self._scope = Scope("IG", "demo", account_id)
        _validate_scope(self._scope)
        self._journal = GateJournal(engine)
        self._credentials = (api_key, username, password)

    def evaluate(self, scope: Scope, intent_id: UUID) -> OperationalEvaluation:
        result = OperationalEvaluation(scope, intent_id)
        if scope != self._scope:
            return replace(result, refusals=("scope_not_configured_ig_demo_account",))

        try:
            with self._journal._transaction() as session:
                row = self._journal._scoped_intent(session, scope, intent_id)
                result = replace(result, evaluated_at=_clock(session))
                canonical = _verified_request(row)
                result = replace(
                    result, operation=row.operation, fingerprint=row.fingerprint
                )

            api_key, username, password = self._credentials
            try:
                evidence = acquire_demo_execution_evidence(
                    environment="demo",
                    account_id=self._scope.account_id,
                    api_key=api_key,
                    username=username,
                    password=password,
                )
            except (IGError, RequestException):
                return replace(
                    result,
                    acquisition_status="failed",
                    refusals=("authenticated_acquisition_failed",),
                )
            capture = evidence.capture
            if (
                evidence.scope != scope
                or capture.account.account_id != scope.account_id
                or capture.account.active is not True
                or capture.market.epic != MINI.epic
            ):
                return replace(
                    result,
                    acquisition_status="identity_conflict",
                    refusals=("authenticated_scope_mismatch",),
                )
            result = replace(
                result,
                acquisition_status="authenticated_sequential",
                exposure_complete=(
                    capture.positions.count == len(capture.position_rows)
                    and capture.working_orders.count == len(capture.working_order_rows)
                ),
                native_findings=evidence.blockers,
            )
            with self._journal._transaction() as session:
                # Read gate updates committed by the previous lock holder even
                # when the account row itself was unchanged.
                session.connection(
                    execution_options={"isolation_level": "READ COMMITTED"}
                )
                row = self._journal._scoped_intent(session, scope, intent_id, lock=True)
                if (
                    _verified_request(row) != canonical
                    or row.fingerprint != result.fingerprint
                ):
                    return replace(result, refusals=("committed_intent_changed",))
                gate_checked_at = _clock(session)
                state = self._journal._recover(
                    session, scope, row.scope_id, gate_checked_at
                )
                refusals = self._action_refusals(
                    session, row, state, capture, gate_checked_at
                )
                exposure_deadline, exposure_issue = _compare_exposure(state, capture)
                if exposure_issue:
                    refusals.append(exposure_issue)
                approval, approval_issue = _approval(session, row, scope, canonical)
                at = _clock(session)
                deadline = capture.session.authenticated_at + MAX_AGE
                session_age = monotonic() - capture.session.authenticated_tick
                fresh = capture.finished_at <= at < deadline and (
                    capture.session_age_seconds <= session_age < MAX_AGE.total_seconds()
                )
                if fresh:
                    deadline = min(
                        deadline, at + MAX_AGE - timedelta(seconds=session_age)
                    )
                if at < gate_checked_at:
                    refusals.append("database_clock_order_unverified")
                if not fresh or not result.exposure_complete:
                    refusals.append("authenticated_evidence_stale_or_incomplete")
                if exposure_deadline is not None and at >= exposure_deadline:
                    refusals.append("stored_exposure_expired")
                approval_current = approval is not None and (
                    row.created_at <= approval.issued_at <= at < approval.expires_at
                )
                if approval is not None and not approval_current:
                    refusals.append("approval_outside_original_window")
                if approval_issue:
                    refusals.append(approval_issue)

                # Keep the actual recovered blockers visible. Only this call's
                # authenticated, current capture can satisfy its identity requirement.
                blockers = set(state.blockers)
                if fresh and result.exposure_complete:
                    blockers.discard(Blocker.IDENTITY_UNVERIFIED)
                if row.operation == "CLOSE":
                    blockers.discard(Blocker.KNOWN_POSITION)
                refusals.extend(sorted(blockers))
                expires = (
                    min(deadline, exposure_deadline, approval.expires_at)
                    if not refusals
                    and exposure_deadline is not None
                    and approval is not None
                    else None
                )
                return replace(
                    result,
                    gate_revision=state.revision,
                    gate_blockers=state.blockers,
                    authorization_id=approval.authorization_id
                    if approval is not None
                    else None,
                    approval_verified=approval_current and approval_issue is None,
                    exposure_fresh=fresh,
                    refusals=tuple(refusals),
                    evaluated_at=at,
                    expires_at=expires,
                )
        except (LookupError, ApprovalRefused):
            return replace(result, refusals=("committed_mini_intent_unverified",))
        except (JournalConflict, JournalStorageError, ReplayUnavailable):
            return replace(result, refusals=("account_evaluation_unverified",))

    def _action_refusals(
        self,
        session: Session,
        row: IntentRow,
        state: GateState,
        capture: IGExecutionCapture,
        at: datetime,
    ) -> list[str]:
        if row.operation == "CLOSE":
            try:
                self._journal._closing_preparation(session, row, state, at)
            except (GateEvidenceError, JournalConflict, LookupError):
                return ["full_close_binding_unverified"]
            return []
        return _open_refusals(row, state, capture)


def _open_refusals(
    row: IntentRow, state: GateState, capture: IGExecutionCapture
) -> list[str]:
    refusals = []
    stop = row.stop_distance if row.stop_distance is not None else row.stop_level
    if stop is None or stop <= 0:
        refusals.append("protective_stop_required")
    if (
        row.request.get("order_type") != "MARKET"
        or row.request.get("currency") != MINI.order_currency
        or row.request.get("expiry") != capture.market.expiry.value
        or row.request.get("force_open") is not True
        or row.request.get("guaranteed_stop") is not False
    ):
        refusals.append("open_terms_outside_reviewed_profile")
    if state.claims:
        refusals.append("open_lifecycle_successor_unsupported")
    if capture.position_rows or capture.working_order_rows:
        refusals.append("open_requires_flat_account")
    return refusals


def _normalized_exposure_window(state: GateState) -> tuple[datetime | None, str | None]:
    positions, orders = state.positions, state.orders
    if (
        not _full(positions)
        or not _full(orders)
        or positions is None
        or orders is None
        or positions.collection is None
        or orders.collection is None
        or positions.collection.started_at is None
        or orders.collection.started_at is None
        or not isinstance(positions.value, PositionRead)
        or not isinstance(orders.value, WorkingOrderRead)
    ):
        return None, "stored_account_exposure_unverified"
    start = min(positions.collection.started_at, orders.collection.started_at)
    end = max(
        positions.value.provenance.observed_at, orders.value.provenance.observed_at
    )
    if not start <= end <= start + MAX_COLLECTION_SPAN:
        return None, "stored_exposure_collection_outside_window"
    return start + MAX_AGE, None


def _compare_exposure(
    state: GateState, capture: IGExecutionCapture
) -> tuple[datetime | None, str | None]:
    deadline, issue = _normalized_exposure_window(state)
    if issue is not None:
        return None, issue
    positions, orders = state.positions, state.orders
    assert positions is not None and isinstance(positions.value, PositionRead)
    assert orders is not None and isinstance(orders.value, WorkingOrderRead)
    if set(positions.value.positions) != {
        position_evidence(item) for item in capture.position_rows
    } or set(orders.value.orders) != {
        working_order_evidence(item) for item in capture.working_order_rows
    }:
        return None, "stored_and_broker_exposure_disagree"
    return deadline, None


def _approval(
    session: Session, row: IntentRow, scope: Scope, canonical: str
) -> tuple[ApprovalRow | None, str | None]:
    try:
        authorization = UUID(row.authorization_id)
    except ValueError:
        return None, "authorization_uuid_invalid"
    approval = session.get(ApprovalRow, authorization)
    if (
        str(authorization) != row.authorization_id
        or approval is None
        or approval.scope_id != row.scope_id
        or approval.account_id != scope.account_id
        or approval.intent_id != row.id
        or approval.operation != row.operation
        or approval.canonical_request != canonical
        or approval.fingerprint != row.fingerprint
        or not approval.operator.strip()
        or approval.confirmation != "CONFIRMED"
    ):
        return None, "exact_approval_unverified"
    reservation = session.scalar(
        select(ReservationRow.id).where(
            ReservationRow.authorization_id == authorization
        )
    )
    claimed = session.scalar(
        select(ClaimRow.id)
        .join(IntentRow, IntentRow.id == ClaimRow.intent_id)
        .where(
            ClaimRow.scope_id == row.scope_id,
            IntentRow.authorization_id == row.authorization_id,
        )
        .limit(1)
    )
    if reservation is not None or claimed is not None:
        return approval, "approval_already_reserved_or_claimed"
    return approval, None
