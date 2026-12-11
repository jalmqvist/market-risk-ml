"""Linux diagnostic socket service and explicit terminal client."""

import argparse
import contextlib
import json
import logging
import os
import signal
import socket
import sys
import warnings
from dataclasses import fields
from pathlib import Path
from threading import Event, Thread
from time import monotonic
from typing import Any, Protocol
from uuid import UUID, uuid4

import psycopg

from mrml.data import _protected_acquisition_diagnostics as diagnostics
from mrml.data._actual_demo_service import (
    RECONCILIATION_CONFIG,
    RECONCILIATION_CREDENTIALS,
    RECONCILIATION_SOCKET,
    ActualDemoService,
)
from mrml.data._protected_service_config import (
    CONFIG,
    CREDENTIALS,
    SERVICE_ROLE,
    ServiceConfig,
    exact,
    installed_revision,
    json_object,
    load_config,
    private_file,
    private_state,
    uuid,
)
from mrml.data.protected_acquisition import (
    AcquisitionRefused,
    AcquisitionWriteUnconfirmed,
    _operator,
)
from mrml.data.protected_native_acquisition import ProtectedNativeAcquisitionService

SOCKET = Path("/run/mrml-admission/admission.sock")
FRAME_LIMIT = 1024
READ_SECONDS = 3
REQUEST_SECONDS = 120
_DATABASE_OPTIONS = "-c statement_timeout=3000 -c lock_timeout=1500"


def receive(peer: socket.socket, seconds: int) -> dict[str, Any]:
    deadline = monotonic() + seconds
    data = bytearray()
    while len(data) < FRAME_LIMIT:
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError
        peer.settimeout(remaining)
        chunk = peer.recv(FRAME_LIMIT - len(data))
        if not chunk:
            raise ValueError
        data.extend(chunk)
        if b"\n" in chunk:
            if not data.endswith(b"\n") or data.count(b"\n") != 1:
                raise ValueError
            return json_object(bytes(data[:-1]))
    raise ValueError


def send(peer: socket.socket, payload: dict[str, Any]) -> None:
    data = json.dumps(payload, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    if len(data) >= FRAME_LIMIT:
        raise ValueError
    peer.settimeout(2)
    peer.sendall(data + b"\n")


def error(code: str) -> dict[str, Any]:
    return {"version": 1, "status": "error", "code": code}


class DiagnosticServer:
    def __init__(
        self, config: ServiceConfig, credentials: Path, *, enabled: bool = False
    ) -> None:
        self.config = config
        self.enabled = enabled
        self.instance = str(uuid4())
        if enabled:
            self.service = ProtectedNativeAcquisitionService(
                config.acquisition(credentials, os.getegid())
            )
        else:
            # Offline boot inspects metadata only. It has no database password
            # or IG credential values and never constructs a broker client.
            private_file(credentials, os.getegid(), read=False)

    def request(self, peer: socket.socket) -> dict[str, Any]:
        try:
            _operator(peer, self.config.operators)
        except AcquisitionRefused:
            return error("unauthorized")
        request = receive(peer, READ_SECONDS)
        if type(request.get("version")) is not int or request["version"] != 1:
            return error("invalid_request")
        if request.get("operation") == "health":
            exact(request, "operation", "version")
            pending = self.local_state()
            return {
                "version": 1,
                "status": "ok",
                "operation": "health",
                "instance": self.instance,
                "service_uid": os.geteuid(),
                "revision": self.config.revision,
                "mode": "diagnostic" if self.enabled else "offline",
                "local_state": pending,
                "database": self.database_state() if self.enabled else "unverified",
            }
        if request.get("operation") != "acquire":
            return error("invalid_request")
        exact(request, "operation", "version", "intent")
        intent = uuid(request["intent"])
        if not self.enabled:
            return error("offline")
        try:
            peer.setblocking(False)
            peer.recv(1, socket.MSG_PEEK)
        except BlockingIOError:
            pass
        else:
            return error("connection_failed")
        with diagnostics.observe():
            return self._acquire(intent, peer)

    def _acquire(self, intent: UUID, peer: socket.socket) -> dict[str, Any]:
        if self.local_state() != "clear":
            diagnostics.refuse()
            return error("pending_or_unavailable")
        diagnostics.reach(diagnostics.Stage.DATABASE_HOLD)
        if self.database_state() != "no_visible_hold":
            diagnostics.refuse()
            return error("database_or_hold_unavailable")
        diagnostics.reach(diagnostics.Stage.LOCAL_STATE)
        identity = self.service.acquire(intent, peer)
        diagnostics.reach(diagnostics.Stage.RESPONSE)
        return {
            "version": 1,
            "status": "ok",
            "operation": "acquire",
            **{
                field.name: str(getattr(identity, field.name))
                for field in fields(identity)
            },
        }

    def local_state(self) -> str:
        private_state(self.config.state_directory, os.geteuid(), os.getegid())
        if self.enabled and self.service._unconfirmed is not None:
            return "pending"
        try:
            (self.config.state_directory / "pending-acquisition.json").lstat()
        except FileNotFoundError:
            return "clear"
        return "pending"

    def database_state(self) -> str:
        try:
            return self._inspect_database()
        except (OSError, psycopg.Error) as failure:
            diagnostics.retain_classification(failure)
            return "unavailable"

    def _inspect_database(self) -> str:
        with psycopg.connect(
            self.service._config.database_dsn,
            connect_timeout=4,
            options=_DATABASE_OPTIONS,
        ) as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ ONLY")
            row = db.execute(
                "SELECT session_user, current_user, current_database(), "
                "pg_is_in_recovery()"
            ).fetchone()
            if row != (SERVICE_ROLE, SERVICE_ROLE, self.config.database, False):
                return "unavailable"
            hold = db.execute(
                "SELECT mrml_acquisition_api.inspect_native_hold(%s, NULL)",
                (self.config.scope,),
            ).fetchone()
            if hold is None:
                return "unavailable"
            return "no_visible_hold" if hold == (None,) else "pending"


class RequestServer(Protocol):
    def request(self, peer: socket.socket) -> dict[str, Any]: ...


def handle(server: RequestServer, peer: socket.socket, finished: Event) -> None:
    with peer:
        try:
            response = server.request(peer)
        except AcquisitionWriteUnconfirmed:
            response = error("pending_or_unavailable")
        except (ValueError, RecursionError, UnicodeError):
            response = error("invalid_request")
        except (TimeoutError, ConnectionError):
            response = error("connection_failed")
        except Exception:
            # Driver messages, HTTP payloads and private paths never cross the socket.
            response = error("refused")
        finished.set()
        try:
            send(peer, response)
        except Exception as failure:
            if response.get("operation") == "acquire" and response["status"] == "ok":
                diagnostics.report(
                    diagnostics.Stage.RESPONSE, diagnostics.classify(failure)
                )
            if not isinstance(failure, OSError):
                raise


def serve(listener: socket.socket, server: RequestServer, stop: Event) -> bool:
    """One active request. Reject excess accepted connections without dispatch."""
    listener.settimeout(0.2)
    active: Thread | None = None
    finished = Event()
    deadline = 0.0
    while not stop.is_set() or active is not None:
        if active is not None:
            if finished.is_set() or not active.is_alive():
                active.join()
                active = None
            elif monotonic() >= deadline:
                # The daemon worker cannot retain the process. A death during
                # recording leaves the existing durable marker for review.
                return False
        if stop.is_set():
            if active is not None:
                active.join(0.05)
            continue
        try:
            peer, _ = listener.accept()
        except TimeoutError:
            continue
        if stop.is_set():
            peer.close()
            continue
        if active is not None and finished.is_set():
            active.join()
            active = None
        if active is not None:
            with peer, contextlib.suppress(OSError):
                peer.setblocking(False)
                peer.send(json.dumps(error("busy")).encode("ascii") + b"\n")
            continue
        deadline = monotonic() + REQUEST_SECONDS
        finished.clear()
        active = Thread(target=handle, args=(server, peer, finished), daemon=True)
        active.start()
    return True


def _listener(path: Path) -> socket.socket:
    if (
        os.environ.get("LISTEN_PID") != str(os.getpid())
        or os.environ.get("LISTEN_FDS") != "1"
        or os.environ.get("LISTEN_FDNAMES") != "admission"
    ):
        raise ValueError
    listener = socket.socket(fileno=3)
    if (
        listener.family != socket.AF_UNIX
        or listener.type != socket.SOCK_STREAM
        or not listener.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)
        or listener.getsockname() != str(path)
    ):
        listener.close()
        raise ValueError
    os.set_inheritable(listener.fileno(), False)
    return listener


def _client_result(response: dict[str, Any], operation: str) -> dict[str, Any]:
    if type(response.get("version")) is not int or response["version"] != 1:
        raise ValueError
    if response.get("status") == "error":
        exact(response, "version", "status", "code")
        if response["code"] not in (
            "unauthorized",
            "invalid_request",
            "pending_or_unavailable",
            "offline",
            "database_or_hold_unavailable",
            "connection_failed",
            "refused",
            "busy",
        ):
            raise ValueError
        return response
    if response.get("status") != "ok" or response.get("operation") != operation:
        raise ValueError
    if operation == "health":
        exact(
            response,
            "version",
            "status",
            "operation",
            "instance",
            "service_uid",
            "revision",
            "mode",
            "local_state",
            "database",
        )
        uuid(response["instance"])
        if (
            type(response["service_uid"]) is not int
            or response["service_uid"] < 0
            or response["mode"] not in ("diagnostic", "offline")
            or response["local_state"] not in ("pending", "clear")
            or response["database"]
            not in ("pending", "no_visible_hold", "unavailable", "unverified")
            or type(response["revision"]) is not str
            or len(response["revision"]) != 40
            or any(char not in "0123456789abcdef" for char in response["revision"])
        ):
            raise ValueError
    elif operation == "acquire":
        keys = ("acquisition", "request", "session", "attestation")
        exact(response, "version", "status", "operation", *keys)
        for key in keys:
            uuid(response[key])
    elif operation not in {"status", "terms", "execute", "inspect", "reconcile"}:
        raise ValueError
    return response


def client(
    path: Path,
    operation: str,
    intent: str | None = None,
    *,
    attempt: str | None = None,
    authorization: str | None = None,
) -> dict[str, Any]:
    request = {"version": 1, "operation": operation}
    if intent is not None:
        request["intent"] = str(uuid(intent))
    if attempt is not None:
        request["attempt"] = str(uuid(attempt))
    if authorization is not None:
        request["authorization"] = str(uuid(authorization))
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
        peer.settimeout(READ_SECONDS)
        peer.connect(str(path))
        with contextlib.suppress(BrokenPipeError):
            send(peer, request)
        return _client_result(receive(peer, REQUEST_SECONDS + READ_SECONDS), operation)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    server = commands.add_parser("serve")
    server.add_argument("--config", type=Path)
    server.add_argument("--credentials", type=Path)
    modes = server.add_mutually_exclusive_group()
    modes.add_argument("--enable-diagnostic", action="store_true")
    modes.add_argument("--actual-demo", action="store_true")
    modes.add_argument("--reconciliation", action="store_true")
    for action in (
        "health",
        "acquire",
        "status",
        "terms",
        "execute",
        "inspect",
        "reconcile",
    ):
        command = commands.add_parser(action)
        command.add_argument(
            "--socket",
            type=Path,
            default=RECONCILIATION_SOCKET
            if action in ("inspect", "reconcile")
            else SOCKET,
        )
        if action in ("acquire", "terms", "execute"):
            command.add_argument("intent")
        if action == "execute":
            command.add_argument("authorization")
        if action in ("inspect", "reconcile"):
            command.add_argument("attempt")
    args = parser.parse_args()
    if args.command != "serve":
        try:
            if args.command == "execute":
                terms = client(args.socket, "terms", args.intent)
                if (
                    terms.get("status") != "ok"
                    or terms.get("authorization") != str(uuid(args.authorization))
                ):
                    raise ValueError
                print(json.dumps(terms), file=sys.stderr, flush=True)
            response = client(
                args.socket,
                args.command,
                getattr(args, "intent", None),
                attempt=getattr(args, "attempt", None),
                authorization=getattr(args, "authorization", None),
            )
        except (OSError, ValueError, RecursionError):
            response = error("connection_or_request_failed")
        print(json.dumps(response))
        return 0 if response.get("status") == "ok" else 1

    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    warnings.simplefilter("ignore")
    try:
        if os.geteuid() == 0 or any(key.startswith("PG") for key in os.environ):
            raise ValueError
        config_path = args.config or (
            RECONCILIATION_CONFIG if args.reconciliation else CONFIG
        )
        credentials = args.credentials or (
            RECONCILIATION_CREDENTIALS if args.reconciliation else CREDENTIALS
        )
        config = load_config(config_path, os.getegid())
        if (
            os.geteuid() in config.operators
            or Path(sys.prefix) != config.installation
            or not Path(__file__).is_relative_to(config.installation)
        ):
            raise ValueError
        if installed_revision(config.installation) != config.revision:
            raise ValueError
        private_state(config.state_directory, os.geteuid(), os.getegid())
        daemon: RequestServer
        if args.actual_demo or args.reconciliation:
            if config.socket_path != (
                RECONCILIATION_SOCKET if args.reconciliation else SOCKET
            ):
                raise ValueError
            daemon = ActualDemoService(
                config, credentials, os.getegid(), reconciliation=args.reconciliation
            )
        else:
            daemon = DiagnosticServer(
                config, credentials, enabled=args.enable_diagnostic
            )
        stop = Event()

        def shutdown(*_: Any) -> None:
            stop.set()

        signal.signal(signal.SIGTERM, shutdown)
        signal.signal(signal.SIGINT, shutdown)
        with _listener(config.socket_path) as listener:
            if serve(listener, daemon, stop):
                return 0
    except Exception:
        pass
    print("Protected diagnostic service stopped or refused startup", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
