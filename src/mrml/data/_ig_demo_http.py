"""Private, synchronous HTTP boundary for the protected empirical worker."""

import json
import re
from collections.abc import Mapping
from importlib import import_module
from time import monotonic
from typing import Any
from urllib.parse import urlsplit

from requests import Response
from requests.exceptions import RequestException
from requests.structures import CaseInsensitiveDict

from mrml.data._ig_dispatch import _FixtureReply, _FrozenRequest
from mrml.data.ig import _MAX_RANGE_BYTES, DEMO_GATEWAY
from mrml.data.ig_eurusd_mini import MINI

# A mutation also ends before the exclusive send authority expires. Separately
# cap the whole exchange at one second, within the policy's two-second request
# window and the protected dispatch transaction's four-second idle timeout.
_MUTATION_SECONDS = 1.0
_READ_SECONDS = 1.5
_MUTATION_BYTES = 65536
_HEADER_BYTES = 16384
_POSITION_URL = DEMO_GATEWAY + "/positions/otc"
_READ_PATHS = {
    "/session",
    "/accounts",
    f"/markets/{MINI.epic}",
    "/positions",
    "/workingorders",
}


class _DemoHTTP:
    """One transfer per call, without a background mutation worker."""

    def __init__(self) -> None:
        # Keep the optional transport dependency outside the synthetic path.
        pycurl = import_module("pycurl")

        if not pycurl.version_info()[4] & pycurl.VERSION_ASYNCHDNS:
            raise RuntimeError("Protected IG transport requires asynchronous DNS")
        self._curl = pycurl

    def request(self, method: str, url: str, **options: Any) -> Response:
        headers = options["headers"]
        path = url.removeprefix(DEMO_GATEWAY)
        login = (method, path) == ("POST", "/session")
        if not login and not (
            method == "GET"
            and (
                path in _READ_PATHS
                or re.fullmatch(r"/confirms/[A-Za-z0-9_-]{1,30}", path)
            )
        ):
            raise RequestException("Protected IG read route refused")
        parameters = options.get("params")
        session_query = (method, path, parameters) == (
            "GET",
            "/session",
            {"fetchSessionTokens": "false"},
        )
        if (parameters and not session_query) or (
            not login and options.get("json") is not None
        ):
            raise RequestException("Protected IG read parameters refused")
        body = None
        if login:
            body = json.dumps(options["json"], separators=(",", ":")).encode("utf-8")
            headers = dict(headers) | {"Content-Type": "application/json"}
        before = monotonic() + _READ_SECONDS
        if options.get("protected_before") is not None:
            before = min(before, options["protected_before"])
        return self._transfer(
            method,
            url + "?fetchSessionTokens=false" if session_query else url,
            headers,
            body,
            before,
            _MAX_RANGE_BYTES,
        )

    def _mutate(
        self, wire: _FrozenRequest, credentials: Mapping[str, str], send_before: float
    ) -> _FixtureReply | str:
        common = (
            ("Accept", "application/json"),
            ("Content-Type", "application/json"),
        )
        contracts = {
            ("OPEN", "POST", common + (("VERSION", "2"),)),
            ("CLOSE", "DELETE", common + (("VERSION", "1"),)),
            ("CLOSE", "POST", common + (("VERSION", "1"), ("_method", "DELETE"))),
        }
        if (
            wire.url != _POSITION_URL
            or wire.scope.provider != "IG"
            or wire.scope.environment != "demo"
            or (wire.operation, wire.method, wire.headers) not in contracts
            or set(credentials) != {"X-IG-API-KEY", "CST", "X-SECURITY-TOKEN"}
        ):
            raise ValueError("Exact reviewed demo mutation required")
        try:
            response = self._transfer(
                wire.method,
                wire.url,
                dict(wire.headers) | dict(credentials),
                wire.body,
                min(send_before, monotonic() + _MUTATION_SECONDS),
                _MUTATION_BYTES,
            )
        except RequestException:
            return "unknown"
        return _FixtureReply(response.status_code, response.content)

    def _transfer(
        self,
        method: str,
        url: str,
        headers: Mapping[str, str],
        body: bytes | None,
        before: float,
        limit: int,
    ) -> Response:
        parsed = urlsplit(url)
        if (
            (parsed.scheme, parsed.netloc) != ("https", "demo-api.ig.com")
            or not url.startswith(DEMO_GATEWAY + "/")
            or (
                parsed.query
                and (method, parsed.path, parsed.query)
                != ("GET", "/gateway/deal/session", "fetchSessionTokens=false")
            )
            or parsed.fragment
            or any(
                not v.isascii() or any(ord(c) < 32 or ord(c) == 127 for c in v)
                for v in headers.values()
            )
        ):
            raise RequestException("Protected IG endpoint or headers refused")
        api = self._curl
        content = bytearray()
        response_headers: CaseInsensitiveDict[str] = CaseInsensitiveDict()
        header_bytes = 0

        def receive(chunk: bytes) -> int:
            if monotonic() >= before or len(content) + len(chunk) > limit:
                return 0
            content.extend(chunk)
            return len(chunk)

        def header(chunk: bytes) -> int:
            nonlocal header_bytes
            header_bytes += len(chunk)
            if monotonic() >= before or header_bytes > _HEADER_BYTES:
                return 0
            if chunk.startswith(b"HTTP/"):
                response_headers.clear()
            elif b":" in chunk:
                name, value = chunk.split(b":", 1)
                response_headers[name.decode("latin-1")] = value.decode(
                    "latin-1"
                ).strip()
            return len(chunk)

        with api.Curl() as transfer:
            for option, value in (
                (api.URL, url),
                (api.PROTOCOLS, api.PROTO_HTTPS),
                (api.CUSTOMREQUEST, method),
                (api.FOLLOWLOCATION, 0),
                (api.PROXY, ""),
                (api.NETRC, api.NETRC_IGNORED),
                (api.SSL_VERIFYPEER, 1),
                (api.SSL_VERIFYHOST, 2),
                (api.HTTP_VERSION, api.CURL_HTTP_VERSION_1_1),
                (api.FRESH_CONNECT, 1),
                (api.FORBID_REUSE, 1),
                (api.NOSIGNAL, 1),
                (
                    api.HTTPHEADER,
                    [f"{key}: {value}" for key, value in headers.items()] + ["Expect:"],
                ),
                (api.WRITEFUNCTION, receive),
                (api.HEADERFUNCTION, header),
                (api.NOPROGRESS, 0),
                (api.XFERINFOFUNCTION, lambda *_: int(monotonic() >= before)),
            ):
                transfer.setopt(option, value)
            if body is not None:
                transfer.setopt(api.POSTFIELDS, body)
            milliseconds = int((before - monotonic()) * 1000)
            if milliseconds < 1:
                raise RequestException("Protected IG transfer deadline elapsed")
            transfer.setopt(api.TIMEOUT_MS, milliseconds)
            transfer.setopt(api.CONNECTTIMEOUT_MS, milliseconds)
            try:
                transfer.perform()
            except api.error:
                raise RequestException(
                    "Protected IG transfer outcome unavailable"
                ) from None
            if monotonic() >= before:
                raise RequestException("Protected IG transfer deadline elapsed")
            response = Response()
            response.status_code = transfer.getinfo(api.RESPONSE_CODE)
            response.headers = response_headers
            response._content = bytes(content)
            response._content_consumed = True
            return response
