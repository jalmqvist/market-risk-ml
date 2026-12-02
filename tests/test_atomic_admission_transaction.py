"""Owner-only E2C-2B.2 transaction/recovery rehearsal on disposable PostgreSQL."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import asdict, dataclass, fields, replace
from datetime import timedelta
from math import inf, nextafter
from pathlib import Path
from time import monotonic, sleep
from uuid import UUID, uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from test_account_integrity import CLAIM, CLAIM_EVENT, DECISION, LOCK, scope_of
from test_approval import OPERATOR
from test_approval import issuer_db as issuer_db  # noqa: F401
from test_atomic_admission_foundation import CONSUMPTION
from test_execution_reservation import binding
from test_ig_demo_execution_evidence import CREDENTIALS, LOGIN, MINI_MARKET, setup
from test_operational_admission import PROPOSAL, SCOPE, commit, stored_reads
from test_postgres_roles import isolated_db  # noqa: F401
from test_protected_acquisition import _config
from test_protected_acquisition import peer as peer  # noqa: F401

from mrml.broker.approval import ApprovalJournal, _clock, _verified_request
from mrml.broker.gate import Blocker, GateJournal
from mrml.broker.operational_admission import (
    _approval,
    _compare_exposure,
    _open_refusals,
)
from mrml.broker.reservation import ReservationJournal
from mrml.data import _admission_recovery, ig
from mrml.data._admission_recovery import (
    SNAPSHOT,
    readback,
    retain_expected,
    sync_directory,
    sync_record,
)
from mrml.data._admission_recovery import (
    AdmissionRecoveryPending as Pending,
)
from mrml.data.ig_demo_execution_evidence import acquire_demo_execution_evidence
from mrml.data.protected_acquisition import (
    AcquisitionIdentity,
    AcquisitionWriteUnconfirmed,
    ProtectedAcquisitionService,
    _canonical_evidence,
    _operator,
    _record_capture,
    _remaining_capture_age,
)

# Synthetic policy and profile exist exclusively in this test module.
POLICY = "fixture-account-gate-v1"
PROFILE = "fixture-mini-open-v1"
SUBSTITUTED_BLOCKERS = frozenset(
    {
        "broker_session_expiry_unknown",
        "mini_size_increment_unsupported",
        "mini_rest_size_acceptance_unverified",
        "native_quote_scaling_unverified",
        "broker_quote_update_freshness_unverified",
        "rest_protective_stop_conversion_unverified",
        "sek_execution_margin_unverified",
    }
)
TABLES = (
    "mrml_authority.trusted_acquisitions",
    "mrml_authority.acquisition_attestations",
    "public.execution_reservations",
    "mrml_authority.operational_decisions",
    "public.execution_claims",
    "public.execution_evidence",
)
DECISION_WITH_CONTEXT = text(
    str(DECISION)
    .replace(
        "acquisition_valid_until\n",
        """acquisition_valid_until, principal_id, positions_id, positions_digest,
        orders_id, orders_digest, exposure_valid_until, monotonic_valid_until,
        manifest_version\n""",
    )
    .replace(
        ":attested, :valid_until",
        """:attested, :valid_until, :principal, :positions, :positions_digest,
        :orders, :orders_digest, :exposure_deadline, :monotonic_deadline, 1""",
    )
    .replace("'synthetic', 'synthetic'", ":policy, :profile")
)
IDENTITY = text("""
    SELECT p.principal_id
    FROM mrml_authority.approval_principals b
    JOIN mrml_authority.operator_principals p USING (scope_id, principal_id)
    JOIN mrml_authority.acquisition_service_scope m USING (scope_id)
    WHERE m.service_name = 'mrml_admission_service' AND p.active
        AND b.scope_id = :scope AND b.authorization_id = :approval
""")

CAPTURE_BOUNDS = text("""
    SELECT c.captured_at AS captured, t.attested_at AS attested,
        c.local_valid_until AS valid_until
    FROM mrml_authority.trusted_acquisitions c
    JOIN mrml_authority.acquisition_attestations t ON t.acquisition_id = c.id
    WHERE c.id = :acquisition AND t.id = :attestation
""")


class Refused(Exception):
    pass


@dataclass(frozen=True)
class Request:
    intent: UUID
    principal: UUID
    decision: UUID
    claim: UUID
    acquisition: AcquisitionIdentity

    def marker_record(self, scope):
        return {
            "version": 1,
            "intent": str(self.intent),
            "principal": str(self.principal),
            "scope": str(scope),
            "decision": str(self.decision),
            "claim": str(self.claim),
            **{name: str(value) for name, value in asdict(self.acquisition).items()},
        }


def capture_checks(capture):
    previous = capture.session.authenticated_tick

    def remaining():
        nonlocal previous
        tick = monotonic()
        if tick < previous:
            raise Refused("capture monotonic clock regression")
        previous = tick
        age = _remaining_capture_age(capture, tick=tick)
        if age is None or age <= timedelta(0):
            raise Refused("capture freshness")
        return age

    # Measure before any lock contention.
    remaining()
    return remaining


def record_open(session, request, evidence, remaining_age, *, fault=None):
    """Test policy permits one reviewed structural OPEN shape in a disposable DB."""
    journal = GateJournal(session.get_bind())
    initial = journal._scoped_intent(session, SCOPE, request.intent)
    scope = initial.scope_id
    session.execute(LOCK, {"scope": scope})
    at = _clock(session)
    row = journal._scoped_intent(session, SCOPE, request.intent)
    canonical = _verified_request(row)
    approval, issue = _approval(session, row, SCOPE, canonical)
    if issue is not None or approval is None:
        raise Refused("exact unused approval")
    if not row.created_at <= approval.issued_at <= at < approval.expires_at:
        raise Refused("original approval window")
    params = request.marker_record(scope) | {
        "approval": approval.authorization_id,
        "fingerprint": approval.fingerprint,
        "reservation": request.decision,
        "id": request.decision,
        "provenance": request.decision,
        "dedup": f"operational:{request.claim}",
        "issued": approval.issued_at,
        "expires": approval.expires_at,
        "policy": POLICY,
        "profile": PROFILE,
    }
    if session.scalar(IDENTITY, params) != request.principal:
        raise Refused("active principal or service mapping")
    capture = evidence.capture
    remaining_age()
    if evidence.scope != SCOPE:
        raise Refused("capture scope")
    if set(evidence.blockers) - SUBSTITUTED_BLOCKERS:
        raise Refused("non-substituted acquisition blocker")
    state = journal._recover(session, SCOPE, scope, at)
    # Reuse the diagnostic checks without accepting its result as authority.
    if row.operation != "OPEN":
        raise Refused("unsupported lifecycle")
    if _open_refusals(row, state, capture):
        raise Refused("unsupported OPEN terms or lifecycle")
    exposure_deadline, issue = _compare_exposure(state, capture)
    if (
        issue is not None
        or exposure_deadline is None
        or at >= exposure_deadline
        or set(state.blockers) - {Blocker.IDENTITY_UNVERIFIED}
        or state.positions is None
        or state.orders is None
    ):
        raise Refused("current gate or exposure")
    params |= {
        "revision": state.revision,
        "exposure_deadline": exposure_deadline,
        "positions": state.positions.id,
        "orders": state.orders.id,
    }
    for kind in ("positions", "orders"):
        params[f"{kind}_digest"] = session.scalar(
            text("SELECT digest FROM public.broker_observations WHERE id = :id"),
            {"id": params[kind]},
        )
    payload = _canonical_evidence(
        evidence, request.intent, request.principal, request.acquisition
    )
    remaining_age()
    checked_at = _clock(session)
    if not at <= checked_at < exposure_deadline:
        raise Refused("pre-write expiry or clock regression")
    conn = session.connection()
    # The login boundary is exercised in the same disposable transaction. The
    # fixture administrator resumes its identity for the parked write kernel.
    conn.exec_driver_sql("SET SESSION AUTHORIZATION mrml_admission_service")
    _record_capture(
        conn.connection.driver_connection,
        request.intent,
        request.principal,
        request.acquisition,
        payload,
    )
    conn.exec_driver_sql("RESET SESSION AUTHORIZATION")
    inject(fault, "capture")
    params |= dict(session.execute(CAPTURE_BOUNDS, params).mappings().one())
    session.execute(CONSUMPTION, params)
    inject(fault, "reservation")
    params["decided"] = session.scalar(
        text("SELECT decided_at FROM public.execution_reservations WHERE id = :id"),
        params,
    )
    remaining = remaining_age()
    params["monotonic_deadline"] = params["decided"] + remaining
    deadline = min(
        exposure_deadline,
        approval.expires_at,
        params["valid_until"],
        params["monotonic_deadline"],
    )
    if (
        not checked_at <= params["attested"] <= params["decided"] < deadline
        or params["captured"] > params["attested"]
    ):
        raise Refused("decision deadline or clock regression")
    params["deadline"] = deadline
    if fault != "deferred":
        session.execute(CLAIM_EVENT, params)
        inject(fault, "event")
        session.execute(CLAIM, params)
        inject(fault, "claim")
    session.execute(DECISION_WITH_CONTEXT, params)
    inject(fault, "decision")
    session.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
    return params


def inject(fault, phase):
    if fault == phase:
        raise Refused(phase)


def run_open(owner, marker, intent, peer, operators, *, fault=None, commit_mode=None):
    # The request carries only intent. The service derives all identities and
    # acquires and projects its own mocked authenticated evidence outside the lock.
    principal = _operator(peer, operators)
    if marker.exists():
        raise Pending
    request = Request(
        intent,
        principal,
        uuid4(),
        uuid4(),
        AcquisitionIdentity(*(uuid4() for _ in fields(AcquisitionIdentity))),
    )
    evidence = acquire_demo_execution_evidence(**CREDENTIALS)
    remaining_age = capture_checks(evidence.capture)
    with owner.connect() as conn:
        transaction = conn.begin()
        conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
        conn.exec_driver_sql("SET LOCAL lock_timeout = '2s'")
        conn.exec_driver_sql("SET LOCAL statement_timeout = '4s'")
        conn.exec_driver_sql("SET LOCAL synchronous_commit = on")
        conn.exec_driver_sql("SET LOCAL timezone = 'UTC'")
        with Session(conn) as session:
            scope = GateJournal(owner)._scoped_intent(session, SCOPE, intent).scope_id
            initial = request.marker_record(scope)
            # Exclusive create also shares E2C-2A's on-disk hold boundary.
            with marker.open("x", encoding="ascii") as file:
                os.fchmod(file.fileno(), 0o600)
                sync_record(file, initial)
            sync_directory(marker.parent)
            params = record_open(session, request, evidence, remaining_age, fault=fault)
            snapshot = conn.scalar(SNAPSHOT, params)
            if snapshot is None:
                raise Refused("complete precommit snapshot required")
            retain_expected(marker, initial | {"snapshot": snapshot})
        # The fixed deadline is the minimum of the original approval,
        # acquisition, exposure, and decision-time monotonic bounds.
        now = _clock(conn)
        remaining_age()
        if not params["decided"] <= now < params["deadline"]:
            raise Refused("precommit deadline or wall clock regression")
        try:
            if commit_mode == "no_commit":
                raise ConnectionError
            transaction.commit()
            if commit_mode == "lost_ack":
                raise ConnectionError
        except (ConnectionError, DBAPIError):
            conn.invalidate()
        if commit_mode == "hold":
            raise Pending
        return readback(owner, marker, principal)


@pytest.fixture
def rehearsal(issuer_db, monkeypatch, tmp_path, request):  # noqa: F811
    owner, runtime, issuer = issuer_db
    setup(monkeypatch)
    journal = GateJournal(runtime)
    variant = getattr(request, "param", None)
    terms = (
        replace(PROPOSAL, stop_level=None, stop_distance=None)
        if variant == "no_stop"
        else replace(PROPOSAL, stop_distance=PROPOSAL.quantity)
    )
    intent = commit(journal, terms)
    principal = uuid4()
    with owner.begin() as conn:
        scope = conn.scalar(
            text("SELECT scope_id FROM public.execution_intents WHERE id = :id"),
            {"id": intent.id},
        )
        conn.execute(
            text("""
                INSERT INTO mrml_authority.operator_principals
                    (scope_id, issuer_operator, principal_id)
                VALUES (:scope, :operator, :principal)
            """),
            {"scope": scope, "operator": OPERATOR, "principal": principal},
        )
        conn.execute(
            text("""
                INSERT INTO mrml_authority.acquisition_service_scope VALUES
                    ('mrml_admission_service', :scope)
            """),
            {"scope": scope},
        )
        conn.exec_driver_sql("""
            ALTER TABLE mrml_authority.operational_decisions
                DROP CONSTRAINT operational_decisions_disabled
        """)
    approval = ApprovalJournal(issuer, account=SCOPE.account_id, operator=OPERATOR)
    if variant != "missing_approval":
        approval.issue(*approval.present(intent.id))
    stored_reads(journal, ago=60 if variant == "stale" else 2)
    directory = tmp_path / "private"
    directory.mkdir(mode=0o700)
    return owner, journal, intent, principal, directory / "pending-acquisition.json"


def assert_empty(owner):
    with owner.connect() as conn:
        for table in TABLES:
            assert conn.scalar(text(f"SELECT count(*) FROM {table}")) == 0


@pytest.mark.parametrize("commit_mode", [None, "lost_ack"])
def test_complete_atomic_open_and_exact_recovery(rehearsal, peer, commit_mode):
    owner, journal, intent, principal, marker = rehearsal
    decision = run_open(
        owner,
        marker,
        intent.id,
        peer,
        {os.geteuid(): principal},
        commit_mode=commit_mode,
    )
    with owner.connect() as conn:
        for table in TABLES:
            assert conn.scalar(text(f"SELECT count(*) FROM {table}")) == 1
        row = conn.execute(
            text("""
            SELECT id, reservation_id, claim_id, principal_id,
                acquisition_captured_at, acquisition_attested_at, decided_at,
                expires_at, monotonic_valid_until,
                approval_expires_at, acquisition_valid_until, exposure_valid_until
            FROM mrml_authority.operational_decisions
        """)
        ).one()
        assert decision == row.id == row.reservation_id
        assert row.claim_id == journal.claim_history(SCOPE)[0].id
        assert row.principal_id == principal
        assert (
            row.acquisition_captured_at <= row.acquisition_attested_at <= row.decided_at
        )
        assert (
            row.decided_at
            < row.expires_at
            == min(
                row.approval_expires_at,
                row.acquisition_valid_until,
                row.exposure_valid_until,
                row.monotonic_valid_until,
            )
        )
    assert marker.exists()


@pytest.mark.parametrize(
    "fault", ["capture", "reservation", "event", "claim", "decision", "deferred"]
)
def test_complete_write_set_rolls_back(rehearsal, peer, fault):
    owner, _, intent, principal, marker = rehearsal
    with pytest.raises(DBAPIError if fault == "deferred" else Refused):
        run_open(owner, marker, intent.id, peer, {os.geteuid(): principal}, fault=fault)
    assert marker.exists()
    assert_empty(owner)


def test_uncertain_absence_and_restart_hold(rehearsal, peer):
    owner, _, intent, principal, marker = rehearsal
    with pytest.raises(Pending):
        run_open(
            owner,
            marker,
            intent.id,
            peer,
            {os.geteuid(): principal},
            commit_mode="no_commit",
        )
    expected = marker.read_bytes()
    with pytest.raises(Pending):
        readback(owner, marker, principal)
    with pytest.raises(Pending):
        run_open(owner, marker, intent.id, peer, {os.geteuid(): principal})
    assert marker.read_bytes() == expected
    assert_empty(owner)


def test_unbound_peer_rolls_back(rehearsal, peer):
    owner, _, intent, _, marker = rehearsal
    with pytest.raises(Refused, match="principal"):
        run_open(owner, marker, intent.id, peer, {os.geteuid(): uuid4()})
    assert_empty(owner)


def test_expected_context_sync_failure_aborts_commit(rehearsal, peer, monkeypatch):
    owner, _, intent, principal, marker = rehearsal

    def fail(*args):
        raise OSError("fixture disk unavailable")

    monkeypatch.setitem(globals(), "retain_expected", fail)
    with pytest.raises(OSError, match="disk unavailable"):
        run_open(owner, marker, intent.id, peer, {os.geteuid(): principal})
    assert marker.exists()
    assert "snapshot" not in json.loads(marker.read_bytes())
    assert_empty(owner)


def test_recovery_holds_on_conflict_and_unavailable_primary(rehearsal, peer):
    owner, _, intent, principal, marker = rehearsal
    with pytest.raises(Pending):
        run_open(
            owner,
            marker,
            intent.id,
            peer,
            {os.geteuid(): principal},
            commit_mode="hold",
        )
    context = json.loads(marker.read_bytes())
    with pytest.raises(Pending):
        readback(owner, marker, uuid4())
    unavailable = create_engine(owner.url.set(database="missing_disposable_primary"))
    try:
        with pytest.raises(Pending):
            readback(unavailable, marker, principal)
    finally:
        unavailable.dispose()
    retain_expected(marker, context | {"snapshot": "[]"})
    with pytest.raises(Pending):
        readback(owner, marker, principal)
    assert marker.exists()
    retain_expected(marker, context)
    assert readback(owner, marker, principal) == UUID(context["decision"])


def test_existing_e1_reservation_is_never_attached(rehearsal, peer):
    owner, _, intent, principal, marker = rehearsal
    ReservationJournal(owner).reserve(binding(intent))
    with pytest.raises(Refused, match="unused approval"):
        run_open(owner, marker, intent.id, peer, {os.geteuid(): principal})
    with owner.connect() as conn:
        for table in TABLES:
            expected = int(table == "public.execution_reservations")
            assert conn.scalar(text(f"SELECT count(*) FROM {table}")) == expected


@pytest.mark.parametrize("change", ["mapping", "principal", "gate", "capture_age"])
def test_locked_reload_after_contention(rehearsal, peer, change, monkeypatch):
    owner, _, intent, principal, marker = rehearsal
    with (
        owner.connect() as holder,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        scope = scope_of(holder, intent.id)
        holder.execute(LOCK, {"scope": scope})
        pid = holder.scalar(text("SELECT pg_backend_pid()"))
        factory = pool.submit(
            run_open, owner, marker, intent.id, peer, {os.geteuid(): principal}
        )
        try:
            deadline = monotonic() + 2
            while not holder.scalar(
                text("""
                SELECT EXISTS (
                    SELECT FROM pg_locks a
                    WHERE a.pid IS NOT NULL AND NOT a.granted
                        AND :pid = ANY(pg_blocking_pids(a.pid))
                )
            """),
                {"pid": pid},
            ):
                assert monotonic() < deadline, (
                    "admission never reached the account lock"
                )
                sleep(0.01)
            if change == "mapping":
                holder.exec_driver_sql(
                    "DELETE FROM mrml_authority.acquisition_service_scope"
                )
            elif change == "principal":
                holder.exec_driver_sql(
                    "UPDATE mrml_authority.operator_principals SET active = false"
                )
            elif change == "capture_age":
                monkeypatch.setitem(
                    globals(), "_remaining_capture_age", lambda *a, **k: None
                )
            else:
                holder.execute(
                    text("""
                    INSERT INTO public.broker_gate_transitions (
                        id, scope_id, revision, previous_revision, decided_at,
                        recorded_at, policy, actor, reason, before_blockers,
                        after_blockers
                    ) VALUES (
                        :id, :scope, 1, 0, clock_timestamp(), clock_timestamp(),
                        'account-gate-v1', 'fixture', 'OPERATIONAL_RESTRICTION', '[]',
                        '["OPERATIONAL_RESTRICTION"]'
                    )
                """),
                    {"id": uuid4(), "scope": scope},
                )
            holder.commit()
        finally:
            holder.rollback()
        with pytest.raises(Refused):
            factory.result(timeout=5)
    assert_empty(owner)


@pytest.mark.parametrize("same_authorization", [True, False])
def test_competing_open_has_one_complete_winner(
    rehearsal, peer, issuer_db, monkeypatch, same_authorization
):  # noqa: F811
    owner, journal, intent, principal, marker = rehearsal
    other_intent = intent
    if not same_authorization:
        other_intent = commit(
            journal, replace(PROPOSAL, stop_distance=PROPOSAL.quantity)
        )
        approvals = ApprovalJournal(
            issuer_db[2], account=SCOPE.account_id, operator=OPERATOR
        )
        approvals.issue(*approvals.present(other_intent.id))
    sessions = iter((setup(monkeypatch), setup(monkeypatch)))
    monkeypatch.setattr(ig.requests, "Session", lambda: next(sessions))
    operators = {os.geteuid(): principal}
    other_directory = marker.parent / "other-test-process"
    other_directory.mkdir(mode=0o700)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(run_open, owner, marker, intent.id, peer, operators)
        second = pool.submit(
            run_open,
            owner,
            other_directory / marker.name,
            other_intent.id,
            peer,
            operators,
        )
        successes = []
        refusals = []
        for result in (first, second):
            try:
                successes.append(result.result(timeout=8))
            except Refused as error:
                refusals.append(str(error))
    assert len(successes) == 1
    reason = (
        "exact unused approval"
        if same_authorization
        else ("unsupported OPEN terms or lifecycle")
    )
    assert refusals == [reason]
    with owner.connect() as conn:
        for table in TABLES:
            assert conn.scalar(text(f"SELECT count(*) FROM {table}")) == 1


def test_unmapped_approval_cannot_be_promoted_on_replay(issuer_db):  # noqa: F811
    owner, runtime, issuer = issuer_db
    journal = GateJournal(runtime)
    intent = commit(journal, replace(PROPOSAL, stop_distance=PROPOSAL.quantity))
    approvals = ApprovalJournal(issuer, account=SCOPE.account_id, operator=OPERATOR)
    confirmed = approvals.issue(*approvals.present(intent.id))
    with owner.begin() as conn:
        scope = scope_of(conn, intent.id)
        conn.execute(
            text("""
                INSERT INTO mrml_authority.operator_principals
                    (scope_id, issuer_operator, principal_id)
                VALUES (:scope, :operator, :principal)
            """),
            {"scope": scope, "operator": OPERATOR, "principal": uuid4()},
        )
    assert approvals.issue(*approvals.present(intent.id)) == confirmed
    with owner.connect() as conn:
        assert (
            conn.scalar(text("SELECT count(*) FROM mrml_authority.approval_principals"))
            == 0
        )


def test_recovery_of_expired_decision_keeps_original_identity(
    rehearsal, peer, monkeypatch
):
    owner, _, intent, principal, marker = rehearsal
    # Add a short conservative bound exclusively to the fixture's monotonic clock.
    monkeypatch.setitem(
        globals(), "_remaining_capture_age", lambda *a, **k: timedelta(seconds=1)
    )
    with pytest.raises(Pending):
        run_open(
            owner,
            marker,
            intent.id,
            peer,
            {os.geteuid(): principal},
            commit_mode="hold",
        )
    bound = text("SELECT id, expires_at FROM mrml_authority.operational_decisions")
    with owner.connect() as conn:
        original = conn.execute(bound).one()
        conn.execute(
            text("""
                SELECT pg_sleep(greatest(0, extract(epoch FROM
                    CAST(:expiry AS timestamptz) - clock_timestamp())) + 0.02)
            """),
            {"expiry": original.expires_at},
        )
        assert conn.scalar(text("SELECT clock_timestamp()")) > original.expires_at
    assert readback(owner, marker, principal) == original.id
    with owner.connect() as conn:
        assert conn.execute(bound).one() == original


@pytest.mark.parametrize(
    ("rehearsal", "reason"),
    [
        ("no_stop", "OPEN terms"),
        ("stale", "current gate or exposure"),
        ("missing_approval", "unused approval"),
    ],
    indirect=["rehearsal"],
)
def test_locked_checks_fail_closed(rehearsal, peer, reason):
    owner, _, intent, principal, marker = rehearsal
    with pytest.raises(Refused, match=reason):
        run_open(owner, marker, intent.id, peer, {os.geteuid(): principal})
    assert_empty(owner)


def test_historical_claim_blocks_initial_operational_open(rehearsal, peer):
    owner, journal, intent, principal, marker = rehearsal
    unrelated = commit(journal, replace(PROPOSAL, stop_distance=PROPOSAL.quantity))
    old = GateJournal(owner).claim_dispatch(SCOPE, unrelated.id)
    with pytest.raises(Refused, match="OPEN terms or lifecycle"):
        run_open(owner, marker, intent.id, peer, {os.geteuid(): principal})
    assert journal.claim_history(SCOPE) == (old,)
    with owner.connect() as conn:
        assert (
            conn.scalar(
                text("SELECT operational_decision_id FROM public.execution_claims")
            )
            is None
        )
        for table in TABLES[:4]:
            assert conn.scalar(text(f"SELECT count(*) FROM {table}")) == 0


def test_occupied_revision_rejects_another_approval(rehearsal, peer, issuer_db):
    owner, journal, intent, principal, marker = rehearsal
    other = commit(journal, replace(PROPOSAL, stop_distance=PROPOSAL.quantity))
    approvals = ApprovalJournal(
        issuer_db[2], account=SCOPE.account_id, operator=OPERATOR
    )
    approvals.issue(*approvals.present(other.id))
    ReservationJournal(owner).reserve(binding(other))
    with pytest.raises(DBAPIError, match="duplicate key"):
        run_open(owner, marker, intent.id, peer, {os.geteuid(): principal})
    with owner.connect() as conn:
        for table in TABLES:
            expected = int(table == "public.execution_reservations")
            assert conn.scalar(text(f"SELECT count(*) FROM {table}")) == expected


@pytest.mark.parametrize(
    ("phase", "failure", "message"),
    [
        ("decision", "wall_expiry", "precommit deadline"),
        ("sync", "wall_expiry", "precommit deadline"),
        ("sync", "wall_regression", "wall clock regression"),
        ("sync", "monotonic_regression", "monotonic clock regression"),
        ("sync", "monotonic_expiry", "capture freshness"),
    ],
)
def test_final_freshness_refuses_before_commit(
    rehearsal, peer, monkeypatch, phase, failure, message
):
    owner, _, intent, principal, marker = rehearsal
    persist = retain_expected
    wall_clock = _clock
    real_tick = monotonic
    inject_fault = inject
    last_tick = None
    changed = False

    def fake_tick():
        nonlocal last_tick
        if changed and failure == "monotonic_regression":
            # Reverse by one floating-point step, staying above capture age.
            return nextafter(last_tick, -inf)
        if changed and failure == "monotonic_expiry":
            return real_tick() + 60
        last_tick = real_tick()
        return last_tick

    def during_sync(*args):
        nonlocal changed
        persist(*args)
        if phase == "sync":
            changed = True

    def after_insert(fault, step):
        nonlocal changed
        inject_fault(fault, step)
        if phase == "decision" and step == "decision":
            changed = True

    def fake_wall(session):
        now = wall_clock(session)
        if changed and failure == "wall_expiry":
            return now + timedelta(minutes=10)
        if changed and failure == "wall_regression":
            return now - timedelta(seconds=2)
        return now

    # Keep real PostgreSQL insertion and constraints, replacing only the clocks
    # observed by the fixture when the selected phase finishes.
    monkeypatch.setitem(globals(), "_clock", fake_wall)
    monkeypatch.setitem(globals(), "monotonic", fake_tick)
    monkeypatch.setitem(globals(), "retain_expected", during_sync)
    monkeypatch.setitem(globals(), "inject", after_insert)
    with pytest.raises(Refused, match=message):
        run_open(owner, marker, intent.id, peer, {os.geteuid(): principal})
    assert "snapshot" in json.loads(marker.read_bytes())
    assert_empty(owner)


def test_verified_readback_keeps_hold_across_restart(rehearsal, peer, monkeypatch):
    owner, _, intent, principal, marker = rehearsal
    with pytest.raises(Pending):
        run_open(
            owner,
            marker,
            intent.id,
            peer,
            {os.geteuid(): principal},
            commit_mode="hold",
        )
    expected = marker.read_bytes()
    decision = UUID(json.loads(expected)["decision"])

    def unavailable(*args, **kwargs):
        pytest.fail("readback must never attempt marker finalization")

    # An unlink or directory sync failure cannot affect the marker because
    # exact readback performs neither operation.
    monkeypatch.setattr(Path, "unlink", unavailable)
    monkeypatch.setattr(_admission_recovery, "sync_directory", unavailable)
    assert readback(owner, marker, principal) == decision
    assert marker.read_bytes() == expected

    # Simulate a filesystem error after the exact database match. Recovery
    # fails closed, but never attempts to repair or remove the marker.
    lstat = Path.lstat

    def unavailable_marker(path, *args, **kwargs):
        if path == marker:
            raise OSError("marker status unavailable")
        return lstat(path, *args, **kwargs)

    with monkeypatch.context() as fault:
        fault.setattr(Path, "lstat", unavailable_marker)
        with pytest.raises(Pending):
            readback(owner, marker, principal)

    # Fresh invocations with the same durable state, without in-memory history.
    with pytest.raises(Pending):
        run_open(owner, marker, intent.id, peer, {os.geteuid(): principal})
    acquisition = ProtectedAcquisitionService(
        _config("unused", principal, marker.parent)
    )
    with pytest.raises(AcquisitionWriteUnconfirmed):
        acquisition.acquire(intent.id, peer)
    assert readback(owner, marker, principal) == decision
    assert marker.read_bytes() == expected


@pytest.mark.parametrize(
    "adverse",
    [
        "dealing_disabled",
        "dealing_missing",
        "market_closed",
        "delay",
        "missing_bid",
        "missing_limits",
        "missing_margin",
        "unknown_blocker",
    ],
)
def test_non_substituted_acquisition_blockers_hold(
    rehearsal, peer, monkeypatch, adverse
):
    owner, _, intent, principal, marker = rehearsal
    market = deepcopy(MINI_MARKET)
    login = {**LOGIN, "dealingEnabled": True}
    if adverse == "dealing_disabled":
        login["dealingEnabled"] = False
    elif adverse == "dealing_missing":
        del login["dealingEnabled"]
    elif adverse == "market_closed":
        market["snapshot"]["marketStatus"] = "EDITS_ONLY"
    elif adverse == "delay":
        market["snapshot"]["delayTime"] = 15
    elif adverse == "missing_bid":
        del market["snapshot"]["bid"]
    elif adverse == "missing_limits":
        market["dealingRules"] = {}
    elif adverse == "missing_margin":
        del market["instrument"]["marginDepositBands"]
    else:
        collect = acquire_demo_execution_evidence

        def future_evidence(**credentials):
            evidence = collect(**credentials)
            return replace(evidence, blockers=(*evidence.blockers, "new_blocker"))

        monkeypatch.setitem(
            globals(), "acquire_demo_execution_evidence", future_evidence
        )
    setup(monkeypatch, market=market, login_payload=login)
    with pytest.raises(Refused, match="non-substituted acquisition blocker"):
        run_open(owner, marker, intent.id, peer, {os.geteuid(): principal})
    assert_empty(owner)
