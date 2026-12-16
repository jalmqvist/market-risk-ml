"""Offline checks for the native deadline-aware transfer boundary."""

import hashlib
import json
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from time import monotonic
from uuid import UUID

import pycurl
import pytest

from mrml.broker.evidence import Scope
from mrml.data import _ig_demo_http
from mrml.data import _protected_acquisition_diagnostics as diagnostics
from mrml.data._empirical_actual_demo import ProtectedActualDemoWorker
from mrml.data._empirical_open_reconciliation import (
    ProtectedSyntheticEmpiricalOpenReads,
)
from mrml.data._ig_demo_http import _DemoHTTP
from mrml.data._ig_dispatch import _FixtureReply, _FrozenRequest
from mrml.data.ig import DEMO_GATEWAY

_CREDENTIALS = {
    "X-IG-API-KEY": "fixture-key",
    "CST": "fixture-cst",
    "X-SECURITY-TOKEN": "fixture-token",
}


def test_override_transport_refuses_inconsistent_contracts(monkeypatch):
    transport = _DemoHTTP()
    wire = _FrozenRequest(
        Scope("IG", "demo", "fixture-account"),
        "POST",
        DEMO_GATEWAY + "/positions/otc",
        (
            ("Accept", "application/json"),
            ("Content-Type", "application/json"),
            ("VERSION", "1"),
            ("_method", "DELETE"),
        ),
        b'{"size":0.10}',
        "fixture",
        None,
        "CLOSE",
    )
    monkeypatch.setattr(transport, "_transfer", lambda *args: pytest.fail("sent"))
    base = wire.headers[:2]
    for method, headers in (
        ("POST", base + (("VERSION", "1"),)),
        ("POST", base + (("VERSION", "1"), ("_method", "PATCH"))),
        ("POST", base + (("VERSION", "2"), ("_method", "DELETE"))),
        ("DELETE", wire.headers),
        ("POST", wire.headers + (("_method", "DELETE"),)),
        ("POST", wire.headers + (("_METHOD", "DELETE"),)),
        ("PUT", wire.headers),
        ("POST", base + (("VERSION", "3"), ("_method", "DELETE"))),
    ):
        with pytest.raises(ValueError):
            transport._mutate(
                replace(wire, method=method, headers=headers),
                _CREDENTIALS,
                monotonic() + 1,
            )
    with pytest.raises(ValueError):
        transport._mutate(
            replace(wire, url=wire.url + "/other"), _CREDENTIALS, monotonic() + 1
        )
    for operation in (None, "OPEN", "OTHER"):
        with pytest.raises(ValueError):
            transport._mutate(
                replace(wire, operation=operation), _CREDENTIALS, monotonic() + 1
            )


def test_override_localhost_receives_one_exact_request_on_http_error(monkeypatch):
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            received.append((self.command, self.path, self.headers, body))
            self.send_response(400)
            self.end_headers()
            self.wfile.write(b"fixture error")

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    original_curl = pycurl.Curl

    class LocalCurl:
        def __init__(self):
            self.handle = original_curl()

        def __enter__(self):
            return self

        def __exit__(self, *_):
            self.handle.close()

        def setopt(self, key, value):
            # Keep validation on the production URL; redirect only the fixture socket.
            if key == pycurl.URL:
                assert value == DEMO_GATEWAY + "/positions/otc"
                value = (
                    f"http://127.0.0.1:{server.server_port}/gateway/deal/positions/otc"
                )
            elif key == pycurl.PROTOCOLS:
                value = pycurl.PROTO_HTTP
            self.handle.setopt(key, value)

        def perform(self):
            self.handle.perform()

        def getinfo(self, key):
            return self.handle.getinfo(key)

    monkeypatch.setattr(pycurl, "Curl", LocalCurl)
    wire = _FrozenRequest(
        Scope("IG", "demo", "fixture-account"),
        "POST",
        DEMO_GATEWAY + "/positions/otc",
        (
            ("Accept", "application/json"),
            ("Content-Type", "application/json"),
            ("VERSION", "1"),
            ("_method", "DELETE"),
        ),
        b'{"dealId":"DEAL1","direction":"SELL","orderType":"MARKET",'
        b'"timeInForce":"FILL_OR_KILL","size":0.10}',
        "fixture",
        None,
        "CLOSE",
    )
    try:
        reply = _DemoHTTP()._mutate(wire, _CREDENTIALS, monotonic() + 1)
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
    assert reply == _FixtureReply(400, b"fixture error")
    assert len(received) == 1
    method, path, headers, body = received[0]
    assert (method, path, headers["VERSION"], headers["_method"], body) == (
        "POST",
        "/gateway/deal/positions/otc",
        "1",
        "DELETE",
        wire.body,
    )


@pytest.mark.parametrize(("method", "version"), [("POST", "2"), ("DELETE", "1")])
def test_native_transfer_sends_exact_bytes_once_without_fallback(
    monkeypatch, method, version
):
    performed = []

    class Handle:
        def __init__(self):
            self.options = {}

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def setopt(self, key, value):
            self.options[key] = value

        def perform(self):
            performed.append(self.options)
            self.options[pycurl.WRITEFUNCTION](b'{"dealReference":"fixture-result"}')

        def getinfo(self, key):
            assert key == pycurl.RESPONSE_CODE
            return 200

    monkeypatch.setattr(pycurl, "Curl", Handle)
    wire = _FrozenRequest(
        Scope("IG", "demo", "fixture-account"),
        method,
        DEMO_GATEWAY + "/positions/otc",
        (
            ("Accept", "application/json"),
            ("Content-Type", "application/json"),
            ("VERSION", version),
        ),
        b'{"size":0.10}',
        "fixture",
        None,
        "OPEN" if method == "POST" else "CLOSE",
    )
    transport = _DemoHTTP()
    for operation in (None, "CLOSE" if method == "POST" else "OPEN"):
        with pytest.raises(ValueError):
            transport._mutate(
                replace(wire, operation=operation), _CREDENTIALS, monotonic() + 1
            )
    for url in (
        "https://api.ig.com/gateway/deal/positions/otc",
        "https://fixture.invalid/gateway/deal/positions/otc",
    ):
        with pytest.raises(ValueError):
            transport._mutate(replace(wire, url=url), _CREDENTIALS, monotonic() + 1)
    assert transport._mutate(wire, _CREDENTIALS, monotonic() - 1) == "unknown"
    assert performed == []
    reply = transport._mutate(wire, _CREDENTIALS, monotonic() + 0.8)
    assert reply.status == 200
    (options,) = performed
    assert options[pycurl.URL] == wire.url
    assert options[pycurl.CUSTOMREQUEST] == method
    assert options[pycurl.POSTFIELDS] == wire.body
    assert options[pycurl.FOLLOWLOCATION] == 0
    assert options[pycurl.PROXY] == ""
    assert options[pycurl.FRESH_CONNECT] == 1
    assert options[pycurl.SSL_VERIFYHOST] == 2
    assert 0 < options[pycurl.TIMEOUT_MS] <= 800
    assert options[pycurl.CONNECTTIMEOUT_MS] == options[pycurl.TIMEOUT_MS]

    def interrupted(self):
        performed.append(self.options)
        self.options[pycurl.WRITEFUNCTION](b'{"dealRef')
        raise pycurl.error(pycurl.E_OPERATION_TIMEDOUT, "fixture")

    monkeypatch.setattr(Handle, "perform", interrupted)
    assert transport._mutate(wire, _CREDENTIALS, monotonic() + 1) == "unknown"
    assert len(performed) == 2


def test_native_transport_refuses_synchronous_dns(monkeypatch):
    monkeypatch.setattr(
        _ig_demo_http,
        "import_module",
        lambda _: type(
            "CurlModule",
            (),
            {"VERSION_ASYNCHDNS": 1, "version_info": lambda: (0, 0, 0, 0, 0)},
        ),
    )
    with pytest.raises(RuntimeError, match="asynchronous DNS"):
        _DemoHTTP()


def _journal_message(monkeypatch, body, *, status=400, operation="CLOSE"):
    messages = []

    class Journal:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def sendto(self, message, flags, address):
            assert flags == diagnostics.socket.MSG_DONTWAIT
            assert address == "/run/systemd/journal/socket"
            messages.append(message.decode("ascii"))

    monkeypatch.setattr(diagnostics.socket, "socket", lambda *_: Journal())
    attempt = UUID("a7a5e3d4-85a3-4f4b-94b6-06e26d010d19")
    diagnostics.report_mutation_http_error(attempt, operation, status, body)
    return messages


@pytest.mark.parametrize("operation", ["OPEN", "CLOSE"])
def test_http_error_diagnostic_contains_validated_code_and_exact_digest(
    monkeypatch, operation
):
    body = json.dumps(
        {
            "errorCode": "error.position.not-found",
            "CST": "synthetic-cst",
            "X-SECURITY-TOKEN": "synthetic-token",
            "apiKey": "synthetic-api-key",
        }
    ).encode()

    (message,) = _journal_message(monkeypatch, body, operation=operation)

    assert "MESSAGE=ig_mutation_http_error version=1" in message
    assert "attempt_id=a7a5e3d4-85a3-4f4b-94b6-06e26d010d19" in message
    assert f"operation={operation} http_status=400" in message
    assert "error_code=error.position.not-found" in message
    assert f"response_sha256={hashlib.sha256(body).hexdigest()}" in message
    assert all(
        secret not in message
        for secret in ("synthetic-cst", "synthetic-token", "synthetic-api-key")
    )


@pytest.mark.parametrize(
    "body",
    [
        b"not-json",
        b'{"status":"error"}',
        b"[]",
        b'{"errorCode":"first","errorCode":"second"}',
        b'{"errorCode":4}',
        b'{"errorCode":"bad\\nMESSAGE=forged"}',
        b'{"errorCode":"bad\\u0000code"}',
        b'{"errorCode":"bad value"}',
        b'{"errorCode":"synthetic-secret-token"}',
        b'{"errorCode":"' + b"x" * 129 + b'"}',
        b'{"errorCode":"bad","nested":{"x":1,"x":2}}',
        b'{"errorCode":"bad"}\xff',
        b'{"errorCode":' + b" " * 8192 + b'"error.code"}',
    ],
)
def test_http_error_diagnostic_rejects_untrusted_error_codes(monkeypatch, body):
    (message,) = _journal_message(monkeypatch, body)

    assert "error_code=null" in message
    assert body.decode("latin-1") not in message


def test_http_error_diagnostic_bounds_parsing_and_never_logs_other_fields(monkeypatch):
    prefix = b'{"errorCode":"error.valid"}'
    body = prefix + b" " * (8193 - len(prefix))

    (message,) = _journal_message(monkeypatch, body)

    assert "error_code=null" in message
    assert f"response_sha256={hashlib.sha256(body).hexdigest()}" in message


def test_http_error_diagnostic_survives_extraction_failure(monkeypatch):
    def fail(_):
        raise RuntimeError("sensitive synthetic error")

    monkeypatch.setattr(diagnostics, "_ig_error_code", fail)
    (message,) = _journal_message(monkeypatch, b'{"errorCode":"error.valid"}')

    assert "error_code=null" in message
    assert "sensitive synthetic error" not in message


def test_success_response_and_transport_without_response_emit_no_http_event(
    monkeypatch,
):
    assert _journal_message(monkeypatch, b'{"errorCode":"ignored"}', status=200) == []


@pytest.mark.parametrize(
    "operation",
    ["OPEN", "CLOSE"],
)
def test_actual_worker_emits_after_dispatch_hook_without_affecting_it(
    monkeypatch, operation
):
    worker = object.__new__(ProtectedActualDemoWorker)
    body = b'{"errorCode":"error.position.rejected"}'
    worker._mutation_response = (operation, _FixtureReply(400, body))
    attempt = UUID("a7a5e3d4-85a3-4f4b-94b6-06e26d010d19")
    emitted = []
    monkeypatch.setattr(
        diagnostics,
        "report_mutation_http_error",
        lambda *args: emitted.append(args),
    )
    reconciled = []
    monkeypatch.setattr(
        ProtectedSyntheticEmpiricalOpenReads,
        "_after_dispatch",
        lambda *args: reconciled.append(args[1:]),
    )

    worker._after_dispatch(attempt, UUID(int=1), None)

    assert reconciled == [(attempt, UUID(int=1), None)]
    assert emitted == [(attempt, operation, 400, body)]
    assert worker._mutation_response is None


def test_actual_worker_suppresses_diagnostic_emission_failure(monkeypatch):
    worker = object.__new__(ProtectedActualDemoWorker)
    worker._mutation_response = ("CLOSE", _FixtureReply(400, b"{}"))

    def fail(*_):
        raise RuntimeError("synthetic log failure")

    monkeypatch.setattr(diagnostics, "report_mutation_http_error", fail)
    monkeypatch.setattr(
        ProtectedSyntheticEmpiricalOpenReads, "_after_dispatch", lambda *_: None
    )

    worker._after_dispatch(UUID(int=1), UUID(int=2), None)

    assert worker._mutation_response is None


def test_actual_worker_preserves_reconciliation_failure(monkeypatch):
    worker = object.__new__(ProtectedActualDemoWorker)
    worker._mutation_response = ("CLOSE", _FixtureReply(400, b"{}"))
    emitted = []

    def fail(*_):
        raise ValueError("synthetic reconciliation failure")

    monkeypatch.setattr(ProtectedSyntheticEmpiricalOpenReads, "_after_dispatch", fail)
    monkeypatch.setattr(
        diagnostics, "report_mutation_http_error", lambda *args: emitted.append(args)
    )
    with pytest.raises(ValueError, match="synthetic reconciliation failure"):
        worker._after_dispatch(UUID(int=1), UUID(int=2), None)
    assert len(emitted) == 1
