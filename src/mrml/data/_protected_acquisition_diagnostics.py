"""Fixed, best-effort journal events for authorized diagnostic acquisitions."""

import socket
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass
from enum import StrEnum

import psycopg
from requests.exceptions import RequestException

from mrml.broker.approval import ApprovalRefused
from mrml.data.ig import (
    IGAuthenticationError,
    IGError,
    IGMalformedResponse,
    IGSessionError,
    IGTransportError,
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
