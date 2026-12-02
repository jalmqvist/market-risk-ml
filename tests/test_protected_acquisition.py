"""Protected acquisition using kernel peers, mocked IG and disposable PostgreSQL."""

import hashlib
import json
import os
import socket
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from test_atomic_admission_foundation import ACQUISITION, acquisition, assert_counts
from test_execution_journal import REQUEST, create
from test_ig_broker_state import AMOUNT, ORDER, POSITION
from test_ig_demo_execution_evidence import (
    CREDENTIALS,
    CST,
    KEY,
    LOGIN,
    MINI_MARKET,
    PASSWORD,
    TOKEN,
    USER,
    setup,
)
from test_postgres_roles import assert_denied, isolated_db, provision  # noqa: F401

from mrml.broker.evidence import Scope
from mrml.broker.journal import ExecutionJournal
from mrml.data.ig_demo_execution_evidence import acquire_demo_execution_evidence
from mrml.data.ig_eurusd_mini import MINI
from mrml.data.protected_acquisition import (
    AcquisitionIdentity,
    AcquisitionRefused,
    AcquisitionWriteUnconfirmed,
    ProtectedAcquisitionConfig,
    ProtectedAcquisitionService,
    _canonical_evidence,
    _json_value,
)

BASE = "0011_atomic_admission_foundation"
ACCOUNT = Scope("IG", "demo", CREDENTIALS["account_id"])
SERVICE = "mrml_admission_service"
RECORD = "SELECT mrml_acquisition_api.record_capture(%s,%s,%s,%s,%s,%s,%s)"


def _identity():
    return AcquisitionIdentity(uuid4(), uuid4(), uuid4(), uuid4())


def _arguments(intent, operator, identity, data):
    return (
        intent,
        identity.acquisition,
        identity.request,
        identity.session,
        identity.attestation,
        operator,
        data,
    )


@pytest.fixture
def peer(tmp_path):
    with (
        socket.socket(socket.AF_UNIX) as listener,
        socket.socket(socket.AF_UNIX) as client,
    ):
        listener.bind(str(tmp_path / "acquisition.sock"))
        listener.listen()
        client.connect(listener.getsockname())
        accepted, _ = listener.accept()
        with accepted:
            yield accepted


def test_canonical_evidence_preserves_precision_and_filters_payload(
    monkeypatch, caplog
):
    market = {
        **MINI_MARKET,
        "snapshot": {**MINI_MARKET["snapshot"], "bid": "10902.000000000000000001"},
    }
    transport = setup(
        monkeypatch,
        market=market,
        login_payload={**LOGIN, "dealingEnabled": "malformed"},
        positions={
            "positions": [
                {
                    **POSITION,
                    "position": {
                        **POSITION["position"],
                        "dealId": "fixture-position",
                        "dealReference": f"unsafe {PASSWORD}",
                        "createdDate": f"unsafe {PASSWORD}",
                        "unrecognized": PASSWORD,
                    },
                }
            ],
        },
        orders={
            "workingOrders": [
                {
                    **ORDER,
                    "workingOrderData": {
                        **ORDER["workingOrderData"],
                        "dealId": "fixture-order",
                    },
                }
            ]
        },
    )
    capture = acquire_demo_execution_evidence(**CREDENTIALS)
    args = capture, uuid4(), uuid4(), _identity()
    evidence = _canonical_evidence(*args)
    assert evidence == _canonical_evidence(*args)
    assert evidence == _json_value(json.loads(evidence, parse_float=Decimal))
    data = json.loads(evidence, parse_float=Decimal)
    assert data["market"]["native_bid"]["value"] == Decimal("10902.000000000000000001")
    assert data["market"]["size_increment"] == {"status": "unsupported", "value": None}
    assert data["timing"]["broker_quote_at"] is None
    assert data["dealing_entitlement"] == "MALFORMED"
    assert data["positions"][0]["quantity"] == Decimal(AMOUNT)
    assert data["positions"][0]["created_date"] is None
    assert data["positions"][0]["deal_reference"] is None
    assert data["local_session_closed"]
    assert data["monotonic_elapsed_seconds"]["session_age"] >= 0
    assert data["positions_count"] == data["orders_count"] == 1
    assert "native_quote_scaling_unverified" in data["limitations"]
    for secret in (KEY, USER, PASSWORD, CST, TOKEN):
        assert secret not in evidence
        assert secret not in caplog.text
    assert [
        (call["method"], call["url"].rsplit("/", 1)[-1])
        for call in transport.calls
        if call["method"] != "GET"
    ] == [
        ("POST", "session"),
    ]


def _config(dsn, operator, state_directory, **changes):
    values = {
        "database_dsn": dsn,
        "account_id": ACCOUNT.account_id,
        "api_key": KEY,
        "username": USER,
        "password": PASSWORD,
        "operators": {os.getuid(): operator},
        "state_directory": state_directory,
    }
    return ProtectedAcquisitionConfig(**(values | changes))


def test_identity_boundary_refuses_missing_mapping_and_spoofing(peer, tmp_path):
    service = ProtectedAcquisitionService(
        _config("unusable", uuid4(), tmp_path, operators={})
    )
    with pytest.raises(AcquisitionRefused, match="identity unavailable"):
        service.acquire(uuid4(), peer)
    with pytest.raises(AcquisitionRefused, match="identity unavailable"):
        service.acquire(uuid4(), object())
    with pytest.raises(AcquisitionRefused, match="intent UUID"):
        service.acquire("operator label", peer)
    with pytest.raises(TypeError):
        service.acquire(uuid4(), peer, operator=uuid4())


@pytest.fixture
def protected_db(isolated_db):  # noqa: F811
    owner, url, config = isolated_db
    command.upgrade(config, BASE)
    journal = ExecutionJournal(owner)
    intent = create(
        journal, scope=ACCOUNT, request=replace(REQUEST, instrument=MINI.epic)
    )
    wrong_product = create(journal, key="other-product", scope=ACCOUNT)
    wrong_account = create(
        journal,
        scope=replace(ACCOUNT, account_id="another-account"),
        request=replace(REQUEST, instrument=MINI.epic),
    )
    fixture = acquisition(intent.id, account=ACCOUNT.account_id)
    with owner.begin() as db:
        db.execute(ACQUISITION, fixture)
    command.upgrade(config, "head")
    provision(owner)
    provision(owner)
    with owner.begin() as db:
        assert_counts(db, acquisitions=1)
        assert not db.scalar(
            text(
                "SELECT rolcanlogin OR has_database_privilege(oid, current_database(), "
                "'CONNECT') FROM pg_roles WHERE rolname = 'mrml_admission_service'"
            )
        )
        db.execute(
            text("""
            INSERT INTO mrml_authority.acquisition_service_scope
            SELECT 'mrml_admission_service', scope_id
            FROM public.execution_intents WHERE id = :intent
        """),
            {"intent": intent.id},
        )
        # Test-only grants. Production provisioning leaves the service staged.
        db.exec_driver_sql("ALTER ROLE mrml_admission_service LOGIN")
        db.exec_driver_sql(
            f"GRANT CONNECT, TEMP ON DATABASE {url.database} TO {SERVICE}"
        )
    dsn = url.set(drivername="postgresql", username=SERVICE).render_as_string(
        hide_password=False
    )
    return (
        owner,
        url,
        config,
        dsn,
        intent.id,
        wrong_product.id,
        wrong_account.id,
        fixture,
    )


def test_protected_api_exact_binding_and_immutable_history(
    protected_db, monkeypatch, peer, tmp_path
):
    owner, url, config, dsn, intent, wrong_product, wrong_account, fixture = (
        protected_db
    )
    transport = setup(monkeypatch)
    operator = uuid4()
    service = ProtectedAcquisitionService(_config(dsn, operator, tmp_path))
    for target in (uuid4(), wrong_product, wrong_account):
        with pytest.raises(AcquisitionRefused):
            service.acquire(target, peer)
    with pytest.raises(AcquisitionRefused):
        ProtectedAcquisitionService(
            _config(dsn, operator, tmp_path, account_id="wrong")
        ).acquire(intent, peer)
    assert transport.calls == []
    receipt = service.acquire(intent, peer)
    with owner.connect() as db:
        stored = db.execute(
            text("""
            SELECT a.*, c.provenance, c.positions::text AS positions,
                c.working_orders::text AS orders
            FROM mrml_authority.acquisition_attestations a
            JOIN mrml_authority.trusted_acquisitions c ON c.id = a.acquisition_id
        """)
        ).one()
        assert stored.service_name == SERVICE
        assert stored.provenance == "UNTRUSTED"
        assert stored.operator_id == operator
        assert stored.intent_id == intent
        assert stored.acquisition_id == receipt.acquisition
        assert stored.request_id == receipt.request
        assert stored.session_id == receipt.session
        assert stored.id == receipt.attestation
        for canonical, digest in (
            (stored.canonical_evidence, stored.evidence_sha256),
            (stored.positions, stored.positions_sha256),
            (stored.orders, stored.orders_sha256),
        ):
            assert hashlib.sha256(canonical.encode()).hexdigest() == digest
        assert_counts(db, acquisitions=2)
        assert (
            db.scalar(
                text(
                    "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                    "WHERE conname = 'operational_decisions_disabled'"
                )
            )
            == "CHECK (false)"
        )
    for action in (
        "UPDATE mrml_authority.acquisition_attestations SET id = id",
        "DELETE FROM mrml_authority.acquisition_attestations",
        "TRUNCATE mrml_authority.acquisition_attestations",
        "UPDATE mrml_authority.trusted_acquisitions SET id = id",
        "DELETE FROM mrml_authority.trusted_acquisitions",
        "TRUNCATE mrml_authority.trusted_acquisitions, "
        "mrml_authority.operational_decisions,"
        " mrml_authority.acquisition_attestations",
    ):
        assert_denied(owner, action, code="55000")
    with pytest.raises(DBAPIError, match="Protected history"):
        command.downgrade(config, BASE)

    setup(monkeypatch)
    capture = acquire_demo_execution_evidence(**CREDENTIALS)
    existing = replace(_identity(), acquisition=fixture["id"])
    duplicate_attestation = replace(_identity(), attestation=receipt.attestation)
    duplicate_request = replace(_identity(), request=receipt.request)
    duplicate_session = replace(_identity(), session=receipt.session)
    with psycopg.connect(dsn, autocommit=True) as db:
        for identity in (
            existing,
            duplicate_attestation,
            duplicate_request,
            duplicate_session,
        ):
            data = _canonical_evidence(capture, intent, operator, identity)
            with pytest.raises(psycopg.errors.UniqueViolation):
                db.execute(RECORD, _arguments(intent, operator, identity, data))
        identity = _identity()
        data = _canonical_evidence(capture, intent, operator, identity)
        with pytest.raises(psycopg.errors.RaiseException, match="binding refused"):
            db.execute(RECORD, _arguments(intent, uuid4(), identity, data))
        with pytest.raises(psycopg.errors.RaiseException, match="freshness refused"):
            stale = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
            deadline = json.loads(data)["timing"]["local_valid_until"]
            db.execute(
                RECORD,
                _arguments(intent, operator, identity, data.replace(deadline, stale)),
            )
        # Both the API and 0011's scope trigger use qualified names.
        db.execute("CREATE TEMP TABLE execution_accounts (id uuid)")
        db.execute("CREATE TEMP TABLE acquisition_service_scope (service_name name)")
        db.execute("SET search_path = pg_temp, public, pg_catalog")
        db.execute(RECORD, _arguments(intent, operator, identity, data))
    with owner.connect() as db:
        assert_counts(db, acquisitions=3)
        assert (
            db.scalar(
                text("SELECT count(*) FROM mrml_authority.acquisition_attestations")
            )
            == 2
        )

    runtime = create_engine(url.set(username="mrml_runtime"))
    service_db = create_engine(url.set(username=SERVICE))
    try:
        for statement in (
            "SET ROLE mrml_admission_owner",
            "SET SESSION AUTHORIZATION mrml_admission_owner",
            "SET session_replication_role = replica",
            "INSERT INTO public.execution_claims DEFAULT VALUES",
            "INSERT INTO public.execution_reservations DEFAULT VALUES",
            "INSERT INTO public.execution_approvals DEFAULT VALUES",
            "INSERT INTO mrml_authority.trusted_acquisitions DEFAULT VALUES",
            "INSERT INTO mrml_authority.acquisition_attestations DEFAULT VALUES",
            "INSERT INTO mrml_authority.operational_decisions DEFAULT VALUES",
        ):
            assert_denied(service_db, statement)
        assert_denied(
            runtime, f"SELECT * FROM mrml_acquisition_api.resolve_intent('{intent}')"
        )
        with owner.connect() as db:
            assert not db.scalar(
                text("""
                SELECT has_schema_privilege(
                        'mrml_issuer', 'mrml_acquisition_api', 'USAGE'
                    )
                    OR has_function_privilege(
                        'mrml_issuer', 'mrml_acquisition_api.resolve_intent(uuid)',
                        'EXECUTE'
                    )
            """)
            )
            assert not db.scalar(
                text("""
                SELECT count(*) FROM pg_proc p, LATERAL aclexplode(p.proacl) acl
                WHERE p.pronamespace = 'mrml_acquisition_api'::regnamespace
                    AND acl.grantee = 0
            """)
            )
        assert_denied(runtime, f"SET ROLE {SERVICE}")
        # A caller with EXECUTE still needs the exact mapped session identity.
        with owner.begin() as db:
            db.exec_driver_sql(
                "GRANT USAGE ON SCHEMA mrml_acquisition_api TO mrml_runtime"
            )
            db.exec_driver_sql(
                "GRANT EXECUTE ON FUNCTION mrml_acquisition_api.resolve_intent(uuid)"
                " TO mrml_runtime"
            )
        assert_denied(
            runtime, f"SELECT * FROM mrml_acquisition_api.resolve_intent('{intent}')"
        )
    finally:
        runtime.dispose()
        service_db.dispose()


def test_write_failure_latches_original_identity(
    protected_db, monkeypatch, peer, tmp_path
):
    owner, _, _, dsn, intent, *_ = protected_db
    with owner.begin() as db:
        db.exec_driver_sql(
            "REVOKE INSERT ON mrml_authority.acquisition_attestations "
            "FROM mrml_admission_owner"
        )
    transport = setup(monkeypatch)
    config = _config(dsn, uuid4(), tmp_path)
    service = ProtectedAcquisitionService(config)
    with pytest.raises(AcquisitionWriteUnconfirmed) as first:
        service.acquire(intent, peer)
    with pytest.raises(AcquisitionWriteUnconfirmed) as later:
        service.acquire(intent, peer)
    with pytest.raises(AcquisitionWriteUnconfirmed) as restarted:
        ProtectedAcquisitionService(config).acquire(intent, peer)
    assert first.value.identity == later.value.identity == restarted.value.identity
    assert first.value.__context__ is None
    assert len(transport.calls) == 7
    with owner.connect() as db:
        assert_counts(db, acquisitions=1)


def test_lost_commit_ack_preserves_receipt_on_restart(
    protected_db, monkeypatch, peer, tmp_path
):
    owner, _, _, dsn, intent, *_ = protected_db
    transport = setup(monkeypatch)
    connect = psycopg.connect

    class LostAcknowledgement:
        def __enter__(self):
            self.connection = connect(dsn)
            return self.connection.__enter__()

        def __exit__(self, *error):
            self.connection.__exit__(*error)
            raise psycopg.OperationalError(f"untrusted diagnostic {PASSWORD}")

    def connection(dsn, **kwargs):
        return connect(dsn, **kwargs) if kwargs else LostAcknowledgement()

    monkeypatch.setattr(psycopg, "connect", connection)
    config = _config(dsn, uuid4(), tmp_path)
    with pytest.raises(AcquisitionWriteUnconfirmed) as first:
        ProtectedAcquisitionService(config).acquire(intent, peer)
    with pytest.raises(AcquisitionWriteUnconfirmed) as restarted:
        ProtectedAcquisitionService(config).acquire(intent, peer)
    assert first.value.identity == restarted.value.identity
    assert first.value.__context__ is None
    assert PASSWORD not in str(first.value)
    assert len(transport.calls) == 7
    monkeypatch.setattr(psycopg, "connect", connect)
    with owner.connect() as db:
        assert_counts(db, acquisitions=2)
        assert (
            db.scalar(text("SELECT id FROM mrml_authority.acquisition_attestations"))
            == first.value.identity.attestation
        )
