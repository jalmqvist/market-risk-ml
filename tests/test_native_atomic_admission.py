"""Structural native admission with synthetic IG and a disposable database."""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from threading import Event
from uuid import UUID, uuid4

import psycopg
import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import DBAPIError, OperationalError
from test_approval_policy import approve, publish, retire
from test_ig_mini_risk import POLICY, native_v2_payload
from test_operational_admission import SCOPE, commit, stored_reads
from test_postgres_roles import isolated_db  # noqa: F401
from test_protected_native_evidence import REQUEST_V2, transport
from test_protected_native_evidence import native_db as native_db  # noqa: F401
from test_protected_native_evidence import peer as peer  # noqa: F401

from mrml.broker.approval import ApprovalJournal
from mrml.broker.gate import GateJournal
from mrml.data import _native_admission as native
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

    def protected_recorder(conn, evidence, origin):
        conn.exec_driver_sql("SET SESSION AUTHORIZATION mrml_admission_service")
        native._record_native_capture(
            conn.connection.driver_connection, evidence, origin
        )
        conn.exec_driver_sql("RESET SESSION AUTHORIZATION")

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
        from mrml.data import protected_native_acquisition

        monotonic = protected_native_acquisition.monotonic
        monkeypatch.setattr(
            protected_native_acquisition, "monotonic", lambda: monotonic() + 31.0
        )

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
    monkeypatch.setattr(native, "_record_protected", lambda *_: None)
    with pytest.raises(AcquisitionRefused, match="locked chronology"):
        worker.acquire(intent.id, peer)
    assert counts(owner) == (1,) + (0,) * (len(TABLES) - 1)
