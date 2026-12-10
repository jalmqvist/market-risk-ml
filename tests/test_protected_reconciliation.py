"""Protected OPEN proof and full CLOSE rehearsal on disposable PostgreSQL."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import DBAPIError, OperationalError, SQLAlchemyError
from test_approval_policy import approve, publish
from test_execution_reservation import binding
from test_ig_mini_risk import native_v2_payload
from test_native_atomic_admission import structural_schema, substitute
from test_operational_admission import SCOPE, commit, stored_reads
from test_postgres_roles import isolated_db  # noqa: F401
from test_protected_native_evidence import REQUEST_V2, transport
from test_protected_native_evidence import native_db as native_db
from test_protected_native_evidence import peer as peer

from mrml.broker import protected_reconciliation as reconciliation
from mrml.broker.approval import ApprovalJournal
from mrml.broker.evidence import (
    Acknowledgement,
    AffectedDeal,
    Confirmation,
    Position,
    PositionRead,
    Provenance,
    WorkingOrder,
    WorkingOrderRead,
)
from mrml.broker.gate import GateEvidenceError, GateJournal
from mrml.broker.journal import (
    _PROTECTED_ACCOUNT_LOCK_SCOPE,
    ApprovedRequest,
    JournalConflict,
    JournalStorageError,
)
from mrml.broker.observations import AssessmentInputs, Collection
from mrml.broker.protected_reconciliation import (
    ExposureReadback,
    OpeningOutcome,
    OpeningReadback,
    ProtectedOpenReconciliation,
    ReconciliationRefused,
)
from mrml.broker.reservation import ReservationJournal
from mrml.data import _native_admission as native

REF = "synthetic-open-ref"
DEAL = "synthetic-open-deal"
POSITION = Position(
    DEAL,
    REQUEST_V2.instrument,
    "BUY",
    Decimal(".10"),
    REF,
    "OPEN",
    Decimal("11000"),
    stop_level=Decimal("10900"),
)
ORDER = WorkingOrder("order", POSITION.instrument, side="BUY", quantity=Decimal(".10"))
CLOSE = ApprovedRequest(
    "CLOSE",
    POSITION.instrument,
    "SELL",
    POSITION.quantity,
    "MARKET",
    "-",
    target_deal_id=DEAL,
)


def test_reconciliation_readback_distinguishes_database_error_from_absence():
    class FailedSession:
        def scalar(self, *_args, **_kwargs):
            raise SQLAlchemyError("synthetic read failure")

    class EmptySession:
        def scalar(self, *_args, **_kwargs):
            return None

    @contextmanager
    def transaction(session):
        yield session

    protected = object.__new__(ProtectedOpenReconciliation)
    identities = (
        uuid4(),
        uuid4(),
        SCOPE.account_id,
        "digest",
        "{}",
        "digest",
        "expected",
        "acknowledged",
    )
    protected._gate = SimpleNamespace(_transaction=lambda: transaction(FailedSession()))
    with pytest.raises(ReconciliationRefused, match="readback unavailable"):
        protected._read_empirical_reconciliation(*identities)

    protected._gate = SimpleNamespace(_transaction=lambda: transaction(EmptySession()))
    assert protected._read_empirical_reconciliation(*identities) is None


def test_observation_lock_reuses_only_matching_protected_account_lock():
    scope_id = uuid4()

    class Session:
        info = {}

        def scalar(self, query):
            self.query = query
            return SimpleNamespace(id=scope_id)

    session = Session()
    assert GateJournal._account(session, SCOPE, lock=True).id == scope_id
    assert session.query._for_update_arg is not None

    session.info[_PROTECTED_ACCOUNT_LOCK_SCOPE] = scope_id
    assert GateJournal._account(session, SCOPE, lock=True).id == scope_id
    assert session.query._for_update_arg is None

    session.info[_PROTECTED_ACCOUNT_LOCK_SCOPE] = uuid4()
    with pytest.raises(JournalConflict, match="lock scope mismatch"):
        GateJournal._account(session, SCOPE, lock=True)


@pytest.fixture
def setup_open(native_db, peer, monkeypatch):
    owner, url, _, _, _, _, config = native_db
    opening = commit(GateJournal(owner), replace(REQUEST_V2, request_reference=REF))
    definition = publish(owner, SCOPE)
    with owner.begin() as conn:
        approve(conn, definition)
        conn.exec_driver_sql("ALTER ROLE mrml_issuer LOGIN")
    issuer = create_engine(url.set(username="mrml_issuer"))
    service = create_engine(url.set(username="mrml_admission_service"))
    try:
        approvals = ApprovalJournal(
            issuer, account=config.account_id, operator="fixture-operator"
        )
        approvals.issue(*approvals.present(opening.id))
        stored_reads(GateJournal(owner), ago=2)
        structural_schema(owner)
        substitute(monkeypatch)
        transport(monkeypatch, market=native_v2_payload())
        native.ParkedNativeAdmission(config, service).acquire(opening.id, peer)
        with owner.connect() as conn:
            decision_id = conn.scalar(
                text("SELECT id FROM mrml_authority.native_open_decisions")
            )
        yield owner, url, approvals, opening, decision_id
    finally:
        issuer.dispose()
        service.dispose()


def exposure_at(at, positions=(POSITION,), orders=(), *, complete=True):
    def provenance():
        return Provenance(
            str(uuid4()), SCOPE, at + timedelta(microseconds=100), "readback"
        )

    collection = Collection("COMPLETE", at, at)
    return ExposureReadback(
        PositionRead(provenance(), complete, positions),
        collection if complete else replace(collection, status="INCOMPLETE"),
        WorkingOrderRead(provenance(), True, orders),
        collection,
    )


def fresh_readback(gate, exposure):
    positions = gate.record_collection(
        uuid4(), exposure.positions, exposure.positions_collection
    )
    orders = gate.record_collection(
        uuid4(), exposure.orders, exposure.orders_collection
    )
    return positions.id, orders.id


def recorded_open(setup, *, rejected=False):
    owner, _, _, opening, decision_id = setup
    protected = ProtectedOpenReconciliation(owner, SCOPE)
    attempt = uuid4()
    protected.record_synthetic_attempt(attempt, decision_id, opening.fingerprint)
    at = datetime.now(UTC)
    ack = Acknowledgement(Provenance("ack", SCOPE, at, "attempt-response"), REF)
    confirmation = Confirmation(
        Provenance(
            "confirmation", SCOPE, at + timedelta(microseconds=100), "confirmation"
        ),
        REF,
        "REJECTED" if rejected else "ACCEPTED",
        None if rejected else DEAL,
        () if rejected else (AffectedDeal(DEAL, "OPENED"),),
        POSITION.instrument,
        POSITION.side,
        POSITION.quantity,
        object_status="OPEN" if not rejected else None,
        definitive_rejection=rejected,
        level=POSITION.open_level if not rejected else None,
        stop_level=POSITION.stop_level if not rejected else None,
    )
    exposure = exposure_at(
        at + timedelta(microseconds=200), positions=() if rejected else (POSITION,)
    )
    gate = GateJournal(owner)
    transactions = tuple(
        gate.record_transaction(uuid4(), opening.id, fact).id
        for fact in (ack, confirmation)
    )
    positions, orders = fresh_readback(gate, exposure)
    assessment = gate.assess_opening(
        uuid4(),
        SCOPE,
        opening.id,
        AssessmentInputs(positions, orders, transactions),
        evaluated_at=datetime.now(UTC),
        max_age=timedelta(seconds=30),
    )
    (claim,) = gate.claim_history(SCOPE)
    transition = gate.resolve_claim(
        uuid4(),
        SCOPE,
        claim.id,
        assessment.id,
        expected_revision=0,
        actor="synthetic-gate",
        decided_at=datetime.now(UTC),
    )
    return (
        protected,
        attempt,
        transition.id,
        OpeningReadback(ack, confirmation, exposure),
    )


def test_separate_approval_after_protected_attribution(setup_open):
    owner, _, issuer, opening, _ = setup_open
    protected, attempt, transition, evidence = recorded_open(setup_open)
    gate = GateJournal(owner)
    close = commit(gate, CLOSE)
    with pytest.raises(ReconciliationRefused, match="Protected accepted"):
        protected.evaluate_full_close(attempt, close.id, evidence.exposure)
    assert protected.reconcile(attempt, transition, opening.fingerprint, evidence) == (
        OpeningOutcome.ACCEPTED
    )
    with pytest.raises(ReconciliationRefused, match="unconsumed CLOSE approval"):
        protected.evaluate_full_close(attempt, close.id, evidence.exposure)
    issuer.issue(*issuer.present(close.id))

    refreshed = exposure_at(datetime.now(UTC))
    positions, orders = fresh_readback(gate, refreshed)
    with pytest.raises(ReconciliationRefused, match="current exposure"):
        protected.evaluate_full_close(attempt, close.id, evidence.exposure)
    result = protected.evaluate_full_close(attempt, close.id, refreshed)
    assert (result.positions_id, result.orders_id) == (positions, orders)
    assert result.gate_revision == 1
    assert result.deal_id == DEAL
    assert result.quantity == POSITION.quantity
    assert str(result.authorization_id) == close.authorization_id
    assert (
        "atomic_close_approval_consumption_and_claim_unimplemented"
        in result.prerequisites
    )
    assert len(gate.claim_history(SCOPE)) == 1


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("ack_only", OpeningOutcome.UNKNOWN),
        ("missing_exposure", OpeningOutcome.INCOMPLETE_EXPOSURE),
        ("incomplete", OpeningOutcome.INCOMPLETE_EXPOSURE),
        ("wrong_digest", OpeningOutcome.CONFLICTING_EVIDENCE),
        ("wrong_transition", OpeningOutcome.CONFLICTING_EVIDENCE),
        ("wrong_confirmation", OpeningOutcome.CONFLICTING_EVIDENCE),
        ("wrong_stop_conversion", OpeningOutcome.CONFLICTING_EVIDENCE),
        ("different_observation", OpeningOutcome.CONFLICTING_EVIDENCE),
        ("wrong_account", OpeningOutcome.CONFLICTING_EVIDENCE),
        ("absent_position", OpeningOutcome.STOPPED_OR_CHANGED),
        ("stop_moved", OpeningOutcome.STOPPED_OR_CHANGED),
        ("residual", OpeningOutcome.UNEXPECTED_POSITION),
        ("unrelated", OpeningOutcome.UNEXPECTED_POSITION),
        ("contingent", OpeningOutcome.CONTINGENT_EXPOSURE),
    ],
)
def test_inexact_outcome_leaves_durable_unresolved_attempt(setup_open, case, expected):
    owner, _, _, opening, _ = setup_open
    protected, attempt, transition, evidence = recorded_open(setup_open)
    digest = opening.fingerprint
    if case == "ack_only":
        evidence = replace(evidence, confirmation=None)
    elif case == "missing_exposure":
        evidence = replace(evidence, exposure=None)
    elif case == "incomplete":
        evidence = replace(
            evidence,
            exposure=replace(
                evidence.exposure,
                positions=replace(evidence.exposure.positions, complete=False),
            ),
        )
    elif case == "wrong_digest":
        digest = "0" * 64
    elif case == "wrong_transition":
        transition = uuid4()
    elif case == "wrong_stop_conversion":
        evidence = replace(
            evidence,
            confirmation=replace(evidence.confirmation, stop_level=Decimal("10950")),
        )
    elif case in {"wrong_confirmation", "different_observation", "wrong_account"}:
        confirmation = evidence.confirmation
        if case == "wrong_confirmation":
            confirmation = replace(confirmation, returned_reference="unrelated")
        else:
            provenance = confirmation.provenance
            confirmation = replace(
                confirmation,
                provenance=replace(
                    provenance,
                    evidence_id="other-confirmation",
                    scope=provenance.scope
                    if case != "wrong_account"
                    else replace(SCOPE, account_id="another-demo-account"),
                ),
            )
        evidence = replace(evidence, confirmation=confirmation)
    else:
        positions = {
            "absent_position": (),
            "stop_moved": (replace(POSITION, stop_level=Decimal("10800")),),
            "residual": (replace(POSITION, quantity=Decimal(".06")),),
            "unrelated": (POSITION, replace(POSITION, deal_id="another-deal")),
            "contingent": (POSITION,),
        }[case]
        exposure = evidence.exposure
        evidence = replace(
            evidence,
            exposure=replace(
                exposure,
                positions=replace(exposure.positions, positions=positions),
                orders=replace(
                    exposure.orders,
                    orders=((ORDER,) if case == "contingent" else ()),
                ),
            ),
        )
    assert protected.reconcile(attempt, transition, digest, evidence) == expected
    with owner.connect() as conn:
        assert (
            conn.scalar(
                text("SELECT count(*) FROM mrml_authority.synthetic_open_attempts")
            )
            == 1
        )
        assert (
            conn.scalar(
                text("SELECT count(*) FROM mrml_authority.synthetic_open_resolutions")
            )
            == 0
        )


def test_rejected_open_cannot_support_close(setup_open):
    _, _, _, opening, _ = setup_open
    protected, attempt, transition, evidence = recorded_open(setup_open, rejected=True)
    assert protected.reconcile(attempt, transition, opening.fingerprint, evidence) == (
        OpeningOutcome.REJECTED
    )
    with pytest.raises(ReconciliationRefused, match="Protected accepted"):
        protected.evaluate_full_close(attempt, uuid4(), evidence.exposure)


@pytest.mark.parametrize(
    "changes",
    [
        {"target_deal_id": "unrelated"},
        {"side": "BUY"},
        {"quantity": Decimal(".05")},
        {"instrument": "OTHER.EPIC"},
    ],
)
def test_close_uses_exact_deal_direction_size_and_instrument(setup_open, changes):
    owner, _, _, opening, _ = setup_open
    protected, attempt, transition, evidence = recorded_open(setup_open)
    assert protected.reconcile(attempt, transition, opening.fingerprint, evidence) == (
        OpeningOutcome.ACCEPTED
    )
    close = commit(GateJournal(owner), replace(CLOSE, **changes))
    with pytest.raises((ValueError, JournalConflict)):
        protected.evaluate_full_close(attempt, close.id, evidence.exposure)


def test_protected_write_rollback_and_concurrent_reconciliation(setup_open):
    owner, _, _, opening, _ = setup_open
    protected, attempt, transition, evidence = recorded_open(setup_open)

    def rollback(_):
        raise OperationalError(None, None, OSError("synthetic commit failure"))

    event.listen(owner, "commit", rollback, once=True)
    with pytest.raises(JournalStorageError):
        protected.reconcile(attempt, transition, opening.fingerprint, evidence)

    barrier = Barrier(2)

    def attest(_):
        barrier.wait(timeout=10)
        try:
            return protected.reconcile(
                attempt, transition, opening.fingerprint, evidence
            )
        except JournalConflict:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(attest, range(2)))
    assert outcomes.count(OpeningOutcome.ACCEPTED) == 1
    assert outcomes.count(None) == 1


def test_competing_successor_approvals_refuse(setup_open):
    owner, _, issuer, opening, _ = setup_open
    protected, attempt, transition, evidence = recorded_open(setup_open)
    protected.reconcile(attempt, transition, opening.fingerprint, evidence)
    first, second = (commit(GateJournal(owner), CLOSE) for _ in range(2))
    for close in (first, second):
        issuer.issue(*issuer.present(close.id))
    for close in (first, second):
        with pytest.raises(ReconciliationRefused, match="successor authority conflict"):
            protected.evaluate_full_close(attempt, close.id, evidence.exposure)


def test_runtime_and_issuer_cannot_attest_or_write_proof(setup_open):
    owner, url, _, opening, decision = setup_open
    with owner.begin() as conn:
        conn.exec_driver_sql("ALTER ROLE mrml_runtime LOGIN")
    for role in ("mrml_runtime", "mrml_issuer", "mrml_admission_service"):
        engine = create_engine(url.set(username=role))
        try:
            protected = ProtectedOpenReconciliation(engine, SCOPE)
            with pytest.raises(ReconciliationRefused, match="owner rehearsal"):
                protected.record_synthetic_attempt(
                    uuid4(), decision, opening.fingerprint
                )
            for table in ("synthetic_open_attempts", "synthetic_open_resolutions"):
                with engine.begin() as conn, pytest.raises(DBAPIError) as error:
                    conn.exec_driver_sql(
                        f"INSERT INTO mrml_authority.{table} DEFAULT VALUES"
                    )
                assert error.value.orig.sqlstate == "42501"
        finally:
            engine.dispose()


def test_unresolved_admission_recovery_blocks_attempt(setup_open):
    owner, _, _, opening, decision = setup_open
    with owner.begin() as conn:
        conn.exec_driver_sql("""
            INSERT INTO mrml_authority.native_recovery_events (hold_id, revision, state)
            SELECT hold_id, revision + 1, 'conflict'
            FROM mrml_authority.native_recovery_events WHERE state = 'committed'
        """)
    protected = ProtectedOpenReconciliation(owner, SCOPE)
    with pytest.raises(
        ReconciliationRefused, match="Unresolved admission recovery hold"
    ):
        protected.record_synthetic_attempt(uuid4(), decision, opening.fingerprint)


def test_gate_restriction_after_open_invalidates_successor(setup_open):
    owner, _, issuer, opening, _ = setup_open
    protected, attempt, transition, evidence = recorded_open(setup_open)
    protected.reconcile(attempt, transition, opening.fingerprint, evidence)
    gate = GateJournal(owner)
    close = commit(gate, CLOSE)
    issuer.issue(*issuer.present(close.id))
    gate.restrict(
        uuid4(),
        SCOPE,
        expected_revision=1,
        actor="fixture",
        decided_at=datetime.now(UTC),
    )
    with pytest.raises((ReconciliationRefused, GateEvidenceError)):
        protected.evaluate_full_close(attempt, close.id, evidence.exposure)


@pytest.mark.parametrize("past_reservation", [False, True])
def test_preparatory_or_historical_claim_cannot_be_an_attempt(
    native_db, past_reservation
):
    owner, url, _, _, _, _, config = native_db
    gate = GateJournal(owner)
    opening = commit(gate, replace(REQUEST_V2, stop_distance_unit=None))
    if past_reservation:
        with owner.begin() as conn:
            conn.exec_driver_sql("ALTER ROLE mrml_issuer LOGIN")
        with create_engine(url.set(username="mrml_issuer")).connect() as conn:
            issuer = ApprovalJournal(
                conn.engine, account=config.account_id, operator="fixture-operator"
            )
            issuer.issue(*issuer.present(opening.id))
        ReservationJournal(owner).reserve(
            replace(binding(opening), operator=issuer.operator)
        )
    claim = gate.claim_dispatch(SCOPE, opening.id)
    protected = ProtectedOpenReconciliation(owner, SCOPE)
    with pytest.raises(ReconciliationRefused, match="native OPEN decision and claim"):
        protected.record_synthetic_attempt(uuid4(), claim.id, opening.fingerprint)


def test_close_expiry_and_existing_approval_consumption(setup_open, monkeypatch):
    owner, _, issuer, opening, _ = setup_open
    protected, attempt, transition, evidence = recorded_open(setup_open)
    protected.reconcile(attempt, transition, opening.fingerprint, evidence)
    close = commit(GateJournal(owner), CLOSE)
    issuer.issue(*issuer.present(close.id))
    result = protected.evaluate_full_close(attempt, close.id, evidence.exposure)
    with monkeypatch.context() as patch:
        patch.setattr(reconciliation, "_clock", lambda _: result.valid_before)
        with pytest.raises(ReconciliationRefused, match="Fresh exact"):
            protected.evaluate_full_close(attempt, close.id, evidence.exposure)
    ReservationJournal(owner).reserve(
        replace(binding(close, revision=1), operator=issuer.operator)
    )
    with pytest.raises(ReconciliationRefused, match="unconsumed CLOSE approval"):
        protected.evaluate_full_close(attempt, close.id, evidence.exposure)


def test_close_after_lost_proof_commit_acknowledgement(setup_open):
    owner, _, issuer, opening, _ = setup_open
    protected, attempt, transition, evidence = recorded_open(setup_open)

    def commit_then_disconnect(conn):
        conn.connection.driver_connection.commit()
        raise OperationalError(None, None, OSError("synthetic acknowledgement loss"))

    event.listen(owner, "commit", commit_then_disconnect, once=True)
    with pytest.raises(JournalStorageError):
        protected.reconcile(attempt, transition, opening.fingerprint, evidence)

    close = commit(GateJournal(owner), CLOSE)
    issuer.issue(*issuer.present(close.id))
    restarted = ProtectedOpenReconciliation(owner, SCOPE)
    result = restarted.evaluate_full_close(attempt, close.id, evidence.exposure)
    assert result.transition_id == transition
    assert result.intent_id == close.id
    assert result.fingerprint == close.fingerprint
    assert not result.dispatch_authorized


def test_wrong_configured_account_refuses_rehearsal(setup_open):
    owner, _, _, opening, decision = setup_open
    other = ProtectedOpenReconciliation(
        owner, replace(SCOPE, account_id="another-demo")
    )
    with pytest.raises(ReconciliationRefused, match="IG demo scope unavailable"):
        other.record_synthetic_attempt(uuid4(), decision, opening.fingerprint)


@pytest.mark.parametrize("change", ["unrelated", "stop_moved", "incomplete", "order"])
def test_changed_latest_exposure_revokes_structural_close(setup_open, change):
    owner, _, issuer, opening, _ = setup_open
    protected, attempt, transition, evidence = recorded_open(setup_open)
    protected.reconcile(attempt, transition, opening.fingerprint, evidence)
    gate = GateJournal(owner)
    close = commit(gate, CLOSE)
    issuer.issue(*issuer.present(close.id))
    positions = {
        "unrelated": (POSITION, replace(POSITION, deal_id="other-position")),
        "stop_moved": (replace(POSITION, stop_level=Decimal("10800")),),
    }.get(change, (POSITION,))
    orders = (ORDER,) if change == "order" else ()
    exposure = exposure_at(
        datetime.now(UTC), positions, orders, complete=change != "incomplete"
    )
    fresh_readback(gate, exposure)
    with pytest.raises(ReconciliationRefused, match="account history"):
        protected.evaluate_full_close(attempt, close.id, exposure)


def test_close_approval_with_retired_principal_refuses(setup_open):
    owner, _, issuer, opening, _ = setup_open
    protected, attempt, transition, evidence = recorded_open(setup_open)
    protected.reconcile(attempt, transition, opening.fingerprint, evidence)
    close = commit(GateJournal(owner), CLOSE)
    issuer.issue(*issuer.present(close.id))
    with owner.begin() as conn:
        conn.exec_driver_sql(
            "UPDATE mrml_authority.operator_principals SET active = false"
        )
    with pytest.raises(ReconciliationRefused, match="CLOSE principal"):
        protected.evaluate_full_close(attempt, close.id, evidence.exposure)
