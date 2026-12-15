"""Structural native admission with synthetic IG and a disposable database."""

import fcntl
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from math import ulp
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
from test_ig_broker_state import POSITION
from test_ig_mini_risk import POLICY, native_v2_payload
from test_operational_admission import SCOPE, commit, stored_reads
from test_postgres_roles import assert_denied, isolated_db, provision  # noqa: F401
from test_protected_native_evidence import REQUEST_V2, transport
from test_protected_native_evidence import native_db as native_db  # noqa: F401
from test_protected_native_evidence import peer as peer  # noqa: F401

from mrml.broker.approval import ApprovalJournal
from mrml.broker.evidence import PositionRead, Provenance, WorkingOrderRead
from mrml.broker.gate import Blocker, GateJournal
from mrml.broker.observations import Collection
from mrml.broker.reservation import ReservationJournal
from mrml.data import _admission_recovery as recovery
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
    profile = getattr(request, "param", "BUY")
    side, observation_age = profile if isinstance(profile, tuple) else (profile, 2)
    intent = commit(GateJournal(owner), replace(REQUEST_V2, side=side))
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
    stored_reads(GateJournal(owner), ago=observation_age)
    service = create_engine(
        url.set(username="mrml_admission_service"), hide_parameters=True
    )
    try:
        yield owner, config, intent, service
    finally:
        service.dispose()


def substitute(monkeypatch):
    def known_blockers(evidence):
        return () if evidence.blockers == BLOCKERS else evidence.blockers

    monkeypatch.setattr(native, "_clock_error", lambda: POLICY.max_clock_error)
    monkeypatch.setattr(native, "_empirical_refusals", known_blockers)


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
    owner, config, intent, service = rehearsal
    substitute(monkeypatch)
    structural_schema(owner, allow_decision=outcome != "barrier")
    if outcome in ("lost", "rollback"):

        def lost(connection):
            if outcome == "lost":
                connection.connection.driver_connection.commit()
            raise OperationalError(None, None, OSError("synthetic disconnect"))

        event.listen(service, "commit", lost, once=True)
    if outcome == "deferred":
        with owner.begin() as conn:
            conn.exec_driver_sql("""
                CREATE FUNCTION public.fixture_skip_claim() RETURNS trigger
                LANGUAGE plpgsql AS $$ BEGIN RETURN NULL; END $$;
                CREATE TRIGGER fixture_skip_claim BEFORE INSERT
                ON public.execution_claims
                FOR EACH ROW EXECUTE FUNCTION public.fixture_skip_claim()
            """)
    if outcome == "hold_failure":

        def failure(*_):
            raise OSError("synthetic fsync failure")

        monkeypatch.setattr(native, "retain_expected", failure)

    transport(monkeypatch, market=native_v2_payload())
    worker = native.ParkedNativeAdmission(config, service)
    if outcome in ("ack", "lost"):
        identity = worker.acquire(intent.id, peer)
        assert counts(owner) == (1, 1, 1, 1, 1, 0, 0, 0)
        marker = json.loads(worker._pending.read_bytes())
        principal = UUID(marker["principal"])
        assert readback(service, worker._pending, principal, version=4) == UUID(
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
        assert decision.decided_at == decision.native_recorded_at
        assert (
            decision.risk_evaluated_at
            <= decision.guarded_write_at
            < decision.expires_at
        )
        assert "guarded_write_at" in json.loads(marker["snapshot"])[0]
        with owner.begin() as conn:
            retire(conn, decision.policy_id)
            conn.exec_driver_sql(
                "UPDATE mrml_authority.operator_principals SET active = false"
            )
        assert readback(service, worker._pending, principal, version=4) == decision.id
        assert worker.recover(decision.scope_id) == "committed"
        wrong = marker | {"request": str(uuid4())}
        with service.connect() as conn:
            assert conn.scalar(native.PROTECTED_NATIVE_SNAPSHOT, wrong) is None
        worker._pending.write_text(json.dumps(marker | {"snapshot": "conflict"}))
        with pytest.raises(AdmissionRecoveryPending):
            readback(service, worker._pending, principal, version=4)
        worker._pending.write_text(json.dumps(marker))
        with owner.begin() as conn:
            conn.exec_driver_sql("DELETE FROM mrml_authority.acquisition_service_scope")
        with pytest.raises(AdmissionRecoveryPending):
            readback(service, worker._pending, principal, version=4)
        with pytest.raises(AdmissionRecoveryPending, match="hold unavailable"):
            worker.recover(decision.scope_id)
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
    owner, config, intent, service = rehearsal
    transport(monkeypatch, market=native_v2_payload())
    worker = native.ParkedNativeAdmission(config, service)
    with pytest.raises(AcquisitionRefused, match="clock_quality"):
        worker.acquire(intent.id, peer)
    assert counts(owner) == (0,) * len(TABLES)


@pytest.mark.parametrize("change", ["policy", "principal", "mapping"])
def test_locked_reload_after_eligibility_change(rehearsal, monkeypatch, peer, change):
    owner, config, intent, service = rehearsal
    transport(monkeypatch, market=native_v2_payload())
    substitute(monkeypatch)
    held, resume = Event(), Event()
    establish = native.establish_account_hold

    def pause_after_hold(*args):
        establish(*args)
        held.set()
        assert resume.wait(timeout=4)

    monkeypatch.setattr(native, "establish_account_hold", pause_after_hold)
    worker = native.ParkedNativeAdmission(config, service)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(worker.acquire, intent.id, peer)
        try:
            assert held.wait(timeout=3)
            with owner.begin() as blocker:
                blocker.exec_driver_sql("SELECT id FROM execution_accounts FOR UPDATE")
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
        finally:
            resume.set()
        with pytest.raises(
            AcquisitionRefused,
            match=(
                "policy and principal|native intent or principal|scope refused|no rows"
            ),
        ):
            pending.result(timeout=3)
    assert counts(owner) == (0,) * len(TABLES)


@pytest.mark.parametrize("fault", ["wrong_policy", "orders", "gate", "entitlement"])
def test_native_admission_refuses_adverse_inputs(rehearsal, monkeypatch, peer, fault):
    owner, config, intent, service = rehearsal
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
        native.ParkedNativeAdmission(config, service).acquire(intent.id, peer)
    assert counts(owner) == (0,) * len(TABLES)


def test_native_expiry_after_expected_marker(rehearsal, monkeypatch, peer):
    owner, config, intent, service = rehearsal
    substitute(monkeypatch)
    structural_schema(owner)
    transport(monkeypatch, market=native_v2_payload())
    retain = native.retain_expected

    def expire(marker, record):
        retain(marker, record)
        monotonic = collector.monotonic
        monkeypatch.setattr(collector, "monotonic", lambda: monotonic() + 31.0)

    monkeypatch.setattr(native, "retain_expected", expire)
    worker = native.ParkedNativeAdmission(config, service)
    with pytest.raises(AcquisitionRefused, match="window expired"):
        worker.acquire(intent.id, peer)
    assert "snapshot" in json.loads(worker._pending.read_bytes())
    assert counts(owner) == (0,) * len(TABLES)


def test_previous_native_record_cannot_be_promoted(rehearsal, monkeypatch, peer):
    owner, config, intent, service = rehearsal
    structural_schema(owner)
    substitute(monkeypatch)
    transport(monkeypatch, market=native_v2_payload())
    worker = native.ParkedNativeAdmission(config, service)
    principal = next(iter(config.operators.values()))
    evidence, origin = worker._collect_native(intent.id, principal)
    with psycopg.connect(config.database_dsn) as recorder:
        native._record_native_capture(recorder, evidence, origin)
    monkeypatch.setattr(worker, "_collect_native", lambda *_: (evidence, origin))
    monkeypatch.setattr(native, "_record_protected", lambda *args: args[-1])
    with pytest.raises(
        AdmissionRecoveryPending, match="hold establishment unconfirmed"
    ):
        worker.acquire(intent.id, peer)
    assert counts(owner) == (1,) + (0,) * (len(TABLES) - 1)


def test_fresh_normalized_reads_with_incompatible_combined_span(
    rehearsal, monkeypatch, peer
):
    owner, config, intent, service = rehearsal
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
        native.ParkedNativeAdmission(config, service).acquire(intent.id, peer)
    assert counts(owner) == (0,) * len(TABLES)


def test_native_transaction_tag_is_enforced_and_committed_capture_refused(
    rehearsal, monkeypatch
):
    owner, config, intent, service = rehearsal
    transport(monkeypatch, market=native_v2_payload())
    worker = native.ParkedNativeAdmission(config, service)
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
    worker = collector.ProtectedNativeAcquisitionService(config)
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
    owner, config, intent, service = rehearsal
    structural_schema(owner)
    substitute(monkeypatch)
    transport(monkeypatch, market=native_v2_payload())
    worker = native.ParkedNativeAdmission(config, service)
    record = native._record_protected
    initial = {}

    def regress_after_recorder(conn, evidence, origin, previous):
        elapsed, wall = sample = record(conn, evidence, origin, previous)
        initial.update(json.loads(worker._pending.read_bytes()))
        if clock == "monotonic":
            tick = origin + elapsed
            regressed_tick = tick - max(1e-6, 4 * ulp(tick))
            assert regressed_tick - origin < elapsed
            monkeypatch.setattr(collector, "monotonic", lambda: regressed_tick)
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
    event.listen(service, "commit", lambda _: commit_seen.set())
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
    owner, config, intent, service = rehearsal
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
        native.ParkedNativeAdmission(config, service).acquire(intent.id, peer)
    assert counts(owner) == before


def test_native_quote_expires_waiting_for_account_lock(rehearsal, monkeypatch, peer):
    owner, config, intent, service = rehearsal
    substitute(monkeypatch)
    transport(monkeypatch, market=native_v2_payload())
    requested = Event()
    establish = native.establish_account_hold

    def before_hold(*args):
        requested.set()
        return establish(*args)

    monkeypatch.setattr(native, "establish_account_hold", before_hold)
    with ThreadPoolExecutor(max_workers=1) as pool, owner.connect() as blocker:
        with blocker.begin():
            blocker.exec_driver_sql("SELECT id FROM execution_accounts FOR UPDATE")
            job = pool.submit(
                native.ParkedNativeAdmission(config, service).acquire, intent.id, peer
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
    owner, config, intent, service = rehearsal
    substitute(monkeypatch)
    structural_schema(owner)
    other_dir = tmp_path / "second"
    other_dir.mkdir(mode=0o700)
    workers = [
        native.ParkedNativeAdmission(c, service)
        for c in (config, replace(config, state_directory=other_dir))
    ]
    other_intent = commit(GateJournal(owner), replace(REQUEST_V2, side="SELL"))
    issuer = create_engine(owner.url.set(username="mrml_issuer"))
    try:
        journal = ApprovalJournal(
            issuer, account=config.account_id, operator="fixture-operator"
        )
        journal.issue(*journal.present(other_intent.id))
    finally:
        issuer.dispose()
    intents = (intent, other_intent)
    for worker, action in zip(workers, intents, strict=True):
        transport(monkeypatch, market=native_v2_payload())
        collected = worker._collect_native(
            action.id, next(iter(config.operators.values()))
        )
        monkeypatch.setattr(
            worker, "_collect_native", lambda *args, value=collected: value
        )

    lock_requests = Queue()

    establish = native.establish_account_hold

    def before_hold(*args):
        lock_requests.put(None)
        return establish(*args)

    monkeypatch.setattr(native, "establish_account_hold", before_hold)
    with ThreadPoolExecutor(max_workers=2) as pool, owner.connect() as blocker:
        with blocker.begin():
            blocker.exec_driver_sql("SELECT id FROM execution_accounts FOR UPDATE")
            jobs = [
                pool.submit(worker.acquire, action.id, peer)
                for worker, action in zip(workers, intents, strict=True)
            ]
            for _ in jobs:
                lock_requests.get(timeout=3)
        winners = 0
        for job in jobs:
            try:
                job.result(timeout=5)
                winners += 1
            except AdmissionRecoveryPending as error:
                assert "hold establishment unconfirmed" in str(error)
        assert winners == 1
    assert counts(owner) == (1, 1, 1, 1, 1, 0, 0, 0)
    holds = [json.loads(worker._pending.read_bytes()) for worker in workers]
    assert len({hold["acquisition"] for hold in holds}) == 2
    assert sum("snapshot" in hold for hold in holds) == 1


def test_scoped_api_denials_and_backing_privileges(rehearsal):
    owner, config, intent, service = rehearsal
    principal = next(iter(config.operators.values()))
    runtime = create_engine(owner.url.set(username="mrml_runtime"))
    issuer = create_engine(owner.url.set(username="mrml_issuer"))
    try:
        for actor in (runtime, issuer):
            for statement in (
                "SELECT mrml_acquisition_api.native_open_inputs(NULL, NULL)",
                "SELECT mrml_acquisition_api.write_native_open("
                "NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL)",
                "SELECT mrml_acquisition_api.read_native_open("
                "NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL)",
                "SELECT * FROM mrml_authority.native_evidence",
                "INSERT INTO public.execution_reservations DEFAULT VALUES",
                "INSERT INTO public.execution_claims DEFAULT VALUES",
                "INSERT INTO mrml_authority.native_open_decisions DEFAULT VALUES",
                "SET ROLE mrml_admission_owner",
            ):
                assert_denied(actor, statement)
        for statement in (
            "SELECT * FROM mrml_authority.native_evidence",
            "SELECT * FROM public.execution_reservations",
            "SELECT * FROM public.execution_approvals",
            "SELECT mrml_authority.lock_account(NULL)",
            "INSERT INTO public.execution_reservations DEFAULT VALUES",
            "INSERT INTO public.execution_claims DEFAULT VALUES",
            "INSERT INTO public.execution_evidence DEFAULT VALUES",
            "INSERT INTO mrml_authority.native_open_decisions DEFAULT VALUES",
            "INSERT INTO mrml_authority.mini_policy_definitions DEFAULT VALUES",
            "INSERT INTO mrml_authority.mini_policy_approvals DEFAULT VALUES",
            "UPDATE mrml_authority.mini_policy_approvals SET retired_at = now()",
            "UPDATE mrml_authority.operator_principals SET active = false",
            "INSERT INTO mrml_authority.approval_principals DEFAULT VALUES",
            "UPDATE mrml_authority.acquisition_service_scope SET scope_id = NULL",
            "DELETE FROM mrml_authority.native_evidence",
            "TRUNCATE mrml_authority.native_evidence",
            "SELECT public.mrml_issue_approval(NULL,NULL,NULL,NULL,NULL,NULL,NULL)",
            "CREATE SCHEMA forbidden",
            "CREATE TEMP TABLE forbidden(i int)",
            "CREATE FUNCTION mrml_acquisition_api.forbidden() RETURNS void "
            "LANGUAGE sql AS 'SELECT'",
            "SET ROLE mrml_admission_owner",
            "SET ROLE mrml_issuer",
        ):
            assert_denied(service, statement)
        with pytest.raises(DBAPIError) as error, runtime.begin() as conn:
            conn.execute(
                text("""
                INSERT INTO public.execution_evidence (
                    id, scope_id, intent_id, deduplication_key, kind,
                    reason, observed_at, recorded_at
                ) SELECT gen_random_uuid(), scope_id, id, 'operational:fake',
                    'DISPATCH_CLAIM', 'NATIVE_ATOMIC_OPEN',
                    clock_timestamp(), clock_timestamp()
                FROM public.execution_intents WHERE id = :intent
            """),
                {"intent": intent.id},
            )
        assert error.value.orig.sqlstate == "42501"
        with service.begin() as conn:
            assert conn.exec_driver_sql("SELECT session_user, current_user").one() == (
                "mrml_admission_service",
                "mrml_admission_service",
            )
            assert conn.scalar(
                native._INPUTS, {"intent": intent.id, "principal": principal}
            )
        foreign = GateJournal(owner).create_intent(
            replace(SCOPE, account_id="other-fixture"),
            idempotency_key="foreign",
            request=REQUEST_V2,
            authorization_id=str(uuid4()),
        )
        for params in (
            {"intent": intent.id, "principal": uuid4()},
            {"intent": foreign.id, "principal": principal},
        ):
            with service.begin() as conn, pytest.raises(DBAPIError):
                conn.scalar(native._INPUTS, params)
        with owner.connect() as conn:
            assert not conn.scalar(
                text("""
                SELECT rolcanlogin OR rolsuper OR rolcreatedb OR rolcreaterole
                    OR rolreplication OR rolbypassrls FROM pg_roles
                WHERE rolname = 'mrml_admission_owner'
            """)
            )
            owned_routines = conn.scalars(
                text("""
                SELECT n.nspname || '.' || p.proname
                FROM pg_proc p JOIN pg_roles r ON p.proowner = r.oid
                JOIN pg_namespace n ON n.oid = p.pronamespace
                WHERE r.rolname = 'mrml_admission_owner'
                """)
            ).all()
            assert sorted(owned_routines) == sorted(
                [
                    f"mrml_acquisition_api.{name}"
                    for name in (
                        "resolve_intent",
                        "record_capture",
                        "resolve_native_intent",
                        "record_native_capture",
                        "native_open_inputs",
                        "write_native_open",
                        "read_native_open",
                        "establish_native_hold",
                        "inspect_native_hold",
                        "recover_native_hold",
                        "establish_empirical_hold",
                        "write_empirical_open",
                        "inspect_empirical_hold",
                        "empirical_dispatch_phase",
                        "empirical_reconciliation_snapshot",
                        "read_empirical_reconciliation_source",
                        "record_empirical_reconciliation_observation",
                        "reserve_empirical_reconciliation_read",
                        "empirical_reconciliation_context",
                        "empirical_reconciliation_scope_allowed",
                        "lock_empirical_reconciliation_scope",
                        "read_empirical_open_reconciliation",
                        "record_empirical_open_reconciliation",
                        "record_empirical_open_attribution",
                        "empirical_native_successor_predicate",
                        "finalize_empirical_open",
                        "finalize_empirical_non_execution",
                        "read_empirical_open_finalization",
                        "lock_empirical_open_finalization_scope",
                        "archive_empirical_open_marker",
                        "read_empirical_close_predecessor",
                        "reserve_empirical_close_capture",
                        "empirical_dispatch_lane",
                        "finalize_empirical_close",
                        "read_empirical_close_finalization",
                    )
                ]
                + [
                    "mrml_authority.bind_empirical_reconciliation_inputs",
                    "mrml_authority.bind_empirical_open_reconciliation_result",
                    "mrml_authority.bind_empirical_native_projection",
                    "mrml_authority.empirical_observation_digest",
                    "mrml_authority.empirical_open_gate_replay",
                    "mrml_authority.empirical_projection_json",
                    "mrml_authority.empirical_projection_timestamp",
                    "mrml_authority.empirical_account_read_count",
                    "mrml_authority.empirical_close_evidence",
                    "mrml_authority.empirical_close_gate",
                    "mrml_authority.empirical_close_gate_replay",
                    "mrml_authority.empirical_close_predecessor",
                    "mrml_authority.empirical_close_source",
                    "mrml_authority.project_empirical_close_observation",
                    "public.mrml_check_broker_assessment_manifest",
                    "public.mrml_issue_empirical_close",
                    "public.mrml_present_empirical_close",
                ]
            )
            assert not conn.scalar(
                text("""
                SELECT has_table_privilege('mrml_admission_owner',
                    'mrml_authority.native_open_decisions', 'UPDATE,DELETE,TRUNCATE')
            """)
            )
            assert not conn.scalar(
                text("""
                SELECT has_table_privilege('mrml_admission_owner',
                    'mrml_authority.mini_policy_approvals', 'INSERT,UPDATE,DELETE')
            """)
            )
    finally:
        runtime.dispose()
        issuer.dispose()


def test_writer_direct_invocation_and_reprovisioning(rehearsal, monkeypatch):
    owner, config, intent, service = rehearsal
    principal = next(iter(config.operators.values()))
    worker = native.ParkedNativeAdmission(config, service)
    transport(monkeypatch, market=native_v2_payload())
    evidence, origin = worker._collect_native(intent.id, principal)
    identity = evidence.identity
    with owner.begin() as conn:
        conn.exec_driver_sql("ALTER ROLE mrml_admission_service NOLOGIN")
        conn.exec_driver_sql("""
            GRANT SELECT (canonical_evidence) ON mrml_authority.native_evidence
            TO PUBLIC, mrml_admission_service
        """)
        conn.exec_driver_sql("GRANT CREATE ON SCHEMA public TO mrml_admission_service")
        conn.exec_driver_sql("""
            GRANT INSERT ON mrml_authority.mini_policy_approvals TO mrml_admission_owner
        """)
        conn.exec_driver_sql("""
            GRANT INSERT (id) ON public.execution_reservations
                TO mrml_runtime WITH GRANT OPTION;
            GRANT SELECT (native_decision_id) ON public.execution_reservations
                TO mrml_issuer;
            GRANT UPDATE (native_decision_id) ON public.execution_claims
                TO mrml_runtime;
            GRANT INSERT (native_decision_id) ON public.execution_claims TO mrml_issuer;
            GRANT UPDATE (authorization_id) ON public.execution_intents TO mrml_runtime;
            GRANT SELECT (request_context) ON mrml_authority.native_recovery_holds
                TO mrml_admission_service;
            GRANT EXECUTE ON FUNCTION mrml_authority.clear_native_hold(uuid,text,text)
                TO mrml_admission_service, PUBLIC;
        """)
    provision(owner)
    provision(owner)
    with owner.begin() as conn:
        assert not conn.scalar(
            text("""
            SELECT has_column_privilege('mrml_admission_service',
                'mrml_authority.native_evidence', 'canonical_evidence', 'SELECT')
        """)
        )
        assert not conn.scalar(
            text("""
            SELECT has_schema_privilege('mrml_admission_service', 'public', 'CREATE')
                OR has_table_privilege('mrml_admission_owner',
                    'mrml_authority.mini_policy_approvals', 'INSERT')
        """)
        )
        assert not conn.scalar(
            text("""
            SELECT has_database_privilege('mrml_admission_service',
                current_database(), 'CONNECT,TEMP,CREATE')
                OR has_column_privilege('mrml_admission_service',
                    'mrml_authority.native_recovery_holds', 'request_context', 'SELECT')
                OR has_function_privilege('mrml_admission_service',
                    'mrml_authority.clear_native_hold(uuid,text,text)', 'EXECUTE')
        """)
        )
        for role, table, column, privilege in (
            ("mrml_runtime", "execution_reservations", "id", "INSERT"),
            (
                "mrml_runtime",
                "execution_reservations",
                "id",
                "INSERT WITH GRANT OPTION",
            ),
            ("mrml_issuer", "execution_reservations", "native_decision_id", "SELECT"),
            ("mrml_runtime", "execution_claims", "native_decision_id", "UPDATE"),
            ("mrml_issuer", "execution_claims", "native_decision_id", "INSERT"),
            ("mrml_runtime", "execution_intents", "authorization_id", "UPDATE"),
        ):
            assert not conn.scalar(
                text("SELECT has_column_privilege(:role, :table, :column, :privilege)"),
                {
                    "role": role,
                    "table": f"public.{table}",
                    "column": column,
                    "privilege": privilege,
                },
            )
        assert conn.scalar(
            text("""
            SELECT has_column_privilege('mrml_runtime', 'public.runs',
                    'status', 'UPDATE')
                AND has_column_privilege('mrml_runtime', 'public.execution_accounts',
                    'id', 'UPDATE')
                AND has_table_privilege('mrml_issuer', 'public.execution_claims',
                    'SELECT')
        """)
        )
        conn.exec_driver_sql("ALTER ROLE mrml_admission_service LOGIN")
        # Only the disposable cluster enables its otherwise staged login.
        database = conn.dialect.identifier_preparer.quote(owner.url.database)
        conn.exec_driver_sql(
            f"GRANT CONNECT ON DATABASE {database} TO mrml_admission_service"
        )
    with psycopg.connect(config.database_dsn) as recorder:
        native._record_native_capture(recorder, evidence, origin)
    now = datetime.now(UTC)
    params = {
        "intent": intent.id,
        "principal": principal,
        "scope": identity.scope_id,
        "attestation": identity.attestation_id,
        "decision": uuid4(),
        "claim": uuid4(),
        "sha256": native.digest(native.encode_native_evidence(evidence)),
        "positions": uuid4(),
        "orders": uuid4(),
        "evaluated": now,
        "deadline": now + timedelta(seconds=1),
        "monotonic_deadline": now + timedelta(seconds=1),
        "risk_context": "[]",
    }
    # No previous eligibility call. The write independently locks and checks its scope
    # and refuses a native record already committed by the protected recorder.
    for changes, expected in (
        ({"scope": uuid4()}, "scope mismatch"),
        ({}, "query returned no rows"),
    ):
        with service.begin() as conn, pytest.raises(DBAPIError, match=expected):
            conn.execute(native._WRITE, params | changes)
    assert counts(owner) == (1,) + (0,) * (len(TABLES) - 1)


@pytest.mark.parametrize(
    ("rehearsal", "case", "refusal"),
    [
        (("BUY", 60 if case == "normalized_stale" else 2), case, refusal)
        for case, refusal in (
            ("ok", None),
            ("no_hold", "requires original held transaction"),
            ("savepoint", "requires the top-level held transaction"),
            ("wrong_claim", "requires original held transaction"),
            ("wrong_xid", "requires original held transaction"),
            ("competing", "requires original held transaction"),
            ("cleared", "requires original held transaction"),
            ("scope", "scope mismatch"),
            ("principal", "native intent or principal refused"),
            ("policy_digest", "query returned no rows"),
            ("native_digest", "query returned no rows"),
            ("approval_missing", "policy and principal refused"),
            ("policy_retired", "policy and principal refused"),
            ("positions_id", "query returned no rows"),
            ("orders_id", "query returned no rows"),
            ("native_nonflat", "exposure or deadline refused"),
            ("entitlement", "exposure or deadline refused"),
            ("deadline_past", "exposure or deadline refused"),
            ("deadline_excess", "exposure or deadline refused"),
            ("normalized_span", "exposure or deadline refused"),
            ("normalized_future", "exposure or deadline refused"),
            ("normalized_stale", "exposure or deadline refused"),
        )
    ],
    indirect=["rehearsal"],
)
def test_direct_guarded_write_with_current_capture(
    rehearsal, monkeypatch, case, refusal
):
    owner, config, intent, service = rehearsal
    structural_schema(owner)
    substitute(monkeypatch)
    principal = next(iter(config.operators.values()))
    args = {}
    if case == "policy_digest":
        config = replace(config, diagnostic_policy=replace(POLICY, policy_id="other"))
    if case == "approval_missing":
        intent = commit(GateJournal(owner), REQUEST_V2)
    if case == "native_nonflat":
        args["positions"] = {
            "positions": [
                {
                    **POSITION,
                    "position": {
                        **POSITION["position"],
                        "size": POSITION["position"]["dealSize"],
                        "level": "10813.1",
                    },
                }
            ]
        }
    if case == "entitlement":
        args["dealing_fields"] = {"dealingEnabled": False}
    if case == "policy_retired":
        with owner.begin() as conn:
            retire(
                conn,
                conn.scalar(
                    text("SELECT policy_id FROM mrml_authority.mini_policy_approvals")
                ),
            )
    if case in ("normalized_span", "normalized_future"):
        gate = GateJournal(owner)
        end = datetime.now(UTC)
        span = timedelta(seconds=11)
        if case == "normalized_future":
            end += timedelta(seconds=3)
            span = timedelta(seconds=1)
        gate.record_collection(
            uuid4(),
            PositionRead(Provenance("late-positions", SCOPE, end, "fixture"), True, ()),
            Collection("COMPLETE", end - span, end),
        )
    old_read = None
    if case in ("positions_id", "orders_id"):
        end = datetime.now(UTC) - timedelta(seconds=10)
        read_type = PositionRead if case == "positions_id" else WorkingOrderRead
        old_read = (
            GateJournal(owner)
            .record_collection(
                uuid4(),
                read_type(Provenance("older", SCOPE, end, "fixture"), True, ()),
                Collection("COMPLETE", end - timedelta(seconds=1), end),
            )
            .id
        )
    transport(monkeypatch, market=native_v2_payload(), **args)
    worker = native.ParkedNativeAdmission(config, service)
    evidence, origin = worker._collect_native(intent.id, principal)
    if case == "native_nonflat":
        assert evidence.capture.positions.status == "available"
        assert len(evidence.capture.positions.value) == 1
    identity = evidence.identity
    with owner.connect() as conn:
        observations = dict(
            conn.execute(
                text("""
            SELECT DISTINCT ON (kind) kind, id FROM public.broker_observations
            WHERE scope_id = :scope
            ORDER BY kind, observed_at DESC, recorded_at DESC, id DESC
        """),
                {"scope": identity.scope_id},
            ).all()
        )
    early_refusals = ("no_hold", "wrong_claim", "wrong_xid", "competing", "cleared")
    if case in early_refusals:
        with owner.begin() as conn:
            conn.exec_driver_sql("""
                CREATE FUNCTION public.reject_authority_insert() RETURNS trigger
                LANGUAGE plpgsql AS $$ BEGIN
                    RAISE EXCEPTION 'Authority insert was reached';
                END $$;
                CREATE TRIGGER reject_authority_insert
                    BEFORE INSERT ON public.execution_reservations
                    FOR EACH ROW EXECUTE FUNCTION public.reject_authority_insert();
            """)
    with service.begin() as conn, ExitStack() as other_connections:
        decision, claim = uuid4(), uuid4()
        if case in (
            "ok",
            "savepoint",
            "wrong_claim",
            "wrong_xid",
            "competing",
            "cleared",
        ):
            original = (
                other_connections.enter_context(service.connect())
                if case in ("wrong_xid", "competing", "cleared")
                else conn
            )
            xid, backend = original.exec_driver_sql(
                "SELECT pg_current_xact_id()::text, pg_backend_pid()"
            ).one()
            context = {
                "version": 4,
                "hold": str(uuid4()),
                "scope": str(identity.scope_id),
                "intent": str(intent.id),
                "principal": str(principal),
                "decision": str(decision),
                "claim": str(claim),
                "attestation": str(identity.attestation_id),
                "acquisition": str(identity.acquisition_id),
                "request": str(identity.request_id),
                "session": str(identity.session_id),
                "service": identity.service,
                "sha256": native.digest(native.encode_native_evidence(evidence)),
                "xid": xid,
            }
            native.establish_account_hold(service, context, backend)
            if case in ("wrong_xid", "cleared"):
                original.rollback()
            if case == "cleared":
                hold = UUID(context["hold"])
                with service.begin() as recovery_conn:
                    assert (
                        recovery_conn.scalar(
                            recovery._RECOVER,
                            {
                                "scope": identity.scope_id,
                                "hold": hold,
                                "context": json.dumps(context),
                                "snapshot": None,
                            },
                        )
                        == "not_committed"
                    )
                with owner.begin() as admin:
                    admin.execute(_CLEAR_HOLD, {"hold": hold})
        sample = native._record_native_capture(
            conn.connection.driver_connection, evidence, origin
        )
        # Positive invocation uses the trusted evaluator. The adverse
        # cases exercise SQL's own validation independently.
        if case in ("ok", "savepoint") or case in early_refusals:
            lifetime = native._Lifetime(evidence, origin)
            lifetime.advance(sample)
            checked = lifetime.check(POLICY)
            deadline = lifetime.wall_deadline
            risk_context = lifetime.risk_context
        else:
            checked = datetime.now(UTC)
            deadline = checked + timedelta(seconds=1)
            risk_context = "[]"
        params = {
            "intent": intent.id,
            "principal": principal,
            "scope": identity.scope_id,
            "attestation": identity.attestation_id,
            "decision": decision,
            "claim": claim,
            "sha256": native.digest(native.encode_native_evidence(evidence)),
            "positions": observations["POSITIONS"],
            "orders": observations["WORKING_ORDERS"],
            "evaluated": checked,
            "deadline": deadline,
            "monotonic_deadline": deadline,
            "risk_context": risk_context,
        }
        changes = {
            "wrong_claim": {"claim": uuid4()},
            "scope": {"scope": uuid4()},
            "principal": {"principal": uuid4()},
            "native_digest": {"sha256": "0" * 64},
            "positions_id": {"positions": old_read},
            "orders_id": {"orders": old_read},
            "deadline_past": {"deadline": checked - timedelta(seconds=1)},
            "deadline_excess": {
                "deadline": evidence.record_before + timedelta(seconds=1),
                "monotonic_deadline": evidence.record_before + timedelta(seconds=1),
            },
        }.get(case, {})
        if refusal:
            with pytest.raises(DBAPIError, match=refusal), conn.begin_nested():
                conn.execute(native._WRITE, params | changes)
        else:
            stamp = conn.execute(native._WRITE, params).one()
            assert stamp.recorded <= checked <= stamp.checked_at < deadline
    if refusal:
        # Standalone diagnostic native evidence can still commit.
        assert counts(owner) == (1,) + (0,) * (len(TABLES) - 1)
    else:
        assert counts(owner) == (1, 1, 1, 1, 1, 0, 0, 0)


def recovery_events(owner):
    with owner.connect() as conn:
        return conn.exec_driver_sql("""
            SELECT revision, state, original_xact_status, primary_snapshot_sha256,
                marker_snapshot_sha256, actor, administrator, reason
            FROM mrml_authority.native_recovery_events ORDER BY revision
        """).all()


_CLEAR_HOLD = text("""
    SELECT mrml_authority.clear_native_hold(
        :hold, 'Fixture DBA', 'Verified original transaction aborted'
    )
""")


@pytest.mark.parametrize(
    "failure", ["marker", "hold_rollback", "hold_ack_lost", "hold_unverified"]
)
def test_account_hold_failure_never_admits(rehearsal, monkeypatch, peer, failure):
    owner, config, intent, service = rehearsal
    transport(monkeypatch, market=native_v2_payload())
    substitute(monkeypatch)
    worker = native.ParkedNativeAdmission(config, service)
    stage = Event()
    monkeypatch.setattr(worker, "_stage", lambda *_: stage.set())

    if failure == "marker":

        def refuse_marker(*_):
            raise OSError("marker failed before the account hold")

        monkeypatch.setattr(native, "establish_pending", refuse_marker)
    else:
        reconnect = recovery._fresh_primary

        def fail_commit(conn):
            if failure == "hold_ack_lost":
                conn.connection.driver_connection.commit()
            raise OperationalError(None, None, OSError("synthetic disconnect"))

        @contextmanager
        def fail_hold(*args, **kwargs):
            with reconnect(*args, **kwargs) as conn:
                if failure != "hold_unverified" or kwargs.get("read_only"):
                    event.listen(conn, "commit", fail_commit, once=True)
                yield conn

        with monkeypatch.context() as override:
            override.setattr(recovery, "_fresh_primary", fail_hold)
            with pytest.raises(
                AdmissionRecoveryPending, match="establishment unconfirmed"
            ):
                worker.acquire(intent.id, peer)
    if failure == "marker":
        with pytest.raises(OSError, match="before the account hold"):
            worker.acquire(intent.id, peer)
    assert not stage.is_set()
    assert counts(owner) == (0,) * len(TABLES)
    with owner.connect() as conn:
        holds = (
            conn.exec_driver_sql(
                "SELECT request_context FROM mrml_authority.native_recovery_holds"
            )
            .scalars()
            .all()
        )
    if failure in ("hold_ack_lost", "hold_unverified"):
        assert holds == [json.loads(worker._pending.read_bytes())]
        assert worker.recover(UUID(holds[0]["scope"])) == "not_committed"
    else:
        assert not holds
        if failure == "hold_rollback":
            marker = json.loads(worker._pending.read_bytes())
            with pytest.raises(AdmissionRecoveryPending, match="hold unavailable"):
                worker.recover(UUID(marker["scope"]))
            assert worker._pending.exists()


def test_active_original_and_administrative_clearance(
    rehearsal, monkeypatch, peer, tmp_path
):
    owner, config, intent, service = rehearsal
    substitute(monkeypatch)
    transport(monkeypatch, market=native_v2_payload())
    first = native.ParkedNativeAdmission(config, service)
    restarted = native.ParkedNativeAdmission(config, service)
    reached_stage, finish = Event(), Event()

    def abort_after_verified_hold(*_):
        reached_stage.set()
        assert finish.wait(timeout=5)
        raise OSError("original transaction interrupted")

    monkeypatch.setattr(first, "_stage", abort_after_verified_hold)
    with ThreadPoolExecutor(max_workers=1) as pool:
        job = pool.submit(first.acquire, intent.id, peer)
        try:
            assert reached_stage.wait(timeout=4)
            marker = json.loads(first._pending.read_bytes())
            hold, scope = UUID(marker["hold"]), UUID(marker["scope"])
            with pytest.raises(AdmissionRecoveryPending, match="directory unavailable"):
                restarted.recover(scope)
            with pytest.raises(
                AdmissionRecoveryPending, match="disposition unconfirmed"
            ):
                recovery.archive_cleared_marker(service, first._pending, scope, hold)
            observer_dir = tmp_path / "observer"
            observer_dir.mkdir(mode=0o700)
            observer = native.ParkedNativeAdmission(
                replace(config, state_directory=observer_dir), service
            )
            assert observer.recover(scope) == "pending"
            assert recovery_events(owner) == []
            with pytest.raises(DBAPIError, match="not eligible"), owner.begin() as conn:
                conn.execute(_CLEAR_HOLD, {"hold": hold})
        finally:
            finish.set()
        with pytest.raises(OSError, match="interrupted"):
            job.result(timeout=4)
    assert restarted.recover(scope) == "not_committed"
    assert restarted.recover(scope) == "not_committed"
    assert [row.state for row in recovery_events(owner)] == ["not_committed"]
    with pytest.raises(AcquisitionWriteUnconfirmed):
        restarted.acquire(intent.id, peer)

    other = tmp_path / "other-recovery-worker"
    other.mkdir(mode=0o700)
    transport(monkeypatch, market=native_v2_payload())
    worker = native.ParkedNativeAdmission(
        replace(config, state_directory=other), service
    )
    with pytest.raises(AdmissionRecoveryPending, match="establishment unconfirmed"):
        worker.acquire(intent.id, peer)
    for role in ("mrml_runtime", "mrml_issuer", "mrml_admission_service"):
        actor = create_engine(owner.url.set(username=role))
        try:
            assert_denied(
                actor, "SELECT mrml_authority.clear_native_hold(NULL, NULL, NULL)"
            )
        finally:
            actor.dispose()
    with service.begin() as conn:
        assert conn.scalar(recovery._INSPECT, {"scope": uuid4(), "hold": hold}) is None
    with pytest.raises(DBAPIError, match="scope unavailable"), service.begin() as conn:
        conn.scalar(
            recovery._RECOVER,
            {"scope": uuid4(), "hold": hold, "context": None, "snapshot": None},
        )

    with owner.connect() as conn:
        conn.execute(_CLEAR_HOLD, {"hold": hold})
        conn.rollback()
    with pytest.raises(AdmissionRecoveryPending, match="disposition refused"):
        recovery.archive_cleared_marker(service, first._pending, scope, hold)
    with owner.begin() as conn:
        conn.execute(_CLEAR_HOLD, {"hold": hold})
    assert first._pending.exists()  # A crash after clearance preserves the marker.
    assert restarted.recover(scope) == "cleared"
    assert [
        (row.state, row.original_xact_status) for row in recovery_events(owner)
    ] == [
        ("not_committed", "aborted"),
        ("cleared", "aborted"),
    ]
    assert recovery_events(owner)[-1].administrator == "Fixture DBA"
    with pytest.raises(DBAPIError), owner.begin() as conn:
        conn.exec_driver_sql("DELETE FROM mrml_authority.native_recovery_events")

    with monkeypatch.context() as override:

        def fail_sync(_):
            raise OSError("simulated crash before archive directory fsync")

        override.setattr(recovery, "sync_directory", fail_sync)
        with pytest.raises(AdmissionRecoveryPending, match="disposition unconfirmed"):
            recovery.archive_cleared_marker(service, first._pending, scope, hold)
    assert first._pending.exists()
    archived = recovery.archive_cleared_marker(service, first._pending, scope, hold)
    assert not first._pending.exists()
    assert json.loads(archived.read_bytes()) == marker
    assert (
        recovery.archive_cleared_marker(service, first._pending, scope, hold)
        == archived
    )

    with service.begin() as conn:
        xid, backend = conn.exec_driver_sql(
            "SELECT pg_current_xact_id()::text, pg_backend_pid()"
        ).one()
        with pytest.raises(AdmissionRecoveryPending, match="establishment unconfirmed"):
            native.establish_account_hold(
                service, marker | {"hold": str(uuid4()), "xid": xid}, backend
            )
        replacement = {
            field: str(uuid4())
            for field in (
                "hold",
                "decision",
                "claim",
                "acquisition",
                "request",
                "session",
                "attestation",
            )
        }
        with pytest.raises(AdmissionRecoveryPending, match="establishment unconfirmed"):
            native.establish_account_hold(
                service, marker | replacement | {"xid": xid}, backend
            )
    assert counts(owner) == (0,) * len(TABLES)


@pytest.mark.parametrize(
    "context_fault", ["missing", "corrupt", "identity", "snapshot"]
)
def test_restart_committed_outcome_requires_retained_snapshot(
    rehearsal, monkeypatch, peer, context_fault
):
    owner, config, intent, service = rehearsal
    substitute(monkeypatch)
    structural_schema(owner)
    transport(monkeypatch, market=native_v2_payload())
    worker = native.ParkedNativeAdmission(config, service)
    reconnect = recovery._fresh_primary

    def drop_outcome_ack(_):
        raise OperationalError(None, None, OSError("outcome commit interrupted"))

    @contextmanager
    def fail_outcome(*args, **kwargs):
        with reconnect(*args, **kwargs) as conn:
            event.listen(conn, "commit", drop_outcome_ack, once=True)
            yield conn

    recover = worker._recover_original

    def interrupted(scope):
        with monkeypatch.context() as override:
            override.setattr(recovery, "_fresh_primary", fail_outcome)
            return recover(scope)

    monkeypatch.setattr(worker, "_recover_original", interrupted)
    with pytest.raises(AdmissionRecoveryPending, match="account recovery unconfirmed"):
        worker.acquire(intent.id, peer)
    assert counts(owner) == (1, 1, 1, 1, 1, 0, 0, 0)
    assert not recovery_events(owner)
    payload = worker._pending.read_bytes()
    marker = json.loads(payload)
    hold, scope = UUID(marker["hold"]), UUID(marker["scope"])
    restarted = native.ParkedNativeAdmission(config, service)
    if context_fault == "missing":
        worker._pending.unlink()
    elif context_fault == "corrupt":
        worker._pending.write_text("{", encoding="ascii")
    else:
        changes = (
            {"request": str(uuid4())}
            if context_fault == "identity"
            else {"snapshot": "[]"}
        )
        worker._pending.write_text(json.dumps(marker | changes), encoding="ascii")
    expected = "unverifiable" if context_fault in ("missing", "corrupt") else "conflict"
    assert restarted.recover(scope) == expected
    with pytest.raises(DBAPIError, match="not eligible"), owner.begin() as conn:
        conn.execute(_CLEAR_HOLD, {"hold": hold})
    worker._pending.touch(mode=0o600)
    worker._pending.write_bytes(payload)
    expected = "committed" if expected == "unverifiable" else expected
    assert restarted.recover(scope) == expected
    if expected == "committed":
        evidence = recovery_events(owner)[-1]
        assert evidence.original_xact_status == "committed"
        assert evidence.primary_snapshot_sha256 == evidence.marker_snapshot_sha256
        assert evidence.primary_snapshot_sha256 == native.digest(marker["snapshot"])
        with pytest.raises(DBAPIError, match="not eligible"), owner.begin() as conn:
            conn.execute(_CLEAR_HOLD, {"hold": hold})
    assert counts(owner) == (1, 1, 1, 1, 1, 0, 0, 0)


def test_recovery_leaves_legacy_marker_intact(rehearsal):
    _, config, _, service = rehearsal
    worker = native.ParkedNativeAdmission(config, service)
    legacy = {"version": 3, "decision": str(uuid4())}
    recovery.establish_pending(worker._pending, legacy)
    with pytest.raises(AdmissionRecoveryPending, match="Historical admission marker"):
        worker.recover(uuid4())
    assert json.loads(worker._pending.read_bytes()) == legacy


def test_recovery_refuses_abort_with_conflicting_partial_history(
    rehearsal, monkeypatch, peer
):
    owner, config, intent, service = rehearsal
    transport(monkeypatch, market=native_v2_payload())
    substitute(monkeypatch)
    worker = native.ParkedNativeAdmission(config, service)

    def unexpected_native_record(_, evidence, lifetime, __):
        with psycopg.connect(config.database_dsn) as recorder:
            native._record_native_capture(recorder, evidence, lifetime.origin)
        raise OSError("interrupted original")

    monkeypatch.setattr(worker, "_stage", unexpected_native_record)
    with pytest.raises(OSError, match="interrupted original"):
        worker.acquire(intent.id, peer)
    marker = json.loads(worker._pending.read_bytes())
    assert worker.recover(UUID(marker["scope"])) == "conflict"
    assert counts(owner) == (1,) + (0,) * (len(TABLES) - 1)
    assert recovery_events(owner)[0].original_xact_status == "aborted"
    with pytest.raises(DBAPIError, match="not eligible"), owner.begin() as conn:
        conn.execute(_CLEAR_HOLD, {"hold": UUID(marker["hold"])})


def test_clearance_serializes_a_fresh_attempt(rehearsal, monkeypatch, peer, tmp_path):
    owner, config, intent, service = rehearsal
    substitute(monkeypatch)
    transport(monkeypatch, market=native_v2_payload())
    first = native.ParkedNativeAdmission(config, service)

    def interrupt(*_):
        raise OSError("stop after hold verification")

    monkeypatch.setattr(first, "_stage", interrupt)
    with pytest.raises(OSError, match="stop after hold verification"):
        first.acquire(intent.id, peer)
    marker = json.loads(first._pending.read_bytes())
    scope, hold = UUID(marker["scope"]), UUID(marker["hold"])
    assert first.recover(scope) == "not_committed"

    new_intent = commit(GateJournal(owner), replace(REQUEST_V2, side="SELL"))
    new_dir = tmp_path / "post-clearance"
    new_dir.mkdir(mode=0o700)
    next_worker = native.ParkedNativeAdmission(
        replace(config, state_directory=new_dir), service
    )
    monkeypatch.setattr(next_worker, "_stage", interrupt)
    transport(monkeypatch, market=native_v2_payload())
    establishing = Event()
    establish = native.establish_account_hold

    def before_hold(*args):
        establishing.set()
        return establish(*args)

    monkeypatch.setattr(native, "establish_account_hold", before_hold)
    with ThreadPoolExecutor(max_workers=1) as pool, owner.connect() as admin:
        with admin.begin():
            admin.execute(_CLEAR_HOLD, {"hold": hold})
            job = pool.submit(next_worker.acquire, new_intent.id, peer)
            assert establishing.wait(timeout=3)
            with pytest.raises(TimeoutError):
                job.result(timeout=0.1)
        with pytest.raises(OSError, match="stop after hold verification"):
            job.result(timeout=4)

    assert first.recover(scope) == "cleared"
    assert next_worker.recover(scope) == "not_committed"
    assert counts(owner) == (0,) * len(TABLES)


@pytest.mark.parametrize(
    "setting",
    [
        "SET LOCAL synchronous_commit = off",
        "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ",
        "SET TRANSACTION READ ONLY",
    ],
)
def test_direct_recovery_transaction_requirements(rehearsal, setting):
    owner, _, _, service = rehearsal
    identity = {"scope": uuid4(), "hold": uuid4()}
    for query, params in (
        (recovery._ESTABLISH, {"context": "{}", "xid": "1", "backend": 1}),
        (recovery._RECOVER, identity | {"context": None, "snapshot": None}),
    ):
        with (
            service.begin() as conn,
            pytest.raises(
                DBAPIError,
                match="Unsupported native recovery transaction configuration",
            ),
        ):
            conn.exec_driver_sql(setting)
            conn.scalar(query, params)
    with (
        owner.begin() as conn,
        pytest.raises(
            DBAPIError, match="Unsupported native recovery transaction configuration"
        ),
    ):
        conn.exec_driver_sql(setting)
        conn.execute(_CLEAR_HOLD, {"hold": identity["hold"]})
    with service.begin() as conn:
        conn.exec_driver_sql(setting)
        if "REPEATABLE READ" in setting:
            with pytest.raises(
                DBAPIError, match="Unsupported native recovery transaction"
            ):
                conn.scalar(recovery._INSPECT, identity)
        else:
            assert conn.scalar(recovery._INSPECT, identity) is None


def inject_native_xact_status(owner, status):
    # Only the disposable administrator can replace the internal status adapter.
    with owner.begin() as conn:
        conn.exec_driver_sql(f"""
            CREATE OR REPLACE FUNCTION mrml_authority.native_xact_status(original xid8)
            RETURNS text LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
                SELECT {status}::text
            $$;
        """)


@pytest.mark.parametrize("classification", ["aborted", "discarded", "subsequent"])
def test_exact_history_and_transaction_status(
    rehearsal, monkeypatch, peer, classification
):
    owner, config, intent, service = rehearsal
    substitute(monkeypatch)
    structural_schema(owner)
    transport(monkeypatch, market=native_v2_payload())
    worker = native.ParkedNativeAdmission(config, service)
    if classification != "subsequent":
        inject_native_xact_status(
            owner, "'aborted'" if classification == "aborted" else "NULL"
        )
    if classification == "aborted":
        with pytest.raises(AdmissionRecoveryPending, match="requires account recovery"):
            worker.acquire(intent.id, peer)
    else:
        worker.acquire(intent.id, peer)
    marker = json.loads(worker._pending.read_bytes())
    scope, hold = UUID(marker["scope"]), UUID(marker["hold"])
    if classification == "subsequent":
        assert worker.recover(scope) == "committed"
        worker._pending.unlink()
        assert worker.recover(scope) == "committed"
        assert [row.state for row in recovery_events(owner)] == ["committed"]
        inject_native_xact_status(owner, "'aborted'")
    expected = "committed" if classification == "discarded" else "conflict"
    assert worker.recover(scope) == expected
    states = ["committed", "conflict"] if classification == "subsequent" else [expected]
    rows = recovery_events(owner)
    assert [row.state for row in rows] == states
    if classification != "subsequent":
        assert rows[-1].primary_snapshot_sha256 == rows[-1].marker_snapshot_sha256
    assert rows[-1].original_xact_status == (
        None if classification == "discarded" else "aborted"
    )
    with owner.begin() as conn, pytest.raises(DBAPIError, match="not eligible"):
        conn.execute(_CLEAR_HOLD, {"hold": hold})


def test_abort_fact_survives_marker_loss_but_clearance_rechecks_status(
    rehearsal, monkeypatch, peer
):
    owner, config, intent, service = rehearsal
    transport(monkeypatch, market=native_v2_payload())
    worker = native.ParkedNativeAdmission(config, service)
    with pytest.raises(AcquisitionRefused, match="clock_quality"):
        worker.acquire(intent.id, peer)
    marker = json.loads(worker._pending.read_bytes())
    scope, hold = UUID(marker["scope"]), UUID(marker["hold"])
    inject_native_xact_status(owner, "NULL")
    assert worker.recover(scope) == "unverifiable"
    with owner.begin() as conn, pytest.raises(DBAPIError, match="not eligible"):
        conn.execute(_CLEAR_HOLD, {"hold": hold})
    inject_native_xact_status(owner, "pg_xact_status(original)")
    assert worker.recover(scope) == "not_committed"
    worker._pending.unlink()
    assert worker.recover(scope) == "not_committed"
    inject_native_xact_status(owner, "NULL")
    assert worker.recover(scope) == "not_committed"
    assert [row.state for row in recovery_events(owner)] == [
        "unverifiable",
        "not_committed",
    ]
    with owner.begin() as conn, pytest.raises(DBAPIError, match="not eligible"):
        conn.execute(_CLEAR_HOLD, {"hold": hold})
    inject_native_xact_status(owner, "'committed'")
    assert worker.recover(scope) == "conflict"
    with owner.begin() as conn, pytest.raises(DBAPIError, match="not eligible"):
        conn.execute(_CLEAR_HOLD, {"hold": hold})


@pytest.mark.parametrize("operation", ["historical_readback", "restart", "archive"])
def test_marker_replacement_during_readback(rehearsal, monkeypatch, peer, operation):
    owner, config, intent, service = rehearsal
    transport(monkeypatch, market=native_v2_payload())
    worker = native.ParkedNativeAdmission(config, service)
    if operation == "historical_readback":
        substitute(monkeypatch)
        structural_schema(owner)
        worker.acquire(intent.id, peer)
    else:
        with pytest.raises(AcquisitionRefused, match="clock_quality"):
            worker.acquire(intent.id, peer)
    marker = json.loads(worker._pending.read_bytes())
    scope, hold = UUID(marker["scope"]), UUID(marker["hold"])
    if operation == "archive":
        assert worker.recover(scope) == "not_committed"
        with owner.begin() as conn:
            conn.execute(_CLEAR_HOLD, {"hold": hold})

    replacement = worker._pending.with_name("replacement.json")
    recovery.establish_pending(replacement, marker)
    connect = recovery._fresh_primary

    def replace_after_read(_conn, _cursor, statement, *_):
        operation_name = {
            "historical_readback": "read_native_open",
            "restart": "recover_native_hold",
            "archive": "inspect_native_hold",
        }[operation]
        if operation_name in statement:
            # An independent contender cannot take the original inode lock.
            with worker._pending.open() as contender, pytest.raises(BlockingIOError):
                fcntl.flock(contender, fcntl.LOCK_EX | fcntl.LOCK_NB)
            replacement.replace(worker._pending)

    # Ignore the preliminary primary probe when selecting the one read to replace.
    @contextmanager
    def observed_primary(*args, **kwargs):
        with connect(*args, **kwargs) as conn:
            event.listen(conn, "after_cursor_execute", replace_after_read)
            try:
                yield conn
            finally:
                event.remove(conn, "after_cursor_execute", replace_after_read)

    monkeypatch.setattr(recovery, "_fresh_primary", observed_primary)
    with pytest.raises(AdmissionRecoveryPending, match="marker changed"):
        if operation == "historical_readback":
            readback(service, worker._pending, UUID(marker["principal"]), version=4)
        elif operation == "restart":
            worker.recover(scope)
        else:
            recovery.archive_cleared_marker(service, worker._pending, scope, hold)
    assert worker._pending.exists()
    assert not list(worker._pending.parent.glob("cleared-admission-*.json"))
    if operation == "restart":
        assert not recovery_events(owner)
