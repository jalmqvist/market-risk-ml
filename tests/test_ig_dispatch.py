"""Candidate wire bytes and private one-shot dispatch on disposable PostgreSQL."""

import hashlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from threading import Barrier, Event
from time import monotonic, sleep
from unittest.mock import Mock
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import OperationalError
from test_approval_policy import approve, publish
from test_execution_reservation import binding
from test_ig_demo_execution_evidence import CREDENTIALS, setup
from test_operational_admission import SCOPE, commit
from test_postgres_roles import assert_denied, isolated_db  # noqa: F401
from test_protected_native_evidence import REQUEST_V2
from test_protected_native_evidence import native_db as native_db

from mrml.broker.approval import ApprovalJournal
from mrml.broker.evidence import Position
from mrml.broker.gate import GateJournal
from mrml.broker.journal import ApprovedRequest, _canonical, _json
from mrml.broker.reservation import ReservationJournal
from mrml.data import _ig_dispatch as dispatch
from mrml.data._empirical_open_dispatch import ProtectedSyntheticEmpiricalDispatch
from mrml.data.ig import DEMO_GATEWAY, IGClient
from mrml.data.ig_eurusd_mini import MINI

REFERENCE = "rc1-open"
OPEN = replace(REQUEST_V2, request_reference=REFERENCE)
CLOSE = ApprovedRequest(
    "CLOSE", MINI.epic, "SELL", Decimal(".10"), "MARKET", "-", target_deal_id="DEAL1"
)
POSITION = Position("DEAL1", MINI.epic, "BUY", Decimal(".10"))
ACK = dispatch._FixtureReply(200, b'{"dealReference":"rc1-open"}')


def freeze(terms, *, scope=SCOPE, predecessor=None, fingerprint=None):
    canonical = _json(_canonical(terms))
    return dispatch._freeze_request(
        scope,
        SCOPE.account_id,
        canonical,
        fingerprint or hashlib.sha256(canonical.encode()).hexdigest(),
        predecessor=predecessor,
    )


def test_deterministic_candidate_open_and_close():
    opening = freeze(OPEN)
    closing = freeze(CLOSE, predecessor=POSITION)
    assert opening == freeze(OPEN)
    assert closing == freeze(CLOSE, predecessor=POSITION)
    assert opening.url == closing.url == DEMO_GATEWAY + "/positions/otc"
    assert (opening.method, dict(opening.headers)["VERSION"]) == ("POST", "2")
    assert (closing.method, dict(closing.headers)["VERSION"]) == ("DELETE", "1")
    assert opening.body == (
        b'{"currencyCode":"USD","dealReference":"rc1-open","direction":"BUY",'
        b'"epic":"CS.D.EURUSD.CEEM.IP","expiry":"-","forceOpen":true,'
        b'"guaranteedStop":false,"orderType":"MARKET","stopDistance":100,'
        b'"timeInForce":"FILL_OR_KILL","trailingStop":false,"size":0.10}'
    )
    assert closing.body == (
        b'{"dealId":"DEAL1","direction":"SELL","orderType":"MARKET",'
        b'"timeInForce":"FILL_OR_KILL","size":0.10}'
    )
    assert opening.digest != opening.fingerprint
    assert closing.broker_reference is None
    for changes in (
        {"method": "PUT"},
        {"url": "https://example.invalid"},
        {"headers": ()},
        {"body": opening.body.replace(b"0.10", b"0.1")},
        {"scope": replace(SCOPE, account_id="another")},
    ):
        assert replace(opening, **changes).digest != opening.digest


def test_versioned_close_wire_preserves_body_and_binds_transport():
    canonical = _json(_canonical(CLOSE))
    fingerprint = hashlib.sha256(canonical.encode()).hexdigest()
    old = freeze(CLOSE, predecessor=POSITION)
    new = dispatch._freeze_request(
        SCOPE,
        SCOPE.account_id,
        canonical,
        fingerprint,
        predecessor=POSITION,
        policy_version="0.1.1",
    )
    assert (old.method, old.headers[-1]) == ("DELETE", ("VERSION", "1"))
    assert (new.method, new.headers[-2:]) == (
        "POST",
        (("VERSION", "1"), ("_method", "DELETE")),
    )
    assert new.body == old.body
    assert new.operation == old.operation == "CLOSE"
    assert old.digest == (
        "acfa54d470c09f9876487f0388c82d6504ad6d3c588c470b1205e987c86f545a"
    )
    assert new.digest == (
        "905866e0f3c477ecb702d59f5d7a420d87a8d9df5f05f2c306f9cc6d0b650afb"
    )
    assert new.digest != old.digest
    assert replace(new, headers=new.headers[:-1]).digest != new.digest
    assert (
        replace(new, headers=new.headers[:-1] + (("_method", "PATCH"),)).digest
        != new.digest
    )
    assert dispatch._freeze_request(
        SCOPE,
        SCOPE.account_id,
        _json(_canonical(OPEN)),
        hashlib.sha256(_json(_canonical(OPEN)).encode()).hexdigest(),
        policy_version="0.1.1",
    ) == freeze(OPEN)
    with pytest.raises(dispatch.DispatchRefused):
        dispatch._freeze_request(
            SCOPE,
            SCOPE.account_id,
            canonical,
            fingerprint,
            predecessor=POSITION,
            policy_version="0.1.2",
        )


def test_override_close_acknowledgement_uses_logical_operation():
    canonical = _json(_canonical(CLOSE))
    wire = dispatch._freeze_request(
        SCOPE,
        SCOPE.account_id,
        canonical,
        hashlib.sha256(canonical.encode()).hexdigest(),
        predecessor=POSITION,
        policy_version="0.1.1",
    )
    outcome = ProtectedSyntheticEmpiricalDispatch._outcome(
        dispatch._FixtureReply(200, b'{"dealReference":"close-result"}'),
        wire,
        open_reference="rc1-open",
    )
    assert outcome["outcome"] == "acknowledged"
    assert outcome["reference"] == "close-result"


@pytest.mark.parametrize(
    "changes",
    [
        {"instrument": "OTHER.EPIC"},
        {"quantity": Decimal(".01")},
        {"stop_distance": Decimal("99")},
        {"guaranteed_stop": True},
        {"request_reference": None},
        {"time_in_force": "EXECUTE_AND_ELIMINATE"},
    ],
)
def test_unsupported_open_refuses(changes):
    with pytest.raises(dispatch.DispatchRefused):
        freeze(replace(OPEN, **changes))


@pytest.mark.parametrize(
    "changes",
    [
        {"side": "BUY"},
        {"target_deal_id": "DEAL2"},
        {"quantity": Decimal(".05")},
    ],
)
def test_inexact_close_refuses(changes):
    with pytest.raises(dispatch.DispatchRefused):
        freeze(replace(CLOSE, **changes), predecessor=POSITION)


def test_wrong_scope_and_fingerprint_refuse():
    with pytest.raises(dispatch.DispatchRefused):
        freeze(OPEN, scope=replace(SCOPE, account_id="wrong"))
    with pytest.raises(dispatch.DispatchRefused):
        freeze(OPEN, fingerprint="0" * 64)


@pytest.fixture
def prepared(native_db, monkeypatch):
    owner, url, _, _, _, scope_id, config = native_db
    directory = config.state_directory
    info = directory.stat()
    opening = commit(GateJournal(owner), replace(OPEN, stop_distance_unit=None))
    policy = publish(owner, SCOPE)
    with owner.begin() as conn:
        approve(conn, policy)
        conn.execute(
            text("""
                INSERT INTO mrml_authority.dispatch_rehearsal_contexts
                    (scope_id, state_device, state_inode)
                VALUES (:scope, :device, :inode)
            """),
            {"scope": scope_id, "device": info.st_dev, "inode": info.st_ino},
        )
        conn.exec_driver_sql("ALTER ROLE mrml_issuer LOGIN")
    issuer = create_engine(url.set(username="mrml_issuer"))
    try:
        journal = ApprovalJournal(
            issuer, account=SCOPE.account_id, operator="fixture-operator"
        )
        journal.issue(*journal.present(opening.id))
    finally:
        issuer.dispose()
    ReservationJournal(owner).reserve(
        replace(binding(opening), operator=journal.operator)
    )
    GateJournal(owner).claim_dispatch(SCOPE, opening.id)
    mocked = setup(
        monkeypatch, positions={"positions": []}, orders={"workingOrders": []}
    )
    with IGClient(
        CREDENTIALS["api_key"],
        CREDENTIALS["username"],
        CREDENTIALS["password"],
    ) as client:
        client.authenticate(bounded=True)
        capture = client._collect_execution_evidence(
            MINI.epic, account_id=SCOPE.account_id, confirm_client=True
        )
        deadline = datetime.now(UTC) + timedelta(seconds=15)
        tick = monotonic() + 15
        wire = dispatch._freeze_request(
            SCOPE, SCOPE.account_id, opening.canonical_request, opening.fingerprint
        )
        yield (
            owner,
            url,
            opening,
            mocked,
            client,
            capture,
            deadline,
            tick,
            directory,
            wire,
        )


def worker(prepared):
    owner, _, _, _, client, capture, deadline, tick, directory, _ = prepared
    return dispatch._Rehearsal(
        owner, client, capture, SCOPE, deadline, tick, state_directory=directory
    )


def counts(owner):
    with owner.connect() as conn:
        return conn.exec_driver_sql("""
            SELECT (SELECT count(*) FROM mrml_authority.dispatch_attempts),
                   (SELECT count(*) FROM mrml_authority.dispatch_markers)
        """).one()


def test_positive_marker_precedes_exactly_one_fixture_call(prepared):
    owner, _, opening, mocked, *_, wire = prepared
    read_calls = len(mocked.calls)
    original = worker(prepared)

    def invoke(sent):
        assert sent is wire
        assert counts(owner) == (1, 1)
        return ACK

    fixture = Mock(side_effect=invoke)
    result = original.invoke(opening.id, wire, fixture)
    assert (result.state, result.broker_reference) == (
        dispatch.DispatchState.ACKNOWLEDGED,
        REFERENCE,
    )
    assert (
        original.invoke(opening.id, wire, fixture).state
        == dispatch.DispatchState.REFUSED
    )
    assert (
        worker(prepared).invoke(opening.id, wire, fixture).state
        == dispatch.DispatchState.REFUSED
    )
    fixture.assert_called_once_with(wire)
    assert len(mocked.calls) == read_calls


@pytest.mark.parametrize(
    "reply",
    [
        dispatch._FixtureReply(302, b""),
        dispatch._FixtureReply(429, b""),
        dispatch._FixtureReply(200, b"bad"),
        dispatch._FixtureReply(200, b'{"dealReference":"other"}'),
        dispatch._FixtureReply(
            200, b'{"dealReference":"rc1-open","dealReference":"rc1-open"}'
        ),
        TimeoutError("synthetic timeout"),
    ],
)
def test_uncertain_transport_is_never_retried(prepared, reply):
    owner, _, opening, *_, wire = prepared
    fixture = Mock()
    if isinstance(reply, Exception):
        fixture.side_effect = reply
    else:
        fixture.return_value = reply
    result = worker(prepared).invoke(opening.id, wire, fixture)
    assert result.state == dispatch.DispatchState.UNKNOWN
    assert counts(owner) == (1, 1)
    assert (
        worker(prepared).invoke(opening.id, wire, fixture).state
        == dispatch.DispatchState.REFUSED
    )
    fixture.assert_called_once()


@pytest.mark.parametrize("fault", ["session", "stale", "endpoint", "intent", "expired"])
def test_precondition_refusals_do_not_record_or_invoke(prepared, fault):
    owner, _, opening, _, client, *_, wire = prepared
    original = worker(prepared)
    intent = opening.id
    if fault == "session":
        client._invalidate_session()
    elif fault == "stale":
        original._elapsed_deadline = monotonic() - 1
    elif fault == "endpoint":
        wire = replace(wire, url="https://example.invalid/positions/otc")
    elif fault == "intent":
        intent = uuid4()
    else:
        original._deadline = datetime.now(UTC) - timedelta(seconds=1)
    fixture = Mock()
    assert (
        original.invoke(intent, wire, fixture).state == dispatch.DispatchState.REFUSED
    )
    assert counts(owner) == (0, 0)
    fixture.assert_not_called()


@pytest.mark.parametrize("actually_committed", [True, False])
def test_uncertain_first_fence_commit_never_confers_send(prepared, actually_committed):
    owner, _, opening, *_, directory, wire = prepared

    def lost(conn):
        driver = conn.connection.driver_connection
        if actually_committed:
            driver.commit()
        else:
            driver.rollback()
        raise OperationalError(None, None, OSError("synthetic fence commit loss"))

    event.listen(owner, "commit", lost, once=True)
    fixture = Mock()
    result = worker(prepared).invoke(opening.id, wire, fixture)
    assert result.state == dispatch.DispatchState.COMMIT_UNCERTAIN
    assert counts(owner) == (int(actually_committed), 0)
    assert worker(prepared).inspect(result.attempt_id) == (
        dispatch.DurableState.HELD
        if actually_committed
        else dispatch.DurableState.ABSENT
    )
    pending = directory / f"dispatch-{opening.id}.json"
    assert str(result.attempt_id) in pending.read_text(encoding="ascii")
    assert worker(prepared).invoke(opening.id, wire, fixture).state == (
        dispatch.DispatchState.REFUSED
    )

    alternate = directory / "alternate"
    alternate.mkdir(mode=0o700)
    new_worker = worker(prepared)
    new_worker._state_directory = alternate
    assert new_worker.invoke(opening.id, wire, fixture).state == (
        dispatch.DispatchState.REFUSED
    )
    assert counts(owner) == (int(actually_committed), 0)
    fixture.assert_not_called()


@pytest.mark.parametrize("actually_committed", [True, False])
def test_uncertain_marker_commit_never_confers_send(prepared, actually_committed):
    owner, _, opening, *_, wire = prepared
    commits = 0

    def lost(conn):
        nonlocal commits
        commits += 1
        if commits == 2:
            if actually_committed:
                conn.connection.driver_connection.commit()
            raise OperationalError(None, None, OSError("synthetic commit loss"))

    event.listen(owner, "commit", lost)
    fixture = Mock()
    try:
        result = worker(prepared).invoke(opening.id, wire, fixture)
    finally:
        event.remove(owner, "commit", lost)
    assert result.state == dispatch.DispatchState.COMMIT_UNCERTAIN
    assert counts(owner) == (1, int(actually_committed))
    assert worker(prepared).inspect(result.attempt_id) == (
        dispatch.DurableState.MARKED
        if actually_committed
        else dispatch.DurableState.HELD
    )
    assert (
        worker(prepared).invoke(opening.id, wire, fixture).state
        == dispatch.DispatchState.REFUSED
    )
    fixture.assert_not_called()


@pytest.mark.parametrize("fault", ["deadline", "tamper", "session"])
def test_positive_commit_rechecks_before_invoke(prepared, fault):
    owner, _, opening, _, client, *_, wire = prepared
    original = worker(prepared)
    commits = 0

    def changed(_):
        nonlocal commits
        commits += 1
        if commits == 2:
            if fault == "deadline":
                original._elapsed_deadline = monotonic() - 1
            elif fault == "session":
                observation = client._session_observation
                client._session_observation = replace(observation, generation=uuid4())
            else:
                object.__setattr__(wire, "body", b"tampered")

    event.listen(owner, "commit", changed)
    fixture = Mock()
    try:
        result = original.invoke(opening.id, wire, fixture)
    finally:
        event.remove(owner, "commit", changed)
    assert result.state == dispatch.DispatchState.STOPPED
    assert counts(owner) == (1, 1)
    fixture.assert_not_called()


def test_runtime_issuer_and_service_have_no_dispatch_provenance_grants(prepared):
    owner, url, *_ = prepared
    with owner.begin() as db:
        db.execute(text("ALTER ROLE mrml_runtime LOGIN"))
    for role in ("mrml_runtime", "mrml_issuer", "mrml_admission_service"):
        engine = create_engine(url.set(username=role))
        try:
            for table in (
                "dispatch_rehearsal_contexts",
                "dispatch_attempts",
                "dispatch_markers",
            ):
                assert_denied(
                    engine, f"INSERT INTO mrml_authority.{table} DEFAULT VALUES"
                )
        finally:
            engine.dispose()


def test_marker_insert_abort_keeps_fence(prepared):
    owner, _, opening, *_, wire = prepared

    def abort(conn, cursor, statement, params, context, executemany):
        if "INSERT INTO mrml_authority.dispatch_markers" in statement:
            raise OperationalError(None, None, OSError("synthetic rollback"))

    event.listen(owner, "before_cursor_execute", abort)
    fixture = Mock()
    try:
        assert worker(prepared).invoke(opening.id, wire, fixture).state == (
            dispatch.DispatchState.ABORTED
        )
    finally:
        event.remove(owner, "before_cursor_execute", abort)
    assert counts(owner) == (1, 0)
    assert worker(prepared).invoke(opening.id, wire, fixture).state == (
        dispatch.DispatchState.REFUSED
    )
    fixture.assert_not_called()


def test_concurrent_workers_share_exactly_one_fence(prepared):
    owner, _, opening, *_, wire = prepared
    barrier = Barrier(2, timeout=5)
    fixture = Mock(return_value=ACK)

    def invoke(_):
        original = worker(prepared)
        barrier.wait()
        return original.invoke(opening.id, wire, fixture).state

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(invoke, range(2)))
    assert sorted(outcomes) == [
        dispatch.DispatchState.ACKNOWLEDGED,
        dispatch.DispatchState.REFUSED,
    ]
    assert counts(owner) == (1, 1)
    fixture.assert_called_once_with(wire)


def test_elapsed_deadline_during_account_lock_wait(prepared):
    owner, _, opening, *_, wire = prepared
    fixture = Mock()
    locked = Event()

    def hold():
        with owner.begin() as conn:
            conn.execute(text("SELECT id FROM execution_accounts FOR UPDATE"))
            locked.set()
            sleep(0.35)

    with ThreadPoolExecutor(max_workers=1) as pool:
        held = pool.submit(hold)
        assert locked.wait(5)
        original = worker(prepared)
        original._elapsed_deadline = monotonic() + 0.2
        assert original.invoke(opening.id, wire, fixture).state == (
            dispatch.DispatchState.REFUSED
        )
        held.result(timeout=5)
    assert counts(owner) == (0, 0)
    fixture.assert_not_called()


def test_process_stop_after_mocked_invocation_holds_attempt(prepared):
    owner, _, opening, *_, wire = prepared
    fixture = Mock(side_effect=SystemExit)
    with pytest.raises(SystemExit):
        worker(prepared).invoke(opening.id, wire, fixture)
    assert counts(owner) == (1, 1)
    assert worker(prepared).invoke(opening.id, wire, fixture).state == (
        dispatch.DispatchState.REFUSED
    )
    fixture.assert_called_once_with(wire)
