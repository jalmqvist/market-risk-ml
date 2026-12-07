"""Socket-to-journal diagnostics using mocked IG and database transports."""

import json
import socket
from contextlib import nullcontext
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
from requests.exceptions import ConnectionError
from test_ig_h1_range import Stream
from test_ig_probe import CST, KEY, LOGIN, PASSWORD, TOKEN
from test_protected_native_evidence import transport
from test_protected_service import listening, metadata, wire

from mrml.broker.journal import _AMOUNT_FIELDS
from mrml.data import _protected_acquisition_diagnostics as diagnostics
from mrml.data import _protected_service_config as protected_config
from mrml.data import protected_native_acquisition as native
from mrml.data import protected_service as service
from mrml.data.protected_native_evidence import digest

PRIVATE = "private-synthetic-acquisition-data"

pytestmark = pytest.mark.skipif(
    not hasattr(socket, "SO_PEERCRED"), reason="requires Linux Unix peer credentials"
)


def fail(error):
    def raise_error(*args, **kwargs):
        raise error

    return raise_error


@pytest.fixture
def journal(monkeypatch):
    entries = []

    def sendto(data, flags, address):
        assert flags == socket.MSG_DONTWAIT
        assert address == "/run/systemd/journal/socket"
        entries.append(data)

    def datagram(family, kind):
        assert (family, kind) == (socket.AF_UNIX, socket.SOCK_DGRAM)
        return nullcontext(SimpleNamespace(sendto=sendto))

    monkeypatch.setattr(
        diagnostics,
        "socket",
        SimpleNamespace(
            socket=datagram,
            AF_UNIX=socket.AF_UNIX,
            SOCK_DGRAM=socket.SOCK_DGRAM,
            MSG_DONTWAIT=socket.MSG_DONTWAIT,
        ),
    )
    return entries


@pytest.fixture
def acquisition(tmp_path, monkeypatch):
    monkeypatch.setattr(protected_config, "admin_directory", lambda path: None)
    config = metadata(tmp_path, account=LOGIN["currentAccountId"])
    credentials = tmp_path / "secret"
    settings = native.ProtectedNativeAcquisitionConfig(
        f"password={PRIVATE}",
        config.account,
        KEY,
        PRIVATE,
        PASSWORD,
        config.operators,
        tmp_path,
        config.policy,
        config.scope,
    )
    monkeypatch.setattr(type(config), "acquisition", lambda *args: settings)
    daemon = service.DiagnosticServer(config, credentials, enabled=True)
    monkeypatch.setattr(daemon, "_inspect_database", lambda: "no_visible_hold")
    mocked = transport(monkeypatch)
    fixture = Path(__file__).parent / "fixtures" / "protected_native_evidence_v1.json"
    canonical = json.loads(fixture.read_text())["canonical_intent"]
    terms = json.loads(canonical)
    intent = uuid4()
    row = {
        "account_id": config.account,
        "id": intent,
        "scope_id": config.scope,
        "fingerprint": digest(canonical),
        "request": terms,
        "operation": terms["operation"],
        "request_reference": terms["request_reference"],
        **{
            name: Decimal(terms[name]) if terms[name] is not None else None
            for name in _AMOUNT_FIELDS
        },
    }
    commits = []
    writes = []

    def execute(query, parameters=None):
        if parameters is not None:
            writes.append(parameters)

    db = SimpleNamespace(
        execute=execute, autocommit=False, commit=lambda: commits.append(True)
    )

    def connect(dsn, *, autocommit=False, **kwargs):
        if autocommit:
            return nullcontext(
                SimpleNamespace(
                    execute=lambda *args: SimpleNamespace(fetchone=lambda: row.copy())
                )
            )
        return nullcontext(db)

    monkeypatch.setattr(psycopg, "connect", connect)
    return SimpleNamespace(
        daemon=daemon,
        broker=mocked,
        intent=intent,
        row=row,
        db=db,
        commits=commits,
        writes=writes,
        marker=tmp_path / "pending-acquisition.json",
    )


def entry(stage, failure, recording="not_started"):
    return (
        f"MESSAGE=mrml_protected_acquisition_failure version=1 stage={stage} "
        f"failure={failure} recording={recording} retry_authorized=false\n"
        "PRIORITY=4\n"
    ).encode("ascii")


@pytest.mark.parametrize(
    ("fault", "stage", "failure", "calls"),
    [
        ("resolver_connection", "intent_resolution", "database_error", 0),
        ("principal_scope", "intent_resolution", "refused", 0),
        ("binding", "restricted_intent", "refused", 0),
        ("client", "broker_client", "unexpected", 0),
        ("login", "broker_authentication", "authentication", 1),
        ("scope", "broker_collection", "session_or_scope", 1),
        ("transport", "broker_collection", "broker_transport", 2),
        ("body", "broker_collection", "broker_response", 2),
        ("normalize", "normalization", "invalid_data", 8),
        ("evidence", "evidence", "invalid_data", 8),
        ("expiry", "recording_window", "window_expired", 8),
        ("unexpected", "normalization", "unexpected", 8),
    ],
)
def test_refusal_event(
    acquisition, journal, monkeypatch, caplog, capsys, fault, stage, failure, calls
):
    error = psycopg.OperationalError(PRIVATE)
    broker = acquisition.broker
    if fault == "resolver_connection":
        monkeypatch.setattr(psycopg, "connect", fail(error))
    elif fault == "principal_scope":
        acquisition.row["scope_id"] = uuid4()
    elif fault == "binding":
        acquisition.row["fingerprint"] = PRIVATE
    elif fault == "client":
        monkeypatch.setattr(native, "IGClient", fail(RuntimeError(PRIVATE)))
    elif fault == "login":
        broker.responses = iter([Stream({"errorCode": PRIVATE}, status=401)])
    elif fault == "scope":
        broker.responses = iter(
            [
                Stream(
                    {**LOGIN, "currentAccountId": PRIVATE},
                    cst=CST,
                    **{"x-security-token": TOKEN},
                )
            ]
        )
    elif fault in {"transport", "body"}:
        login = next(broker.responses)
        reply = (
            ConnectionError(PRIVATE)
            if fault == "transport"
            else Stream(f'{{"accountId":"{PRIVATE}",'.encode())
        )
        broker.responses = iter((login, reply))
    elif fault in {"normalize", "unexpected"}:
        error_type = ValueError if fault == "normalize" else RuntimeError
        monkeypatch.setattr(native, "_native_observations", fail(error_type(PRIVATE)))
    elif fault == "evidence":
        monkeypatch.setattr(native, "encode_native_evidence", fail(ValueError(PRIVATE)))
    else:
        check = native._check_record_window
        monkeypatch.setattr(
            native,
            "_check_record_window",
            lambda evidence, tick: check(evidence, tick - 60),
        )

    with listening(acquisition.daemon) as path:
        result = service.client(path, "acquire", str(acquisition.intent))

    assert result == service.error("refused")
    assert journal == [entry(stage, failure)]
    output = capsys.readouterr()
    for secret in (PRIVATE, CST, TOKEN, KEY, PASSWORD, str(acquisition.intent)):
        assert secret not in f"{result!r}{journal!r}{caplog.text}{output}"
    assert len(broker.calls) == calls
    assert not acquisition.marker.exists()
    assert acquisition.writes == acquisition.commits == []


@pytest.mark.parametrize(
    ("fault", "code", "stage", "failure", "recording", "writes", "commits", "marker"),
    [
        (
            "marker",
            "pending_or_unavailable",
            "private_marker",
            "unconfirmed",
            "review_required",
            0,
            0,
            True,
        ),
        (
            "database",
            "pending_or_unavailable",
            "database_recording",
            "database_error",
            "review_required",
            0,
            0,
            True,
        ),
        (
            "clock",
            "pending_or_unavailable",
            "database_recording",
            "clock_regression",
            "review_required",
            1,
            0,
            True,
        ),
        (
            "commit",
            "pending_or_unavailable",
            "commit",
            "database_error",
            "commit_unconfirmed",
            1,
            1,
            True,
        ),
        (
            "finalization",
            "pending_or_unavailable",
            "finalization",
            "unconfirmed",
            "commit_acknowledged",
            1,
            1,
            False,
        ),
        ("response", None, "response", "io_error", "commit_acknowledged", 1, 1, False),
    ],
)
def test_recording_event(
    acquisition,
    journal,
    monkeypatch,
    fault,
    code,
    stage,
    failure,
    recording,
    writes,
    commits,
    marker,
):
    error = psycopg.OperationalError(PRIVATE)
    daemon = acquisition.daemon
    if fault == "marker":
        monkeypatch.setattr(
            daemon.service, "_sync_state_directory", fail(OSError(PRIVATE))
        )
    elif fault == "database":
        acquisition.db.execute = fail(error)
    elif fault == "clock":
        record = native._record_native_capture

        def regress(*args):
            result = record(*args)
            monkeypatch.setattr(native, "monotonic", lambda: -1.0)
            return result

        monkeypatch.setattr(native, "_record_native_capture", regress)
    elif fault == "commit":
        commit = acquisition.db.commit

        def lose_acknowledgment():
            commit()
            raise error

        acquisition.db.commit = lose_acknowledgment
    elif fault == "finalization":
        sync = daemon.service._sync_state_directory

        def fail_after_commit():
            if acquisition.commits:
                raise OSError(PRIVATE)
            sync()

        monkeypatch.setattr(daemon.service, "_sync_state_directory", fail_after_commit)
    else:
        monkeypatch.setattr(service, "send", fail(BrokenPipeError(PRIVATE)))

    with listening(daemon) as path:
        if code is None:
            payload = json.dumps(
                {
                    "version": 1,
                    "operation": "acquire",
                    "intent": str(acquisition.intent),
                }
            )
            with pytest.raises(ValueError):
                wire(path, payload.encode("ascii") + b"\n")
        else:
            assert service.client(
                path, "acquire", str(acquisition.intent)
            ) == service.error(code)
    assert journal == [entry(stage, failure, recording)]
    assert len(acquisition.broker.calls) == 8
    assert len(acquisition.writes) == writes
    assert len(acquisition.commits) == commits
    assert acquisition.marker.exists() is marker


def test_preflight_observes_only_accepted_acquire(acquisition, journal, monkeypatch):
    daemon = acquisition.daemon
    with listening(daemon) as path:
        assert service.client(path, "health")["database"] == "no_visible_hold"
        assert wire(path, b'{"version":1,"operation":"acquire","intent":"bad"}\n') == (
            service.error("invalid_request")
        )
    monkeypatch.setattr(daemon, "config", replace(daemon.config, operators={}))
    with listening(daemon) as path:
        assert service.client(path, "acquire", str(acquisition.intent)) == (
            service.error("unauthorized")
        )
    assert journal == []
    assert acquisition.broker.calls == []


def test_sink_failure_preserves_uncertainty(acquisition, monkeypatch, caplog, capsys):
    monkeypatch.setattr(diagnostics, "_journal", fail(BlockingIOError(PRIVATE)))
    acquisition.db.commit = fail(psycopg.OperationalError(PRIVATE))
    with listening(acquisition.daemon) as path:
        for _ in range(2):
            assert service.client(path, "acquire", str(acquisition.intent)) == (
                service.error("pending_or_unavailable")
            )
    assert acquisition.marker.exists()
    assert acquisition.daemon.service._unconfirmed is not None
    assert len(acquisition.broker.calls) == 8
    assert len(acquisition.writes) == 1
    assert not acquisition.commits
    assert PRIVATE not in f"{caplog.text}{capsys.readouterr()}"


def test_database_preflight_refusal_stops_before_broker(
    acquisition, journal, monkeypatch
):
    monkeypatch.setattr(
        acquisition.daemon, "_inspect_database", fail(psycopg.OperationalError(PRIVATE))
    )
    with listening(acquisition.daemon) as path:
        assert service.client(path, "health")["database"] == "unavailable"
        assert not journal
        assert service.client(path, "acquire", str(acquisition.intent)) == (
            service.error("database_or_hold_unavailable")
        )
    assert journal == [entry("database_hold", "database_error")]
    assert not acquisition.broker.calls
    assert not acquisition.marker.exists()


def test_success_does_not_emit_a_failure(acquisition, journal):
    with listening(acquisition.daemon) as path:
        response = service.client(path, "acquire", str(acquisition.intent))
    assert response["status"] == "ok"
    assert journal == []
    assert len(acquisition.broker.calls) == 8
    assert len(acquisition.writes) == len(acquisition.commits) == 1
    assert not acquisition.marker.exists()
