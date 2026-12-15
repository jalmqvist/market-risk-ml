"""Fixed, best-effort journal events for authorized diagnostic acquisitions."""

import hashlib
import json
import re
import socket
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

import psycopg
from requests.exceptions import RequestException

from mrml.broker.approval import ApprovalRefused
from mrml.data.ig import (
    IGAuthenticationError,
    IGError,
    IGMalformedResponse,
    IGSessionError,
    IGTransportError,
    _native_wire_constant,
    _native_wire_object,
)
from mrml.data.protected_acquisition import (
    AcquisitionRefused,
    AcquisitionWriteUnconfirmed,
)


class Stage(StrEnum):
    LOCAL_STATE = "local_state"
    DATABASE_HOLD = "database_hold"
    INTENT_RESOLUTION = "intent_resolution"
    RESTRICTED_INTENT = "restricted_intent"
    BROKER_CLIENT = "broker_client"
    BROKER_AUTHENTICATION = "broker_authentication"
    BROKER_COLLECTION = "broker_collection"
    NORMALIZATION = "normalization"
    EVIDENCE = "evidence"
    RECORDING_WINDOW = "recording_window"
    PRIVATE_MARKER = "private_marker"
    DATABASE_RECORDING = "database_recording"
    COMMIT = "commit"
    FINALIZATION = "finalization"
    RESPONSE = "response"
    INTERNAL = "internal"


class Failure(StrEnum):
    REFUSED = "refused"
    DATABASE_ERROR = "database_error"
    AUTHENTICATION = "authentication"
    SESSION_OR_SCOPE = "session_or_scope"
    BROKER_TRANSPORT = "broker_transport"
    BROKER_RESPONSE = "broker_response"
    BROKER_ERROR = "broker_error"
    INVALID_DATA = "invalid_data"
    CLOCK_REGRESSION = "clock_regression"
    WINDOW_EXPIRED = "window_expired"
    IO_ERROR = "io_error"
    UNCONFIRMED = "unconfirmed"
    UNEXPECTED = "unexpected"


_ERROR_BODY_PARSE_LIMIT = 8192
_ERROR_CODE = re.compile(r"error\.[A-Za-z0-9][A-Za-z0-9._-]{0,121}", re.ASCII)


class ClockRegression(AcquisitionRefused):
    """The protected recording clock regressed."""


class WindowExpired(AcquisitionRefused):
    """The protected recording window expired."""


_FAILURE_TYPES = (
    (ClockRegression, Failure.CLOCK_REGRESSION),
    (WindowExpired, Failure.WINDOW_EXPIRED),
    (AcquisitionWriteUnconfirmed, Failure.UNCONFIRMED),
    ((AcquisitionRefused, ApprovalRefused), Failure.REFUSED),
    (IGAuthenticationError, Failure.AUTHENTICATION),
    (IGSessionError, Failure.SESSION_OR_SCOPE),
    (IGMalformedResponse, Failure.BROKER_RESPONSE),
    ((IGTransportError, RequestException), Failure.BROKER_TRANSPORT),
    (IGError, Failure.BROKER_ERROR),
    (psycopg.Error, Failure.DATABASE_ERROR),
    ((KeyError, TypeError, ValueError), Failure.INVALID_DATA),
    (OSError, Failure.IO_ERROR),
)


def classify(error: Exception) -> Failure:
    for kind, failure in _FAILURE_TYPES:
        if issubclass(type(error), kind):
            return failure
    return Failure.UNEXPECTED


def _journal(stage: Stage, failure: Failure) -> None:
    recording = {
        Stage.PRIVATE_MARKER: "review_required",
        Stage.DATABASE_RECORDING: "review_required",
        Stage.COMMIT: "commit_unconfirmed",
        Stage.FINALIZATION: "commit_acknowledged",
        Stage.RESPONSE: "commit_acknowledged",
    }.get(stage, "not_started")
    message = (
        "MESSAGE=mrml_protected_acquisition_failure version=1 "
        f"stage={stage.value} failure={failure.value} "
        f"recording={recording} retry_authorized=false\n"
        "PRIORITY=4\n"
    )
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as journal:
        journal.sendto(
            message.encode("ascii"), socket.MSG_DONTWAIT, "/run/systemd/journal/socket"
        )


def report(stage: Stage, failure: Failure) -> None:
    # Called only with internal enum members. A full, absent or inaccessible
    # journal must never block the worker, change the response, or log an error.
    with suppress(Exception):
        _journal(stage, failure)


def _ig_error_code(body: bytes) -> str | None:
    if type(body) is not bytes or len(body) > _ERROR_BODY_PARSE_LIMIT:
        return None
    try:
        value = json.loads(
            body.decode("utf-8"),
            object_pairs_hook=_native_wire_object,
            parse_constant=_native_wire_constant,
        )
    except (UnicodeDecodeError, ValueError, RecursionError):
        return None
    if type(value) is not dict or type(value.get("errorCode")) is not str:
        return None
    code = value["errorCode"]
    return code if _ERROR_CODE.fullmatch(code) else None


def report_mutation_http_error(
    attempt: UUID, operation: str, status: int, body: bytes
) -> None:
    """Best-effort sanitized response detail; never an execution classification."""
    with suppress(Exception):
        if (
            type(attempt) is not UUID
            or operation not in {"OPEN", "CLOSE"}
            or type(status) is not int
            or not 100 <= status <= 599
            or status == 200
            or type(body) is not bytes
        ):
            return
        try:
            error_code = _ig_error_code(body)
        except Exception:
            error_code = None
        digest = hashlib.sha256(body).hexdigest()
        message = (
            "MESSAGE=ig_mutation_http_error version=1 "
            f"attempt_id={attempt} operation={operation} http_status={status} "
            f"error_code={error_code or 'null'} response_sha256={digest}\n"
            "PRIORITY=4\n"
        )
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as journal:
            journal.sendto(
                message.encode("ascii"),
                socket.MSG_DONTWAIT,
                "/run/systemd/journal/socket",
            )


@dataclass
class _Attempt:
    stage: Stage = Stage.LOCAL_STATE
    failure: Failure | None = None


_attempt: ContextVar[_Attempt | None] = ContextVar("protected_attempt", default=None)


def reach(stage: Stage) -> None:
    attempt = _attempt.get()
    if attempt is not None:
        attempt.stage = stage


def retain_classification(error: Exception) -> None:
    """Retain only the classification where the original error is suppressed."""
    attempt = _attempt.get()
    if attempt is not None:
        attempt.failure = classify(error)


def refuse() -> None:
    attempt = _attempt.get()
    if attempt is not None:
        report(attempt.stage, attempt.failure or Failure.REFUSED)


@contextmanager
def observe() -> Iterator[None]:
    attempt = _Attempt()
    token = _attempt.set(attempt)
    try:
        yield
    except Exception as error:
        report(attempt.stage, attempt.failure or classify(error))
        raise
    finally:
        _attempt.reset(token)
