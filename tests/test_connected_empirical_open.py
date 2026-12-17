"""Protected issuer and broker-read boundary for the empirical OPEN lane."""

import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from copy import deepcopy
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from itertools import chain
from threading import Barrier, Event
from types import SimpleNamespace
from uuid import UUID, uuid4

import psycopg
import pycurl
import pytest
from alembic import command
from requests.exceptions import RequestException
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import DBAPIError, OperationalError
from test_ig_demo_execution_evidence import SESSION_INFO
from test_ig_h1_range import Stream
from test_ig_mini_risk import native_v2_payload
from test_operational_admission import commit
from test_postgres_roles import assert_denied, isolated_db, provision  # noqa: F401
from test_protected_native_evidence import REQUEST_V2, transport
from test_protected_native_evidence import native_db as native_db
from test_protected_native_evidence import peer as peer

from mrml.broker.approval import ApprovalRefused
from mrml.broker.empirical_open_approval import (
    issue_empirical_close,
    issue_empirical_open,
    present_empirical_close,
    present_empirical_open,
)
from mrml.broker.evidence import (
    Acknowledgement,
    PositionRead,
    Provenance,
    Scope,
    WorkingOrderRead,
)
from mrml.broker.gate import GateJournal
from mrml.broker.journal import ApprovedRequest, JournalStorageError
from mrml.broker.mini_policy_admin import (
    approve_empirical_policy,
    publish_empirical_policy,
)
from mrml.broker.observations import Collection, ObservationJournal
from mrml.broker.protected_reconciliation import (
    ProtectedOpenReconciliation,
    ReconciliationRefused,
)
from mrml.data import _empirical_actual_demo as actual_demo
from mrml.data import _empirical_open_capture as empirical
from mrml.data import _empirical_open_dispatch as dispatch
from mrml.data import _empirical_open_reconciliation as reconciliation
from mrml.data._admission_recovery import AdmissionRecoveryPending
from mrml.data._empirical_actual_demo import ProtectedActualDemoWorker
from mrml.data._empirical_open_capture import (
    ProtectedEmpiricalOpenCapture,
    ProtectedSyntheticEmpiricalAdmission,
)
from mrml.data._empirical_open_dispatch import (
    ProtectedSyntheticEmpiricalDispatch,
    SyntheticOpenFixture,
)
from mrml.data._empirical_open_evidence import PhysicalRead
from mrml.data._empirical_open_reconciliation import (
    HistoricalEmpiricalOpen,
    ProtectedSyntheticEmpiricalOpenReads,
)
from mrml.data._ig_demo_http import _DemoHTTP
from mrml.data._ig_dispatch import _FixtureReply
from mrml.data.ig import IGClient, IGConfirmation, IGNativeExposure
from mrml.data.ig_empirical_policy import (
    CANONICAL,
    ENCODING,
    EVALUATOR,
    PROFILE,
    SHA256,
    SUCCESSOR_CANONICAL,
    SUCCESSOR_SHA256,
)
from mrml.data.ig_native_market import IGReadTiming
from mrml.data.protected_acquisition import (
    AcquisitionRefused,
    AcquisitionWriteUnconfirmed,
)


@pytest.fixture
def prepared(native_db, request):
    owner, url, _, _, _, _, config = native_db
    requested = getattr(request, "param", "BUY")
    side, successor = (requested, False) if isinstance(requested, str) else requested
    opening = commit(
        GateJournal(owner),
        replace(
            REQUEST_V2,
            request_reference="empirical-open",
            side=side,
        ),
    )
    scope = Scope("IG", "demo", config.account_id)
    with owner.begin() as conn:
        canonical, digest = (
            (SUCCESSOR_CANONICAL, SUCCESSOR_SHA256)
            if successor
            else (CANONICAL, SHA256)
        )
        policy = publish_empirical_policy(conn, config.account_id, canonical, digest)
        approve_empirical_policy(conn, config.account_id, policy, digest)
        conn.exec_driver_sql("ALTER ROLE mrml_issuer LOGIN")
    issuer = create_engine(url.set(username="mrml_issuer"))
    try:
        yield owner, url, config, opening, scope, issuer
    finally:
        issuer.dispose()


def test_empirical_reconciliation_migration_roundtrips(native_db):
    owner, url, migration, _, _, _, _ = native_db
    command.downgrade(migration, "0031_empirical_recon_readback")
    command.upgrade(migration, "head")
    with owner.begin() as db:
        db.exec_driver_sql("ALTER ROLE mrml_admission_service NOLOGIN")
        db.exec_driver_sql(
            f"REVOKE CONNECT ON DATABASE {url.database} FROM mrml_admission_service"
        )
    provision(owner)
    with owner.connect() as db:
        for tick in (0, 120000, 123456):
            value = datetime(2026, 12, 10, 12, 0, 0, tick, tzinfo=UTC)
            assert (
                db.scalar(
                    text(
                        "SELECT mrml_authority.empirical_projection_timestamp(:value)"
                    ),
                    {"value": value},
                )
                == value.isoformat()
            )
    command.check(migration)


def issue(prepared, valid_for=90):
    _, _, _, opening, scope, issuer = prepared
    with issuer.begin() as db:
        projection = present_empirical_open(db, scope, opening.id, "fixture-operator")
        expiry = projection.started_at + timedelta(seconds=valid_for)
        issue_empirical_open(db, projection, expiry)
    return projection


def rewrite_synthetic_reconciliation_source(owner, attempt, mutation, level=None):
    with owner.begin() as db:
        db.exec_driver_sql("SET LOCAL session_replication_role = replica")
        if mutation == "digest-mismatch":
            db.exec_driver_sql("""
                ALTER TABLE mrml_authority.empirical_reconciliation_observations
                DROP CONSTRAINT empirical_reconciliation_observations_check
            """)
        if mutation == "unrecorded-reservation":
            db.execute(
                text("""
                INSERT INTO mrml_authority.empirical_reconciliation_reads
                    (id, scope_id, attempt_id, kind, reserved_at)
                SELECT :id, scope_id, attempt_id, kind, reserved_at
                FROM mrml_authority.empirical_reconciliation_reads
                WHERE attempt_id = :attempt
                ORDER BY reserved_at LIMIT 1
            """),
                {"id": uuid4(), "attempt": attempt},
            )
        if mutation == "recording-before-receipt":
            db.execute(
                text("""
                UPDATE mrml_authority.empirical_reconciliation_observations o
                SET recorded_at = r.reserved_at
                FROM mrml_authority.empirical_reconciliation_reads r
                WHERE r.id = o.id AND r.attempt_id = :attempt
                    AND r.kind = 'confirmation'
            """),
                {"attempt": attempt},
            )
        rows = db.execute(
            text("""
            SELECT o.id, o.canonical
            FROM mrml_authority.empirical_reconciliation_observations o
            JOIN mrml_authority.empirical_reconciliation_reads r ON r.id = o.id
            WHERE r.attempt_id = :attempt
        """),
            {"attempt": attempt},
        ).all()
        assert len(rows) >= 2
        for row in rows:
            document = json.loads(row.canonical)
            value = document["value"]
            if mutation == "source-attempt-mismatch":
                document["attempt"] = str(uuid4())
            elif mutation == "source-session-mismatch":
                document["session"] = str(uuid4())
            elif mutation == "source-reference-mismatch":
                document["reference"] = "substituted-reference"
            if isinstance(value, dict) and "positions" in value:
                if mutation == "absent-booked-terms":
                    value["positions"][0]["booked_terms"] = None
                elif mutation == "malformed-stop-number":
                    value["positions"][0]["booked_terms"]["stop_level"]["value"] = 10711
                elif mutation == "position-size-missing":
                    value["positions"][0].pop("size")
                elif mutation == "position-size-null":
                    value["positions"][0]["size"] = None
                elif mutation == "position-size-number":
                    value["positions"][0]["size"] = 0.1
                elif mutation == "position-size-malformed":
                    value["positions"][0]["size"] = "not-a-number"
                elif mutation == "positions-not-array":
                    value["positions"] = {}
                elif mutation == "account-balance-number":
                    value["account"]["balances"]["balance"] = 2000
                elif mutation == "scope-currency-eur":
                    value["account_scope"]["currency"] = "EUR"
                elif mutation == "account-currency-eur":
                    value["account"]["currency"] = "EUR"
                elif mutation in {"financial-nan", "financial-infinity"}:
                    value["account"]["balances"]["balance"] = (
                        "NaN" if mutation == "financial-nan" else "Infinity"
                    )
                elif mutation == "additional-position":
                    additional = deepcopy(value["positions"][0])
                    additional["deal_id"] = "unrelated-deal"
                    additional["deal_reference"] = "unrelated-reference"
                    value["positions"].append(additional)
                elif mutation == "additional-working-order":
                    value["working_orders"].append(
                        {
                            "deal_id": "unrelated-order",
                            "epic": "CS.D.EURUSD.CEEM.IP",
                            "direction": "BUY",
                            "size": "0.10",
                            "deal_reference": "unrelated-reference",
                            "status": "OPEN",
                            "order_type": "LIMIT",
                            "time_in_force": "GOOD_TILL_CANCELLED",
                            "order_level": "10800",
                            "created_date": None,
                            "created_date_utc": None,
                            "good_till_date": None,
                            "attached_terms": None,
                        }
                    )
                elif mutation == "compound-abnormal":
                    value["positions"][0]["size"] = "0.05"
                    value["positions"][0]["open_level"] = str(level)
                    value["positions"][0]["booked_terms"] = None
                    value["working_orders"].append(
                        {
                            "deal_id": "unrelated-order",
                            "epic": "CS.D.EURUSD.CEEM.IP",
                            "direction": "BUY",
                            "size": "0.10",
                            "deal_reference": "unrelated-reference",
                            "status": "OPEN",
                            "order_type": "LIMIT",
                            "time_in_force": "GOOD_TILL_CANCELLED",
                            "order_level": "10800",
                            "created_date": None,
                            "created_date_utc": None,
                            "good_till_date": None,
                            "attached_terms": None,
                        }
                    )
                    value["account"]["balances"]["deposit"] = "501"
                    value["account"]["balances"]["available"] = "1499"
                elif mutation == "receipt-id-reused":
                    receipts = document["receipts"]
                    receipts[2]["receipt_id"] = receipts[1]["receipt_id"]
                elif mutation == "receipt-unreserved":
                    document["receipts"][2]["request_id"] = str(uuid4())
                elif mutation == "request-id-reused":
                    receipts = document["receipts"]
                    receipts[2]["request_id"] = receipts[1]["request_id"]
                elif mutation == "receipt-bracket-outside":
                    timing = document["receipts"][2]["timing"]
                    timing["received_tick"] = timing["received_tick"] + 1
                elif mutation == "receipt-missing-tick":
                    document["receipts"][2]["timing"].pop("started_tick")
                elif mutation == "receipt-invalid-timestamp":
                    document["receipts"][2]["timing"]["started_at"] = (
                        "2026-99-99T00:00:00+00:00"
                    )
                elif mutation == "receipt-invalid-bracket":
                    timing = document["receipts"][2]["timing"]
                    timing["started_at"] = (
                        datetime.fromisoformat(timing["received_at"])
                        + timedelta(seconds=1)
                    ).isoformat()
                elif mutation.startswith("deviation-") or mutation == (
                    "compound-abnormal"
                ):
                    value["positions"][0]["open_level"] = str(level)
                    if mutation.startswith("deviation-"):
                        stop = Decimal(level) + (
                            Decimal("-100")
                            if value["positions"][0]["direction"] == "BUY"
                            else Decimal("100")
                        )
                        value["positions"][0]["booked_terms"]["stop_level"]["value"] = (
                            str(stop)
                        )
            elif document["last_kind"] == "confirmation":
                if mutation == "confirmation-reference-mismatch":
                    value["deal_reference"] = "substituted-reference"
                elif mutation == "confirmation-reference-missing":
                    value.pop("deal_reference")
                if mutation.startswith("deviation-") or mutation == "compound-abnormal":
                    value["level"] = str(level)
                if mutation.startswith("deviation-"):
                    value["stop_level"] = str(
                        Decimal(level)
                        + (
                            Decimal("-100")
                            if value["direction"] == "BUY"
                            else Decimal("100")
                        )
                    )
                if mutation == "compound-abnormal":
                    value["size"] = "0.10"
            encoded = reconciliation.canonical(document)
            db.execute(
                text("""
                UPDATE mrml_authority.empirical_reconciliation_observations
                SET canonical = :canonical,
                    digest = CASE WHEN :corrupt_digest
                        THEN repeat('0', 64)
                        ELSE mrml_authority.acquisition_digest(:canonical)
                    END
                WHERE id = :id
            """),
                {
                    "canonical": encoded,
                    "id": row.id,
                    "corrupt_digest": mutation == "digest-mismatch",
                },
            )


@pytest.mark.parametrize(
    ("kind", "value_type"),
    [("positions", PositionRead), ("working_orders", WorkingOrderRead)],
)
def test_empirical_physical_collection_projection(kind, value_type, monkeypatch):
    start = datetime.now(UTC)
    received = start + timedelta(milliseconds=10)
    native_end = received + timedelta(milliseconds=2)
    read = PhysicalRead(kind, uuid4(), uuid4(), IGReadTiming(start, received, 1, 1.01))
    value = value_type(
        Provenance(
            str(read.receipt_id), Scope("IG", "demo", "fixture"), received, kind
        ),
        True,
        (),
    )
    journal = ObservationJournal(create_engine("postgresql+psycopg://"))
    monkeypatch.setattr(journal, "_transaction", lambda: nullcontext(object()))
    monkeypatch.setattr(
        journal, "_ensure_account", lambda *args: SimpleNamespace(id=uuid4())
    )
    monkeypatch.setattr(journal, "_record", lambda session, row, *args: row)

    with pytest.raises(ValueError, match="Invalid broker collection interval"):
        journal.record_collection(
            uuid4(), value, Collection("COMPLETE", start, native_end)
        )
    collection = reconciliation._physical_collection(read)
    stored = journal.record_collection(uuid4(), value, collection)
    assert (stored.started_at, stored.ended_at, value.provenance.observed_at) == (
        start,
        received,
        received,
    )


def test_independent_issuer_to_protected_empirical_capture(prepared, peer, monkeypatch):
    owner, _, config, opening, _, _ = prepared
    presentation = issue(prepared)
    assert '"timeInForce":"FILL_OR_KILL"' in presentation.effective_terms
    assert '"size":0.10' in presentation.effective_terms
    assert '"stopDistance":100' in presentation.effective_terms
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    result = ProtectedEmpiricalOpenCapture(config).assess(opening.id, peer)
    assert result.eligibility.eligible, result.eligibility.refusals
    assert not result.eligibility.dispatch_authorized
    assert result.action.policy_sha256 == SHA256
    assert result.action.wire_sha256 == presentation.wire.digest
    assert result.action.wire_sha256 != result.action.fingerprint
    assert result.action.authorization == presentation.authorization_id
    by_kind = {reading.kind: reading for reading in result.capture.observations}
    assert by_kind["fx"].receipt_id == by_kind["quote"].receipt_id
    assert result.capture.fx is result.capture.quote
    assert {reading.session for reading in by_kind.values()} == {
        result.capture.session.generation,
    }
    assert len(broker.calls) == 8
    assert sum(call["method"] == "POST" for call in broker.calls) == 1
    assert all("/positions/otc" not in call["url"] for call in broker.calls)
    with owner.connect() as db:
        for table in (
            "public.execution_approvals",
            "public.execution_claims",
            "mrml_authority.dispatch_attempts",
            "mrml_authority.native_open_decisions",
        ):
            assert db.exec_driver_sql(f"SELECT count(*) FROM {table}").scalar_one() == 0


def test_wrong_principal_or_retired_policy_refuses_before_broker(
    prepared, peer, monkeypatch
):
    owner, _, config, opening, _, _ = prepared
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    with pytest.raises(AcquisitionRefused, match="approval unavailable"):
        ProtectedEmpiricalOpenCapture(config).assess(opening.id, peer)
    approval = issue(prepared)
    changed = replace(config, operators={key: uuid4() for key in config.operators})
    with pytest.raises(AcquisitionRefused, match="approval unavailable"):
        ProtectedEmpiricalOpenCapture(changed).assess(opening.id, peer)
    with owner.begin() as db:
        db.execute(
            text("""
            UPDATE mrml_authority.mini_policy_approvals
            SET retired_at = clock_timestamp() WHERE policy_id = :policy
        """),
            {"policy": approval.policy_id},
        )
    with pytest.raises(AcquisitionRefused, match="approval unavailable"):
        ProtectedEmpiricalOpenCapture(config).assess(opening.id, peer)
    assert broker.calls == []


def test_mismatched_reviewed_wire_and_role_boundaries(prepared):
    _, url, _, opening, scope, issuer = prepared
    with issuer.connect() as db:
        approval = present_empirical_open(db, scope, opening.id, "fixture-operator")
    with issuer.begin() as db, pytest.raises(DBAPIError):
        changed = replace(approval, wire=replace(approval.wire, body=b"{}"))
        issue_empirical_open(db, changed, approval.started_at + timedelta(seconds=90))
    with issuer.begin() as db, pytest.raises(DBAPIError):
        issue_empirical_open(db, approval, approval.started_at + timedelta(seconds=120))
    with create_engine(url.set(username="mrml_admission_service")).connect() as db:
        with pytest.raises(DBAPIError):
            present_empirical_open(db, scope, opening.id, "fixture-operator")
    runtime = create_engine(url.set(username="mrml_runtime"))
    try:
        for engine in (runtime, issuer):
            assert_denied(
                engine,
                "INSERT INTO mrml_authority.empirical_open_approvals DEFAULT VALUES",
            )
    finally:
        runtime.dispose()


def test_atomic_empirical_admission(prepared, peer, monkeypatch):
    owner, _, config, opening, _, _ = prepared
    presentation = issue(prepared)
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    observed = []

    class Worker(ProtectedSyntheticEmpiricalAdmission):
        def _after_admission(self, receipt, client):
            assert client._session_observation is not None
            observed.append((receipt, client._session_observation.generation))

    Worker(config, broker)._admit(opening.id, peer)
    [(receipt, session)] = observed
    with owner.connect() as db:
        row = db.execute(
            text("""
            SELECT d.id, d.authorization_id, d.original_xid::text,
                e.session_id, d.claim_id, d.reservation_id, d.attestation_id,
                h.id AS hold, e.canonical::jsonb AS document
            FROM mrml_authority.empirical_open_decisions d
            JOIN mrml_authority.empirical_open_evidence e ON e.id = d.acquisition_id
            JOIN mrml_authority.native_recovery_holds h ON h.id = d.hold_id
            JOIN public.execution_claims c ON c.empirical_decision_id = d.id
            JOIN public.execution_reservations r ON r.empirical_decision_id = d.id
        """)
        ).one()
        assert tuple(row)[:-1] == (
            receipt.decision,
            presentation.authorization_id,
            receipt.transaction,
            session,
            receipt.claim,
            receipt.reservation,
            receipt.attestation,
            receipt.hold,
        )
        assert row.document["action"]["wire_sha256"] == presentation.wire.digest
        assert row.document["lane"] == "connected-synthetic"
        assert (
            db.scalar(text("SELECT count(*) FROM mrml_authority.dispatch_attempts"))
            == 0
        )
        assert (
            db.scalar(text("SELECT count(*) FROM mrml_authority.dispatch_markers")) == 0
        )
    assert len(broker.calls) == 8
    assert all("/positions/otc" not in call["url"] for call in broker.calls)


@pytest.mark.parametrize("actually_committed", [True, False])
def test_lost_empirical_commit_acknowledgement(
    prepared, peer, monkeypatch, actually_committed
):
    owner, _, config, opening, _, _ = prepared
    issue(prepared)
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    reached = []

    class Worker(ProtectedSyntheticEmpiricalAdmission):
        @staticmethod
        def _acknowledge(db):
            db.execute("COMMIT" if actually_committed else "ROLLBACK")
            raise OSError("synthetic acknowledgement loss")

        def _after_admission(self, receipt, client):
            reached.append(receipt)

    with pytest.raises(AdmissionRecoveryPending, match="acknowledgement"):
        Worker(config, broker)._admit(opening.id, peer)
    with owner.connect() as db:
        scope = db.scalar(text("SELECT id FROM public.execution_accounts"))
        for table in (
            "mrml_authority.empirical_open_evidence",
            "mrml_authority.empirical_open_decisions",
            "public.execution_claims",
            "public.execution_reservations",
        ):
            assert db.scalar(text(f"SELECT count(*) FROM {table}")) == int(
                actually_committed
            )
        assert (
            db.scalar(text("SELECT count(*) FROM mrml_authority.dispatch_attempts"))
            == 0
        )
    replacement = Worker(config, broker)
    expected = "committed" if actually_committed else "not_committed"
    assert replacement._inspect_admission(scope, peer) == expected
    assert (config.state_directory / "pending-acquisition.json").exists()
    with pytest.raises(AcquisitionWriteUnconfirmed):
        replacement._admit(opening.id, peer)
    # A worker with another private directory still sees the same account hold.
    new_directory = config.state_directory / "other-worker"
    new_directory.mkdir(mode=0o700)
    isolated = Worker(replace(config, state_directory=new_directory), broker)
    with pytest.raises(AcquisitionRefused, match="approval unavailable"):
        isolated._admit(opening.id, peer)
    assert reached == []
    assert len(broker.calls) == 8
    assert all("/positions/otc" not in call["url"] for call in broker.calls)


@pytest.mark.parametrize(
    ("table", "trigger_name"),
    [
        ("mrml_authority.empirical_open_decisions", "fail_decision"),
        ("public.execution_claims", "fail_claim"),
    ],
)
def test_empirical_atomic_failure(prepared, peer, monkeypatch, table, trigger_name):
    owner, _, config, opening, _, _ = prepared
    issue(prepared)
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    with owner.begin() as db:
        db.exec_driver_sql("""
            CREATE FUNCTION public.fail_empirical_test() RETURNS trigger
            LANGUAGE plpgsql AS $$ BEGIN
                RAISE EXCEPTION 'Injected failure';
            END $$;
        """)
        db.exec_driver_sql(
            f"CREATE TRIGGER {trigger_name} BEFORE INSERT ON {table} FOR EACH ROW "
            "EXECUTE FUNCTION public.fail_empirical_test()"
        )
    worker = ProtectedSyntheticEmpiricalAdmission(config, broker)
    with pytest.raises(AcquisitionRefused, match="admission unavailable"):
        worker._admit(opening.id, peer)
    with owner.connect() as db:
        scope = db.scalar(text("SELECT id FROM public.execution_accounts"))
        for relation in (
            "mrml_authority.empirical_open_evidence",
            "mrml_authority.empirical_open_decisions",
            "public.execution_claims",
            "public.execution_reservations",
        ):
            assert db.scalar(text(f"SELECT count(*) FROM {relation}")) == 0
    assert worker._inspect_admission(scope, peer) == "not_committed"
    assert all("/positions/otc" not in call["url"] for call in broker.calls)


def test_connected_eligibility_refusal_creates_no_authority(
    prepared, peer, monkeypatch
):
    owner, _, config, opening, _, _ = prepared
    issue(prepared)
    broker = transport(monkeypatch, market=native_v2_payload(), funds=0)
    worker = ProtectedSyntheticEmpiricalAdmission(config, broker)
    with pytest.raises(AcquisitionRefused, match="eligibility refused"):
        worker._admit(opening.id, peer)
    with owner.connect() as db:
        for table in (
            "mrml_authority.native_recovery_holds",
            "mrml_authority.empirical_open_evidence",
            "mrml_authority.empirical_open_decisions",
            "public.execution_claims",
        ):
            assert db.scalar(text(f"SELECT count(*) FROM {table}")) == 0
    assert all("/positions/otc" not in call["url"] for call in broker.calls)


@pytest.mark.parametrize(
    ("path", "replacement"),
    [
        (("action", "canonical"), "{}"),
        (("action", "fingerprint"), "0" * 64),
        (("action", "wire_sha256"), "0" * 64),
        (("action", "policy_sha256"), "0" * 64),
        (("purpose",), "NORMAL_OPERATIONAL"),
        (("lane",), "historical-diagnostic"),
        (("lane",), "component-rehearsal"),
        (("capture", "observations", 2, "receipt_id"), "a" * 32),
        (("capture", "fx"), {}),
    ],
)
def test_empirical_writer_refuses_mismatched_evidence(
    prepared, peer, monkeypatch, path, replacement
):
    owner, _, config, opening, _, _ = prepared
    issue(prepared)
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    encode = empirical._canonical

    def substitute(document):
        serialized = json.loads(encode(document))
        parent = serialized
        for key in path[:-1]:
            parent = parent[key]
        parent[path[-1]] = replacement
        return encode(serialized)

    monkeypatch.setattr(empirical, "_canonical", substitute)
    # This regression exercises the database guard in isolation. Separate
    # connected tests exercise the earlier deterministic replay boundary.
    monkeypatch.setattr(empirical, "replay_empirical_open", lambda *a, **kw: None)
    worker = ProtectedSyntheticEmpiricalAdmission(config, broker)
    with pytest.raises(AcquisitionRefused, match="admission unavailable"):
        worker._admit(opening.id, peer)
    with owner.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM public.execution_claims")) == 0
    assert all("/positions/otc" not in call["url"] for call in broker.calls)


def test_connected_scope_and_expired_approval_refusals(prepared, peer, monkeypatch):
    _, _, config, opening, scope, issuer = prepared
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    with issuer.begin() as db:
        approval = present_empirical_open(db, scope, opening.id, "fixture-operator")
        issue_empirical_open(db, approval, approval.started_at + timedelta(seconds=1))
    changed = replace(config, account_id="another-account")
    with pytest.raises(AcquisitionRefused, match="approval unavailable"):
        ProtectedSyntheticEmpiricalAdmission(changed, broker)._admit(opening.id, peer)
    time.sleep(1.05)
    with pytest.raises(AcquisitionRefused, match="approval unavailable"):
        ProtectedSyntheticEmpiricalAdmission(config, broker)._admit(opening.id, peer)
    assert broker.calls == []


def test_gate_change_during_empirical_acquisition(prepared, peer, monkeypatch):
    owner, _, config, opening, scope, _ = prepared
    issue(prepared)
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)

    class Worker(ProtectedSyntheticEmpiricalAdmission):
        def _commit(self, *args):
            GateJournal(owner).restrict(
                uuid4(),
                scope,
                expected_revision=0,
                actor="fixture-operator",
                decided_at=datetime.now(UTC),
            )
            return super()._commit(*args)

    with pytest.raises(AcquisitionRefused, match="admission unavailable"):
        Worker(config, broker)._admit(opening.id, peer)
    with owner.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM public.execution_claims")) == 0
    assert all("/positions/otc" not in call["url"] for call in broker.calls)


@pytest.mark.parametrize("connected", [False, True])
def test_competing_empirical_workers_create_one_claim(
    prepared, peer, monkeypatch, connected
):
    owner, _, config, opening, _, _ = prepared
    issue(prepared)
    other_directory = config.state_directory / "competitor"
    other_directory.mkdir(mode=0o700)
    configurations = (config, replace(config, state_directory=other_directory))
    brokers = [
        transport(monkeypatch, market=native_v2_payload(), funds=2000)
        for _ in configurations
    ]
    ready = Barrier(2)
    fixture = SyntheticOpenFixture("lost_response", [])
    base = (
        ProtectedSyntheticEmpiricalDispatch
        if connected
        else ProtectedSyntheticEmpiricalAdmission
    )
    if connected:
        for broker in brokers:
            broker.responses = chain(
                broker.responses, [Stream({**SESSION_INFO, "dealingEnabled": True})]
            )

    class Worker(base):
        def _commit(self, *args):
            ready.wait(timeout=3)
            return super()._commit(*args)

    def try_admission(worker):
        try:
            worker._admit(opening.id, peer)
        except AcquisitionRefused:
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(
                try_admission,
                [
                    Worker(settings, source, *((fixture,) if connected else ()))
                    for settings, source in zip(configurations, brokers, strict=True)
                ],
            )
        )
    assert sorted(results) == [False, True]
    assert len(fixture.calls) == int(connected)
    with owner.connect() as db:
        for table in (
            "mrml_authority.native_recovery_holds",
            "mrml_authority.empirical_open_decisions",
            "public.execution_claims",
        ):
            assert db.scalar(text(f"SELECT count(*) FROM {table}")) == 1
    assert all(
        "/positions/otc" not in call["url"]
        for source in brokers
        for call in source.calls
    )


def test_empirical_deadline_rechecked_at_commit(prepared, peer, monkeypatch):
    owner, _, config, opening, _, _ = prepared
    issue(prepared)
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)

    class Worker(ProtectedSyntheticEmpiricalAdmission):
        @staticmethod
        def _acknowledge(db):
            # Delay after the worker's final check, before PostgreSQL sees COMMIT.
            db.execute("SELECT pg_sleep(5.1)")
            ProtectedSyntheticEmpiricalAdmission._acknowledge(db)

    # Allow the injected sleep to complete. The deferred trigger must refuse it.
    class DelayedWorker(Worker):
        def _connect(self):
            db = super()._connect()
            db.execute("SET statement_timeout = '7s'")
            return db

    with pytest.raises(AcquisitionRefused, match="commit refused"):
        DelayedWorker(config, broker)._admit(opening.id, peer)
    with owner.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM public.execution_claims")) == 0
    assert all("/positions/otc" not in call["url"] for call in broker.calls)


def test_expiry_while_waiting_for_empirical_account_lock(prepared, peer, monkeypatch):
    owner, _, config, opening, scope, issuer = prepared
    with issuer.begin() as db:
        approval = present_empirical_open(db, scope, opening.id, "fixture-operator")
        issue_empirical_open(db, approval, approval.started_at + timedelta(seconds=2))
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    locked = Event()

    def hold_account():
        with owner.begin() as db:
            db.execute(
                text("SELECT id FROM public.execution_accounts FOR UPDATE")
            ).one()
            locked.set()
            db.execute(text("SELECT pg_sleep(2.1)"))

    class Worker(ProtectedSyntheticEmpiricalAdmission):
        def _commit(self, *args):
            with ThreadPoolExecutor(max_workers=1) as pool:
                blocker = pool.submit(hold_account)
                assert locked.wait(timeout=2)
                try:
                    return super()._commit(*args)
                finally:
                    blocker.result()

    with pytest.raises(AcquisitionRefused, match="admission unavailable"):
        Worker(config, broker)._admit(opening.id, peer)
    with owner.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM public.execution_claims")) == 0
    assert len(broker.calls) == 8
    assert all("/positions/otc" not in call["url"] for call in broker.calls)


def test_consumed_open_has_no_replacement_approval(prepared, peer, monkeypatch):
    owner, _, config, opening, scope, issuer = prepared
    approval = issue(prepared, valid_for=2)
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    ProtectedSyntheticEmpiricalAdmission(config, broker)._admit(opening.id, peer)
    with owner.connect() as db:
        db.execute(
            text("SELECT pg_sleep_until(:expiry)"),
            {"expiry": approval.started_at + timedelta(seconds=2)},
        )
    contender = commit(
        GateJournal(owner), replace(REQUEST_V2, request_reference="second-open")
    )
    with issuer.begin() as db:
        presentation = present_empirical_open(
            db, scope, contender.id, "fixture-operator"
        )
        with pytest.raises(DBAPIError):
            issue_empirical_open(
                db, presentation, presentation.started_at + timedelta(seconds=90)
            )
    assert all("/positions/otc" not in call["url"] for call in broker.calls)


@pytest.mark.parametrize("prepared", ["BUY", "SELL"], indirect=True)
def test_connected_open_dispatch(prepared, peer, monkeypatch):
    owner, _, config, opening, _, _ = prepared
    presentation = issue(prepared)
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    broker.responses = chain(
        broker.responses, [Stream({**SESSION_INFO, "dealingEnabled": True})]
    )
    mutation = SyntheticOpenFixture(
        _FixtureReply(200, b'{"dealReference":"empirical-open"}'), []
    )

    ProtectedSyntheticEmpiricalDispatch(config, broker, mutation)._admit(
        opening.id, peer
    )
    assert mutation.calls == [presentation.wire]
    assert len(broker.calls) == 9
    assert (config.state_directory / f"dispatch-{opening.id}.json").exists()
    with owner.connect() as db:
        row = db.execute(
            text("""
            SELECT a.wire_sha256, a.purpose, m.reserved_reads, o.outcome,
                o.acknowledgement
            FROM mrml_authority.dispatch_attempts a
            JOIN mrml_authority.dispatch_markers m ON m.attempt_id = a.id
            JOIN mrml_authority.empirical_dispatch_outcomes o ON o.attempt_id = a.id
            JOIN mrml_authority.empirical_open_decisions d
                ON d.id = a.empirical_decision_id AND d.original_xid = a.admission_xid
        """)
        ).one()
        assert tuple(row) == (
            presentation.wire.digest,
            "connected-synthetic",
            1,
            "acknowledged",
            "empirical-open",
        )
        assert (
            db.scalar(text("SELECT count(*) FROM public.broker_gate_transitions")) == 0
        )


@pytest.mark.parametrize("stage", ["fence", "marker"])
@pytest.mark.parametrize("committed", [True, False])
def test_empirical_dispatch_write_acknowledgement_loss(
    prepared, peer, monkeypatch, stage, committed
):
    owner, _, config, opening, _, _ = prepared
    issue(prepared)
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    fixture = SyntheticOpenFixture("lost_response", [])

    class Worker(ProtectedSyntheticEmpiricalDispatch):
        def _dispatch_commit(self, db, current):
            if current == stage:
                db.execute("COMMIT" if committed else "ROLLBACK")
                raise OSError("synthetic commit acknowledgement loss")
            super()._dispatch_commit(db, current)

    with pytest.raises(AdmissionRecoveryPending, match=stage):
        Worker(config, broker, fixture)._admit(opening.id, peer)
    with owner.connect() as db:
        scope = db.scalar(text("SELECT id FROM public.execution_accounts"))
        assert db.scalar(
            text("SELECT count(*) FROM mrml_authority.dispatch_attempts")
        ) == (1 if stage == "marker" or committed else 0)
        assert db.scalar(
            text("SELECT count(*) FROM mrml_authority.dispatch_markers")
        ) == (1 if stage == "marker" and committed else 0)
    assert (config.state_directory / f"dispatch-{opening.id}.json").exists()
    replacement = Worker(config, broker, fixture)
    assert replacement._inspect_admission(scope, peer) == "committed"
    with pytest.raises(AcquisitionWriteUnconfirmed):
        replacement._admit(opening.id, peer)
    alternate = config.state_directory / "alternate"
    alternate.mkdir(mode=0o700)
    with pytest.raises(AcquisitionRefused):
        Worker(replace(config, state_directory=alternate), broker, fixture)._admit(
            opening.id, peer
        )
    assert fixture.calls == []


@pytest.mark.parametrize(
    ("response", "outcome"),
    [
        ("refused", "refused"),
        ("timeout", "timeout"),
        ("lost_response", "lost_response"),
        (_FixtureReply(200, b"not-json"), "malformed"),
        (_FixtureReply(200, b'{"dealReference":"wrong"}'), "reference_mismatch"),
    ],
)
def test_empirical_dispatch_records_one_transport_outcome(
    prepared, peer, monkeypatch, response, outcome
):
    owner, _, config, opening, _, _ = prepared
    issue(prepared)
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    broker.responses = chain(
        broker.responses, [Stream({**SESSION_INFO, "dealingEnabled": True})]
    )
    fixture = SyntheticOpenFixture(response, [])
    worker = ProtectedSyntheticEmpiricalDispatch(config, broker, fixture)
    worker._admit(opening.id, peer)
    with pytest.raises(AcquisitionWriteUnconfirmed):
        worker._admit(opening.id, peer)
    assert len(fixture.calls) == 1
    with owner.connect() as db:
        assert (
            db.scalar(
                text("SELECT outcome FROM mrml_authority.empirical_dispatch_outcomes")
            )
            == outcome
        )


@pytest.mark.parametrize(
    ("path", "replacement"),
    [
        (("capture", "exposure", "account", "balances", "available"), "4000"),
        (("capture", "quote", "v4_quote", "price_ladder", 0, "bid"), "1"),
        (("capture", "observations", 2, "timing", "started_tick"), 1.0),
        (("eligibility", "required_sek"), "9"),
        (("eligibility", "monotonic_before"), "999999999"),
        (("eligibility", "refusals"), [["different", "risk"]]),
    ],
)
def test_empirical_replay_refuses_consistent_digests(
    prepared, peer, monkeypatch, path, replacement
):
    owner, _, config, opening, _, _ = prepared
    issue(prepared)
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    fixture = SyntheticOpenFixture("lost_response", [])
    encode = empirical._canonical

    def substitute(document):
        serialized = json.loads(encode(document))
        parent = serialized
        for key in path[:-1]:
            parent = parent[key]
        parent[path[-1]] = replacement
        return encode(serialized)

    monkeypatch.setattr(empirical, "_canonical", substitute)
    worker = ProtectedSyntheticEmpiricalDispatch(config, broker, fixture)
    with pytest.raises(AcquisitionRefused, match="replay refused"):
        worker._admit(opening.id, peer)
    assert fixture.calls == []
    with owner.connect() as db:
        assert (
            db.scalar(text("SELECT count(*) FROM mrml_authority.dispatch_attempts"))
            == 0
        )


@pytest.mark.parametrize(
    ("stage", "fences", "markers", "invocations"),
    [
        ("fence", 0, 0, 0),
        ("mark", 1, 0, 0),
        ("preflight", 1, 1, 0),
        ("outcome", 1, 1, 1),
    ],
)
def test_empirical_dispatch_worker_interruption(
    prepared, peer, monkeypatch, stage, fences, markers, invocations
):
    owner, _, config, opening, _, _ = prepared
    issue(prepared)
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    broker.responses = chain(
        broker.responses, [Stream({**SESSION_INFO, "dealingEnabled": True})]
    )
    fixture = SyntheticOpenFixture("lost_response", [])

    class Interrupted(ProtectedSyntheticEmpiricalDispatch):
        def _phase(self, db, binding, current, payload=None):
            if current == stage:
                raise RuntimeError("synthetic process interruption")
            return super()._phase(db, binding, current, payload)

    with pytest.raises(RuntimeError, match="process interruption"):
        Interrupted(config, broker, fixture)._admit(opening.id, peer)
    with owner.connect() as db:
        for table, count in (
            ("dispatch_attempts", fences),
            ("dispatch_markers", markers),
            ("empirical_dispatch_outcomes", 0),
        ):
            assert (
                db.scalar(text(f"SELECT count(*) FROM mrml_authority.{table}")) == count
            )
    with pytest.raises(AcquisitionWriteUnconfirmed):
        ProtectedSyntheticEmpiricalDispatch(config, broker, fixture)._admit(
            opening.id, peer
        )
    assert (config.state_directory / f"dispatch-{opening.id}.json").exists()
    assert len(fixture.calls) == invocations


@pytest.mark.parametrize(
    "invalid",
    [
        "decision",
        "admission_xid",
        "claim",
        "reservation",
        "attestation",
        "acquisition",
        "hold",
        "session",
        "scope",
        "principal",
        "approval",
        "policy",
        "fingerprint",
        "wire",
    ],
)
def test_dispatch_refuses_inexact_durable_chain(prepared, peer, monkeypatch, invalid):
    owner, _, config, opening, _, _ = prepared
    issue(prepared)
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    fixture = SyntheticOpenFixture("lost_response", [])

    class Substituted(ProtectedSyntheticEmpiricalDispatch):
        def _phase(self, db, binding, stage, payload=None):
            if stage == "verify":
                binding = binding | {
                    invalid: "0" if invalid == "admission_xid" else str(uuid4())
                }
            return super()._phase(db, binding, stage, payload)

    with pytest.raises(AcquisitionRefused):
        Substituted(config, broker, fixture)._admit(opening.id, peer)
    assert fixture.calls == []
    with owner.connect() as db:
        assert (
            db.scalar(text("SELECT count(*) FROM mrml_authority.dispatch_attempts"))
            == 0
        )


@pytest.mark.parametrize("shift", [-1.0, 0.2])
def test_dispatch_blocks_clock_regression_and_elapsed_disagreement(
    prepared, peer, monkeypatch, shift
):
    owner, _, config, opening, _, _ = prepared
    issue(prepared)
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    fixture = SyntheticOpenFixture("lost_response", [])
    monkeypatch.setattr(dispatch, "monotonic", lambda: time.monotonic() + shift)
    with pytest.raises(AcquisitionRefused, match="clock or deadline"):
        ProtectedSyntheticEmpiricalDispatch(config, broker, fixture)._admit(
            opening.id, peer
        )
    with owner.connect() as db:
        assert (
            db.scalar(text("SELECT count(*) FROM mrml_authority.dispatch_attempts"))
            == 0
        )
    assert fixture.calls == []


@pytest.mark.parametrize(
    "updates",
    [
        {"dealingEnabled": False},
        {"dealingEnabled": None},
        {"dealingEnabled": 1},
        {"dealingEnabled": "true"},
        {"accountId": "wrong"},
        {"clientId": "wrong"},
        {"currency": "USD"},
    ],
)
def test_dispatch_refuses_failed_same_session_preflight(
    prepared, peer, monkeypatch, updates
):
    owner, _, config, opening, _, _ = prepared
    issue(prepared)
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    broker.responses = chain(
        broker.responses, [Stream({**DOCUMENTED_SESSION, **updates})]
    )
    fixture = SyntheticOpenFixture("lost_response", [])
    with pytest.raises(AcquisitionRefused):
        ProtectedSyntheticEmpiricalDispatch(config, broker, fixture)._admit(
            opening.id, peer
        )
    assert fixture.calls == []
    with owner.connect() as db:
        assert (
            db.scalar(
                text("SELECT reserved_reads FROM mrml_authority.dispatch_markers")
            )
            == 1
        )
        assert (
            db.scalar(
                text("SELECT count(*) FROM mrml_authority.empirical_dispatch_outcomes")
            )
            == 0
        )


def test_dispatch_replays_the_readback_document(prepared, peer, monkeypatch):
    owner, _, config, opening, _, _ = prepared
    issue(prepared)
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    fixture = SyntheticOpenFixture("lost_response", [])

    class AlteredReadback(ProtectedSyntheticEmpiricalDispatch):
        def _phase(self, db, binding, stage, payload=None):
            value = super()._phase(db, binding, stage, payload)
            if stage != "verify":
                return value
            document = json.loads(value)
            document["eligibility"]["economics"]["native_reference"] = "1"
            altered = empirical._canonical(document)
            binding["admission_marker"]["sha256"] = empirical.digest(altered)
            return altered

    with pytest.raises(AcquisitionRefused, match="replay refused"):
        AlteredReadback(config, broker, fixture)._admit(opening.id, peer)
    with owner.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM public.execution_claims")) == 1
        assert (
            db.scalar(text("SELECT count(*) FROM mrml_authority.dispatch_attempts"))
            == 0
        )
    assert fixture.calls == []


def test_dispatch_refuses_exhausted_preflight_budget(prepared, peer, monkeypatch):
    owner, _, config, opening, _, _ = prepared
    issue(prepared)
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    fixture = SyntheticOpenFixture("lost_response", [])
    # Fault injection models a lifecycle with only seven read slots left.
    policy = dispatch.APPROVED
    monkeypatch.setattr(
        dispatch,
        "APPROVED",
        replace(policy, reconciliation=replace(policy.reconciliation, rolling_reads=7)),
    )
    with pytest.raises(AcquisitionRefused, match="read budget exhausted"):
        ProtectedSyntheticEmpiricalDispatch(config, broker, fixture)._admit(
            opening.id, peer
        )
    assert fixture.calls == []
    assert len(broker.calls) == 8
    with owner.connect() as db:
        assert (
            db.scalar(
                text(
                    "SELECT count(*) FROM mrml_authority.empirical_dispatch_preflights"
                )
            )
            == 0
        )


def test_dispatch_clock_preserves_cumulative_offset_envelope():
    origin = datetime(2026, 12, 9, tzinfo=UTC)
    clock = dispatch._Continuity(
        origin,
        100.0,
        origin + timedelta(seconds=3),
        Decimal("103"),
        ((origin - timedelta(milliseconds=60), 100.0),),
    )
    clock.observe(origin + timedelta(milliseconds=230), 100.2)
    # This point is only 10ms from the previous check and 40ms from the
    # evaluation anchor, but is exactly 100ms from the original low offset.
    with pytest.raises(AcquisitionRefused, match="clock or deadline"):
        clock.observe(origin + timedelta(milliseconds=440), 100.4)


@pytest.mark.parametrize(
    (
        "quantity",
        "controlled",
        "available_adjustment",
        "confirmation_quantity",
        "confirmation_stop",
        "outcome",
        "commit_mode",
        "transport_outcome",
        "rejected",
        "protection_case",
    ),
    [
        (
            "0.10",
            False,
            "0.00",
            "0.10",
            "10711",
            "expected",
            "finalized",
            "acknowledged",
            False,
            None,
        ),
        (
            "0.10",
            False,
            "0.00",
            "0.10",
            "10711",
            "expected",
            "journal-substitution",
            "acknowledged",
            False,
            None,
        ),
        (
            "0.10",
            False,
            "0.00",
            "0.10",
            "10711",
            "expected",
            "polling",
            "acknowledged",
            False,
            None,
        ),
        (
            "0.10",
            False,
            "0.00",
            "0.10",
            "10711",
            "expected",
            "source-reader",
            "acknowledged",
            False,
            None,
        ),
        (
            "0.10",
            False,
            "0.01",
            "0.10",
            "10711",
            "expected",
            "committed",
            "acknowledged",
            False,
            None,
        ),
        (
            "0.10",
            False,
            "0.00",
            "0.10",
            "10711",
            "expected",
            "aborted",
            "acknowledged",
            False,
            None,
        ),
        (
            "0.10",
            False,
            "0.00",
            "0.10",
            "10711",
            "expected",
            "interrupted",
            "acknowledged",
            False,
            None,
        ),
        (
            "0.10",
            False,
            "0.00",
            "0.10",
            "10711",
            "expected",
            "competing",
            "acknowledged",
            False,
            None,
        ),
        (
            "0.10",
            False,
            "0.02",
            "0.10",
            "10711",
            "abnormal",
            None,
            "acknowledged",
            False,
            None,
        ),
        (
            "0.05",
            False,
            "0.00",
            "0.05",
            "10711",
            "abnormal",
            None,
            "acknowledged",
            False,
            None,
        ),
        (
            "0.05",
            False,
            "0.00",
            "0.10",
            "10711",
            "abnormal",
            None,
            "acknowledged",
            False,
            None,
        ),
        (
            "0.10",
            True,
            "0.00",
            "0.10",
            "10711",
            "abnormal",
            None,
            "acknowledged",
            False,
            None,
        ),
        (
            "0.10",
            False,
            "0.00",
            "0.10",
            "10712",
            "abnormal",
            None,
            "acknowledged",
            False,
            None,
        ),
        (
            "0.10",
            False,
            "0.00",
            "0.10",
            "10711",
            "expected",
            "finalized-uncertain",
            "lost_response",
            False,
            None,
        ),
        (
            "0.10",
            False,
            "0.00",
            "0.10",
            "10711",
            "rejected",
            "finalized-rejected",
            "acknowledged",
            True,
            None,
        ),
        (
            "0.10",
            False,
            "0.00",
            "0.10",
            "10711",
            "abnormal",
            "finalized-abnormal",
            "acknowledged",
            False,
            "missing-position-stop",
        ),
        (
            "0.10",
            False,
            "0.00",
            "0.10",
            "10711",
            "abnormal",
            "missing-confirmation-stop",
            "acknowledged",
            False,
            "missing-confirmation-stop",
        ),
        (
            "0.10",
            False,
            "0.00",
            "0.10",
            "10711",
            "abnormal",
            "mismatched-stop",
            "acknowledged",
            False,
            "mismatched-stop",
        ),
        (
            "0.10",
            False,
            "0.00",
            "0.10",
            "10711",
            "abnormal",
            "absent-booked-terms",
            "acknowledged",
            False,
            "absent-booked-terms",
        ),
        (
            "0.10",
            False,
            "0.00",
            "0.10",
            "10711",
            "unresolved",
            "finalized-unresolved",
            "acknowledged",
            False,
            "malformed-stop-number",
        ),
        (
            "0.10",
            False,
            "0.00",
            "0.10",
            "10711",
            "unresolved",
            None,
            "acknowledged",
            False,
            "position-size-missing",
        ),
        (
            "0.10",
            False,
            "0.00",
            "0.10",
            "10711",
            "unresolved",
            None,
            "acknowledged",
            False,
            "position-size-number",
        ),
        *[
            (
                "0.10",
                False,
                "0.00",
                "0.10",
                "10711",
                "unresolved",
                None,
                "acknowledged",
                False,
                case,
            )
            for case in (
                "position-size-null",
                "position-size-malformed",
                "account-balance-number",
                "confirmation-reference-missing",
                "source-session-mismatch",
                "source-reference-mismatch",
            )
        ],
        (
            "0.10",
            False,
            "0.00",
            "0.10",
            "10711",
            "unresolved",
            None,
            "acknowledged",
            False,
            "positions-not-array",
        ),
        (
            "0.10",
            False,
            "0.00",
            "0.10",
            "10711",
            "unresolved",
            None,
            "acknowledged",
            False,
            "source-attempt-mismatch",
        ),
        (
            "0.10",
            False,
            "0.00",
            "0.10",
            "10711",
            "unresolved",
            None,
            "acknowledged",
            False,
            "confirmation-reference-mismatch",
        ),
        (
            "0.10",
            False,
            "0.00",
            "0.10",
            "10711",
            "unresolved",
            None,
            "acknowledged",
            False,
            "receipt-invalid-bracket",
        ),
        (
            "0.10",
            False,
            "0.00",
            "0.10",
            "10711",
            "unresolved",
            None,
            "acknowledged",
            False,
            "digest-mismatch",
        ),
        *[
            (
                "0.10",
                False,
                adjustment,
                "0.10",
                "10711",
                expected,
                None,
                "acknowledged",
                False,
                case,
            )
            for case, adjustment, expected in (
                ("financial-tolerance-positive", "0.01", "expected"),
                ("financial-tolerance-negative", "-0.01", "expected"),
                ("financial-tolerance-negative-outside", "-0.010001", "abnormal"),
            )
        ],
        (
            "0.10",
            False,
            "0.010001",
            "0.10",
            "10711",
            "abnormal",
            None,
            "acknowledged",
            False,
            "financial-tolerance-outside",
        ),
        *[
            (
                "0.10",
                False,
                "0.00",
                "0.10",
                "10711",
                expected,
                None,
                "acknowledged",
                False,
                case,
            )
            for case, expected in (
                ("deviation-positive-boundary", "expected"),
                ("deviation-positive-outside", "abnormal"),
                ("deviation-negative-boundary", "expected"),
                ("deviation-negative-outside", "abnormal"),
                ("margin-zero", "expected"),
                ("margin-500", "expected"),
                ("margin-below-zero", "abnormal"),
                ("margin-above-500", "abnormal"),
                ("additional-position", "abnormal"),
                ("additional-working-order", "abnormal"),
                ("scope-currency-eur", "unresolved"),
                ("account-currency-eur", "unresolved"),
                ("compound-abnormal", "abnormal"),
                ("receipt-id-reused", "unresolved"),
                ("receipt-unreserved", "unresolved"),
                ("receipt-bracket-outside", "unresolved"),
                ("receipt-missing-tick", "unresolved"),
                ("request-id-reused", "unresolved"),
                ("unrecorded-reservation", "unresolved"),
                ("recording-before-receipt", "unresolved"),
                ("receipt-invalid-timestamp", "unresolved"),
                ("financial-nan", "unresolved"),
                ("financial-infinity", "unresolved"),
            )
        ],
    ],
)
@pytest.mark.parametrize("prepared", ["BUY", "SELL"], indirect=True)
def test_empirical_postdispatch_reads_are_durable(
    prepared,
    peer,
    monkeypatch,
    quantity,
    controlled,
    available_adjustment,
    confirmation_quantity,
    confirmation_stop,
    outcome,
    commit_mode,
    transport_outcome,
    rejected,
    protection_case,
):
    owner, url, config, opening, _, _ = prepared
    side = json.loads(opening.canonical_request)["side"]
    confirmation_stop = str(
        Decimal("10911") + Decimal(confirmation_stop) - Decimal("10711")
        if side == "SELL"
        else Decimal(confirmation_stop)
    )
    principal = next(iter(config.operators.values()))
    presentation = issue(prepared, valid_for=20)
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    confirmation = (
        {
            "dealReference": "empirical-open",
            "dealStatus": "REJECTED",
            "reason": "MARKET_CLOSED",
        }
        if rejected
        else {
            "dealReference": "empirical-open",
            "dealStatus": "ACCEPTED",
            "status": "OPEN",
            "dealId": "booked-mini",
            "affectedDeals": [{"dealId": "booked-mini", "status": "OPENED"}],
            "epic": REQUEST_V2.instrument,
            "direction": side,
            "size": confirmation_quantity,
            "level": "10811",
            "stopLevel": confirmation_stop,
        }
    )
    if protection_case == "missing-confirmation-stop":
        confirmation.pop("stopLevel")
    position = {
        "market": {"epic": REQUEST_V2.instrument, "marketStatus": "TRADEABLE"},
        "position": {
            "dealId": "booked-mini",
            "dealReference": "empirical-open",
            "size": quantity,
            "direction": side,
            "level": "10811",
            "stopLevel": "10911" if side == "SELL" else "10711",
            "controlledRisk": controlled,
        },
    }
    if protection_case == "missing-position-stop":
        position["position"].pop("stopLevel")
    elif protection_case == "mismatched-stop":
        position["position"]["stopLevel"] = "10712" if side == "BUY" else "10912"
    margin_deposit = {
        "margin-zero": Decimal("0"),
        "margin-500": Decimal("500"),
        "margin-below-zero": Decimal("-0.01"),
        "margin-above-500": Decimal("500.0001"),
    }.get(protection_case, Decimal("125"))
    account = {
        "accountId": config.account_id,
        "currency": "SEK",
        "status": "ENABLED",
        "accountType": "CFD",
        "balance": {
            "balance": 2000,
            "available": str(
                Decimal("2000") - margin_deposit + Decimal(available_adjustment)
            ),
            "deposit": str(margin_deposit),
            "profitLoss": 0,
        },
    }
    read_responses = [
        {**SESSION_INFO, "dealingEnabled": True},
        confirmation,
        SESSION_INFO,
        {"accounts": [account]},
        {"positions": [] if rejected else [position]},
        {"workingOrders": []},
        SESSION_INFO,
    ]
    if commit_mode == "polling":
        read_responses[1:1] = [
            Stream({"errorCode": "error.confirms.deal-not-found"}, status=404),
            Stream({"errorCode": "error.confirms.deal-not-found"}, status=404),
        ]
    broker.responses = chain(
        broker.responses,
        (
            response if isinstance(response, Stream) else Stream(response)
            for response in read_responses
        ),
    )
    dispatch_reply = (
        _FixtureReply(200, b'{"dealReference":"empirical-open"}')
        if transport_outcome == "acknowledged"
        else transport_outcome
    )
    fixture = SyntheticOpenFixture(dispatch_reply, [])
    worker = ProtectedSyntheticEmpiricalOpenReads(config, broker, fixture)
    worker._admit(opening.id, peer)
    assert fixture.calls == [presentation.wire]
    assert len(broker.calls) == (17 if commit_mode == "polling" else 15)
    with owner.connect() as db:
        receipts = db.scalars(
            text("""
            SELECT kind FROM mrml_authority.empirical_reconciliation_reads
            ORDER BY reserved_at
        """)
        ).all()
        expected_receipts = [
            "confirmation",
            "session",
            "accounts",
            "positions",
            "working_orders",
            "session",
        ]
        if commit_mode == "polling":
            expected_receipts[1:1] = ["confirmation", "confirmation"]
        assert receipts == expected_receipts
        observations = db.scalars(
            text("""
            SELECT canonical::jsonb
            FROM mrml_authority.empirical_reconciliation_observations
            ORDER BY recorded_at
        """)
        ).all()
        terminal_confirmation = next(
            observation
            for observation in observations
            if observation["value"] is not None
        )
        inventory_observation = next(
            observation
            for observation in observations
            if isinstance(observation["value"], dict)
            and "positions" in observation["value"]
        )
        if commit_mode == "polling":
            assert [observation["value"] for observation in observations[:3]] == [
                None,
                None,
                terminal_confirmation["value"],
            ]
        if rejected:
            assert terminal_confirmation["value"]["deal_status"] == "REJECTED"
            assert inventory_observation["value"]["positions"] == []
        else:
            assert terminal_confirmation["value"]["deal_id"] == "booked-mini"
            assert (
                inventory_observation["value"]["positions"][0]["deal_id"]
                == "booked-mini"
            )
        attempt = db.scalar(text("SELECT id FROM mrml_authority.dispatch_attempts"))
    if protection_case in {
        "absent-booked-terms",
        "malformed-stop-number",
        "scope-currency-eur",
        "account-currency-eur",
        "additional-position",
        "additional-working-order",
        "compound-abnormal",
        "receipt-id-reused",
        "receipt-unreserved",
        "receipt-bracket-outside",
        "receipt-missing-tick",
        "request-id-reused",
        "unrecorded-reservation",
        "recording-before-receipt",
        "receipt-invalid-timestamp",
        "financial-nan",
        "financial-infinity",
        "position-size-missing",
        "position-size-null",
        "position-size-number",
        "position-size-malformed",
        "positions-not-array",
        "account-balance-number",
        "source-attempt-mismatch",
        "source-session-mismatch",
        "source-reference-mismatch",
        "confirmation-reference-mismatch",
        "confirmation-reference-missing",
        "receipt-invalid-bracket",
        "digest-mismatch",
    } or (protection_case is not None and protection_case.startswith("deviation-")):
        initial = HistoricalEmpiricalOpen(config).inspect(attempt, peer)
        reference_level = initial["attribution"].reference_level
        assert reference_level is not None
        requested_deviation = {
            "deviation-positive-boundary": Decimal("50"),
            "deviation-positive-outside": Decimal("50.0001"),
            "deviation-negative-boundary": Decimal("-50"),
            "deviation-negative-outside": Decimal("-50.0001"),
        }.get(protection_case)
        sign = Decimal(1 if side == "BUY" else -1)
        adjusted_level = (
            reference_level + requested_deviation / sign
            if requested_deviation is not None
            else reference_level + Decimal("51") / sign
        )
        rewrite_synthetic_reconciliation_source(
            owner,
            attempt,
            protection_case,
            adjusted_level,
        )
    with owner.begin() as db:
        db.execute(
            text("""
            UPDATE mrml_authority.mini_policy_approvals
            SET retired_at = clock_timestamp() WHERE policy_id = :policy
        """),
            {"policy": presentation.policy_id},
        )
    replay_inputs = {}
    replay = reconciliation._replay_attribution

    def capture_replay(snapshot, action, eligibility):
        replay_inputs.update(
            snapshot=deepcopy(snapshot), action=action, eligibility=eligibility
        )
        return replay(snapshot, action, eligibility)

    monkeypatch.setattr(reconciliation, "_replay_attribution", capture_replay)
    try:
        historical = HistoricalEmpiricalOpen(config).inspect(attempt, peer)
    except (AcquisitionRefused, InvalidOperation, ValueError):
        if protection_case not in {
            "malformed-stop-number",
            "scope-currency-eur",
            "account-currency-eur",
            "receipt-id-reused",
            "receipt-unreserved",
            "receipt-bracket-outside",
            "receipt-missing-tick",
            "request-id-reused",
            "unrecorded-reservation",
            "recording-before-receipt",
            "receipt-invalid-timestamp",
            "financial-nan",
            "financial-infinity",
            "position-size-missing",
            "position-size-null",
            "position-size-number",
            "position-size-malformed",
            "positions-not-array",
            "account-balance-number",
            "source-attempt-mismatch",
            "source-session-mismatch",
            "source-reference-mismatch",
            "confirmation-reference-mismatch",
            "confirmation-reference-missing",
            "receipt-invalid-bracket",
            "digest-mismatch",
        }:
            raise
        attributed = None
    else:
        assert historical["reference"] == "empirical-open"
        assert historical["exposure_pending"] is True
        attributed = historical["attribution"]
        assert attributed.outcome == outcome, attributed.findings
    sql_results = {}
    for timezone in ("UTC", "Europe/Stockholm"):
        with owner.connect() as db:
            db.exec_driver_sql(f"SET TIME ZONE '{timezone}'")
            db.exec_driver_sql("SET SESSION AUTHORIZATION mrml_reconciliation_service")
            sql_results[timezone] = json.loads(
                db.scalar(
                    text("""
                    SELECT mrml_acquisition_api.empirical_native_successor_predicate(
                        :attempt, :principal, :account
                    )::text
                """),
                    {
                        "attempt": attempt,
                        "principal": principal,
                        "account": config.account_id,
                    },
                ),
                parse_float=Decimal,
            )
            db.exec_driver_sql("RESET SESSION AUTHORIZATION")
    sql_attribution = sql_results["UTC"]
    assert sql_results["Europe/Stockholm"] == sql_attribution
    assert sql_attribution["outcome"] == outcome, sql_attribution
    assert isinstance(sql_attribution["findings"], list)
    assert all(isinstance(item, str) for item in sql_attribution["findings"])
    if protection_case == "receipt-invalid-timestamp":
        assert sql_attribution["findings"] == ["malformed_source"]
    if attributed is not None:
        if attributed.outcome != "unresolved":
            assert sql_attribution["findings"] == list(attributed.findings)
            assert sql_attribution.get("deal_id") == attributed.deal_id
            for field in (
                "quantity",
                "execution_level",
                "reference_level",
                "adverse_deviation",
                "account_margin_sek",
                "candidate_margin_sek",
                "stressed_margin_sek",
                "margin_difference_sek",
                "stressed_margin_difference_sek",
            ):
                expected = getattr(attributed, field)
                actual = sql_attribution.get(field)
                if expected is None:
                    assert actual is None, (field, actual)
                else:
                    actual_decimal = Decimal(str(actual))
                    tolerance = (
                        Decimal("1e-24") if "difference" in field else Decimal(0)
                    )
                    assert abs(actual_decimal - expected) <= tolerance, (
                        field,
                        actual,
                        expected,
                    )
        else:
            assert sql_attribution.get("deal_id") is None
            assert sql_attribution.get("quantity") is None
        if attributed.outcome != "unresolved" and rejected:
            assert (attributed.deal_id, attributed.quantity) == (None, None)
        elif attributed.outcome != "unresolved":
            assert (attributed.deal_id, attributed.quantity) == (
                "booked-mini",
                Decimal("0.05")
                if protection_case == "compound-abnormal"
                else Decimal(quantity),
            )
            expected_margin = (
                None
                if protection_case
                in {
                    "additional-position",
                    "additional-working-order",
                    "compound-abnormal",
                }
                else margin_deposit
            )
            assert attributed.account_margin_sek == expected_margin
            assert attributed.reference_level is not None
            assert attributed.adverse_deviation == (
                Decimal("1") if side == "BUY" else Decimal("-1")
            ) * (attributed.execution_level - attributed.reference_level)
    snapshot = replay_inputs["snapshot"]
    action, eligibility = replay_inputs["action"], replay_inputs["eligibility"]
    if commit_mode in {"polling", "source-reader"}:
        with pytest.raises(JournalStorageError):
            reconciliation.replay_empirical_gate_evidence(snapshot, GateJournal(owner))
        with owner.connect() as db:
            assert (
                db.scalar(text("SELECT count(*) FROM public.broker_observations")) == 0
            )
            assert (
                db.scalar(text("SELECT count(*) FROM public.broker_assessments")) == 0
            )
    if commit_mode == "source-reader":
        with owner.connect() as db:
            db.exec_driver_sql("SET SESSION AUTHORIZATION mrml_reconciliation_service")
            source = db.execute(
                text("""
                SELECT mrml_acquisition_api.read_empirical_reconciliation_source(
                    :attempt, :principal, :account
                )
            """),
                {
                    "attempt": attempt,
                    "principal": principal,
                    "account": config.account_id,
                },
            ).scalar_one()
            refused = db.execute(
                text("""
                SELECT mrml_acquisition_api.read_empirical_reconciliation_source(
                    :attempt, :principal, :account
                )
            """),
                {
                    "attempt": attempt,
                    "principal": principal,
                    "account": "unrelated-account",
                },
            ).scalar_one()
            db.exec_driver_sql("RESET SESSION AUTHORIZATION")
        assert source["attempt"] == str(attempt)
        assert source["principal"] == str(principal)
        assert source["scope"] == snapshot["scope"]
        assert source["document"] == snapshot["document"]
        assert source["digest"] == snapshot["digest"]
        assert (
            len(
                [
                    observation
                    for observation in source["observations"]
                    if observation["canonical"] is not None
                ]
            )
            == 2
        )
        assert refused is None
        terminal_model = reconciliation._decode(
            terminal_confirmation["value"], IGConfirmation
        )
        exposure_model = reconciliation._decode(
            inventory_observation["value"], IGNativeExposure
        )
        standalone = reconciliation.attribute_open(
            terminal_model,
            replace(
                exposure_model,
                account=replace(exposure_model.account, currency="EUR"),
            ),
            eligibility,
            snapshot["reference"],
            json.loads(action.canonical)["side"],
        )
        assert standalone.outcome == "abnormal"
        assert set(standalone.findings) == {
            "account_financial_consistency",
            "account_margin",
        }
        original_decode = reconciliation._decode
        for field in ("account_scope", "account"):
            with monkeypatch.context() as patch:

                def decode_non_sek(value, expected_type, *, field=field):
                    result = original_decode(value, expected_type)
                    if expected_type is not IGNativeExposure:
                        return result
                    if field == "account_scope":
                        return replace(
                            result,
                            account_scope=replace(result.account_scope, currency="EUR"),
                        )
                    return replace(
                        result,
                        account=replace(result.account, currency="EUR"),
                    )

                patch.setattr(reconciliation, "_decode", decode_non_sek)
                with pytest.raises(
                    AcquisitionRefused, match="inventory scope mismatch"
                ):
                    reconciliation._replay_attribution(snapshot, action, eligibility)
        return
    if commit_mode == "polling":
        return
    with owner.connect() as db:
        native_foundation = db.scalar(
            text("""
            SELECT version_num = '0033_empirical_native_successor'
            FROM public.alembic_version
        """)
        )
        atomic_finalizer = db.scalar(
            text("""
            SELECT version_num IN (
                '0034_empirical_open_atomic', '0035_empirical_full_close',
                '0036_empirical_close_terminal', '0037_empirical_actual_demo',
                '0038_empirical_unused_approval', '0039_empirical_pretransport',
                '0040_empirical_close_override'
            )
            FROM public.alembic_version
        """)
        )
    if atomic_finalizer:
        with owner.begin() as db:
            db.exec_driver_sql("ALTER ROLE mrml_reconciliation_service LOGIN")
            db.exec_driver_sql(
                f"GRANT CONNECT ON DATABASE {url.database} "
                "TO mrml_reconciliation_service"
            )
        service = create_engine(url.set(username="mrml_reconciliation_service"))
        protected = ProtectedOpenReconciliation(service, action.scope, config.operators)
        try:
            identity = {
                "attempt": attempt,
                "principal": principal,
                "account": config.account_id,
            }
            finalize = text("""
                SELECT mrml_acquisition_api.finalize_empirical_open(
                    :attempt, :principal, :account
                )
            """)
            if commit_mode == "finalized":
                with service.connect() as db:
                    assert db.scalar(text("SELECT session_user")) == (
                        "mrml_reconciliation_service"
                    )
                for incorrect in (
                    {"attempt": uuid4()},
                    {"principal": uuid4()},
                    {"account": "unrelated-account"},
                ):
                    with pytest.raises(DBAPIError, match="Exact empirical OPEN source"):
                        with service.begin() as db:
                            db.execute(finalize, identity | incorrect)
                for table in (
                    "public.broker_observations",
                    "public.broker_assessments",
                    "public.broker_gate_transitions",
                    "mrml_authority.empirical_reconciliation_observations",
                    "mrml_authority.empirical_native_projection_lineage",
                    "mrml_authority.empirical_native_reconciliation_lineage",
                    "mrml_authority.empirical_open_reconciliation_results",
                    "mrml_authority.native_recovery_events",
                ):
                    assert_denied(service, f"INSERT INTO {table} DEFAULT VALUES")
                assert_denied(service, "SET ROLE mrml_admission_owner")
                assert_denied(
                    service,
                    """
                    SELECT mrml_acquisition_api.record_empirical_open_reconciliation(
                        NULL::uuid, NULL::uuid, NULL::text, NULL::text, NULL::text,
                        NULL::uuid, NULL::integer, NULL::uuid, NULL::uuid, NULL::uuid,
                        NULL::uuid, NULL::uuid, NULL::timestamptz, NULL::timestamptz,
                        NULL::jsonb, NULL::jsonb
                    )
                    """,
                )
                for role in ("mrml_runtime", "mrml_issuer", "mrml_admission_service"):
                    caller = create_engine(url.set(username=role))
                    try:
                        with pytest.raises(DBAPIError) as error, caller.begin() as db:
                            assert db.scalar(text("SELECT session_user")) == role
                            db.execute(finalize, identity)
                        assert error.value.orig.sqlstate == "42501"
                    finally:
                        caller.dispose()
            if outcome == "unresolved":
                with service.begin() as db:
                    assert db.scalar(finalize, identity)["outcome"] == "unresolved"

            if commit_mode == "journal-substitution":
                journal = ObservationJournal(owner)
                unrelated_ack = Acknowledgement(
                    Provenance(
                        "ordinary-unrelated-ack",
                        action.scope,
                        datetime.now(UTC),
                        "attempt-response",
                    ),
                    "unrelated-reference",
                )
                with (
                    pytest.raises(DBAPIError, match="requires native lineage"),
                    journal._sessions.begin() as session,
                ):
                    journal.record_transaction(
                        uuid4(), opening.id, unrelated_ack, session=session
                    )
                # Seed a historical generic row to test the finalizer's own guard.
                with journal._transaction() as session:
                    session.execute(
                        text("SET LOCAL session_replication_role = replica")
                    )
                    journal.record_transaction(
                        uuid4(), opening.id, unrelated_ack, session=session
                    )
                with pytest.raises(
                    DBAPIError, match="Exact pending empirical OPEN hold"
                ):
                    with service.begin() as db:
                        db.execute(finalize, identity)
            finalizing_modes = {
                "finalized",
                "finalized-uncertain",
                "finalized-abnormal",
                "finalized-rejected",
                "finalized-unresolved",
                "committed",
                "aborted",
                "interrupted",
                "competing",
            }
            if commit_mode not in finalizing_modes:
                with owner.connect() as db:
                    assert (
                        db.scalar(
                            text("""
                        SELECT count(*) FROM
                            mrml_authority.empirical_open_reconciliation_results
                    """)
                        )
                        == 0
                    )
                    assert (
                        db.scalar(
                            text("SELECT count(*) FROM public.broker_gate_transitions")
                        )
                        == 0
                    )
                return

            if commit_mode in {"committed", "aborted"}:

                def identify_finalizer_write(
                    connection, cursor, statement, parameters, context, executemany
                ):
                    if "finalize_empirical_open" in statement:
                        connection.info["finalizer_write"] = True

                def lose_commit_acknowledgement(connection):
                    if not connection.info.pop("finalizer_write", False):
                        return
                    if commit_mode == "committed":
                        connection.connection.driver_connection.commit()
                    raise OperationalError(
                        None, None, OSError("synthetic reconciliation commit loss")
                    )

                event.listen(service, "before_cursor_execute", identify_finalizer_write)
                event.listen(service, "commit", lose_commit_acknowledgement)

            if commit_mode == "interrupted":
                with owner.begin() as db:
                    db.exec_driver_sql("""
                        CREATE FUNCTION public.fail_empirical_open_finalize()
                        RETURNS trigger LANGUAGE plpgsql AS $$
                        BEGIN
                            RAISE EXCEPTION 'synthetic finalizer interruption';
                        END;
                        $$
                    """)
                    db.exec_driver_sql("""
                        CREATE TRIGGER fail_empirical_open_finalize
                        BEFORE INSERT ON
                            mrml_authority.empirical_open_reconciliation_results
                        FOR EACH ROW EXECUTE FUNCTION
                            public.fail_empirical_open_finalize()
                    """)

            try:
                if commit_mode == "competing":
                    both_callers = Barrier(2, timeout=5)

                    def rendezvous(worker):
                        both_callers.wait()
                        return worker.reconcile_empirical_open(attempt, peer)

                    competitors = [
                        protected,
                        ProtectedOpenReconciliation(
                            service, action.scope, config.operators
                        ),
                    ]
                    with ThreadPoolExecutor(max_workers=2) as pool:
                        actual = list(pool.map(rendezvous, competitors))
                    assert actual == ["expected", "expected"]
                elif commit_mode == "aborted":
                    with pytest.raises(
                        ReconciliationRefused, match="could not be verified"
                    ):
                        protected.reconcile_empirical_open(attempt, peer)
                elif commit_mode == "interrupted":
                    before = None
                    with owner.connect() as db:
                        before = (
                            db.scalar(
                                text("SELECT count(*) FROM public.broker_observations")
                            ),
                            db.scalar(
                                text("SELECT count(*) FROM public.broker_assessments")
                            ),
                        )
                    with pytest.raises(
                        ReconciliationRefused, match="could not be verified"
                    ):
                        protected.reconcile_empirical_open(attempt, peer)
                    with owner.connect() as db:
                        assert (
                            db.scalar(
                                text("SELECT count(*) FROM public.broker_observations")
                            ),
                            db.scalar(
                                text("SELECT count(*) FROM public.broker_assessments")
                            ),
                        ) == before
                elif commit_mode in {"finalized", "finalized-uncertain"}:
                    with service.begin() as db:
                        direct_result = db.scalar(finalize, identity)
                    assert direct_result["outcome"] == "expected"
                    assert direct_result["source_sha256"] == snapshot["digest"]
                else:
                    expected = {
                        "finalized-abnormal": "abnormal",
                        "finalized-rejected": "rejected",
                        "finalized-unresolved": "unresolved",
                        "committed": "expected",
                    }[commit_mode]
                    assert protected.reconcile_empirical_open(attempt, peer) == expected

                with owner.connect() as db:
                    stored = db.execute(
                        text("""
                        SELECT result.outcome, result.deal_id, result.quantity,
                            result.transition_id, result.assessment_id,
                            result.acknowledgement_id,
                            mrml_authority.native_hold_state(result.hold_id)
                                AS hold_state
                        FROM mrml_authority.empirical_open_reconciliation_results result
                        WHERE result.attempt_id = :attempt
                    """),
                        {"attempt": attempt},
                    ).one_or_none()
                    if outcome == "unresolved" or commit_mode in {
                        "aborted",
                        "interrupted",
                    }:
                        assert stored is None
                    else:
                        assert stored is not None
                        assert stored.outcome == outcome
                        assert stored.hold_state == (
                            "committed" if outcome == "expected" else "pending"
                        )
                        assert (stored.transition_id is not None) == (
                            outcome == "expected"
                        )
                        if outcome == "expected" and commit_mode not in {
                            "aborted",
                            "interrupted",
                        }:
                            assert stored.quantity == Decimal("0.10")
                            assert stored.assessment_id is not None
                            if transport_outcome != "acknowledged":
                                assert stored.acknowledgement_id is None
                    assert db.scalar(
                        text("SELECT count(*) FROM public.broker_gate_transitions")
                    ) == (
                        1
                        if outcome == "expected"
                        and commit_mode not in {"aborted", "interrupted"}
                        else 0
                    )
                    assert (
                        db.scalar(
                            text(
                                "SELECT count(*) FROM mrml_authority.dispatch_attempts"
                            )
                        )
                        == 1
                    )
                    accepted = outcome == "expected" and commit_mode not in {
                        "aborted",
                        "interrupted",
                    }
                    assert db.scalar(
                        text("""
                        SELECT count(*)
                        FROM mrml_authority.empirical_native_reconciliation_lineage
                    """)
                    ) == int(stored is not None)
                    assert db.scalar(
                        text("""
                        SELECT count(*)
                        FROM mrml_authority.empirical_native_projection_lineage
                    """)
                    ) == (
                        (5 if transport_outcome == "acknowledged" else 4)
                        if accepted
                        else 0
                    )
                    assert db.scalar(
                        text("""
                        SELECT count(*)
                        FROM mrml_authority.native_recovery_events
                        WHERE state = 'committed'
                    """)
                    ) == int(accepted)
                    assert (
                        db.scalar(
                            text("SELECT count(*) FROM public.broker_observations")
                        )
                        == (4 if transport_outcome == "acknowledged" else 3) * accepted
                    )
                    assert db.scalar(
                        text("SELECT count(*) FROM public.broker_assessments")
                    ) == int(accepted)
                    assert db.scalar(
                        text("SELECT mrml_authority.native_hold_state(:hold)"),
                        {"hold": snapshot["hold"]},
                    ) == ("committed" if accepted else "pending")
                assert fixture.calls == [presentation.wire]

                if outcome == "expected" and commit_mode not in {
                    "aborted",
                    "interrupted",
                }:
                    with service.begin() as db:
                        readback = db.scalar(
                            text("""
                            SELECT mrml_acquisition_api
                                .read_empirical_open_finalization(
                                    :attempt, :principal, :account
                                )
                        """),
                            {
                                "attempt": attempt,
                                "principal": principal,
                                "account": config.account_id,
                            },
                        )
                    assert Decimal(
                        str(readback["close_predecessor"]["quantity"])
                    ) == Decimal("0.10")
                    assert readback["close_predecessor"]["stop_status"] == "available"
                    runtime = create_engine(url.set(username="mrml_runtime"))
                    try:
                        with owner.connect() as db:
                            decided_at, recorded_at = db.execute(
                                text("""
                                SELECT decided_at, recorded_at
                                FROM public.broker_gate_transitions
                                WHERE id = :transition
                            """),
                                {"transition": readback["transition_id"]},
                            ).one()
                        replayed = GateJournal(runtime).recover_gate(
                            action.scope, at=recorded_at
                        )
                        assert replayed.outstanding_claims == (), (
                            replayed.blockers,
                            decided_at,
                            recorded_at,
                        )
                        assert len(replayed.attributable_positions) == 1
                        assert (
                            replayed.attributable_positions[0].deal_id == "booked-mini"
                        )
                    finally:
                        runtime.dispose()
                    assert (
                        protected.reconcile_empirical_open(attempt, peer) == "expected"
                    )
                    with owner.connect() as db:
                        assert (
                            db.scalar(
                                text("""
                            SELECT count(*) FROM
                                mrml_authority.empirical_open_reconciliation_results
                        """)
                            )
                            == 1
                        )
            finally:
                if commit_mode == "interrupted":
                    with owner.begin() as db:
                        db.exec_driver_sql("""
                            DROP TRIGGER fail_empirical_open_finalize
                            ON mrml_authority.empirical_open_reconciliation_results
                        """)
                        db.exec_driver_sql("""
                            DROP FUNCTION public.fail_empirical_open_finalize()
                        """)
                if commit_mode in {"committed", "aborted"}:
                    event.remove(service, "commit", lose_commit_acknowledgement)
                    event.remove(
                        service,
                        "before_cursor_execute",
                        identify_finalizer_write,
                    )
        finally:
            service.dispose()
            with owner.begin() as db:
                db.exec_driver_sql("ALTER ROLE mrml_reconciliation_service NOLOGIN")
                db.exec_driver_sql(
                    f"REVOKE CONNECT ON DATABASE {url.database} "
                    "FROM mrml_reconciliation_service"
                )
        return
    if native_foundation:
        service = create_engine(config.database_dsn)
        try:
            assert_denied(
                service,
                """
                SELECT mrml_acquisition_api.record_empirical_open_reconciliation(
                    NULL::uuid, NULL::uuid, NULL::text, NULL::text, NULL::text,
                    NULL::uuid, NULL::integer, NULL::uuid, NULL::uuid, NULL::uuid,
                    NULL::uuid, NULL::uuid, NULL::timestamptz, NULL::timestamptz,
                    NULL::jsonb, NULL::jsonb
                )
                """,
            )
            assert_denied(
                service,
                """
                SELECT mrml_acquisition_api.record_empirical_open_attribution(
                    NULL::uuid, NULL::uuid, NULL::text, NULL::text, NULL::text
                )
                """,
            )
        finally:
            service.dispose()
        with owner.connect() as db:
            status = db.execute(
                text("""
                SELECT mrml_authority.native_hold_state(d.hold_id),
                    (SELECT count(*) FROM
                        mrml_authority.empirical_open_reconciliation_results r
                     WHERE r.attempt_id = a.id),
                    (SELECT count(*) FROM
                        mrml_authority.empirical_native_reconciliation_lineage l
                     WHERE l.attempt_id = a.id),
                    (SELECT count(*) FROM public.broker_gate_transitions t
                     WHERE t.claim_id = a.claim_id
                        AND t.reason = 'OPENING_RESOLVED')
                FROM mrml_authority.dispatch_attempts a
                JOIN mrml_authority.empirical_open_decisions d
                    ON d.id = a.empirical_decision_id
                WHERE a.id = :attempt
            """),
                {"attempt": attempt},
            ).one()
        assert tuple(status) == ("pending", 0, 0, 0)
        return
    if outcome in {"expected", "abnormal", "rejected"}:
        with owner.connect() as db:
            expiry = db.scalar(
                text("""
            SELECT d.expires_at
            FROM mrml_authority.empirical_open_decisions d
            JOIN mrml_authority.dispatch_attempts a
                ON a.empirical_decision_id = d.id
            WHERE a.id = :attempt
        """),
                {"attempt": attempt},
            )
        time.sleep(max(0, (expiry - datetime.now(UTC)).total_seconds() + 0.05))
        assert datetime.now(UTC) >= expiry
        service = create_engine(config.database_dsn)
        protected = ProtectedOpenReconciliation(service, action.scope, config.operators)
        with pytest.raises(
            ReconciliationRefused, match="Exact empirical OPEN evidence unavailable"
        ):
            ProtectedOpenReconciliation(
                owner, action.scope, config.operators
            ).reconcile_empirical_open(attempt, peer)
        assert_denied(
            service,
            "INSERT INTO mrml_authority.empirical_open_reconciliation_results "
            "DEFAULT VALUES",
        )
        attribution_document = json.dumps(
            asdict(attributed),
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
        if outcome == "expected":
            with pytest.raises(DBAPIError):
                with service.begin() as db:
                    db.execute(
                        text("""
                        SELECT mrml_acquisition_api
                            .record_empirical_open_reconciliation(
                                :attempt, :principal, :account, :source,
                                :attribution, :transition, 1, :assessment, :ack,
                                :confirmation, :positions, :orders, :decided,
                                :recorded, CAST('[]' AS jsonb), CAST('[]' AS jsonb)
                            )
                    """),
                        {
                            "attempt": attempt,
                            "principal": principal,
                            "account": config.account_id,
                            "source": snapshot["digest"],
                            "attribution": attribution_document,
                            "transition": uuid4(),
                            "assessment": uuid4(),
                            "ack": uuid4(),
                            "confirmation": uuid4(),
                            "positions": uuid4(),
                            "orders": uuid4(),
                            "decided": datetime.now(UTC),
                            "recorded": datetime.now(UTC),
                        },
                    )
        elif outcome == "abnormal":
            substituted = asdict(attributed) | {"deal_id": "unrelated-deal"}
            with pytest.raises(DBAPIError):
                with service.begin() as db:
                    db.execute(
                        text("""
                        SELECT mrml_acquisition_api
                            .record_empirical_open_attribution(
                                :attempt, :principal, :account, :source,
                                :attribution
                            )
                    """),
                        {
                            "attempt": attempt,
                            "principal": principal,
                            "account": config.account_id,
                            "source": snapshot["digest"],
                            "attribution": json.dumps(
                                substituted,
                                sort_keys=True,
                                separators=(",", ":"),
                                default=str,
                            ),
                        },
                    )
            for identity_override in (
                {"source": "0" * 64},
                {"principal": uuid4()},
                {"account": "wrong-account"},
            ):
                parameters = {
                    "attempt": attempt,
                    "principal": principal,
                    "account": config.account_id,
                    "source": snapshot["digest"],
                    "attribution": attribution_document,
                } | identity_override
                with pytest.raises(DBAPIError):
                    with service.begin() as db:
                        db.execute(
                            text("""
                            SELECT mrml_acquisition_api
                                .record_empirical_open_attribution(
                                    :attempt, :principal, :account, :source,
                                    :attribution
                                )
                        """),
                            parameters,
                        )
        if commit_mode in {"committed", "aborted"}:

            def identify_reconciliation_write(
                connection, cursor, statement, parameters, context, executemany
            ):
                if "record_empirical_open_reconciliation" in statement:
                    connection.info["reconciliation_write"] = True

            def lose_commit_acknowledgement(connection):
                if not connection.info.pop("reconciliation_write", False):
                    return
                if commit_mode == "committed":
                    connection.connection.driver_connection.commit()
                raise OperationalError(
                    None, None, OSError("synthetic reconciliation commit loss")
                )

            event.listen(
                service, "before_cursor_execute", identify_reconciliation_write
            )
            event.listen(service, "commit", lose_commit_acknowledgement)
        interrupted_counts = None
        try:
            if commit_mode == "interrupted":
                with owner.connect() as db:
                    before_counts = (
                        db.scalar(
                            text("SELECT count(*) FROM public.broker_observations")
                        ),
                        db.scalar(
                            text("SELECT count(*) FROM public.broker_assessments")
                        ),
                    )
                original_reconcile = protected._reconcile_empirical_open_replayed

                def interrupt_before_result(*args, **kwargs):
                    raise ReconciliationRefused("synthetic interruption")

                protected._reconcile_empirical_open_replayed = interrupt_before_result
                with pytest.raises(
                    ReconciliationRefused, match="synthetic interruption"
                ):
                    protected.reconcile_empirical_open(attempt, peer)
                protected._reconcile_empirical_open_replayed = original_reconcile
                with owner.connect() as db:
                    interrupted_counts = (
                        db.scalar(
                            text("SELECT count(*) FROM public.broker_observations")
                        ),
                        db.scalar(
                            text("SELECT count(*) FROM public.broker_assessments")
                        ),
                    )
                assert interrupted_counts[0] > before_counts[0]
                assert interrupted_counts[1] == before_counts[1] + 1
            if commit_mode == "competing":
                readback_barrier = Barrier(2)
                peers = [
                    protected,
                    ProtectedOpenReconciliation(
                        service, action.scope, config.operators
                    ),
                ]
                for worker in peers:
                    original_readback = worker._read_empirical_reconciliation

                    def synchronized_readback(*args, _read=original_readback):
                        result = _read(*args)
                        if result is None:
                            readback_barrier.wait(timeout=10)
                        return result

                    worker._read_empirical_reconciliation = synchronized_readback
                with ThreadPoolExecutor(max_workers=2) as pool:
                    results = list(
                        pool.map(
                            lambda worker: worker.reconcile_empirical_open(
                                attempt, peer
                            ),
                            peers,
                        )
                    )
                assert results == ["expected", "expected"]
            elif commit_mode == "aborted":
                with pytest.raises(
                    ReconciliationRefused, match="could not be verified"
                ):
                    protected.reconcile_empirical_open(attempt, peer)
            else:
                assert protected.reconcile_empirical_open(attempt, peer) == outcome
            if interrupted_counts is not None:
                with owner.connect() as db:
                    assert (
                        db.scalar(
                            text("SELECT count(*) FROM public.broker_observations")
                        ),
                        db.scalar(
                            text("SELECT count(*) FROM public.broker_assessments")
                        ),
                    ) == interrupted_counts
            with owner.connect() as db:
                if commit_mode == "aborted":
                    assert (
                        db.scalar(
                            text("""
                        SELECT count(*) FROM
                            mrml_authority.empirical_open_reconciliation_results
                    """)
                        )
                        == 0
                    )
                    assert (
                        db.scalar(
                            text("SELECT count(*) FROM public.broker_gate_transitions")
                        )
                        == 0
                    )
                    assert (
                        db.scalar(
                            text("""
                        SELECT mrml_authority.native_hold_state(d.hold_id)
                        FROM mrml_authority.empirical_open_decisions d
                        JOIN mrml_authority.dispatch_attempts a
                            ON a.empirical_decision_id = d.id
                        WHERE a.id = :attempt
                    """),
                            {"attempt": attempt},
                        )
                        == "pending"
                    )
                else:
                    result = db.execute(
                        text("""
                        SELECT r.outcome, r.deal_id, r.quantity, r.successor_revision,
                            r.transition_id, r.acknowledgement_id,
                            r.assessment_id,
                            mrml_authority.native_hold_state(r.hold_id) AS hold_state
                        FROM mrml_authority.empirical_open_reconciliation_results r
                        WHERE r.attempt_id = :attempt
                    """),
                        {"attempt": attempt},
                    ).one()
                    assert result.outcome == outcome
                    assert (result.transition_id is not None) == (outcome == "expected")
                    if outcome == "expected":
                        assert tuple(result)[:4] == (
                            "expected",
                            "booked-mini",
                            Decimal("0.10"),
                            1,
                        )
                    elif outcome == "abnormal":
                        assert tuple(result)[:3] == (
                            "abnormal",
                            "booked-mini",
                            Decimal(quantity),
                        )
                    else:
                        assert result.outcome == "rejected"
                        assert result.deal_id is None and result.quantity is None
                    assert result.hold_state == (
                        "committed" if outcome == "expected" else "pending"
                    )
                    if outcome == "expected" and transport_outcome != "acknowledged":
                        assert result.acknowledgement_id is None
                        assert (
                            db.scalar(
                                text("""
                                SELECT transaction_count
                                FROM public.broker_assessments
                                WHERE id = :assessment
                            """),
                                {"assessment": result.assessment_id},
                            )
                            == 1
                        )
                    assert db.scalar(
                        text("SELECT count(*) FROM public.broker_gate_transitions")
                    ) == (1 if outcome == "expected" else 0)
            if commit_mode != "aborted":
                with service.begin() as db:
                    assert (
                        db.scalar(
                            text("""
                            SELECT mrml_acquisition_api
                                .read_empirical_open_reconciliation(
                                    :attempt, :principal, :account
                                )
                        """),
                            {
                                "attempt": attempt,
                                "principal": uuid4(),
                                "account": config.account_id,
                            },
                        )
                        is None
                    )
                    assert (
                        db.scalar(
                            text("""
                            SELECT mrml_acquisition_api
                                .read_empirical_open_reconciliation(
                                    :attempt, :principal, :account
                                )
                        """),
                            {
                                "attempt": attempt,
                                "principal": principal,
                                "account": "wrong-account",
                            },
                        )
                        is None
                    )
                with pytest.raises(
                    ReconciliationRefused,
                    match="Independent protected empirical CLOSE acquisition required",
                ):
                    ProtectedOpenReconciliation(
                        owner, action.scope
                    ).evaluate_full_close(attempt, uuid4(), None)
            assert len(fixture.calls) == 1
        finally:
            service.dispose()
    for corrupt in (
        "missing",
        "duplicate",
        "extra_reservation",
        "scope",
        "kind",
        "request",
        "reused",
        "reused_receipt",
        "chronology",
    ):
        changed = deepcopy(snapshot)
        if corrupt == "missing":
            changed["observations"].pop()
        elif corrupt == "duplicate":
            changed["observations"][1]["id"] = changed["observations"][0]["id"]
        elif corrupt == "extra_reservation":
            changed["observations"].append(
                {
                    "id": str(uuid4()),
                    "scope": changed["scope"],
                    "attempt": changed["attempt"],
                    "kind": "confirmation",
                    "reserved_at": changed["anchor"],
                    "recorded_at": None,
                    "canonical": None,
                    "digest": None,
                }
            )
        elif corrupt == "scope":
            changed["observations"][0]["scope"] = str(uuid4())
        elif corrupt == "kind":
            changed["observations"][0]["kind"] = "positions"
        elif corrupt == "request":
            document = json.loads(changed["observations"][0]["canonical"])
            document["receipts"][0]["request_id"] = str(uuid4())
            raw = reconciliation.canonical(document)
            changed["observations"][0]["canonical"] = raw
            changed["observations"][0]["digest"] = reconciliation.digest(raw)
        elif corrupt == "reused":
            inventory_row = next(
                row
                for row in changed["observations"]
                if row["canonical"] is not None
                and len(json.loads(row["canonical"])["receipts"]) == 5
            )
            document = json.loads(inventory_row["canonical"])
            document["receipts"][0]["request_id"] = changed["observations"][0]["id"]
            raw = reconciliation.canonical(document)
            inventory_row["canonical"] = raw
            inventory_row["digest"] = reconciliation.digest(raw)
        elif corrupt == "reused_receipt":
            inventory_row = next(
                row
                for row in changed["observations"]
                if row["canonical"] is not None
                and len(json.loads(row["canonical"])["receipts"]) == 5
            )
            document = json.loads(inventory_row["canonical"])
            document["receipts"][1]["receipt_id"] = document["receipts"][0][
                "receipt_id"
            ]
            raw = reconciliation.canonical(document)
            inventory_row["canonical"] = raw
            inventory_row["digest"] = reconciliation.digest(raw)
        else:
            row = changed["observations"][0]
            document = json.loads(row["canonical"])
            row["reserved_at"] = (
                datetime.fromisoformat(document["receipts"][0]["timing"]["started_at"])
                + timedelta(seconds=1)
            ).isoformat()
        with pytest.raises(AcquisitionRefused, match="reservation|identity"):
            replay(changed, action, eligibility)
    replacement = ProtectedSyntheticEmpiricalOpenReads(config, broker, fixture)
    with pytest.raises(AcquisitionWriteUnconfirmed):
        replacement._admit(opening.id, peer)
    assert len(fixture.calls) == 1


def test_empirical_read_budget_survives_new_service_connections(
    prepared, peer, monkeypatch
):
    owner, _, config, opening, _, _ = prepared
    issue(prepared)
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    broker.responses = chain(
        broker.responses, [Stream({**SESSION_INFO, "dealingEnabled": True})]
    )
    fixture = SyntheticOpenFixture("lost_response", [])
    ProtectedSyntheticEmpiricalDispatch(config, broker, fixture)._admit(
        opening.id, peer
    )
    with owner.connect() as db:
        attempt = db.scalar(text("SELECT id FROM mrml_authority.dispatch_attempts"))
    principal = next(iter(config.operators.values()))
    reserve = (
        "SELECT mrml_acquisition_api.reserve_empirical_reconciliation_read"
        "(%s,%s,%s,%s,%s)"
    )

    def acquire(kind):
        with psycopg.connect(config.database_dsn, autocommit=True) as db:
            db.execute("SET synchronous_commit = on")
            db.execute(reserve, (attempt, principal, config.account_id, uuid4(), kind))

    acquire("confirmation")
    with pytest.raises(psycopg.Error, match="read budget refused"):
        acquire("confirmation")
    # Credits committed without an observed response still consume the shared
    # budget. Authentication is excluded, and the original eight GETs count.
    for _ in range(11):
        acquire("accounts")
    with pytest.raises(psycopg.Error, match="read budget refused"):
        acquire("accounts")
    with owner.connect() as db:
        assert (
            db.scalar(
                text("""
            SELECT count(*) FROM mrml_authority.empirical_reconciliation_reads
        """)
            )
            == 12
        )
    assert len(broker.calls) == 9
    assert len(fixture.calls) == 1


def test_empirical_inventory_read_duration_is_bounded(prepared, peer, monkeypatch):
    _, _, config, opening, _, _ = prepared
    issue(prepared)
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    confirmation = {
        "dealReference": "empirical-open",
        "dealStatus": "ACCEPTED",
        "status": "OPEN",
        "dealId": "booked-mini",
        "affectedDeals": [{"dealId": "booked-mini", "status": "OPENED"}],
        "epic": REQUEST_V2.instrument,
        "direction": "BUY",
        "size": "0.10",
        "level": "10811",
        "stopLevel": "10711",
    }
    account = {
        "accountId": config.account_id,
        "currency": "SEK",
        "status": "ENABLED",
        "accountType": "CFD",
        "balance": {
            "balance": 2000,
            "available": 1875,
            "deposit": 125,
            "profitLoss": 0,
        },
    }
    position = {
        "market": {"epic": REQUEST_V2.instrument, "marketStatus": "TRADEABLE"},
        "position": {
            "dealId": "booked-mini",
            "dealReference": "empirical-open",
            "size": "0.10",
            "direction": "BUY",
            "level": "10811",
            "stopLevel": "10711",
            "controlledRisk": False,
        },
    }
    broker.responses = chain(
        broker.responses,
        map(
            Stream,
            (
                {**SESSION_INFO, "dealingEnabled": True},
                confirmation,
                SESSION_INFO,
                {"accounts": [account]},
                {"positions": [position]},
                {"workingOrders": []},
                SESSION_INFO,
            ),
        ),
    )
    original = IGClient.get_native_exposure

    def overlong_inventory(self, *args, **kwargs):
        exposure = original(self, *args, **kwargs)
        transport = self._session
        last = transport.reads[-1]
        timing = replace(
            last.timing,
            received_tick=last.timing.started_tick + 2.0,
        )
        transport.reads[-1] = replace(last, timing=timing)
        return exposure

    monkeypatch.setattr(IGClient, "get_native_exposure", overlong_inventory)
    fixture = SyntheticOpenFixture(
        _FixtureReply(200, b'{"dealReference":"empirical-open"}'), []
    )
    with pytest.raises(AcquisitionRefused, match="request deadline"):
        ProtectedSyntheticEmpiricalOpenReads(config, broker, fixture)._admit(
            opening.id, peer
        )
    assert len(fixture.calls) == 1


def test_empirical_observation_commit_uncertainty_never_retries_open(
    prepared, peer, monkeypatch
):
    owner, _, config, opening, _, _ = prepared
    issue(prepared)
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    confirmation = {
        "dealReference": "empirical-open",
        "dealStatus": "ACCEPTED",
        "status": "OPEN",
        "dealId": "booked-mini",
        "affectedDeals": [{"dealId": "booked-mini", "status": "OPENED"}],
        "epic": REQUEST_V2.instrument,
        "direction": "BUY",
        "size": "0.10",
        "level": "10811",
        "stopLevel": "10711",
    }
    broker.responses = chain(
        broker.responses,
        map(
            Stream,
            (
                {**SESSION_INFO, "dealingEnabled": True},
                confirmation,
            ),
        ),
    )
    fixture = SyntheticOpenFixture(
        _FixtureReply(200, b'{"dealReference":"empirical-open"}'), []
    )

    class LostObservationAcknowledgement:
        def __init__(self, connection):
            self.connection = connection

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return self.connection.__exit__(*args)

        def __getattr__(self, name):
            return getattr(self.connection, name)

        def execute(self, query, params=None):
            result = self.connection.execute(query, params)
            if "record_empirical_reconciliation_observation" in query:
                raise psycopg.OperationalError("synthetic commit acknowledgement loss")
            return result

    class Worker(ProtectedSyntheticEmpiricalOpenReads):
        def _connect(self):
            return LostObservationAcknowledgement(super()._connect())

    with pytest.raises(AcquisitionRefused, match="read persistence refused"):
        Worker(config, broker, fixture)._admit(opening.id, peer)
    with owner.connect() as db:
        assert (
            db.scalar(
                text(
                    "SELECT count(*) FROM mrml_authority.empirical_reconciliation_reads"
                )
            )
            == 1
        )
        assert (
            db.scalar(
                text(
                    "SELECT count(*) FROM "
                    "mrml_authority.empirical_reconciliation_observations"
                )
            )
            == 1
        )
        attempt = db.scalar(text("SELECT id FROM mrml_authority.dispatch_attempts"))
    historical = HistoricalEmpiricalOpen(config).inspect(attempt, peer)
    assert historical["attribution"].outcome == "unresolved"
    with pytest.raises(AcquisitionWriteUnconfirmed):
        ProtectedSyntheticEmpiricalOpenReads(config, broker, fixture)._admit(
            opening.id, peer
        )
    assert len(fixture.calls) == 1


@pytest.fixture
def close_request(prepared):
    _, _, _, opening, _, _ = prepared
    side = json.loads(opening.canonical_request)["side"]
    return ApprovedRequest(
        operation="CLOSE",
        instrument=REQUEST_V2.instrument,
        side="SELL" if side == "BUY" else "BUY",
        quantity=Decimal("0.10"),
        order_type="MARKET",
        expiry="-",
        target_deal_id="BOOKEDMINI",
    )


DOCUMENTED_SESSION = {
    **SESSION_INFO,
    "lightstreamerEndpoint": "https://stream.invalid",
    "locale": "en_GB",
    "timezoneOffset": 0,
}


def _actual_http_worker(monkeypatch, config, broker, fixture, approved):
    # Keep the actual URL construction, transfer limits, callbacks and strict
    # native decoding. Replace only libcurl's network handle.
    class Handle:
        def __enter__(self):
            self.options = {}
            return self

        def __exit__(self, *_):
            pass

        def setopt(self, key, value):
            self.options[key] = value

        def getinfo(self, key):
            assert key == pycurl.RESPONSE_CODE
            return self.status

        def perform(self):
            opts = self.options
            url, method = opts[pycurl.URL], opts[pycurl.CUSTOMREQUEST]
            headers = dict(
                item.split(": ", 1)
                for item in opts[pycurl.HTTPHEADER]
                if item != "Expect:"
            )
            assert opts[pycurl.FRESH_CONNECT] == opts[pycurl.FORBID_REUSE] == 1
            assert opts[pycurl.FOLLOWLOCATION] == 0
            assert opts[pycurl.CONNECTTIMEOUT_MS] == opts[pycurl.TIMEOUT_MS] > 0
            assert opts[pycurl.XFERINFOFUNCTION](0, 0, 0, 0) == 0
            if url.endswith("/positions/otc"):
                assert (method, url, opts[pycurl.POSTFIELDS]) == (
                    approved.method,
                    approved.url,
                    approved.body,
                )
                assert headers == dict(approved.headers) | {
                    "X-IG-API-KEY": config.api_key,
                    "CST": broker.calls[-1]["headers"]["CST"],
                    "X-SECURITY-TOKEN": broker.calls[-1]["headers"]["X-SECURITY-TOKEN"],
                }
                reply = fixture._invoke(approved)
                if isinstance(reply, str):
                    raise pycurl.error(pycurl.E_OPERATION_TIMEDOUT, "fixture")
                self.status, body = reply.status, reply.body
            else:
                if method == "GET" and "/session" in url:
                    assert url.endswith("/session?fetchSessionTokens=false")
                    assert headers["VERSION"] == "1"
                    assert opts[pycurl.TIMEOUT_MS] <= 1500
                response = broker.request(method, url, headers=headers)
                self.status = response.status_code
                for name, value in response.headers.items():
                    opts[pycurl.HEADERFUNCTION](f"{name}: {value}\r\n".encode())
                body = response.payload
                if not isinstance(body, bytes):
                    body = json.dumps(body).encode()
            assert opts[pycurl.WRITEFUNCTION](body) == len(body)

    monkeypatch.setattr(pycurl, "Curl", Handle)
    return ProtectedActualDemoWorker(config)


def _enable_actual_fixture(owner, scope_id):
    with owner.begin() as db:
        db.execute(
            text("""
            INSERT INTO mrml_authority.empirical_actual_demo_enabled(scope_id)
            VALUES (:scope)
            """),
            {"scope": scope_id},
        )


def _demo_operator_services(prepared, monkeypatch, *, expect_historical_policy=False):
    from test_protected_service import metadata

    from mrml.data import protected_service_admin as admin
    from mrml.data._actual_demo_service import ActualDemoService
    from mrml.data._protected_service_config import SERVICE_ROLE, ServiceConfig

    owner, url, acquisition, _, _, _ = prepared
    with owner.begin() as db:
        scope_id = db.scalar(text("SELECT id FROM public.execution_accounts"))
        db.exec_driver_sql("ALTER ROLE mrml_issuer PASSWORD 'fixture-only-issuer'")
    config = metadata(
        acquisition.state_directory,
        account=acquisition.account_id,
        operators=dict(acquisition.operators),
        scope=scope_id,
        url=url,
    )
    password = "fixture-only-protected"
    with admin._admin(config, writable=True) as db:
        admin.change_login(db, config, SERVICE_ROLE, enabled=False)
        for role in (SERVICE_ROLE, admin.RECONCILIATION_ROLE):
            admin.stage_login(db, config, role, password)
            admin.change_login(db, config, role, enabled=True)
    with admin._admin(config) as db:
        checks = admin.database_checks(db, config, deployed=True)
        if expect_historical_policy:
            assert checks.pop("reviewed_empirical_policy") is False
        assert all(checks.values())

    def dsn(role):
        return url.set(
            drivername="postgresql", username=role, password=password
        ).render_as_string(False)

    monkeypatch.setattr(
        ServiceConfig,
        "acquisition",
        lambda *_: replace(acquisition, database_dsn=dsn(SERVICE_ROLE)),
    )
    monkeypatch.setattr(
        ServiceConfig, "reconciliation_dsn", lambda *_: dsn(admin.RECONCILIATION_ROLE)
    )
    dummy = acquisition.state_directory / "dummy-credentials"
    return (
        ActualDemoService(config, dummy, 0, reconciliation=False),
        ActualDemoService(config, dummy, 0, reconciliation=True),
        dsn(admin.RECONCILIATION_ROLE),
    )


def _operator_request(server, operation, **keys):
    from test_protected_service import listening

    from mrml.data.protected_service import client

    with listening(server) as path:
        return client(
            path, operation, **{key: str(value) for key, value in keys.items()}
        )


@pytest.fixture
def finalized_open(prepared, peer, monkeypatch, request):
    owner, url, config, opening, scope, issuer = prepared
    actual = getattr(request, "param", False)
    operator_workflow = actual == "operator"
    services = (
        _demo_operator_services(prepared, monkeypatch) if operator_workflow else None
    )
    side = json.loads(opening.canonical_request)["side"]
    stop = "10711" if side == "BUY" else "10911"
    position = {
        "market": {"epic": REQUEST_V2.instrument, "marketStatus": "TRADEABLE"},
        "position": {
            "dealId": "BOOKEDMINI",
            "dealReference": "empirical-open",
            "size": "0.10",
            "direction": side,
            "level": "10811",
            "stopLevel": stop,
            "controlledRisk": False,
        },
    }
    confirmation = {
        "dealReference": "empirical-open",
        "dealStatus": "ACCEPTED",
        "status": "OPEN",
        "dealId": "BOOKEDMINI",
        "affectedDeals": [{"dealId": "BOOKEDMINI", "status": "OPENED"}],
        "epic": REQUEST_V2.instrument,
        "direction": side,
        "size": "0.10",
        "level": "10811",
        "stopLevel": stop,
    }
    account = {
        "accountId": config.account_id,
        "currency": "SEK",
        "status": "ENABLED",
        "accountType": "CFD",
        "balance": {
            "balance": 2000,
            "available": 1875,
            "deposit": 125,
            "profitLoss": 0,
        },
    }
    if actual:
        with issuer.begin() as db:
            presentation = present_empirical_open(
                db, scope, opening.id, "fixture-operator", actual=True
            )
            issue_empirical_open(
                db, presentation, presentation.started_at + timedelta(seconds=90)
            )
        if not operator_workflow:
            _enable_actual_fixture(owner, presentation.scope_id)
    else:
        presentation = issue(prepared)
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    broker.responses = chain(
        broker.responses,
        map(
            Stream,
            (
                DOCUMENTED_SESSION,
                confirmation,
                SESSION_INFO,
                {"accounts": [account]},
                {"positions": [position]},
                {"workingOrders": []},
                SESSION_INFO,
            ),
        ),
    )
    fixture = SyntheticOpenFixture(
        _FixtureReply(200, b'{"dealReference":"empirical-open"}'), []
    )
    worker = (
        _actual_http_worker(monkeypatch, config, broker, fixture, presentation.wire)
        if actual
        else ProtectedSyntheticEmpiricalOpenReads(config, broker, fixture)
    )
    if services is not None:
        admission, reconciliation, reconciliation_dsn = services
        admission.worker = worker
        status = _operator_request(admission, "status")
        assert status["active"] is False and status["remaining_gets"] == 20
        assert (
            _operator_request(
                admission,
                "execute",
                intent=opening.id,
                authorization=presentation.authorization_id,
            )["status"]
            == "error"
        )
        assert not broker.calls
        _enable_actual_fixture(owner, presentation.scope_id)
        terms = _operator_request(admission, "terms", intent=opening.id)
        assert terms["action"] == "OPEN" and terms["side"] == "SELL"
        assert terms["wire"] == presentation.wire.digest
        assert (
            _operator_request(
                admission, "execute", intent=opening.id, authorization=uuid4()
            )["status"]
            == "error"
        )
        assert not broker.calls
        execution = _operator_request(
            admission,
            "execute",
            intent=opening.id,
            authorization=presentation.authorization_id,
        )
        assert execution["status"] == "ok", execution
        attempt = UUID(execution["attempt"])
        assert (
            _operator_request(reconciliation, "inspect", attempt=attempt)["final"]
            is None
        )
        assert (
            _operator_request(reconciliation, "inspect", attempt=uuid4())["status"]
            == "error"
        )
        with owner.begin() as db:
            db.execute(text("DELETE FROM mrml_authority.empirical_actual_demo_enabled"))
        assert (
            _operator_request(reconciliation, "reconcile", attempt=attempt)["final"]
            == "expected"
        )
        assert _operator_request(admission, "status")["active"] is False
        _enable_actual_fixture(owner, presentation.scope_id)
        service = create_engine(
            reconciliation_dsn.replace("postgresql://", "postgresql+psycopg://")
        )
    else:
        worker._admit(opening.id, peer)
        with owner.begin() as db:
            attempt = db.scalar(text("SELECT id FROM mrml_authority.dispatch_attempts"))
            db.exec_driver_sql("ALTER ROLE mrml_reconciliation_service LOGIN")
            db.exec_driver_sql(
                f"GRANT CONNECT ON DATABASE {url.database} "
                "TO mrml_reconciliation_service"
            )
        service = create_engine(url.set(username="mrml_reconciliation_service"))
        protected = ProtectedOpenReconciliation(service, scope, config.operators)
        assert protected.reconcile_empirical_open(attempt, peer) == "expected"
    assert fixture.calls == [presentation.wire]
    try:
        yield (
            (attempt, position, service, services)
            if services is not None
            else (attempt, position, service)
        )
    finally:
        service.dispose()


@pytest.mark.parametrize(
    ("prepared", "finalized_open", "actual"),
    [(("BUY", False), False, False), (("BUY", True), True, True)],
    indirect=["prepared", "finalized_open"],
    ids=["synthetic", "actual"],
)
def test_close_presentation_wire_parity(
    prepared, finalized_open, close_request, actual
):
    owner, _, _, _, scope, issuer = prepared
    assert finalized_open is not None
    closing = commit(GateJournal(owner), close_request)
    suffix = "_actual" if actual else ""
    with issuer.begin() as db:
        row = db.execute(
            text(f"""
                SELECT * FROM public.mrml_present_empirical_close{suffix}
                    (:intent, :account, :operator)
            """),
            {
                "intent": closing.id,
                "account": scope.account_id,
                "operator": "fixture-operator",
            },
        ).one()
        presentation = present_empirical_close(
            db, scope, closing.id, "fixture-operator", actual=actual
        )
    assert row.canonical == closing.canonical_request
    assert row.fingerprint == closing.fingerprint
    assert row.policy_digest == (SUCCESSOR_SHA256 if actual else SHA256)
    assert row.wire_digest == presentation.wire.digest
    assert presentation.wire.method == ("POST" if actual else "DELETE")


@pytest.mark.parametrize(
    ("prepared", "finalized_open", "actual", "target_successor"),
    [
        (("BUY", False), False, False, True),
        (("BUY", True), True, True, False),
        (("BUY", True), False, False, False),
    ],
    indirect=["prepared", "finalized_open"],
    ids=["synthetic", "actual", "successor-to-historical"],
)
def test_close_presentation_refuses_changed_policy(
    prepared, finalized_open, close_request, actual, target_successor
):
    owner, _, _, _, scope, issuer = prepared
    assert finalized_open is not None
    closing = commit(GateJournal(owner), close_request)
    with issuer.begin() as db:
        before = present_empirical_close(
            db, scope, closing.id, "fixture-operator", actual=actual
        )
    with owner.begin() as db:
        predecessor_before = db.scalar(
            text("SELECT mrml_authority.empirical_close_predecessor(:scope)"),
            {"scope": before.scope_id},
        )
        assert predecessor_before is not None
        db.execute(
            text("""
                UPDATE mrml_authority.mini_policy_approvals
                SET retired_at = clock_timestamp(), retired_by = current_user
                WHERE policy_id = :policy
            """),
            {"policy": before.policy_id},
        )
        successor = db.execute(
            text("""
                INSERT INTO mrml_authority.mini_policy_definitions
                    (scope_id, profile, encoding, assessment_contract, canonical)
                VALUES (:scope, :profile, :encoding, :evaluator, :canonical)
                RETURNING id, digest
            """),
            {
                "scope": before.scope_id,
                "profile": PROFILE,
                "encoding": ENCODING,
                "evaluator": EVALUATOR,
                "canonical": SUCCESSOR_CANONICAL if target_successor else CANONICAL,
            },
        ).one()
        assert successor.digest == (SUCCESSOR_SHA256 if target_successor else SHA256)
        db.execute(
            text("""
                INSERT INTO mrml_authority.mini_policy_approvals
                    (policy_id, scope_id, profile, digest)
                VALUES (:policy, :scope, :profile, :digest)
            """),
            {
                "policy": successor.id,
                "scope": before.scope_id,
                "profile": PROFILE,
                "digest": successor.digest,
            },
        )
        predecessor_after = db.scalar(
            text("SELECT mrml_authority.empirical_close_predecessor(:scope)"),
            {"scope": before.scope_id},
        )
        assert predecessor_after == predecessor_before
    with issuer.begin() as db, pytest.raises(ApprovalRefused):
        present_empirical_close(
            db, scope, closing.id, "fixture-operator", actual=actual
        )


@pytest.mark.parametrize("prepared", [("BUY", True)], indirect=True)
def test_successor_open_and_close_presentation(prepared, finalized_open, close_request):
    owner, _, _, _, scope, issuer = prepared
    assert finalized_open is not None
    closing = commit(GateJournal(owner), close_request)
    with issuer.begin() as db:
        row = db.execute(
            text("""
                SELECT * FROM public.mrml_present_empirical_close
                    (:intent, :account, :operator)
            """),
            {
                "intent": closing.id,
                "account": scope.account_id,
                "operator": "fixture-operator",
            },
        ).one()
        presentation = present_empirical_close(
            db, scope, closing.id, "fixture-operator"
        )
        with pytest.raises(ApprovalRefused):
            present_empirical_close(
                db,
                replace(scope, account_id="wrong-account"),
                closing.id,
                "fixture-operator",
            )
        with pytest.raises(ApprovalRefused):
            present_empirical_close(db, scope, closing.id, "wrong-operator")
    assert presentation.policy_digest == SUCCESSOR_SHA256
    assert row.wire_digest == presentation.wire.digest
    assert row.canonical == closing.canonical_request
    assert row.fingerprint == closing.fingerprint
    assert presentation.wire.method == "POST"
    assert presentation.wire.headers[-1] == ("_method", "DELETE")


@pytest.mark.parametrize("prepared", [("BUY", True)], indirect=True)
def test_successor_close_readback_refuses_corrupt_policy_binding(
    prepared, finalized_open, close_request
):
    owner, url, config, _, scope, issuer = prepared
    assert finalized_open is not None
    closing = commit(GateJournal(owner), close_request)
    with issuer.begin() as conn:
        presentation = present_empirical_close(
            conn, scope, closing.id, "fixture-operator"
        )
        issue_empirical_close(
            conn, presentation, presentation.started_at + timedelta(seconds=90)
        )
    principal = next(iter(config.operators.values()))
    read = text("""
        SELECT mrml_acquisition_api.read_empirical_close_predecessor(
            :intent, :principal)
    """)
    args = {"intent": closing.id, "principal": principal}
    service = create_engine(url.set(username="mrml_admission_service"))
    try:
        with service.connect() as conn:
            assert conn.scalar(read, args) is not None
        # Isolated corruption exercises refusal; rollback restores immutable evidence.
        with owner.connect() as conn, conn.begin() as transaction:
            conn.exec_driver_sql("SET LOCAL session_replication_role = replica")
            conn.execute(
                text("""
                    UPDATE mrml_authority.empirical_open_approvals
                    SET policy_digest = :digest WHERE authorization_id = :approval
                """),
                {"digest": SHA256, "approval": presentation.authorization_id},
            )
            conn.exec_driver_sql("SET LOCAL session_replication_role = origin")
            conn.exec_driver_sql(
                "SET LOCAL SESSION AUTHORIZATION mrml_admission_service"
            )
            assert conn.scalar(read, args) is None
            transaction.rollback()
        with service.connect() as conn:
            assert conn.scalar(read, args) is not None
    finally:
        service.dispose()


def test_close_presentation_requires_native_backed_acceptance(prepared, close_request):
    owner, _, _, opening, scope, issuer = prepared
    issue(prepared)
    closing = commit(GateJournal(owner), close_request)
    with issuer.begin() as db:
        with pytest.raises(ApprovalRefused):
            present_empirical_close(db, scope, closing.id, "fixture-operator")
        with pytest.raises(ApprovalRefused):
            present_empirical_close(db, scope, opening.id, "fixture-operator")


@pytest.mark.parametrize(
    "prepared",
    ["BUY", "SELL", ("BUY", True), ("SELL", True)],
    indirect=True,
    ids=["historical-buy", "historical-sell", "successor-buy", "successor-sell"],
)
def test_connected_protected_close(
    prepared, finalized_open, close_request, peer, monkeypatch
):
    owner, url, config, opening, scope, issuer = prepared
    open_attempt, position, readback = finalized_open
    closing = commit(GateJournal(owner), close_request)
    principal = next(iter(config.operators.values()))
    wrong_requests = (
        replace(close_request, side=position["position"]["direction"]),
        replace(close_request, quantity=Decimal("0.11")),
        replace(close_request, target_deal_id="WRONGDEAL"),
        replace(close_request, instrument="WRONGEPIC"),
    )
    for request in wrong_requests:
        wrong = commit(GateJournal(owner), request)
        with issuer.connect() as db, pytest.raises(ApprovalRefused):
            present_empirical_close(db, scope, wrong.id, "fixture-operator")
    with issuer.connect() as db, pytest.raises(ApprovalRefused):
        present_empirical_close(
            db,
            replace(scope, account_id="wrong-account"),
            closing.id,
            "fixture-operator",
        )
    alternative = commit(GateJournal(owner), close_request)
    with issuer.begin() as db:
        competing = present_empirical_close(
            db, scope, alternative.id, "fixture-operator"
        )
        approval = present_empirical_close(db, scope, closing.id, "fixture-operator")
        issue_empirical_close(db, approval, approval.started_at + timedelta(seconds=90))
    with issuer.begin() as db, pytest.raises(DBAPIError):
        issue_empirical_close(
            db, competing, competing.started_at + timedelta(seconds=90)
        )
    restricted = create_engine(url.set(username="mrml_admission_service"))
    try:
        assert_denied(
            restricted,
            "SELECT mrml_acquisition_api.finalize_empirical_open(NULL,NULL,NULL)",
        )
        assert_denied(
            restricted,
            "SELECT public.mrml_present_empirical_close(NULL,NULL,NULL)",
        )
    finally:
        restricted.dispose()
    broker = transport(
        monkeypatch,
        market=native_v2_payload(),
        funds=25,
        positions={"positions": [position]},
    )
    broker.responses = chain(
        broker.responses, [Stream({**SESSION_INFO, "dealingEnabled": True})]
    )
    expected_reference = "close-result" if close_request.side == "SELL" else None
    reply = (
        _FixtureReply(200, b'{"dealReference":"close-result"}')
        if expected_reference is not None
        else _FixtureReply(200, b'{"dealReference":"empirical-open"}')
    )
    fixture = SyntheticOpenFixture(reply, [])
    worker = ProtectedSyntheticEmpiricalDispatch(config, broker, fixture)
    marker = config.state_directory / "pending-acquisition.json"
    archived = config.state_directory / f"resolved-empirical-open-{opening.id}.json"
    ownership = config.state_directory / f"dispatch-{opening.id}.json"
    original_marker, original_ownership = marker.read_bytes(), ownership.read_bytes()
    tampered = json.loads(original_marker) | {"hold": str(uuid4())}
    marker.write_text(json.dumps(tampered))
    with pytest.raises(AdmissionRecoveryPending):
        worker._admit_close(closing.id, peer)
    assert not archived.exists()
    marker.write_bytes(original_marker)

    def interrupted_archive(_directory):
        raise OSError("interruption before archival fsync")

    with monkeypatch.context() as patch:
        patch.setattr(empirical, "sync_directory", interrupted_archive)
        with pytest.raises(AcquisitionRefused):
            worker._admit_close(closing.id, peer)
    assert marker.read_bytes() == archived.read_bytes() == original_marker
    with pytest.raises(AcquisitionWriteUnconfirmed):
        worker._admit(opening.id, peer)
    with pytest.raises(AcquisitionRefused):
        worker._admit_close(closing.id, peer)
    assert not broker.calls
    assert not fixture.calls
    assert archived.read_bytes() == original_marker
    with readback.connect() as db:
        assert (
            db.scalar(
                text("""
            SELECT mrml_acquisition_api.read_empirical_open_finalization(:a,:p,:account)
            ->>'outcome'
        """),
                {"a": open_attempt, "p": principal, "account": config.account_id},
            )
            == "expected"
        )
    # The complete OPEN used fourteen GETs. Age that fixed history out of the
    # frozen rolling window before acquiring the eight CLOSE reads.
    time.sleep(60)
    with pytest.raises(AcquisitionRefused):
        worker._admit(opening.id, peer)
    assert not broker.calls

    def close_broker(positions):
        result = transport(
            monkeypatch,
            market=native_v2_payload(),
            funds=25,
            positions={"positions": positions},
        )
        result.responses = chain(
            result.responses, [Stream({**SESSION_INFO, "dealingEnabled": True})]
        )
        return result

    if expected_reference is not None:
        incomplete = ProtectedSyntheticEmpiricalDispatch(
            config, close_broker([]), fixture
        )
        with pytest.raises(AcquisitionRefused, match="eligibility"):
            incomplete._admit_close(closing.id, peer)
        assert not fixture.calls
        assert not marker.exists()
        worker = ProtectedSyntheticEmpiricalDispatch(
            config, close_broker([position]), fixture
        )
        worker._admit_close(closing.id, peer)
    else:
        ready = Barrier(2, timeout=3)

        def admit(worker):
            ready.wait()
            try:
                worker._admit_close(closing.id, peer)
            except (AcquisitionRefused, AdmissionRecoveryPending):
                return False
            return True

        other_directory = config.state_directory / "competing"
        other_directory.mkdir(mode=0o700)
        misplaced = close_broker([position])
        with pytest.raises(AcquisitionRefused):
            ProtectedSyntheticEmpiricalDispatch(
                replace(config, state_directory=other_directory), misplaced, fixture
            )._admit_close(closing.id, peer)
        assert not misplaced.calls
        workers = tuple(
            ProtectedSyntheticEmpiricalOpenReads(
                config, close_broker([position]), fixture
            )
            for _ in range(2)
        )
        with ThreadPoolExecutor(max_workers=2) as executor:
            outcomes = list(executor.map(admit, workers))
        assert outcomes.count(True) == 1
        worker = workers[outcomes.index(True)]
    assert fixture.calls == [approval.wire]
    wire = fixture.calls[0]
    if approval.policy_digest == SUCCESSOR_SHA256:
        assert wire.method == "POST"
        assert wire.headers[-1] == ("_method", "DELETE")
    else:
        assert wire.method == "DELETE"
    assert wire.url.endswith("/positions/otc")
    assert dict(wire.headers)["VERSION"] == "1"
    assert wire.body == (
        b'{"dealId":"BOOKEDMINI","direction":"'
        + close_request.side.encode()
        + b'","orderType":"MARKET","timeInForce":"FILL_OR_KILL","size":0.10}'
    )
    assert wire.broker_reference is None
    assert archived.read_bytes() == original_marker
    assert ownership.read_bytes() == original_ownership
    with owner.connect() as db:
        close_attempt, revision, reference, hold = db.execute(
            text("""
            SELECT a.id, a.gate_revision, o.acknowledgement,
                mrml_authority.native_hold_state(a.admission_hold_id)
            FROM mrml_authority.dispatch_attempts a
            JOIN mrml_authority.empirical_dispatch_outcomes o ON o.attempt_id = a.id
            WHERE a.operation = 'CLOSE'
        """)
        ).one()
        assert (revision, reference, hold) == (1, expected_reference, "pending")
        assert db.scalar(text("SELECT count(*) FROM public.execution_claims")) == 2
    with readback.connect() as db:
        result = db.scalar(
            text("""
            SELECT mrml_acquisition_api.read_empirical_open_finalization(:a,:p,:account)
        """),
            {"a": open_attempt, "p": principal, "account": config.account_id},
        )
        assert result["hold_state"] == "committed"
        assert result["outcome"] == "expected"
    with worker._connect() as db:
        snapshot = db.execute(
            """
            SELECT mrml_acquisition_api.empirical_reconciliation_snapshot(%s,%s,%s)
        """,
            (close_attempt, principal, config.account_id),
        ).fetchone()[0]
        assert snapshot["reference"] == expected_reference
        assert snapshot["transport_outcome"] == (
            "acknowledged" if expected_reference else "reference_mismatch"
        )
        assert snapshot["operation"] == "CLOSE"
    with pytest.raises(AdmissionRecoveryPending):
        worker._admit_close(closing.id, peer)
    with pytest.raises((AcquisitionWriteUnconfirmed, AcquisitionRefused)):
        worker._admit(opening.id, peer)
    assert len(fixture.calls) == 1


def test_close_presentation_refuses_another_pending_hold(
    prepared, finalized_open, close_request
):
    owner, _, _, _, scope, issuer = prepared
    assert finalized_open is not None
    closing = commit(GateJournal(owner), close_request)
    with owner.begin() as db:
        db.execute(
            text("""
            INSERT INTO mrml_authority.native_recovery_holds
                (id, scope_id, service_name, original_xid, request_context)
            SELECT :id, scope_id, 'mrml_admission_service', pg_current_xact_id(),
                jsonb_build_object('version', 4)
            FROM mrml_authority.empirical_open_decisions WHERE operation = 'OPEN'
        """),
            {"id": uuid4()},
        )
    with issuer.connect() as db, pytest.raises(ApprovalRefused):
        present_empirical_close(db, scope, closing.id, "fixture-operator")


@pytest.mark.parametrize("native_db", ["0034_empirical_open_atomic"], indirect=True)
def test_close_upgrade_preserves_finalized_open(
    native_db, prepared, finalized_open, close_request
):
    owner, url, migration, _, _, _, config = native_db
    _, _, _, opening, scope, issuer = prepared
    open_attempt, _, readback = finalized_open
    principal = next(iter(config.operators.values()))
    args = {
        "attempt": open_attempt,
        "principal": principal,
        "account": config.account_id,
    }
    query = text("""
        SELECT mrml_acquisition_api.read_empirical_open_finalization(
            :attempt, :principal, :account
        )
    """)
    with readback.connect() as db:
        initial = db.scalar(query, args)
    command.upgrade(migration, "0035_empirical_full_close")
    with owner.begin() as db:
        db.exec_driver_sql("ALTER ROLE mrml_admission_service NOLOGIN")
        db.exec_driver_sql("ALTER ROLE mrml_reconciliation_service NOLOGIN")
        db.exec_driver_sql(
            f"REVOKE CONNECT ON DATABASE {url.database} FROM mrml_admission_service"
        )
    provision(owner)
    with owner.begin() as db:
        db.exec_driver_sql("ALTER ROLE mrml_reconciliation_service LOGIN")
        db.exec_driver_sql(
            f"GRANT CONNECT ON DATABASE {url.database} TO mrml_reconciliation_service"
        )
    with readback.connect() as db:
        assert db.scalar(query, args) == initial
    closing = commit(GateJournal(owner), close_request)
    with issuer.begin() as db:
        presentation = present_empirical_close(
            db, scope, closing.id, "fixture-operator"
        )
        assert presentation.wire.method == "DELETE"
    marker = config.state_directory / "pending-acquisition.json"
    assert json.loads(marker.read_bytes())["intent"] == str(opening.id)


@pytest.mark.parametrize(
    ("prepared", "finalized_open", "actual"),
    [
        pytest.param("BUY", False, False, id="BUY-synthetic"),
        pytest.param("SELL", False, False, id="SELL-synthetic"),
        pytest.param(("BUY", True), True, True, id="actual"),
        pytest.param(("SELL", True), "operator", "operator", id="actual-operator"),
        pytest.param(("BUY", True), False, False, id="successor-buy-synthetic"),
        pytest.param(("SELL", True), False, False, id="successor-sell-synthetic"),
        pytest.param(("BUY", True), True, True, id="successor-actual"),
    ],
    indirect=["prepared", "finalized_open"],
)
def test_connected_terminal_close(
    prepared, finalized_open, close_request, peer, monkeypatch, actual
):
    owner, url, config, opening, scope, issuer = prepared
    operator_workflow = actual == "operator"
    open_attempt, position, service = finalized_open[:3]
    if operator_workflow:
        expired = commit(GateJournal(owner), close_request)
        with issuer.begin() as conn:
            prior = present_empirical_close(
                conn, scope, expired.id, "fixture-operator", actual=True
            )
            issue_empirical_close(conn, prior, prior.started_at + timedelta(seconds=30))
        time.sleep(81)
    closing = commit(GateJournal(owner), close_request)
    principal = next(iter(config.operators.values()))
    with issuer.begin() as conn:
        with pytest.raises(ApprovalRefused):
            present_empirical_close(
                conn, scope, closing.id, "fixture-operator", actual=not actual
            )
        presentation = present_empirical_close(
            conn, scope, closing.id, "fixture-operator", actual=bool(actual)
        )
        if presentation.policy_digest == SUCCESSOR_SHA256:
            assert presentation.wire.operation == "CLOSE"
            assert presentation.wire.method == "POST"
            assert presentation.wire.headers[-2:] == (
                ("VERSION", "1"),
                ("_method", "DELETE"),
            )
            assert presentation.wire.body == (
                b'{"dealId":"BOOKEDMINI","direction":"'
                + close_request.side.encode()
                + b'","orderType":"MARKET","timeInForce":"FILL_OR_KILL",'
                + b'"size":0.10}'
            )
        issue_empirical_close(
            conn, presentation, presentation.started_at + timedelta(seconds=115)
        )
    # OPEN used 14 GETs. The successful CLOSE needs another 14 and must use fresh reads.
    if not operator_workflow:
        time.sleep(81 if actual else 60)
    broker = transport(
        monkeypatch,
        market=native_v2_payload(),
        funds=25,
        positions={"positions": [position]},
    )
    confirmation = {
        "dealReference": "close-result",
        "dealStatus": "ACCEPTED",
        "status": "CLOSED",
        "dealId": "BOOKEDMINI",
        "affectedDeals": [{"dealId": "BOOKEDMINI", "status": "FULLY_CLOSED"}],
        "epic": REQUEST_V2.instrument,
        "direction": close_request.side,
        "size": "0.10",
        "level": "10811",
        "reason": "SUCCESS",
    }
    flat_account = {
        "accountId": config.account_id,
        "currency": "SEK",
        "status": "ENABLED",
        "accountType": "CFD",
        "balance": {"balance": 2000, "available": 2000, "deposit": 0, "profitLoss": 0},
    }
    broker.responses = chain(
        broker.responses,
        map(
            Stream,
            (
                DOCUMENTED_SESSION,
                confirmation,
                SESSION_INFO,
                {"accounts": [flat_account]},
                {"positions": []},
                {"workingOrders": []},
                SESSION_INFO,
            ),
        ),
    )
    fixture = SyntheticOpenFixture(
        _FixtureReply(200, b'{"dealReference":"close-result"}'), []
    )
    worker = (
        _actual_http_worker(monkeypatch, config, broker, fixture, presentation.wire)
        if actual
        else ProtectedSyntheticEmpiricalOpenReads(config, broker, fixture)
    )
    if operator_workflow:
        admission, reconciliation, _ = finalized_open[3]
        admission.worker = worker
        assert _operator_request(admission, "status")["remaining_gets"] == 20
        terms = _operator_request(admission, "terms", intent=closing.id)
        assert terms["action"] == "CLOSE" and terms["side"] == "BUY"
        execution = _operator_request(
            admission,
            "execute",
            intent=closing.id,
            authorization=presentation.authorization_id,
        )
        assert execution["status"] == "ok", execution
        assert (
            _operator_request(
                reconciliation, "reconcile", attempt=execution["attempt"]
            )["final"]
            == "expected"
        )
        assert _operator_request(admission, "status")["slots"] == {
            "OPEN": True,
            "CLOSE": True,
        }
        from mrml.data import protected_service_admin as admin

        with admin._admin(admission.config) as db:
            assert all(
                admin.database_checks(db, admission.config, deployed=True).values()
            )
    else:
        worker._admit_close(closing.id, peer)
    assert fixture.calls == [presentation.wire]
    assert len(broker.calls) == 15
    with owner.connect() as conn:
        assert (
            conn.scalar(
                text("""
                SELECT wire_digest FROM mrml_authority.empirical_open_approvals
                WHERE authorization_id = :authorization
            """),
                {"authorization": presentation.authorization_id},
            )
            == presentation.wire.digest
        )
        close_attempt = conn.scalar(
            text("""
            SELECT id FROM mrml_authority.dispatch_attempts WHERE operation = 'CLOSE'
        """)
        )
        assert (
            conn.scalar(text("SELECT count(*) FROM mrml_authority.dispatch_markers"))
            == 2
        )
        assert (
            conn.scalar(
                text("""
            SELECT count(*) FROM mrml_authority.empirical_reconciliation_reads
            WHERE attempt_id = :attempt
        """),
                {"attempt": close_attempt},
            )
            == 6
        )
        assert (
            conn.scalar(
                text("""
            SELECT mrml_authority.empirical_account_read_count(
                scope_id, clock_timestamp()
            ) FROM mrml_authority.dispatch_attempts WHERE id = :attempt
        """),
                {"attempt": close_attempt},
            )
            == 14
        )
    finalizer = ProtectedOpenReconciliation(service, scope, config.operators)
    assert_denied(
        service,
        "SELECT mrml_authority.empirical_close_evidence(NULL,NULL)",
    )
    assert_denied(
        service,
        "INSERT INTO mrml_authority.empirical_close_results DEFAULT VALUES",
    )
    args = {"a": close_attempt, "p": principal, "account": config.account_id}
    finalize = text("""
        SELECT mrml_acquisition_api.finalize_empirical_close(:a,:p,:account)
    """)
    if presentation.policy_digest == SUCCESSOR_SHA256:
        # Synthetic corruption is rolled back; the immutable OPEN binding must
        # not be reinterpreted under a different policy during replay.
        with owner.connect() as conn, conn.begin() as transaction:
            conn.exec_driver_sql("SET LOCAL session_replication_role = replica")
            conn.execute(
                text("""
                    UPDATE mrml_authority.dispatch_attempts SET policy_digest = :digest
                    WHERE id = :attempt
                """),
                {"digest": SHA256, "attempt": open_attempt},
            )
            conn.exec_driver_sql("SET LOCAL session_replication_role = origin")
            conn.exec_driver_sql(
                "SET LOCAL SESSION AUTHORIZATION mrml_reconciliation_service"
            )
            assert conn.scalar(finalize, args) is None
            transaction.rollback()
    if close_request.side == "SELL" and not actual:
        # Substitute otherwise valid-looking native source rows inside disposable
        # transactions. The proof must still derive exact attribution from the source.
        with owner.connect() as conn:
            recorded_account = conn.scalar(
                text("""
                SELECT o.canonical::jsonb#>'{value,account}'
                FROM mrml_authority.empirical_reconciliation_observations o
                JOIN mrml_authority.empirical_reconciliation_reads r ON r.id = o.id
                WHERE r.attempt_id = :a AND r.kind = 'session'
                """),
                args,
            )
        unsettled = recorded_account | {
            "balances": recorded_account["balances"] | {"deposit": "10"}
        }
        changes = (
            ("confirmation", {"deal_reference": "empirical-open"}),
            ("confirmation", {"deal_id": "OTHERDEAL"}),
            ("confirmation", {"size": "0.05"}),
            ("confirmation", {"status": "PARTIALLY_CLOSED"}),
            ("confirmation", {"deal_status": "REJECTED"}),
            ("session", {"positions": [position]}),
            ("session", {"working_orders": [{"deal_id": "OTHERORDER"}]}),
            ("session", {"account": unsettled}),
        )
        with owner.connect() as conn:
            for kind, change in changes:
                with conn.begin() as txn:
                    conn.exec_driver_sql("SET LOCAL session_replication_role = replica")
                    conn.execute(
                        text("""
                        WITH changed AS (
                            SELECT o.id, jsonb_set(o.canonical::jsonb, '{value}',
                                o.canonical::jsonb->'value' || CAST(:change AS jsonb)
                            )::text AS canonical
                            FROM mrml_authority.empirical_reconciliation_observations o
                            JOIN mrml_authority.empirical_reconciliation_reads r
                                ON r.id = o.id
                            WHERE r.attempt_id = :a AND r.kind = :kind
                        )
                        UPDATE mrml_authority.empirical_reconciliation_observations o
                        SET canonical = c.canonical, digest =
                            mrml_authority.acquisition_digest(c.canonical)
                        FROM changed c WHERE c.id = o.id
                        """),
                        {
                            "change": json.dumps(change),
                            "kind": kind,
                            "a": close_attempt,
                        },
                    )
                    conn.exec_driver_sql("SET LOCAL session_replication_role = origin")
                    conn.exec_driver_sql(
                        "SET LOCAL SESSION AUTHORIZATION mrml_reconciliation_service"
                    )
                    assert conn.scalar(finalize, args) is None
                    txn.rollback()
        # A caller transaction can roll back all four terminal writes together.
        with service.connect() as conn:
            txn = conn.begin()
            assert conn.scalar(finalize, args)["outcome"] == "expected"
            txn.rollback()
        with owner.connect() as conn:
            assert (
                conn.scalar(
                    text("SELECT count(*) FROM mrml_authority.empirical_close_results")
                )
                == 0
            )
            assert (
                conn.scalar(
                    text("""
                SELECT mrml_authority.native_hold_state(admission_hold_id)
                FROM mrml_authority.dispatch_attempts WHERE id = :a
            """),
                    args,
                )
                == "pending"
            )

        def lose_commit(connection):
            connection.connection.driver_connection.commit()
            raise OperationalError(
                None, None, OSError("synthetic terminal commit loss")
            )

        event.listen(service, "commit", lose_commit, once=True)
        assert finalizer.reconcile_empirical_close(close_attempt, peer) == "expected"
    else:

        def resolve(_):
            return finalizer.reconcile_empirical_close(close_attempt, peer)

        with ThreadPoolExecutor(max_workers=2) as executor:
            assert list(executor.map(resolve, range(2))) == ["expected", "expected"]
    assert finalizer.reconcile_empirical_close(close_attempt, peer) == "expected"
    runtime = create_engine(url.set(username="mrml_runtime"))
    try:
        gate = GateJournal(runtime).recover_gate(scope, at=datetime.now(UTC))
        assert not gate.outstanding_claims
        assert not gate.attributable_positions
        assert not gate.unmatched_positions
        assert gate.revision == 2
        assert gate.history[-1].reason == "CLOSING_RESOLVED"
    finally:
        runtime.dispose()
    with service.connect() as conn:
        assert (
            conn.scalar(
                text("""
            SELECT mrml_acquisition_api.read_empirical_open_finalization(:a,:p,:account)
            ->>'outcome'
        """),
                {"a": open_attempt, "p": principal, "account": config.account_id},
            )
            == "expected"
        )
    with owner.connect() as conn:
        assert set(
            conn.scalars(
                text("SELECT operation FROM mrml_authority.empirical_open_decisions")
            )
        ) == {"OPEN", "CLOSE"}
        receipts = conn.scalars(
            text("""
            SELECT reads->0 FROM mrml_authority.empirical_dispatch_preflights
        """)
        ).all()
        assert len(receipts) == 2
        for receipt in receipts:
            assert receipt["entitlement_source"] == "login_v2"
            assert receipt["dealing_enabled"] is True
            assert receipt["identity_source"] == "session_v1"
            assert "dealingEnabled" not in receipt
    with owner.connect() as conn:
        assert conn.scalars(
            text("""
            SELECT mrml_authority.native_hold_state(id)
            FROM mrml_authority.native_recovery_holds ORDER BY established_at
        """)
        ).all() == ["committed", "committed"]
    with pytest.raises(AdmissionRecoveryPending):
        worker._admit_close(closing.id, peer)
    with pytest.raises(AcquisitionWriteUnconfirmed):
        worker._admit(opening.id, peer)
    assert fixture.calls == [presentation.wire]


def test_actual_issuance_refuses_historical_policy(prepared):
    owner, _, _, opening, scope, issuer = prepared
    with issuer.begin() as conn:
        presentation = present_empirical_open(
            conn, scope, opening.id, "fixture-operator", actual=True
        )
        assert presentation.policy_digest == SHA256
        with pytest.raises(DBAPIError), conn.begin_nested():
            issue_empirical_open(
                conn, presentation, presentation.started_at + timedelta(seconds=90)
            )
    with owner.connect() as conn:
        assert (
            conn.scalar(
                text("SELECT count(*) FROM mrml_authority.empirical_open_approvals")
            )
            == 0
        )


@pytest.mark.parametrize("prepared", [("BUY", True)], indirect=True)
def test_actual_demo_default_disabled_and_open_credit_survives_failure(
    prepared, peer, monkeypatch
):
    owner, _, config, opening, scope, issuer = prepared
    with issuer.begin() as conn:
        presentation = present_empirical_open(
            conn, scope, opening.id, "fixture-operator", actual=True
        )
        issue_empirical_open(
            conn, presentation, presentation.started_at + timedelta(seconds=90)
        )
    calls = []

    def interrupted(self, method, url, headers, body, before, limit):
        calls.append(method)
        raise RequestException("Synthetic login interruption")

    monkeypatch.setattr(_DemoHTTP, "_transfer", interrupted)
    with pytest.raises(AcquisitionRefused):
        ProtectedActualDemoWorker(config)._admit(opening.id, peer)
    assert not calls
    _enable_actual_fixture(owner, presentation.scope_id)
    synthetic = transport(monkeypatch, market=native_v2_payload())
    mutation = SyntheticOpenFixture("lost_response", [])
    with pytest.raises(AcquisitionRefused):
        ProtectedSyntheticEmpiricalDispatch(config, synthetic, mutation)._admit(
            opening.id, peer
        )
    assert not synthetic.calls
    for _ in range(3):
        with pytest.raises(AcquisitionRefused):
            ProtectedActualDemoWorker(config)._admit(opening.id, peer)
    assert calls == ["POST", "POST"]
    with owner.connect() as conn:
        assert (
            conn.scalar(
                text(
                    "SELECT mrml_authority.empirical_account_read_count"
                    "(:scope,clock_timestamp())"
                ),
                {"scope": presentation.scope_id},
            )
            == 16
        )
        assert conn.scalar(text("SELECT count(*) FROM public.execution_claims")) == 0


@pytest.mark.parametrize("failure", ["interrupted", "malformed", "expired"])
@pytest.mark.parametrize("prepared", [("BUY", True)], indirect=True)
def test_actual_demo_dispatch_failure_stays_held(prepared, peer, monkeypatch, failure):
    owner, _, config, opening, scope, issuer = prepared
    with issuer.begin() as conn:
        presentation = present_empirical_open(
            conn, scope, opening.id, "fixture-operator", actual=True
        )
        issue_empirical_open(
            conn, presentation, presentation.started_at + timedelta(seconds=90)
        )
    _enable_actual_fixture(owner, presentation.scope_id)
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    broker.responses = chain(
        broker.responses,
        [
            Stream({**SESSION_INFO, "dealingEnabled": True}),
            RequestException("Synthetic reconciliation failure"),
        ],
    )
    reply = "lost_response" if failure == "interrupted" else _FixtureReply(200, b"{}")
    fixture = SyntheticOpenFixture(reply, [])
    diagnostics = []
    monkeypatch.setattr(
        actual_demo.diagnostics,
        "report_mutation_http_error",
        lambda *args: diagnostics.append(args),
    )
    worker = _actual_http_worker(
        monkeypatch, config, broker, fixture, presentation.wire
    )
    if failure == "expired":
        phase = worker._phase

        def delayed(db, binding, stage, payload=None):
            result = phase(db, binding, stage, payload)
            if stage == "send":
                time.sleep(3.05)
            return result

        monkeypatch.setattr(worker, "_phase", delayed)
        with pytest.raises(AcquisitionRefused, match="deadline"):
            worker._admit(opening.id, peer)
    else:
        with pytest.raises(AcquisitionRefused):
            worker._admit(opening.id, peer)
    with owner.connect() as conn:
        assert conn.execute(
            text("""
            SELECT a.purpose, m.attempt_id IS NOT NULL, o.outcome,
                mrml_authority.native_hold_state(a.admission_hold_id)
            FROM mrml_authority.dispatch_attempts a
            JOIN mrml_authority.dispatch_markers m ON m.attempt_id = a.id
            LEFT JOIN mrml_authority.empirical_dispatch_outcomes o
                ON o.attempt_id = a.id
        """)
        ).one() == (
            "connected-demo-actual",
            True,
            {"interrupted": "unknown", "malformed": "malformed", "expired": None}[
                failure
            ],
            "pending",
        )
    with pytest.raises(AcquisitionWriteUnconfirmed):
        ProtectedActualDemoWorker(config)._admit(opening.id, peer)
    assert fixture.calls == ([] if failure == "expired" else [presentation.wire])
    assert diagnostics == []


@pytest.mark.parametrize("diagnostic_failure", [False, True])
@pytest.mark.parametrize("prepared", [("BUY", True)], indirect=True)
def test_actual_demo_http_error_stays_unknown_and_reports_after_commit(
    prepared, peer, monkeypatch, diagnostic_failure
):
    owner, _, config, opening, _, issuer = prepared
    with issuer.begin() as conn:
        presentation = present_empirical_open(
            conn,
            Scope("IG", "demo", config.account_id),
            opening.id,
            "fixture-operator",
            actual=True,
        )
        issue_empirical_open(
            conn, presentation, presentation.started_at + timedelta(seconds=90)
        )
    _enable_actual_fixture(owner, presentation.scope_id)
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    broker.responses = chain(
        broker.responses,
        [
            Stream({**SESSION_INFO, "dealingEnabled": True}),
            RequestException("Synthetic reconciliation failure"),
        ],
    )
    body = (
        b'{"errorCode":"error.position.rejected",'
        b'"CST":"synthetic-cst","X-SECURITY-TOKEN":"synthetic-token"}'
    )
    fixture = SyntheticOpenFixture(_FixtureReply(400, body), [])
    observed = []

    def report(attempt, operation, status, response):
        with owner.connect() as conn:
            row = conn.execute(
                text("""
                SELECT o.outcome, o.response_status, o.response_sha256,
                    mrml_authority.native_hold_state(a.admission_hold_id)
                FROM mrml_authority.dispatch_attempts a
                JOIN mrml_authority.empirical_dispatch_outcomes o
                    ON o.attempt_id = a.id
                WHERE a.id = :attempt
            """),
                {"attempt": attempt},
            ).one()
        observed.append((attempt, operation, status, response, row))
        if diagnostic_failure:
            raise RuntimeError("Synthetic diagnostic emission failure")

    monkeypatch.setattr(actual_demo.diagnostics, "report_mutation_http_error", report)
    worker = _actual_http_worker(
        monkeypatch, config, broker, fixture, presentation.wire
    )
    with pytest.raises(AcquisitionRefused):
        worker._admit(opening.id, peer)

    assert len(observed) == 1
    _, operation, status, response, row = observed[0]
    assert (operation, status, response) == ("OPEN", 400, body)
    assert row == ("unknown", 400, hashlib.sha256(body).hexdigest(), "pending")
    assert fixture.calls == [presentation.wire]
    with owner.connect() as conn:
        assert conn.execute(
            text("""
            SELECT o.outcome,
                mrml_authority.native_hold_state(a.admission_hold_id)
            FROM mrml_authority.dispatch_attempts a
            JOIN mrml_authority.empirical_dispatch_outcomes o
                ON o.attempt_id = a.id
        """)
        ).one() == ("unknown", "pending")


@pytest.mark.parametrize("native_db", ["0039_empirical_pretransport"], indirect=True)
def test_unknown_historical_actual_evidence_survives_0040_upgrade(
    native_db, prepared, peer, monkeypatch
):
    owner, _, config, opening, scope, issuer = prepared
    with issuer.begin() as conn:
        presentation = present_empirical_open(
            conn, scope, opening.id, "fixture-operator", actual=True
        )
        issue_empirical_open(
            conn, presentation, presentation.started_at + timedelta(seconds=90)
        )
    _enable_actual_fixture(owner, presentation.scope_id)
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    broker.responses = chain(
        broker.responses,
        [
            Stream({**SESSION_INFO, "dealingEnabled": True}),
            RequestException("Synthetic reconciliation failure"),
        ],
    )
    fixture = SyntheticOpenFixture(_FixtureReply(400, b"{}"), [])
    worker = _actual_http_worker(
        monkeypatch, config, broker, fixture, presentation.wire
    )
    with pytest.raises(AcquisitionRefused):
        worker._admit(opening.id, peer)
    assert fixture.calls == [presentation.wire]

    def snapshot():
        with owner.connect() as conn:
            return conn.execute(
                text("""
                SELECT to_jsonb(ap), to_jsonb(a), to_jsonb(o),
                    to_jsonb(h), to_jsonb(d),
                    mrml_authority.native_hold_state(h.id)
                FROM mrml_authority.dispatch_attempts a
                JOIN mrml_authority.empirical_open_approvals ap
                    ON ap.authorization_id = a.authorization_id
                JOIN mrml_authority.empirical_dispatch_outcomes o
                    ON o.attempt_id = a.id
                JOIN mrml_authority.native_recovery_holds h
                    ON h.id = a.admission_hold_id
                JOIN mrml_authority.empirical_open_decisions d
                    ON d.id = a.empirical_decision_id
            """)
            ).one()

    before = snapshot()
    assert before[2]["outcome"] == "unknown"
    assert before[-1] == "pending"
    assert before[1]["policy_digest"] == SHA256
    assert before[4]["operation"] == "OPEN"
    command.upgrade(native_db[2], "0040_empirical_close_override")
    assert snapshot() == before
    with pytest.raises(AcquisitionWriteUnconfirmed):
        worker._admit(opening.id, peer)
    assert fixture.calls == [presentation.wire]


@pytest.mark.parametrize("native_db", ["0039_empirical_pretransport"], indirect=True)
def test_unknown_historical_close_evidence_survives_0040_upgrade(
    native_db, prepared, finalized_open, close_request, peer, monkeypatch
):
    owner, _, config, _, scope, issuer = prepared
    _, position, _ = finalized_open
    closing = commit(GateJournal(owner), close_request)
    with issuer.begin() as conn:
        presentation = present_empirical_close(
            conn, scope, closing.id, "fixture-operator"
        )
        issue_empirical_close(
            conn, presentation, presentation.started_at + timedelta(seconds=115)
        )
    time.sleep(60)
    broker = transport(
        monkeypatch,
        market=native_v2_payload(),
        funds=25,
        positions={"positions": [position]},
    )
    broker.responses = chain(
        broker.responses, [Stream({**SESSION_INFO, "dealingEnabled": True})]
    )
    fixture = SyntheticOpenFixture(_FixtureReply(400, b"{}"), [])
    worker = ProtectedSyntheticEmpiricalDispatch(config, broker, fixture)
    worker._admit_close(closing.id, peer)
    assert fixture.calls == [presentation.wire]

    def snapshot():
        with owner.connect() as conn:
            return conn.execute(
                text("""
                SELECT to_jsonb(ap), to_jsonb(a), to_jsonb(o),
                    to_jsonb(h), to_jsonb(d),
                    mrml_authority.native_hold_state(h.id),
                    (SELECT count(*) FROM mrml_authority.empirical_close_results)
                FROM mrml_authority.dispatch_attempts a
                JOIN mrml_authority.empirical_open_approvals ap
                    ON ap.authorization_id = a.authorization_id
                JOIN mrml_authority.empirical_dispatch_outcomes o
                    ON o.attempt_id = a.id
                JOIN mrml_authority.native_recovery_holds h
                    ON h.id = a.admission_hold_id
                JOIN mrml_authority.empirical_open_decisions d
                    ON d.id = a.empirical_decision_id
                WHERE a.operation = 'CLOSE'
            """)
            ).one()

    before = snapshot()
    assert before[2]["outcome"] == "unknown"
    assert before[1]["policy_digest"] == SHA256
    assert before[4]["operation"] == "CLOSE"
    assert before[-2:] == ("pending", 0)
    command.upgrade(native_db[2], "0040_empirical_close_override")
    assert snapshot() == before
    with pytest.raises((AcquisitionRefused, AdmissionRecoveryPending)):
        worker._admit_close(closing.id, peer)
    assert fixture.calls == [presentation.wire]


@pytest.mark.parametrize("native_db", ["0039_empirical_pretransport"], indirect=True)
def test_historical_actual_send_refused_after_0040_upgrade(
    native_db, prepared, peer, monkeypatch
):
    owner, _, config, opening, scope, issuer = prepared
    with issuer.begin() as conn:
        presentation = present_empirical_open(
            conn, scope, opening.id, "fixture-operator", actual=True
        )
        issue_empirical_open(
            conn, presentation, presentation.started_at + timedelta(seconds=90)
        )
    _enable_actual_fixture(owner, presentation.scope_id)
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    broker.responses = chain(
        broker.responses, [Stream({**SESSION_INFO, "dealingEnabled": True})]
    )
    fixture = SyntheticOpenFixture(
        _FixtureReply(200, b'{"dealReference":"fixture"}'), []
    )
    worker = _actual_http_worker(
        monkeypatch, config, broker, fixture, presentation.wire
    )
    phase = worker._phase
    upgraded = []
    refused = []

    def upgrade_before_send(db, binding, stage, payload=None):
        if stage == "send":
            command.upgrade(native_db[2], "0040_empirical_close_override")
            assert db.execute(
                "SELECT clock_timestamp() < %s::timestamptz", (binding["deadline"],)
            ).fetchone()[0]
            upgraded.append(True)
        try:
            return phase(db, binding, stage, payload)
        except psycopg.Error as error:
            refused.append(str(error))
            raise

    monkeypatch.setattr(worker, "_phase", upgrade_before_send)
    with pytest.raises(AcquisitionRefused):
        worker._admit(opening.id, peer)
    assert upgraded == [True]
    assert (
        len(refused) == 1
        and "Empirical dispatch gate or deadline refused" in refused[0]
    )
    assert fixture.calls == []
    with owner.connect() as conn:
        assert conn.execute(
            text("""
            SELECT a.policy_digest,
                mrml_authority.native_hold_state(a.admission_hold_id),
                (SELECT count(*) FROM mrml_authority.empirical_dispatch_outcomes)
            FROM mrml_authority.dispatch_attempts a
        """)
        ).one() == (SHA256, "pending", 0)


def test_actual_demo_refuses_synthetic_approval(prepared, peer, monkeypatch):
    owner, _, config, opening, _, _ = prepared
    presentation = issue(prepared)
    _enable_actual_fixture(owner, presentation.scope_id)

    def unexpected_http(*args, **kwargs):
        pytest.fail("Synthetic approval reached the actual HTTP boundary")

    monkeypatch.setattr(_DemoHTTP, "_transfer", unexpected_http)
    with pytest.raises(AcquisitionRefused, match="evidence lane"):
        ProtectedActualDemoWorker(config)._admit(opening.id, peer)
    with owner.connect() as conn:
        assert (
            conn.scalar(
                text(
                    "SELECT count(*) FROM "
                    "mrml_authority.empirical_close_capture_credits"
                )
            )
            == 0
        )


@pytest.mark.parametrize("expired_approval", [False, True])
@pytest.mark.parametrize("prepared", [("BUY", True)], indirect=True)
def test_operator_restart_preserves_uncertain_attempt(
    prepared, monkeypatch, expired_approval
):
    from mrml.data._actual_demo_service import ActualDemoService

    owner, _, config, opening, scope, issuer = prepared
    admission, reconciliation, _ = _demo_operator_services(prepared, monkeypatch)
    with issuer.begin() as conn:
        presentation = present_empirical_open(
            conn, scope, opening.id, "fixture-operator", actual=True
        )
    _enable_actual_fixture(owner, presentation.scope_id)
    assert (
        _operator_request(
            admission,
            "execute",
            intent=opening.id,
            authorization=presentation.authorization_id,
        )["status"]
        == "error"
    )
    if expired_approval:
        from mrml.broker.actual_demo_operator import proposal

        expired = commit(GateJournal(owner), proposal("OPEN", "SELL", None))
        with issuer.begin() as conn:
            old = present_empirical_open(
                conn, scope, expired.id, "fixture-operator", actual=True
            )
            issue_empirical_open(
                conn, old, old.started_at + timedelta(milliseconds=400)
            )
        time.sleep(0.45)
        assert (
            _operator_request(admission, "terms", intent=expired.id)["status"]
            == "error"
        )
        assert (
            _operator_request(
                admission,
                "execute",
                intent=expired.id,
                authorization=old.authorization_id,
            )["status"]
            == "error"
        )
        assert _operator_request(admission, "status")["slots"] == {}
        # Continue with independent fresh authority, then lose the response.
    with issuer.begin() as conn:
        presentation = present_empirical_open(
            conn, scope, opening.id, "fixture-operator", actual=True
        )
        issue_empirical_open(
            conn, presentation, presentation.started_at + timedelta(seconds=90)
        )
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    broker.responses = chain(
        broker.responses,
        [
            Stream({**SESSION_INFO, "dealingEnabled": True}),
            RequestException("Synthetic reconciliation failure"),
        ],
    )
    fixture = SyntheticOpenFixture("lost_response", [])
    admission.worker = _actual_http_worker(
        monkeypatch, config, broker, fixture, presentation.wire
    )
    assert (
        _operator_request(
            admission,
            "execute",
            intent=opening.id,
            authorization=presentation.authorization_id,
        )["status"]
        == "error"
    )
    status = _operator_request(admission, "status")
    attempt = status["attempts"]["OPEN"]["attempt"]
    assert status["unresolved_hold"]
    assert (
        _operator_request(reconciliation, "inspect", attempt=attempt)["outcome"]
        == "unknown"
    )
    restarted = ActualDemoService(
        admission.config, config.state_directory / "dummy", 0, reconciliation=False
    )
    assert (
        _operator_request(
            restarted,
            "execute",
            intent=opening.id,
            authorization=presentation.authorization_id,
        )["status"]
        == "error"
    )
    assert (
        _operator_request(reconciliation, "reconcile", attempt=attempt)["final"]
        == "unresolved"
    )
    assert _operator_request(restarted, "status")["unresolved_hold"]
    assert fixture.calls == [presentation.wire]


@pytest.mark.parametrize("native_db", ["0037_empirical_actual_demo"], indirect=True)
def test_unused_open_upgrade_and_concurrent_issuance(prepared, native_db):
    owner, _, _, opening, scope, issuer = prepared
    migration = native_db[2]
    with issuer.begin() as db:
        old = present_empirical_open(
            db, scope, opening.id, "fixture-operator", actual=True
        )
        issue_empirical_open(db, old, old.started_at + timedelta(milliseconds=400))

    def history():
        with owner.connect() as db:
            return db.execute(
                text("""
                SELECT * FROM mrml_authority.empirical_open_approvals
                ORDER BY issued_at
            """)
            ).all()

    original = history()
    # This test covers the 0038 unused-approval rule. Revision 0040 separately
    # disallows new actual-demo issuance under the historical policy.
    command.upgrade(migration, "0038_empirical_unused_approval")
    assert history() == original
    time.sleep(0.45)
    ready = Barrier(2)

    def compete(intent):
        with issuer.begin() as db:
            candidate = present_empirical_open(
                db, scope, intent.id, "fixture-operator", actual=True
            )
            ready.wait(timeout=5)
            try:
                issue_empirical_open(
                    db, candidate, candidate.started_at + timedelta(seconds=90)
                )
            except DBAPIError as error:
                assert "Empirical issuance refused" in str(error.orig)
                return False
            return True

    intents = [
        commit(GateJournal(owner), replace(REQUEST_V2, request_reference=str(i)))
        for i in range(2)
    ]
    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(compete, intents)) == 1
    rows = history()
    assert len(rows) == 2 and rows[:1] == original
    assert rows[1].intent_id != opening.id
    assert rows[1].authorization_id != old.authorization_id
    with pytest.raises(
        DBAPIError, match="empirical_open_approvals_scope_id_operation_key"
    ):
        command.downgrade(migration, "0037_empirical_actual_demo")
    assert history() == rows


@pytest.mark.parametrize("commit_credit", [True, False])
@pytest.mark.parametrize("prepared", [("BUY", True)], indirect=True)
def test_unused_open_credit_race(prepared, commit_credit):
    owner, _, config, opening, scope, issuer = prepared
    second = commit(GateJournal(owner), replace(REQUEST_V2, request_reference="second"))
    with issuer.begin() as db:
        old = present_empirical_open(
            db, scope, opening.id, "fixture-operator", actual=True
        )
        expiry = old.started_at + timedelta(seconds=1)
        issue_empirical_open(db, old, expiry)
    _enable_actual_fixture(owner, old.scope_id)
    started = Event()

    def compete():
        with issuer.begin() as db:
            candidate = present_empirical_open(
                db, scope, second.id, "fixture-operator", actual=True
            )
            started.set()
            issue_empirical_open(
                db, candidate, candidate.started_at + timedelta(seconds=90)
            )

    with ThreadPoolExecutor(1) as pool, psycopg.connect(config.database_dsn) as db:
        db.execute(
            "SELECT mrml_acquisition_api.reserve_empirical_close_capture(%s,%s,%s)",
            (opening.id, old.principal_id, uuid4()),
        )
        pending = pool.submit(compete)
        assert started.wait(5)
        # Keep the protected reservation lock across the expiry boundary.
        db.execute("SELECT pg_sleep_until(%s)", (expiry,))
        assert not pending.done()
        if commit_credit:
            db.commit()
            with pytest.raises(DBAPIError, match="Empirical issuance refused"):
                pending.result(timeout=5)
        else:
            db.rollback()
            pending.result(timeout=5)


@pytest.mark.parametrize("committed_preflight", [False, True])
@pytest.mark.parametrize("prepared", [("BUY", True)], indirect=True)
def test_actual_pretransport_recovery(
    prepared, peer, monkeypatch, committed_preflight, native_db
):
    owner, _, config, opening, scope, issuer = prepared
    admission, reconciliation, _ = _demo_operator_services(prepared, monkeypatch)
    with issuer.begin() as db:
        approval = present_empirical_open(
            db, scope, opening.id, "fixture-operator", actual=True
        )
        issue_empirical_open(db, approval, approval.started_at + timedelta(seconds=90))
    _enable_actual_fixture(owner, approval.scope_id)
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    broker.responses = chain(broker.responses, [Stream(DOCUMENTED_SESSION)])
    fixture = SyntheticOpenFixture("lost_response", [])
    worker = _actual_http_worker(monkeypatch, config, broker, fixture, approval.wire)
    entered, resume = Event(), Event()
    phase, commit_phase = worker._phase, worker._dispatch_commit

    def suspend(db, binding, stage, payload=None):
        if stage == "preflight" and not committed_preflight:
            entered.set()
            assert resume.wait(12)
        return phase(db, binding, stage, payload)

    def lost_ack(db, stage):
        commit_phase(db, stage)
        if stage == "preflight":
            entered.set()
            raise OSError("lost acknowledgement")

    monkeypatch.setattr(worker, "_phase", suspend)
    monkeypatch.setattr(worker, "_dispatch_commit", lost_ack)
    with ThreadPoolExecutor(3) as pool:
        original = pool.submit(worker._admit, opening.id, peer)
        try:
            assert entered.wait(5)
            status = _operator_request(admission, "status")
            attempt = status["attempts"]["OPEN"]["attempt"]
            files = list(config.state_directory.glob("*.json"))
            assert len(files) == 2
            markers = {path: path.read_bytes() for path in files}
            calls = len(broker.calls)

            def recover():
                return _operator_request(reconciliation, "reconcile", attempt=attempt)

            def check_blocked():
                result = recover()
                if committed_preflight:
                    assert result["final"] == "unresolved", result
                else:
                    assert result["code"] == "refused"

            check_blocked()
            with owner.begin() as db:
                db.execute(
                    text("DELETE FROM mrml_authority.empirical_actual_demo_enabled")
                )
                left = db.scalar(
                    text("""
                    SELECT extract(epoch FROM dispatch_before - clock_timestamp())
                    FROM mrml_authority.dispatch_attempts
                """)
                )
            assert left > 0
            check_blocked()
            time.sleep(float(left) + 0.05)
            if committed_preflight:
                # The protected routine itself must refuse even a direct call.
                with (
                    reconciliation.connect() as db,
                    pytest.raises(psycopg.errors.NoDataFound),
                ):
                    db.execute(
                        "SELECT mrml_acquisition_api.finalize_empirical_non_execution"
                        "(%s,%s,%s,%s)",
                        (
                            UUID(attempt),
                            approval.principal_id,
                            approval.scope_id,
                            config.account_id,
                        ),
                    )
            else:
                connect = reconciliation.connect
                writes = []

                @contextmanager
                def lose_ack():
                    with connect() as db:
                        yield db
                        writing = db.execute(
                            "SHOW transaction_read_only"
                        ).fetchone() == ("off",)
                    if writing:
                        writes.append(True)
                        raise psycopg.OperationalError("lost commit acknowledgement")

                monkeypatch.setattr(reconciliation, "connect", lose_ack)
            ready = Barrier(2)

            def compete(_):
                ready.wait(timeout=5)
                return recover()

            for result in pool.map(compete, range(2)):
                if committed_preflight:
                    assert result["final"] == "unresolved"
                else:
                    assert result["final"] == "pre_transport_non_execution", result
                    assert result["outcome"] == "unrecorded"
                    assert result["open_deal"] is None
        finally:
            resume.set()
        with pytest.raises((AcquisitionRefused, AdmissionRecoveryPending)):
            original.result(timeout=5)
    assert not fixture.calls and len(broker.calls) == calls
    assert {path: path.read_bytes() for path in files} == markers
    status = _operator_request(admission, "status")
    assert status["slots"] == {"OPEN": True}
    assert status["unresolved_hold"] is committed_preflight
    with owner.connect() as db:
        for table in ("empirical_non_execution", "native_recovery_events"):
            assert db.scalar(text(f"SELECT count(*) FROM mrml_authority.{table}")) == (
                0 if committed_preflight else 1
            )
        assert db.scalar(text("SELECT count(*) FROM public.execution_claims")) == 1
        assert (
            db.scalar(text("SELECT count(*) FROM public.execution_reservations")) == 1
        )
        assert (
            db.scalar(text("SELECT count(*) FROM public.broker_gate_transitions")) == 0
        )
        assert (
            db.scalar(
                text("SELECT count(*) FROM mrml_authority.empirical_dispatch_outcomes")
            )
            == 0
        )
    if not committed_preflight:
        assert len(writes) == 2
        monkeypatch.setattr(reconciliation, "connect", connect)
        assert recover()["final"] == "pre_transport_non_execution"
        with pytest.raises(
            DBAPIError, match="Cannot discard successor empirical policy history"
        ):
            command.downgrade(native_db[2], "0038_empirical_unused_approval")
        with owner.connect() as db:
            assert db.scalar(
                text("SELECT version_num FROM public.alembic_version")
            ) == "0040_empirical_close_override"
        assert recover()["final"] == "pre_transport_non_execution"


def test_held_pretransport_deployment(prepared, peer, monkeypatch, native_db):
    from test_postgres_roles import provision

    from mrml.data import protected_service_admin as admin
    from mrml.data._protected_service_config import SERVICE_ROLE

    owner, _, config, opening, scope, issuer = prepared
    admission, reconciliation, _ = _demo_operator_services(
        prepared, monkeypatch, expect_historical_policy=True
    )
    command.downgrade(native_db[2], "0038_empirical_unused_approval")
    with issuer.begin() as db:
        approval = present_empirical_open(
            db, scope, opening.id, "fixture-operator", actual=True
        )
        issue_empirical_open(db, approval, approval.started_at + timedelta(seconds=90))
    _enable_actual_fixture(owner, approval.scope_id)
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    broker.responses = chain(broker.responses, [Stream(DOCUMENTED_SESSION)])
    fixture = SyntheticOpenFixture("lost_response", [])
    worker = _actual_http_worker(monkeypatch, config, broker, fixture, approval.wire)
    phase = worker._phase

    def fail_before_preflight(db, binding, stage, payload=None):
        if stage == "preflight":
            raise AcquisitionRefused("synthetic preflight failure")
        return phase(db, binding, stage, payload)

    monkeypatch.setattr(worker, "_phase", fail_before_preflight)
    with pytest.raises(AcquisitionRefused):
        worker._admit(opening.id, peer)
    markers = {
        path: path.read_bytes() for path in config.state_directory.glob("*.json")
    }
    assert len(markers) == 2 and not fixture.calls
    with owner.begin() as db:
        attempt = db.scalar(text("SELECT id FROM mrml_authority.dispatch_attempts"))
        db.execute(text("DELETE FROM mrml_authority.empirical_actual_demo_enabled"))
        wait = db.scalar(
            text("""
                SELECT greatest(0, extract(epoch FROM
                    dispatch_before - clock_timestamp()))
                FROM mrml_authority.dispatch_attempts
            """)
        )
        for role in (SERVICE_ROLE, admin.RECONCILIATION_ROLE):
            db.exec_driver_sql(f"ALTER ROLE {role} NOLOGIN PASSWORD NULL")
            db.exec_driver_sql(
                f"REVOKE CONNECT ON DATABASE {native_db[1].database} FROM {role}"
            )
    time.sleep(float(wait) + 0.05)
    command.upgrade(native_db[2], "0040_empirical_close_override")
    provision(owner)
    with admin._admin(admission.config) as db:
        checks = admin.database_checks(db, admission.config, deployed=False)
        assert not checks.pop("account_hold_clear")
        assert not checks.pop("reviewed_empirical_policy")
        assert all(checks.values())
    for role in (SERVICE_ROLE, admin.RECONCILIATION_ROLE):
        with admin._admin(admission.config, writable=True) as db:
            admin.stage_login(db, admission.config, role, "fixture-only-protected")
            admin.change_login(db, admission.config, role, enabled=True)
    status = _operator_request(admission, "status")
    assert not status["active"] and status["unresolved_hold"]
    assert status["slots"] == {"OPEN": True}
    result = _operator_request(reconciliation, "reconcile", attempt=attempt)
    assert result["final"] == "pre_transport_non_execution"
    assert result["hold"] == "committed" and result["outcome"] == "unrecorded"
    assert result["preflight_committed"] is False and result["open_deal"] is None
    status = _operator_request(admission, "status")
    assert not status["active"] and not status["unresolved_hold"]
    assert status["slots"] == {"OPEN": True}
    with admin._admin(admission.config) as db:
        checks = admin.database_checks(db, admission.config, deployed=True)
        assert not checks.pop("reviewed_empirical_policy")
        assert all(checks.values())
        primary, marker, source = db.execute("""
            SELECT e.primary_snapshot_sha256, e.marker_snapshot_sha256, n.source_digest
            FROM mrml_authority.native_recovery_events e
            JOIN mrml_authority.empirical_non_execution n ON n.hold_id = e.hold_id
        """).fetchone()
        assert primary == marker == source
    assert {path: path.read_bytes() for path in markers} == markers
    assert not fixture.calls


@pytest.mark.parametrize(
    "entitlement",
    [{}, {"dealingEnabled": False}, {"dealingEnabled": None}, {"dealingEnabled": 1}],
)
@pytest.mark.parametrize("prepared", [("BUY", True)], indirect=True)
def test_actual_login_entitlement_required(prepared, peer, monkeypatch, entitlement):
    owner, _, config, opening, scope, issuer = prepared
    with issuer.begin() as db:
        approval = present_empirical_open(
            db, scope, opening.id, "fixture-operator", actual=True
        )
        issue_empirical_open(db, approval, approval.started_at + timedelta(seconds=90))
    _enable_actual_fixture(owner, approval.scope_id)
    broker = transport(
        monkeypatch, market=native_v2_payload(), funds=2000, dealing_fields=entitlement
    )
    fixture = SyntheticOpenFixture("lost_response", [])
    worker = _actual_http_worker(monkeypatch, config, broker, fixture, approval.wire)
    with pytest.raises(AcquisitionRefused, match="eligibility refused"):
        worker._admit(opening.id, peer)
    assert not fixture.calls
    with owner.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM public.execution_claims")) == 0


@pytest.mark.parametrize(
    "failure", ["transport", "session_validation", "preflight_sql"]
)
@pytest.mark.parametrize("prepared", [("BUY", True)], indirect=True)
def test_sanitized_actual_preflight_failure(
    prepared, peer, monkeypatch, capfd, failure
):
    owner, _, config, opening, scope, issuer = prepared
    with issuer.begin() as db:
        approval = present_empirical_open(
            db, scope, opening.id, "fixture-operator", actual=True
        )
        issue_empirical_open(db, approval, approval.started_at + timedelta(seconds=90))
    _enable_actual_fixture(owner, approval.scope_id)
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    response = {
        "transport": RequestException("sensitive-fixture"),
        "session_validation": Stream(
            {**DOCUMENTED_SESSION, "dealingEnabled": "sensitive-fixture"}
        ),
        "preflight_sql": Stream(DOCUMENTED_SESSION),
    }[failure]
    broker.responses = chain(broker.responses, [response])
    fixture = SyntheticOpenFixture("lost_response", [])
    worker = _actual_http_worker(monkeypatch, config, broker, fixture, approval.wire)
    phase = worker._phase

    def corrupt(db, binding, stage, payload=None):
        if stage == "preflight":
            payload[0]["entitlement_source"] = "sensitive-fixture"
        return phase(db, binding, stage, payload)

    monkeypatch.setattr(worker, "_phase", corrupt)
    with pytest.raises(AcquisitionRefused):
        worker._admit(opening.id, peer)
    assert not fixture.calls
    with owner.connect() as db:
        attempt = db.scalar(
            text("SELECT attempt_id FROM mrml_authority.dispatch_markers")
        )
        assert attempt is not None
        assert (
            db.scalar(
                text(
                    "SELECT count(*) FROM mrml_authority.empirical_dispatch_preflights"
                )
            )
            == 0
        )
    diagnostic = capfd.readouterr().err
    assert f"attempt={attempt} phase={failure}" in diagnostic
    assert "sensitive-fixture" not in diagnostic
