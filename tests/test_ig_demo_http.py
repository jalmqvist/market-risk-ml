"""Offline checks for the native deadline-aware transfer boundary."""

from dataclasses import replace
from time import monotonic

import pycurl
import pytest

from mrml.broker.evidence import Scope
from mrml.data import _ig_demo_http
from mrml.data._ig_demo_http import _DemoHTTP
from mrml.data._ig_dispatch import _FrozenRequest
from mrml.data.ig import DEMO_GATEWAY

_CREDENTIALS = {
    "X-IG-API-KEY": "fixture-key",
    "CST": "fixture-cst",
    "X-SECURITY-TOKEN": "fixture-token",
}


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
    )
    transport = _DemoHTTP()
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
