"""Protected native capture against synthetic transport and disposable PostgreSQL."""

import fcntl
import json
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from math import inf, nextafter, ulp
from pathlib import Path
from time import monotonic, sleep
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from test_execution_journal import REQUEST, create
from test_ig_broker_state import ACCOUNTS, ORDER, POSITION
from test_ig_demo_execution_evidence import (
    CST,
    KEY,
    LOGIN,
    PASSWORD,
    SESSION_INFO,
    TOKEN,
)
from test_ig_h1_range import Stream
from test_ig_mini_risk import POLICY
from test_ig_native_evidence import V2, v4
from test_ig_probe import FakeSession
from test_postgres_roles import assert_denied, isolated_db, provision  # noqa: F401
from test_protected_acquisition import ACCOUNT, SERVICE
from test_protected_acquisition import peer as peer_fixture

from mrml.broker.approval import ApprovalRefused, _verified_request
from mrml.broker.journal import (
    DispatchHeld,
    ExecutionJournal,
    _canonical,
    _json,
    _request_from_canonical,
)
from mrml.broker.journal_models import IntentRow
from mrml.data import ig
from mrml.data import protected_native_acquisition as native
from mrml.data.ig_eurusd_mini import MINI
from mrml.data.ig_execution_market import NativeField
from mrml.data.protected_acquisition import (
    AcquisitionRefused,
    AcquisitionWriteUnconfirmed,
)
from mrml.data.protected_native_evidence import (
    BLOCKERS,
    CONTRACT,
    decode_native_evidence,
    diagnostic_result,
    digest,
    encode_native_evidence,
    policy_digest,
    restricted_intent,
)

peer = peer_fixture

REQUEST_V2 = replace(
    REQUEST,
    instrument=MINI.epic,
    order_type="MARKET",
    level=None,
    quantity=Decimal(".10"),
    stop_distance=Decimal("100"),
    limit_distance=None,
    time_in_force=None,
    stop_distance_unit="CONVENTIONAL_PIPS",
)
RECORD = "SELECT mrml_acquisition_api.record_native_capture(%s,%s,%s,%s,%s)"


def transport(
    monkeypatch,
    *,
    positions=None,
    orders=None,
    market=None,
    quote=None,
    session_after=None,
    dealing_fields=None,
    funds=600,
):
    account = {
        **ACCOUNTS["accounts"][1],
        "currency": "SEK",
        "balance": {
            "balance": funds,
            "available": funds,
            "deposit": 0,
            "profitLoss": 0,
        },
    }
    entitlement = {"dealingEnabled": True} if dealing_fields is None else dealing_fields
    start = Stream({**LOGIN, **entitlement}, cst=CST, **{"x-security-token": TOKEN})
    payload = deepcopy(V2)
    payload["snapshot"]["bid"] = "10811.8000000000000000001"
    if quote is None:
        quote = v4(stamp=int(datetime.now(UTC).timestamp() * 1000))
        quote["snapshot"].update(scalingFactor=1, decimalPlacesFactor=1)
    mocked = FakeSession(
        [
            start,
            *map(
                Stream,
                (
                    SESSION_INFO,
                    {"accounts": [account]},
                    payload if market is None else market,
                    quote,
                    {"positions": []} if positions is None else positions,
                    {"workingOrders": []} if orders is None else orders,
                    SESSION_INFO if session_after is None else session_after,
                ),
            ),
        ]
    )
    mocked.cookies = SimpleNamespace(clear=lambda: None)
    mocked.close = lambda: None
    monkeypatch.setattr(ig.requests, "Session", lambda: mocked)
    return mocked


def stored_evidence(owner):
    with owner.connect() as db:
        return db.execute(text("SELECT * FROM mrml_authority.native_evidence")).one()


@pytest.fixture
def native_db(isolated_db, tmp_path, request):  # noqa: F811
    owner, url, migration = isolated_db
    command.upgrade(migration, getattr(request, "param", "head"))
    provision(owner)
    provision(owner)
    journal = ExecutionJournal(owner)
    intent = create(journal, scope=ACCOUNT, request=REQUEST_V2)
    principal = uuid4()
    with owner.begin() as db:
        assert db.scalar(
            text("""
            SELECT bool_and(NOT rolcanlogin AND NOT
                has_database_privilege(oid,current_database(),'CONNECT'))
            FROM pg_roles
            WHERE rolname IN ('mrml_admission_service','mrml_admission_owner')
        """)
        )
        scope = db.scalar(text("SELECT scope_id FROM execution_intents"))
        db.execute(
            text("""
            INSERT INTO mrml_authority.acquisition_service_scope VALUES
                ('mrml_admission_service', :scope)
        """),
            {"scope": scope},
        )
        db.execute(
            text("""
            INSERT INTO mrml_authority.operator_principals
                (scope_id, issuer_operator, principal_id)
            VALUES (:scope, 'fixture-operator', :principal)
        """),
            {"scope": scope, "principal": principal},
        )
        db.exec_driver_sql(f"ALTER ROLE {SERVICE} LOGIN")
        db.exec_driver_sql(f"GRANT CONNECT ON DATABASE {url.database} TO {SERVICE}")
    dsn = url.set(drivername="postgresql", username=SERVICE).render_as_string(
        hide_password=False
    )
    config = native.ProtectedNativeAcquisitionConfig(
        dsn,
        ACCOUNT.account_id,
        KEY,
        "synthetic-user",
        PASSWORD,
        {os.geteuid(): principal},
        tmp_path,
        POLICY,
    )
    return owner, url, migration, journal, intent, scope, config


def test_native_exact_capture_roundtrip_and_authority(native_db, peer, monkeypatch):
    owner, url, migration, journal, intent, scope, config = native_db
    mocked = transport(
        monkeypatch,
        positions={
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
        },
        orders={"workingOrders": [ORDER]},
    )
    service = native.ProtectedNativeAcquisitionService(config)
    identity = service.acquire(intent.id, peer)
    stored = stored_evidence(owner)
    decoded = decode_native_evidence(stored.canonical_evidence, stored.evidence_sha256)
    assert stored.id == identity.attestation
    assert stored.acquisition_id == identity.acquisition
    assert stored.session_id == identity.session
    assert stored.request_id == identity.request
    assert stored.scope_id == scope
    assert stored.intent_sha256 == intent.fingerprint
    assert stored.operator_id == config.operators[os.geteuid()]
    assert stored.policy_sha256 == policy_digest(POLICY)
    assert stored.contract == CONTRACT
    assert (
        stored.completed_at
        <= stored.assessed_at
        <= stored.attested_at
        <= stored.recorded_at
    )
    assert encode_native_evidence(decoded) == stored.canonical_evidence
    assert decoded.capture.market_v2.value.v2_details.native_bid.value.as_tuple() == (
        Decimal("10811.8000000000000000001").as_tuple()
    )
    assert decoded.capture.positions.value[0].deal_id == POSITION["position"]["dealId"]
    assert (
        decoded.capture.working_orders.value[0].deal_id
        == ORDER["workingOrderData"]["dealId"]
    )
    assert decoded.capture.market_v4.value.currencies.received_at != (
        decoded.capture.market_v4.value.v4_quote.timestamp.utc
    )
    assert decoded.clock.relative_utc_error is None
    assert ("clock_quality", "missing") in decoded.result.refusals
    assert ("positions_not_empty", "policy") in decoded.result.refusals
    assert ("working_orders_not_empty", "policy") in decoded.result.refusals
    assert decoded.result.outcome == "refused"
    assert (
        decoded.result.remaining_validity
        is decoded.result.operational_authorization
        is None
    )
    assert decoded.blockers == BLOCKERS
    assert [call["method"] for call in mocked.calls] == ["POST", *(["GET"] * 7)]
    assert [call["headers"]["VERSION"] for call in mocked.calls] == [
        "2",
        "1",
        "1",
        "2",
        "4",
        "2",
        "2",
        "1",
    ]
    assert all(
        secret not in stored.canonical_evidence
        for secret in (KEY, CST, TOKEN, PASSWORD)
    )
    with pytest.raises(DispatchHeld, match="Diagnostic intent"):
        journal.claim_dispatch(ACCOUNT, intent.id)
    with owner.connect() as db:
        for table in (
            "mrml_authority.acquisition_attestations",
            "mrml_authority.trusted_acquisitions",
            "mrml_authority.operational_decisions",
            "public.execution_claims",
            "public.execution_reservations",
            "public.execution_approvals",
        ):
            assert db.exec_driver_sql(f"SELECT count(*) FROM {table}").scalar_one() == 0
        assert (
            db.scalar(
                text("""
            SELECT pg_get_constraintdef(oid) FROM pg_constraint
            WHERE conname = 'operational_decisions_disabled'
        """)
            )
            == "CHECK (false)"
        )
        assert (
            db.scalar(
                text("""
            SELECT count(*) FROM pg_proc p, LATERAL aclexplode(p.proacl) a
            WHERE p.pronamespace = 'mrml_acquisition_api'::regnamespace
                AND a.grantee = 0
        """)
            )
            == 0
        )
        assert not db.scalar(
            text("""
            SELECT has_function_privilege('mrml_issuer',
                'mrml_acquisition_api.record_native_capture(uuid,uuid,uuid,text,text)',
                'EXECUTE')
        """)
        )
    service_db = create_engine(url.set(username=SERVICE))
    runtime = create_engine(url.set(username="mrml_runtime"))
    try:
        assert_denied(
            service_db, "INSERT INTO mrml_authority.native_evidence DEFAULT VALUES"
        )
        assert_denied(
            runtime,
            "SELECT * FROM mrml_acquisition_api.resolve_native_intent("
            f"'{intent.id}','{stored.operator_id}')",
        )
    finally:
        service_db.dispose()
        runtime.dispose()
    for mutation in (
        "UPDATE {t} SET id = id",
        "DELETE FROM {t}",
        "TRUNCATE {t} CASCADE",
    ):
        assert_denied(
            owner, mutation.format(t="mrml_authority.native_evidence"), code="55000"
        )
    with pytest.raises(DBAPIError, match="Cannot downgrade"):
        command.downgrade(migration, "0014_admission_principals")


def test_tampering_availability_and_policy(native_db, peer, monkeypatch):
    owner, _, _, _, intent, scope, config = native_db
    transport(
        monkeypatch,
        positions={"positions": [], "truncated": True},
        orders={},
        quote=v4(stamp=True),
    )
    native.ProtectedNativeAcquisitionService(config).acquire(intent.id, peer)
    row = stored_evidence(owner)
    canonical = row.canonical_evidence
    decoded = decode_native_evidence(canonical, row.evidence_sha256)
    assert decoded.capture.positions.status == "unsupported"
    assert decoded.capture.working_orders.status == "missing"
    assert decoded.capture.market_v4.status == "malformed"
    assert ("account_exposure", "missing") in decoded.result.refusals
    policy = replace(POLICY, reserve_sek=POLICY.reserve_sek + 1)
    assert policy.policy_id == POLICY.policy_id
    assert policy_digest(policy) != policy_digest(POLICY)

    with pytest.raises(ValueError, match="digest mismatch"):
        decode_native_evidence(canonical, "0" * 64)
    for mutation in (
        lambda d: d["capture"].update(extra=1),
        lambda d: d["policy"].update(reserve_sek="NaN"),
        lambda d: d["policy"].update(reserve_sek="0E-99999"),
        lambda d: d["policy"].update(reserve_sek=True),
        lambda d: d["policy"].update(reserve_sek="51"),
        lambda d: d["capture"].update(completed_at="2026-12-01T10:00:00"),
        lambda d: d["capture"].update(completed_tick="inf"),
        lambda d: d["result"].update(outcome="within_policy"),
        lambda d: d["identity"]["scope"].update(account_id="different"),
    ):
        parsed = json.loads(canonical)
        mutation(parsed)
        tampered = json.dumps(parsed, sort_keys=True, separators=(",", ":"))
        with pytest.raises(ValueError):
            decode_native_evidence(tampered, digest(tampered))
    duplicate = '{"contract":"injected",' + canonical[1:]
    with pytest.raises(ValueError, match="Duplicate"):
        decode_native_evidence(duplicate, digest(duplicate))
    with psycopg.connect(config.database_dsn, autocommit=True) as db:
        for supplied_scope, document, checksum in (
            (scope, canonical, "0" * 64),
            (scope, duplicate, digest(duplicate)),
            (uuid4(), canonical, row.evidence_sha256),
        ):
            with pytest.raises(psycopg.errors.RaiseException, match="encoding refused"):
                db.execute(
                    RECORD,
                    (
                        intent.id,
                        supplied_scope,
                        row.operator_id,
                        document,
                        checksum,
                    ),
                )


def test_bad_provenance_never_promoted(native_db, peer, monkeypatch):
    owner, _, _, journal, intent, _, config = native_db
    mocked = transport(monkeypatch)
    service = native.ProtectedNativeAcquisitionService(config)
    version_one = create(
        journal,
        key="unitless",
        scope=ACCOUNT,
        request=replace(REQUEST_V2, stop_distance_unit=None),
    )
    unsupported = create(
        journal,
        key="size",
        scope=ACCOUNT,
        request=replace(REQUEST_V2, quantity=Decimal(".11")),
    )
    duplicate_intent = uuid4()
    with owner.begin() as db:
        db.execute(
            text("""
            INSERT INTO public.execution_intents (
                id, scope_id, idempotency_key, operation, request, fingerprint,
                quantity, stop_distance, authorization_id, created_at
            )
            SELECT :duplicate_id, scope_id, 'duplicate-keys', operation,
                cast(:request AS json), fingerprint, quantity, stop_distance,
                authorization_id, clock_timestamp()
            FROM public.execution_intents WHERE id = :original_id
        """),
            {
                "duplicate_id": duplicate_intent,
                "request": '{"side":"SELL",' + intent.canonical_request[1:],
                "original_id": intent.id,
            },
        )
    for target in (uuid4(), version_one.id, unsupported.id, duplicate_intent):
        with pytest.raises(AcquisitionRefused):
            service.acquire(target, peer)
    for alternate in (
        replace(config, account_id="other"),
        replace(config, operators={}),
        replace(config, operators={os.geteuid(): uuid4()}),
    ):
        with pytest.raises(AcquisitionRefused):
            native.ProtectedNativeAcquisitionService(alternate).acquire(intent.id, peer)
    for name in ("market_v4", "assessment", "policy", "provenance"):
        with pytest.raises(TypeError):
            service.acquire(intent.id, peer, **{name: {}})
    descriptor = os.open(config.state_directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(AcquisitionRefused, match="request context"):
            service.acquire(intent.id, peer)
    finally:
        os.close(descriptor)
    assert mocked.calls == []
    bad = transport(monkeypatch, session_after={**SESSION_INFO, "clientId": "other"})
    with pytest.raises(AcquisitionRefused) as refused:
        service.acquire(intent.id, peer)
    assert refused.value.__context__ is None and len(bad.calls) == 8
    with owner.begin() as db:
        db.exec_driver_sql("DELETE FROM mrml_authority.acquisition_service_scope")
    mocked = transport(monkeypatch)
    with pytest.raises(AcquisitionRefused):
        service.acquire(intent.id, peer)
    assert mocked.calls == []


@pytest.mark.parametrize("event", ["expiry", "retirement", "mapping"])
def test_account_lock_rechecks_recording_and_binding(
    native_db, peer, monkeypatch, event
):
    owner, _, _, _, intent, scope, config = native_db
    mocked = transport(monkeypatch)
    if event == "expiry":
        monkeypatch.setattr(native, "_RECORD_WINDOW", timedelta(seconds=1))
    with ThreadPoolExecutor(max_workers=1) as pool, owner.connect() as holding:
        holding.execute(
            text("SELECT mrml_authority.lock_account(:scope)"), {"scope": scope}
        )
        task = pool.submit(
            native.ProtectedNativeAcquisitionService(config).acquire, intent.id, peer
        )
        limit = monotonic() + 2
        while monotonic() < limit:
            with owner.connect() as observer:
                waiting = observer.scalar(
                    text("""
                    SELECT EXISTS (SELECT FROM pg_stat_activity
                        WHERE usename = 'mrml_admission_service'
                            AND wait_event_type = 'Lock')
                """)
                )
            if waiting:
                break
            sleep(0.01)
        assert waiting
        if event == "retirement":
            holding.exec_driver_sql(
                "UPDATE mrml_authority.operator_principals SET active=false"
            )
        elif event == "mapping":
            holding.exec_driver_sql(
                "DELETE FROM mrml_authority.acquisition_service_scope"
            )
        else:
            sleep(1)
        holding.commit()
        with pytest.raises(AcquisitionWriteUnconfirmed):
            task.result(timeout=5)
    assert len(mocked.calls) == 8
    assert (config.state_directory / "pending-acquisition.json").exists()
    with owner.connect() as db:
        assert (
            db.scalar(text("SELECT count(*) FROM mrml_authority.native_evidence")) == 0
        )


@pytest.mark.parametrize("commit", [True, False])
def test_write_uncertainty_holds_exact_receipt_across_restart(
    native_db, peer, monkeypatch, commit
):
    owner, _, _, _, intent, _, config = native_db
    mocked = transport(monkeypatch)
    connect = psycopg.connect

    class Unconfirmed:
        def __enter__(self):
            self.connection = connect(config.database_dsn)
            db = self.connection.__enter__()
            return SimpleNamespace(
                execute=db.execute, autocommit=db.autocommit, commit=self.submit
            )

        def submit(self):
            if commit:
                self.connection.commit()
            raise psycopg.OperationalError(PASSWORD)

        def __exit__(self, *error):
            return self.connection.__exit__(*error)

    monkeypatch.setattr(
        psycopg,
        "connect",
        lambda dsn, **kw: connect(dsn, **kw) if kw.get("autocommit") else Unconfirmed(),
    )
    with pytest.raises(AcquisitionWriteUnconfirmed) as first:
        native.ProtectedNativeAcquisitionService(config).acquire(intent.id, peer)
    with pytest.raises(AcquisitionWriteUnconfirmed) as restarted:
        native.ProtectedNativeAcquisitionService(config).acquire(intent.id, peer)
    assert first.value.identity == restarted.value.identity
    assert first.value.__context__ is None
    assert len(mocked.calls) == 8
    marker = json.loads(
        (config.state_directory / "pending-acquisition.json").read_text()
    )
    assert marker["contract"] == CONTRACT
    if commit:
        row = stored_evidence(owner)
        assert marker["sha256"] == row.evidence_sha256
        assert row.id == first.value.identity.attestation
    else:
        with owner.connect() as db:
            assert (
                db.scalar(text("SELECT count(*) FROM mrml_authority.native_evidence"))
                == 0
            )


@pytest.mark.parametrize(
    ("wire", "status", "value", "refusal"),
    [
        ({"dealingEnabled": True}, "available", True, None),
        ({"dealingEnabled": False}, "available", False, "disabled"),
        ({}, "missing", None, "missing"),
        ({"dealingEnabled": "true"}, "malformed", None, "malformed"),
        ({"dealingEnabled": None}, "malformed", None, "malformed"),
    ],
)
def test_dealing_entitlement_replays_from_transport(
    native_db, peer, monkeypatch, wire, status, value, refusal
):
    owner, _, _, _, intent, _, config = native_db
    transport(monkeypatch, dealing_fields=wire)
    native.ProtectedNativeAcquisitionService(config).acquire(intent.id, peer)
    stored = stored_evidence(owner)
    evidence = decode_native_evidence(stored.canonical_evidence, stored.evidence_sha256)
    assert (
        evidence.capture.dealing_enabled.status,
        evidence.capture.dealing_enabled.value,
    ) == (status, value)
    assert ("clock_quality", "missing") in evidence.result.refusals
    assert tuple(
        issue
        for issue in evidence.result.refusals
        if issue[0] == "session_dealing_permission"
    ) == (() if refusal is None else (("session_dealing_permission", refusal),))
    assert encode_native_evidence(evidence) == stored.canonical_evidence


def test_recording_monotonic_deadline_is_exclusive(monkeypatch):
    at = datetime.now(UTC)
    evidence = SimpleNamespace(
        capture=SimpleNamespace(authenticated_at=at),
        record_before=at + timedelta(seconds=30),
    )
    monkeypatch.setattr(native, "datetime", SimpleNamespace(now=lambda tz: at))
    # Reproduce the old fixture's arithmetic against the real production check.
    origin = 2.001
    monkeypatch.setattr(native, "monotonic", lambda: origin + 30)
    elapsed, _ = native._check_record_window(evidence, origin, (0.0, at))
    assert elapsed == nextafter(30.0, -inf)

    # These origin/tick pairs deliberately make the exact boundary representable.
    monkeypatch.setattr(native, "monotonic", lambda: nextafter(32.0, -inf))
    assert native._check_record_window(evidence, 2.0, (0.0, at))[0] < 30.0
    monkeypatch.setattr(native, "monotonic", lambda: 32.0)
    with pytest.raises(AcquisitionRefused, match="window expired"):
        native._check_record_window(evidence, 2.0, (0.0, at))


@pytest.mark.parametrize(
    "event", ["expiry", "regression", "wall_expiry", "wall_regression"]
)
def test_final_recording_window_refuses_before_commit(
    native_db, peer, monkeypatch, event
):
    owner, _, _, _, intent, _, config = native_db
    mocked = transport(monkeypatch)
    record = native._record_native_capture
    connect = psycopg.connect
    commit_attempts = []
    staged = []

    class ObserveCommit:
        def __enter__(self):
            self.connection = connect(config.database_dsn)
            db = self.connection.__enter__()
            return SimpleNamespace(
                execute=db.execute, autocommit=db.autocommit, commit=self.submit
            )

        def submit(self):
            commit_attempts.append(True)
            self.connection.commit()

        def __exit__(self, *error):
            return self.connection.__exit__(*error)

    # Preserve the actual post-SQL wall sample when injecting the final observation.
    def record_then_change_clocks(db, evidence, origin, previous):
        elapsed, observed_wall = record(db, evidence, origin, previous)
        staged.append(evidence)
        sample_tick = origin + elapsed
        step = max(1e-6, 4 * ulp(sample_tick))
        tick = sample_tick + step
        if event == "expiry":
            budget = evidence.record_before - evidence.capture.authenticated_at
            tick = origin + budget.total_seconds() + 1
            assert tick - origin > budget.total_seconds()
        elif event == "regression":
            tick = sample_tick - step
            assert tick - origin < elapsed
        else:
            assert tick - origin >= elapsed
        wall = {
            "wall_expiry": evidence.record_before,
            "wall_regression": observed_wall - timedelta(microseconds=1),
        }.get(event, observed_wall)
        monkeypatch.setattr(native, "monotonic", lambda: tick)
        monkeypatch.setattr(native, "datetime", SimpleNamespace(now=lambda tz: wall))
        return elapsed, observed_wall

    monkeypatch.setattr(native, "_record_native_capture", record_then_change_clocks)
    monkeypatch.setattr(
        psycopg,
        "connect",
        lambda dsn, **kw: (
            connect(dsn, **kw) if kw.get("autocommit") else ObserveCommit()
        ),
    )
    for _ in range(2):
        with pytest.raises(AcquisitionWriteUnconfirmed) as refusal:
            native.ProtectedNativeAcquisitionService(config).acquire(intent.id, peer)
        assert refusal.value.identity.attestation == staged[0].identity.attestation_id
    assert len(staged) == 1
    assert commit_attempts == []
    assert len(mocked.calls) == 8
    marker = json.loads(
        (config.state_directory / "pending-acquisition.json").read_text()
    )
    assert marker["sha256"] == digest(encode_native_evidence(staged[0]))
    monkeypatch.setattr(psycopg, "connect", connect)
    with owner.connect() as db:
        assert (
            db.scalar(text("SELECT count(*) FROM mrml_authority.native_evidence")) == 0
        )


def test_frozen_native_v1_reproduces_exact_bytes_and_diagnostic():
    fixture = Path(__file__).parent / "fixtures" / "protected_native_evidence_v1.json"
    canonical = fixture.read_bytes().decode("ascii")
    expected = "34182afaeac2d552794e42ac7b2740f1f310dd86af67c9cec06b64667656f704"
    evidence = decode_native_evidence(canonical, expected)
    assert encode_native_evidence(evidence).encode("ascii") == fixture.read_bytes()
    assert evidence.result.assessment_version == "mini-diagnostic-risk-v1"
    assert evidence.result.outcome == "refused"
    assert evidence.result.refusals == (
        ("clock_quality", "missing"),
        ("session_dealing_permission", "disabled"),
    )
    assert evidence.result.remaining_validity is None
    assert evidence.result.economics.candidate_native_stop_level == Decimal("10714.4")
    assert evidence.result.required_sek == Decimal("548.56")
    assert evidence.result.headroom_sek == Decimal("51.44")

    unsupported = replace(evidence.capture, dealing_enabled=NativeField("unsupported"))
    diagnostic = diagnostic_result(
        unsupported, evidence.intent, evidence.policy, evidence.clock
    )
    assert diagnostic.refusals[-1] == ("session_dealing_permission", "unsupported")
    assert diagnostic.economics == evidence.result.economics


@pytest.mark.parametrize(
    "change",
    [
        {"quantity": ...},
        {"request_reference": ...},
        {"unknown": "secret"},
        {"version": True},
        {"version": "2"},
        {"version": 2.0},
        {"version": 1},
        {"quantity": True},
        {"quantity": 0.1},
        {"quantity": "NaN"},
        {"stop_distance_unit": "NATIVE_POINTS"},
        {"force_open": 1},
        {"guaranteed_stop": 0},
        {"stop_level": "1"},
    ],
)
def test_malformed_canonical_intent_is_refused(change):
    payload = _canonical(REQUEST_V2)
    for key, value in change.items():
        if value is ...:
            del payload[key]
        else:
            payload[key] = value
    with pytest.raises(ValueError, match="Invalid canonical execution request"):
        restricted_intent(_json(payload))


@pytest.mark.parametrize(
    "changes",
    [
        {"force_open": False},
        {"guaranteed_stop": True},
        {"limit_distance": "5"},
        {"stop_distance": "99"},
        {"time_in_force": "FILL_OR_KILL"},
    ],
)
def test_valid_journal_terms_can_be_outside_the_restricted_profile(changes):
    canonical = _json(_canonical(REQUEST_V2) | changes)
    _request_from_canonical(canonical, version=2)
    with pytest.raises(ValueError, match="Unsupported diagnostic intent"):
        restricted_intent(canonical)


def test_committed_fingerprint_amounts_and_duplicate_keys():
    canonical = _json(_canonical(REQUEST_V2))
    duplicate = '{"side":"SELL",' + canonical[1:]
    with pytest.raises(ValueError, match="Invalid canonical execution request"):
        restricted_intent(duplicate)

    row = IntentRow(
        request=json.loads(canonical),
        operation="OPEN",
        fingerprint=digest(canonical),
        quantity=Decimal(".10"),
        stop_distance=Decimal("100"),
    )
    assert _verified_request(row, version=2) == canonical
    with pytest.raises(ApprovalRefused, match="committed request binding refused"):
        _verified_request(row)
    row.fingerprint = "0" * 64
    with pytest.raises(ApprovalRefused, match="committed request binding refused"):
        _verified_request(row, version=2)
    row.fingerprint = digest(canonical)
    row.stop_distance = Decimal(99)
    with pytest.raises(ApprovalRefused, match="committed request binding refused"):
        _verified_request(row, version=2)


@pytest.mark.parametrize("kind", ["row", "request", "unknown_column", "non_json"])
def test_malformed_resolver_output_stays_in_protected_refusal_boundary(
    tmp_path, peer, monkeypatch, kind
):
    config = native.ProtectedNativeAcquisitionConfig(
        "unused",
        ACCOUNT.account_id,
        KEY,
        "synthetic-user",
        PASSWORD,
        {os.geteuid(): uuid4()},
        tmp_path,
        POLICY,
    )
    row = {"account_id": ACCOUNT.account_id, "request": {"version": 2}}
    if kind == "row":
        row = object()
    elif kind == "request":
        row["request"] = ["private-synthetic-value"]
    elif kind == "unknown_column":
        row["private_synthetic_column"] = PASSWORD
    else:
        row["request"]["private_synthetic_field"] = object()
    monkeypatch.setattr(
        psycopg,
        "connect",
        lambda *args, **kwargs: nullcontext(
            SimpleNamespace(execute=lambda *args: SimpleNamespace(fetchone=lambda: row))
        ),
    )
    mocked = transport(monkeypatch)
    with pytest.raises(
        AcquisitionRefused, match="Protected native acquisition refused"
    ) as refusal:
        native.ProtectedNativeAcquisitionService(config).acquire(uuid4(), peer)
    assert refusal.value.__context__ is None
    assert mocked.calls == []
