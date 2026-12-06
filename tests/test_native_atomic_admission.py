"""Structural native admission with synthetic IG and a disposable database."""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from queue import Queue
from threading import Event
from uuid import UUID, uuid4

import psycopg
import pytest
from alembic import command
from sqlalchemy import Connection, create_engine, event, text
from sqlalchemy.exc import DBAPIError, OperationalError
from test_approval_policy import approve, publish, retire
from test_execution_reservation import binding
from test_ig_mini_risk import POLICY, native_v2_payload
from test_operational_admission import SCOPE, commit, stored_reads
from test_postgres_roles import isolated_db  # noqa: F401
from test_protected_native_evidence import REQUEST_V2, transport
from test_protected_native_evidence import native_db as native_db  # noqa: F401
from test_protected_native_evidence import peer as peer  # noqa: F401

from mrml.broker.approval import ApprovalJournal
from mrml.broker.evidence import PositionRead, Provenance, WorkingOrderRead
from mrml.broker.gate import Blocker, GateJournal
from mrml.broker.observations import Collection
from mrml.broker.reservation import ReservationJournal
from mrml.data import _native_admission as native
from mrml.data import protected_native_acquisition as collector
from mrml.data._admission_recovery import AdmissionRecoveryPending, readback
from mrml.data.protected_acquisition import (
    AcquisitionRefused,
    AcquisitionWriteUnconfirmed,
)
from mrml.data.protected_native_evidence import BLOCKERS

TABLES = (
    "mrml_authority.native_evidence",
    "public.execution_reservations",
    "public.execution_claims",
    "public.execution_evidence",
    "mrml_authority.native_open_decisions",
    "mrml_authority.operational_decisions",
    "mrml_authority.trusted_acquisitions",
    "mrml_authority.acquisition_attestations",
)


@pytest.fixture
def rehearsal(native_db, request):  # noqa: F811
    owner, url, _, _, _, _, config = native_db
    intent = commit(
        GateJournal(owner), replace(REQUEST_V2, side=getattr(request, "param", "BUY"))
    )
    definition = publish(owner, SCOPE)
    with owner.begin() as conn:
        approve(conn, definition)
        conn.exec_driver_sql("ALTER ROLE mrml_issuer LOGIN")
    issuer = create_engine(url.set(username="mrml_issuer"))
    try:
        journal = ApprovalJournal(
            issuer, account=config.account_id, operator="fixture-operator"
        )
        journal.issue(*journal.present(intent.id))
    finally:
        issuer.dispose()
    stored_reads(GateJournal(owner))
    return owner, config, intent


def substitute(monkeypatch):
    def known_blockers(evidence):
        return () if evidence.blockers == BLOCKERS else evidence.blockers

    def protected_recorder(conn, evidence, origin, previous):
        conn.exec_driver_sql("SET SESSION AUTHORIZATION mrml_admission_service")
        sample = native._record_native_capture(
            conn.connection.driver_connection, evidence, origin, previous
        )
        conn.exec_driver_sql("RESET SESSION AUTHORIZATION")
        return sample

    monkeypatch.setattr(native, "_clock_error", lambda: POLICY.max_clock_error)
    monkeypatch.setattr(native, "_empirical_refusals", known_blockers)
    monkeypatch.setattr(native, "_record_protected", protected_recorder)


def structural_schema(owner, *, allow_decision=True):
    with owner.begin() as conn:
        if allow_decision:
            conn.exec_driver_sql("""
                ALTER TABLE mrml_authority.native_open_decisions
                DROP CONSTRAINT native_operational_decisions_disabled
            """)
        conn.exec_driver_sql("""
            ALTER TABLE public.execution_claims DISABLE TRIGGER refuse_native_claim
        """)


def counts(owner):
    with owner.connect() as conn:
        return tuple(
            conn.scalar(text(f"SELECT count(*) FROM {table}")) for table in TABLES
        )


@pytest.mark.parametrize(
    ("rehearsal", "outcome"),
    [
        ("BUY", mode)
        for mode in ("ack", "lost", "rollback", "hold_failure", "barrier", "deferred")
    ]
    + [("SELL", "ack")],
    indirect=["rehearsal"],
)
def test_complete_native_write_set(rehearsal, monkeypatch, peer, outcome):
    owner, config, intent = rehearsal
    substitute(monkeypatch)
    structural_schema(owner, allow_decision=outcome != "barrier")
    if outcome in ("lost", "rollback"):

        def lost(connection):
            if outcome == "lost":
                connection.connection.driver_connection.commit()
            raise OperationalError(None, None, OSError("synthetic disconnect"))

        event.listen(owner, "commit", lost, once=True)
    if outcome == "deferred":
        monkeypatch.setattr(native, "_DECISION", text("SELECT 1"))
    if outcome == "hold_failure":

        def failure(*_):
            raise OSError("synthetic fsync failure")

        monkeypatch.setattr(native, "retain_expected", failure)

    transport(monkeypatch, market=native_v2_payload())
    worker = native.ParkedNativeAdmission(config, owner)
    if outcome in ("ack", "lost"):
        identity = worker.acquire(intent.id, peer)
        assert counts(owner) == (1, 1, 1, 1, 1, 0, 0, 0)
        marker = json.loads(worker._pending.read_bytes())
        principal = UUID(marker["principal"])
        assert readback(owner, worker._pending, principal, version=2) == UUID(
            marker["decision"]
        )
        with owner.connect() as conn:
            decision = conn.execute(
                text("""
                SELECT * FROM mrml_authority.native_open_decisions
            """)
            ).one()
        assert decision.native_id == identity.attestation
        assert (
            decision.decided_at
            < decision.expires_at
            <= min(decision.approval_expires_at, decision.native_record_before)
        )
        assert decision.expires_at - decision.decided_at < timedelta(seconds=5)
        worker._pending.write_text(json.dumps(marker | {"snapshot": "conflict"}))
        with pytest.raises(AdmissionRecoveryPending):
            readback(owner, worker._pending, principal, version=2)
    else:
        expected = {
            "rollback": AdmissionRecoveryPending,
            "hold_failure": OSError,
            "barrier": DBAPIError,
            "deferred": DBAPIError,
        }
        with pytest.raises(expected[outcome]) as error:
            worker.acquire(intent.id, peer)
        if outcome == "barrier":
            assert (
                error.value.orig.diag.constraint_name
                == "native_operational_decisions_disabled"
            )
        assert counts(owner) == (0,) * len(TABLES)
    assert worker._pending.exists()
    with pytest.raises(AcquisitionWriteUnconfirmed):
        worker.acquire(intent.id, peer)


def test_native_clock_is_parked(rehearsal, monkeypatch, peer):
    owner, config, intent = rehearsal
    transport(monkeypatch, market=native_v2_payload())
    worker = native.ParkedNativeAdmission(config, owner)
    with pytest.raises(AcquisitionRefused, match="clock_quality"):
        worker.acquire(intent.id, peer)
    assert counts(owner) == (0,) * len(TABLES)


@pytest.mark.parametrize("change", ["policy", "principal", "mapping"])
def test_locked_reload_after_eligibility_change(rehearsal, monkeypatch, peer, change):
    owner, config, intent = rehearsal
    transport(monkeypatch, market=native_v2_payload())
    substitute(monkeypatch)
    lock_requested = Event()

    def before_lock(_conn, _cursor, statement, *_):
        if statement.startswith("SELECT mrml_authority.lock_account("):
            lock_requested.set()

    event.listen(owner, "before_cursor_execute", before_lock)
    worker = native.ParkedNativeAdmission(config, owner)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool, owner.connect() as blocker:
            with blocker.begin():
                blocker.exec_driver_sql("SELECT id FROM execution_accounts FOR UPDATE")
                pending = pool.submit(worker.acquire, intent.id, peer)
                assert lock_requested.wait(timeout=3)
                if change == "policy":
                    policy = blocker.scalar(
                        text(
                            "SELECT policy_id FROM mrml_authority.mini_policy_approvals"
                        )
                    )
                    retire(blocker, policy)
                elif change == "principal":
                    blocker.exec_driver_sql(
                        "UPDATE mrml_authority.operator_principals SET active = false"
                    )
                else:
                    blocker.exec_driver_sql(
                        "DELETE FROM mrml_authority.acquisition_service_scope"
                    )
            with pytest.raises(AcquisitionRefused, match="policy and principal"):
                pending.result(timeout=3)
    finally:
        event.remove(owner, "before_cursor_execute", before_lock)
    assert counts(owner) == (0,) * len(TABLES)


@pytest.mark.parametrize("fault", ["wrong_policy", "orders", "gate", "entitlement"])
def test_native_admission_refuses_adverse_inputs(rehearsal, monkeypatch, peer, fault):
    owner, config, intent = rehearsal
    substitute(monkeypatch)
    args = {}
    if fault == "wrong_policy":
        config = replace(config, diagnostic_policy=replace(POLICY, policy_id="other"))
    elif fault == "orders":
        args["orders"] = {"unrecognized": []}
    elif fault == "gate":
        GateJournal(owner).restrict(
            uuid4(),
            SCOPE,
            expected_revision=0,
            actor="fixture",
            decided_at=datetime.now(UTC),
        )
    else:
        args["dealing_fields"] = {"dealingEnabled": False}
    transport(monkeypatch, market=native_v2_payload(), **args)
    with pytest.raises(AcquisitionRefused):
        native.ParkedNativeAdmission(config, owner).acquire(intent.id, peer)
    assert counts(owner) == (0,) * len(TABLES)


def test_native_expiry_after_expected_marker(rehearsal, monkeypatch, peer):
    owner, config, intent = rehearsal
    substitute(monkeypatch)
    structural_schema(owner)
    transport(monkeypatch, market=native_v2_payload())
    retain = native.retain_expected

    def expire(marker, record):
        retain(marker, record)
        monotonic = collector.monotonic
        monkeypatch.setattr(collector, "monotonic", lambda: monotonic() + 31.0)

    monkeypatch.setattr(native, "retain_expected", expire)
    worker = native.ParkedNativeAdmission(config, owner)
    with pytest.raises(AcquisitionRefused, match="window expired"):
        worker.acquire(intent.id, peer)
    assert "snapshot" in json.loads(worker._pending.read_bytes())
    assert counts(owner) == (0,) * len(TABLES)


def test_previous_native_record_cannot_be_promoted(rehearsal, monkeypatch, peer):
    owner, config, intent = rehearsal
    structural_schema(owner)
    substitute(monkeypatch)
    transport(monkeypatch, market=native_v2_payload())
    worker = native.ParkedNativeAdmission(config, owner)
    principal = next(iter(config.operators.values()))
    evidence, origin = worker._collect_native(intent.id, principal)
    with psycopg.connect(config.database_dsn) as recorder:
        native._record_native_capture(recorder, evidence, origin)
    monkeypatch.setattr(worker, "_collect_native", lambda *_: (evidence, origin))
    monkeypatch.setattr(native, "_record_protected", lambda *args: args[-1])
    with pytest.raises(AcquisitionRefused, match="locked chronology"):
        worker.acquire(intent.id, peer)
    assert counts(owner) == (1,) + (0,) * (len(TABLES) - 1)


def test_fresh_normalized_reads_with_incompatible_combined_span(
    rehearsal, monkeypatch, peer
):
    owner, config, intent = rehearsal
    gate = GateJournal(owner)
    end = datetime.now(UTC)
    for read_type, label, age in (
        (PositionRead, "positions", timedelta(seconds=11)),
        (WorkingOrderRead, "orders", timedelta(seconds=1)),
    ):
        gate.record_collection(
            uuid4(),
            read_type(Provenance(f"fresh-{label}", SCOPE, end, "fixture"), True, ()),
            Collection("COMPLETE", end - age, end),
        )
    assert gate.recover_gate(SCOPE, at=end).blockers == (Blocker.IDENTITY_UNVERIFIED,)
    substitute(monkeypatch)
    transport(monkeypatch, market=native_v2_payload())
    with pytest.raises(
        AcquisitionRefused, match="stored_exposure_collection_outside_window"
    ):
        native.ParkedNativeAdmission(config, owner).acquire(intent.id, peer)
    assert counts(owner) == (0,) * len(TABLES)


def test_native_transaction_tag_is_enforced_and_committed_capture_refused(
    rehearsal, monkeypatch
):
    owner, config, intent = rehearsal
    transport(monkeypatch, market=native_v2_payload())
    worker = native.ParkedNativeAdmission(config, owner)
    evidence, origin = worker._collect_native(
        intent.id, next(iter(config.operators.values()))
    )
    with owner.begin() as conn:
        # Emulate an explicit INSERT value before the real stamping trigger.
        conn.exec_driver_sql("""
            CREATE FUNCTION public.fixture_native_tag() RETURNS trigger
            LANGUAGE plpgsql AS $$
            BEGIN
                NEW.recording_transaction := '1'::xid8;
                RETURN NEW;
            END $$;
            CREATE TRIGGER fixture_native_tag BEFORE INSERT
            ON mrml_authority.native_evidence FOR EACH ROW
            EXECUTE FUNCTION public.fixture_native_tag()
        """)
    with psycopg.connect(config.database_dsn) as recorder:
        expected = recorder.execute("SELECT pg_current_xact_id()").fetchone()[0]
        native._record_native_capture(recorder, evidence, origin)
    with owner.connect() as conn:
        assert conn.scalar(
            text("""
            SELECT recording_transaction = CAST(:transaction AS xid8)
            FROM mrml_authority.native_evidence
        """),
            {"transaction": str(expected)},
        )
    assert_previously_recorded_refused(owner, evidence.identity)
    assert counts(owner) == (1,) + (0,) * (len(TABLES) - 1)


def assert_previously_recorded_refused(owner, identity):
    # A BEFORE INSERT trigger runs before the NOT NULL checks. This statement
    # directly exercises the provenance guard without the Python chronology.
    with (
        owner.begin() as conn,
        pytest.raises(DBAPIError, match="recorded with the decision"),
    ):
        conn.execute(
            text("""
            INSERT INTO mrml_authority.native_open_decisions (scope_id, native_id)
            VALUES (:scope, :native)
        """),
            {
                "scope": identity.scope_id,
                "native": identity.attestation_id,
            },
        )


def test_upgrade_preserves_untagged_native_history(native_db, monkeypatch):  # noqa: F811
    owner, _, migration, _, intent, _, config = native_db
    command.downgrade(migration, "0016_approval_policy")
    worker = native.ParkedNativeAdmission(config, owner)
    transport(monkeypatch, market=native_v2_payload())
    evidence, origin = worker._collect_native(
        intent.id, next(iter(config.operators.values()))
    )
    with psycopg.connect(config.database_dsn) as recorder:
        native._record_native_capture(recorder, evidence, origin)
    columns = "canonical_evidence, evidence_sha256"
    with owner.connect() as conn:
        original = conn.exec_driver_sql(
            f"SELECT {columns} FROM mrml_authority.native_evidence"
        ).one()
    command.upgrade(migration, "head")
    with owner.connect() as conn:
        migrated = conn.exec_driver_sql(
            f"SELECT {columns}, recording_transaction "
            "FROM mrml_authority.native_evidence"
        ).one()
    assert tuple(migrated) == (*original, None)
    assert_previously_recorded_refused(owner, evidence.identity)


@pytest.mark.parametrize("clock", ["wall", "monotonic", "database"])
def test_subdeadline_regression_prevents_commit(rehearsal, monkeypatch, peer, clock):
    owner, config, intent = rehearsal
    structural_schema(owner)
    substitute(monkeypatch)
    transport(monkeypatch, market=native_v2_payload())
    worker = native.ParkedNativeAdmission(config, owner)
    record = native._record_protected
    initial = {}

    def regress_after_recorder(conn, evidence, origin, previous):
        elapsed, wall = sample = record(conn, evidence, origin, previous)
        initial.update(json.loads(worker._pending.read_bytes()))
        if clock == "monotonic":
            monkeypatch.setattr(collector, "monotonic", lambda: origin + elapsed - 1e-6)
        elif clock == "wall":

            class RegressedWall(datetime):
                @classmethod
                def now(cls, tz=None):
                    return wall - timedelta(microseconds=1)

            monkeypatch.setattr(collector, "datetime", RegressedWall)
        return sample

    if clock == "database":
        retain = native.retain_expected

        def regress_after_marker(marker, expected):
            retain(marker, expected)
            scalar = Connection.scalar

            def regressed(conn, statement, *args, **kwargs):
                if str(statement) == "SELECT clock_timestamp()":
                    # Earlier than the later pre-marker sample, but still
                    # after decided_at and before the original expiry.
                    return datetime.fromisoformat(
                        json.loads(expected["snapshot"])[0]["decided_at"]
                    )
                return scalar(conn, statement, *args, **kwargs)

            monkeypatch.setattr(Connection, "scalar", regressed)

        monkeypatch.setattr(native, "retain_expected", regress_after_marker)
    monkeypatch.setattr(native, "_record_protected", regress_after_recorder)
    commit_seen = Event()
    event.listen(owner, "commit", lambda _: commit_seen.set())
    with pytest.raises(AcquisitionRefused, match="clock regress"):
        worker.acquire(intent.id, peer)
    assert initial
    saved = json.loads(worker._pending.read_bytes())
    assert all(saved[key] == initial[key] for key in initial)
    assert not commit_seen.is_set()
    assert counts(owner) == (0,) * len(TABLES)


@pytest.mark.parametrize(
    "fault", ["reservation", "claim", "funds", "unexpected_blocker"]
)
def test_native_worker_refuses_additional_adverse_state(
    rehearsal, monkeypatch, peer, fault
):
    owner, config, intent = rehearsal
    substitute(monkeypatch)
    if fault in ("reservation", "claim"):
        gate = GateJournal(owner)
        legacy = commit(gate)
        if fault == "claim":
            gate.claim_dispatch(SCOPE, legacy.id)
        else:
            issuer = create_engine(owner.url.set(username="mrml_issuer"))
            try:
                repo = ApprovalJournal(
                    issuer, account=config.account_id, operator="fixture-operator"
                )
                repo.issue(*repo.present(legacy.id))
            finally:
                issuer.dispose()
            ReservationJournal(owner).reserve(
                replace(binding(legacy), operator="fixture-operator")
            )
    transport(
        monkeypatch, market=native_v2_payload(), funds=100 if fault == "funds" else 600
    )
    if fault == "unexpected_blocker":
        monkeypatch.setattr(native, "_empirical_refusals", lambda _: ("unexpected",))
    before = counts(owner)
    refusal = {
        "reservation": "Existing account reservation",
        "claim": "Existing account claim",
        "funds": "fund",
        "unexpected_blocker": "Unresolved broker evidence blockers",
    }[fault]
    with pytest.raises(AcquisitionRefused, match=refusal):
        native.ParkedNativeAdmission(config, owner).acquire(intent.id, peer)
    assert counts(owner) == before


def test_native_quote_expires_waiting_for_account_lock(rehearsal, monkeypatch, peer):
    owner, config, intent = rehearsal
    substitute(monkeypatch)
    transport(monkeypatch, market=native_v2_payload())
    requested = Event()
    event.listen(
        owner,
        "before_cursor_execute",
        lambda *args: (
            requested.set()
            if args[2].startswith("SELECT mrml_authority.lock_account(")
            else None
        ),
    )
    with ThreadPoolExecutor(max_workers=1) as pool, owner.connect() as blocker:
        with blocker.begin():
            blocker.exec_driver_sql("SELECT id FROM execution_accounts FOR UPDATE")
            job = pool.submit(
                native.ParkedNativeAdmission(config, owner).acquire, intent.id, peer
            )
            assert requested.wait(timeout=3)
            original_monotonic = collector.monotonic

            class LaterWall(datetime):
                @classmethod
                def now(cls, tz=None):
                    return datetime.now(tz) + timedelta(seconds=6)

            monkeypatch.setattr(collector, "datetime", LaterWall)
            monkeypatch.setattr(
                collector, "monotonic", lambda: original_monotonic() + 6
            )
        with pytest.raises(AcquisitionRefused, match="broker_quote_stale"):
            job.result(timeout=3)
    assert counts(owner) == (0,) * len(TABLES)


def test_concurrent_native_workers_serialize_across_independent_holds(
    rehearsal, monkeypatch, peer, tmp_path
):
    owner, config, intent = rehearsal
    substitute(monkeypatch)
    structural_schema(owner)
    other_dir = tmp_path / "second"
    other_dir.mkdir(mode=0o700)
    workers = [
        native.ParkedNativeAdmission(c, owner)
        for c in (config, replace(config, state_directory=other_dir))
    ]
    for worker in workers:
        transport(monkeypatch, market=native_v2_payload())
        collected = worker._collect_native(
            intent.id, next(iter(config.operators.values()))
        )
        monkeypatch.setattr(
            worker, "_collect_native", lambda *args, value=collected: value
        )

    lock_requests = Queue()

    def before_lock(_conn, _cursor, statement, *_):
        if statement.startswith("SELECT mrml_authority.lock_account("):
            lock_requests.put(None)

    event.listen(owner, "before_cursor_execute", before_lock)
    with ThreadPoolExecutor(max_workers=2) as pool, owner.connect() as blocker:
        with blocker.begin():
            blocker.exec_driver_sql("SELECT id FROM execution_accounts FOR UPDATE")
            jobs = [pool.submit(worker.acquire, intent.id, peer) for worker in workers]
            for _ in jobs:
                lock_requests.get(timeout=3)
        winners = 0
        for job in jobs:
            try:
                job.result(timeout=5)
                winners += 1
            except AcquisitionRefused as error:
                assert "unused approval" in str(error)
        assert winners == 1
    assert counts(owner) == (1, 1, 1, 1, 1, 0, 0, 0)
    holds = [json.loads(worker._pending.read_bytes()) for worker in workers]
    assert len({hold["acquisition"] for hold in holds}) == 2
    assert sum("snapshot" in hold for hold in holds) == 1
