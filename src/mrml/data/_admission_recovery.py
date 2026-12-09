"""Internal exact readback for parked admission.

The parked worker uses scoped database readback for protected native markers.
Historical administrative rehearsals retain their original snapshot queries.
"""

import fcntl
import json
import os
import stat
from collections.abc import Callable, Iterator, Mapping
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import mkstemp
from typing import Any, TextIO
from uuid import UUID

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import NullPool


class AdmissionRecoveryPending(RuntimeError):
    """The original transaction requires reconciliation."""


# One scoped snapshot. Return the PostgreSQL canonical JSONB text as bytes via
# ASCII JSON framing, so Python never rounds numbers in the evidence document.
SNAPSHOT = text("""
    SELECT jsonb_build_array(
        to_jsonb(d), to_jsonb(c), to_jsonb(t),
        to_jsonb(r) - 'native_decision_id' - 'empirical_decision_id'
            - 'legacy_authorization_id',
        to_jsonb(j) - 'native_decision_id' - 'empirical_decision_id', to_jsonb(e),
        to_jsonb(a), to_jsonb(b), to_jsonb(i), to_jsonb(p), to_jsonb(o),
        to_jsonb(s), to_jsonb(u) - 'active'
    )::text
    FROM mrml_authority.operational_decisions d
    JOIN mrml_authority.trusted_acquisitions c
        ON c.scope_id = d.scope_id AND c.id = d.acquisition_id
    JOIN mrml_authority.acquisition_attestations t
        ON t.scope_id = d.scope_id AND t.id = d.attestation_id
    JOIN public.execution_reservations r
        ON r.scope_id = d.scope_id AND r.id = d.reservation_id
    JOIN public.execution_claims j
        ON j.scope_id = d.scope_id AND j.id = d.claim_id
    JOIN public.execution_evidence e
        ON e.scope_id = d.scope_id AND e.intent_id = j.intent_id AND e.id = j.id
    JOIN public.execution_approvals a
        ON a.scope_id = d.scope_id AND a.authorization_id = d.authorization_id
    JOIN mrml_authority.approval_principals b
        ON b.scope_id = d.scope_id AND b.authorization_id = d.authorization_id
    JOIN mrml_authority.operator_principals u
        ON u.scope_id = d.scope_id AND u.principal_id = b.principal_id
    JOIN public.execution_intents i ON i.scope_id = d.scope_id AND i.id = d.intent_id
    JOIN public.broker_observations p
        ON p.scope_id = d.scope_id AND p.id = d.positions_id
    JOIN public.broker_observations o ON o.scope_id = d.scope_id AND o.id = d.orders_id
    JOIN public.execution_accounts s ON s.id = d.scope_id
    WHERE d.id = :decision AND d.scope_id = :scope AND d.intent_id = :intent
        AND d.principal_id = :principal AND j.id = :claim AND c.id = :acquisition
        AND t.id = :attestation AND t.request_id = :request AND t.session_id = :session
""")


NATIVE_SNAPSHOT = text("""
    SELECT jsonb_build_array(
        to_jsonb(d) - 'guarded_write_at', to_jsonb(n),
        to_jsonb(r) - 'empirical_decision_id' - 'legacy_authorization_id',
        to_jsonb(j) - 'empirical_decision_id', to_jsonb(e),
        to_jsonb(a), to_jsonb(b), to_jsonb(i), to_jsonb(p), to_jsonb(o),
        to_jsonb(s), to_jsonb(u) - 'active', to_jsonb(ap), to_jsonb(pd),
        to_jsonb(pa) - 'retired_at' - 'retired_by'
    )::text
    FROM mrml_authority.native_open_decisions d
    JOIN mrml_authority.native_evidence n ON n.id = d.native_id
    JOIN public.execution_reservations r ON r.id = d.reservation_id
    JOIN public.execution_claims j ON j.id = d.claim_id
    JOIN public.execution_evidence e ON e.id = j.id
    JOIN public.execution_approvals a ON a.authorization_id = d.authorization_id
    JOIN mrml_authority.approval_principals b
        ON b.authorization_id = d.authorization_id
    JOIN mrml_authority.operator_principals u
        ON u.scope_id = d.scope_id AND u.principal_id = b.principal_id
    JOIN public.execution_intents i ON i.id = d.intent_id
    JOIN public.broker_observations p ON p.id = d.positions_id
    JOIN public.broker_observations o ON o.id = d.orders_id
    JOIN public.execution_accounts s ON s.id = d.scope_id
    JOIN mrml_authority.approval_mini_policies ap
        ON ap.authorization_id = d.authorization_id
    JOIN mrml_authority.mini_policy_definitions pd ON pd.id = d.policy_id
    JOIN mrml_authority.mini_policy_approvals pa ON pa.policy_id = pd.id
    WHERE d.id = :decision AND d.scope_id = :scope AND d.intent_id = :intent
        AND d.principal_id = :principal AND j.id = :claim AND n.id = :attestation
        AND n.acquisition_id = :acquisition AND n.request_id = :request
        AND n.session_id = :session AND n.evidence_sha256 = :sha256
""")


PROTECTED_NATIVE_SNAPSHOT = text("""
    SELECT mrml_acquisition_api.read_native_open(
        :decision, :scope, :intent, :principal, :claim, :attestation,
        :acquisition, :request, :session, :sha256
    )
""")


def establish_pending(marker: Path, record: Mapping[str, object]) -> None:
    _require_private_directory(marker.parent)
    descriptor = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, "w", encoding="ascii") as file:
        sync_record(file, record)
    sync_directory(marker.parent)


def _require_private_directory(directory: Path) -> None:
    info = directory.lstat()
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.geteuid()
        or info.st_mode & 0o077
    ):
        raise AdmissionRecoveryPending("Admission recovery directory is unavailable")


def sync_directory(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def sync_record(file: TextIO, record: Mapping[str, object]) -> None:
    json.dump(
        dict(record), file, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    )
    file.flush()
    os.fsync(file.fileno())


def retain_expected(marker: Path, record: Mapping[str, object]) -> None:
    """Replace the existing pending marker with the exact precommit context."""
    _require_private_directory(marker.parent)
    descriptor, filename = mkstemp(dir=marker.parent)
    temporary = Path(filename)
    try:
        with os.fdopen(descriptor, "w", encoding="ascii") as file:
            sync_record(file, record)
        os.replace(temporary, marker)
        sync_directory(marker.parent)
    finally:
        temporary.unlink(missing_ok=True)


def readback(
    primary: Engine, marker: Path, principal: UUID, *, version: int = 1
) -> UUID:
    """Return verified durable identity while preserving the pending hold marker.

    Marker clearance requires a separately reviewed service lifecycle.
    """
    try:
        with _locked_marker(marker) as (expected, check):
            if (
                expected is None
                or expected["version"] != version
                or expected["principal"] != str(principal)
            ):
                raise AdmissionRecoveryPending
            actual = _read_primary(primary, expected)
            check()
            if actual is not None and actual == expected["snapshot"]:
                return UUID(expected["decision"])
    except (OSError, SQLAlchemyError, ValueError, KeyError, TypeError):
        # Do not let connection or filesystem details surface in a service API.
        pass
    raise AdmissionRecoveryPending("Admission outcome could not be verified")


@contextmanager
def _locked_directory(directory: Path) -> Iterator[None]:
    _require_private_directory(directory)
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if (
            info.st_uid != os.geteuid()
            or info.st_mode & 0o077
            or not os.path.samestat(directory.lstat(), info)
        ):
            raise AdmissionRecoveryPending("Admission recovery directory changed")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
        if not os.path.samestat(directory.lstat(), info):
            raise AdmissionRecoveryPending("Admission recovery directory changed")
    finally:
        os.close(fd)


@contextmanager
def _locked_marker(
    marker: Path,
) -> Iterator[tuple[dict[str, Any] | None, Callable[..., None]]]:
    _require_private_directory(marker.parent)
    descriptor = os.open(marker, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, encoding="ascii") as file:
        info = os.fstat(file.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.geteuid()
            or info.st_mode & 0o077
        ):
            raise PermissionError("Invalid private admission marker")
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise AdmissionRecoveryPending("Admission marker is locked") from None

        def check(path: Path = marker, *, linked: bool = False) -> None:
            current = path.lstat()
            if not os.path.samestat(current, info) or (
                not linked and current.st_ctime_ns != info.st_ctime_ns
            ):
                raise AdmissionRecoveryPending(
                    "Admission marker changed during recovery"
                )

        check()
        try:
            record = json.load(file)
        except ValueError:
            record = None
        yield (record if isinstance(record, dict) else None), check


@contextmanager
def _fresh_primary(primary: Engine, *, read_only: bool = False) -> Iterator[Connection]:
    # Reconnect physically, without reusing the original transaction or pool.
    recovery = create_engine(
        primary.url,
        poolclass=NullPool,
        connect_args={"connect_timeout": 2},
        hide_parameters=True,
    )
    try:
        with recovery.begin() as conn:
            conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
            if read_only:
                conn.exec_driver_sql("SET TRANSACTION READ ONLY")
            conn.exec_driver_sql("SET LOCAL lock_timeout = '2s'")
            conn.exec_driver_sql("SET LOCAL statement_timeout = '4s'")
            conn.exec_driver_sql("SET LOCAL synchronous_commit = on")
            conn.exec_driver_sql("SET LOCAL timezone = 'UTC'")
            if conn.scalar(text("SELECT pg_is_in_recovery()")) is not False:
                raise AdmissionRecoveryPending("Recovery requires the writable primary")
            yield conn
    finally:
        recovery.dispose()


def _read_primary(primary: Engine, expected: Mapping[str, object]) -> str | None:
    with _fresh_primary(primary, read_only=True) as conn:
        version = expected["version"]
        if type(version) is not int:
            raise AdmissionRecoveryPending
        query = {
            1: SNAPSHOT,
            2: NATIVE_SNAPSHOT,
            3: PROTECTED_NATIVE_SNAPSHOT,
            4: PROTECTED_NATIVE_SNAPSHOT,
        }[version]
        snapshot: str | None = conn.scalar(query, expected)
        return snapshot


_INSPECT = text("SELECT mrml_acquisition_api.inspect_native_hold(:scope, :hold)")
_ESTABLISH = text("""
    SELECT mrml_acquisition_api.establish_native_hold(
        CAST(:context AS jsonb), CAST(:xid AS xid8), :backend
    )
""")
_RECOVER = text("""
    SELECT mrml_acquisition_api.recover_native_hold(
        :scope, :hold, CAST(:context AS jsonb), :snapshot
    )
""")


def establish_account_hold(
    primary: Engine, context: Mapping[str, Any], backend: int
) -> None:
    identity = {"scope": UUID(context["scope"]), "hold": UUID(context["hold"])}
    try:
        with _fresh_primary(primary) as conn:
            if (
                conn.scalar(
                    _ESTABLISH,
                    {
                        "context": json.dumps(context),
                        "xid": context["xid"],
                        "backend": backend,
                    },
                )
                != identity["hold"]
            ):
                raise AdmissionRecoveryPending
        with _fresh_primary(primary, read_only=True) as conn:
            if conn.scalar(_INSPECT, identity) != {
                "context": context,
                "state": "pending",
            }:
                raise AdmissionRecoveryPending
    except (SQLAlchemyError, OSError):
        raise AdmissionRecoveryPending(
            "Native account hold establishment unconfirmed"
        ) from None


def recover_account_hold(primary: Engine, marker: Path, scope: UUID) -> str:
    """Standalone recovery serializes with admission and marker disposition."""
    try:
        with _locked_directory(marker.parent):
            return recover_locked_account_hold(primary, marker, scope)
    except OSError:
        raise AdmissionRecoveryPending(
            "Admission recovery directory unavailable"
        ) from None


def recover_locked_account_hold(
    primary: Engine, marker: Path, scope: UUID, *, require_snapshot: bool = False
) -> str:
    """Recover while the caller owns the directory lock."""
    try:
        with ExitStack() as locks:
            try:
                record, check = locks.enter_context(_locked_marker(marker))
            except OSError:
                record, check = None, None
            if record is not None and record.get("version") in (1, 2, 3):
                raise AdmissionRecoveryPending(
                    "Historical admission marker requires separate review"
                )
            hold: UUID | None = None
            snapshot: str | None = None
            if record is not None:
                try:
                    hold = UUID(record["hold"])
                except (ValueError, KeyError, TypeError, AttributeError):
                    record = None
                else:
                    value = record.pop("snapshot", None)
                    snapshot = value if isinstance(value, str) else None
            if require_snapshot and snapshot is None:
                raise AdmissionRecoveryPending(
                    "Original admission snapshot unavailable"
                )
            with _fresh_primary(primary) as conn:
                info = conn.scalar(_INSPECT, {"scope": scope, "hold": hold})
                if info is None:
                    raise AdmissionRecoveryPending("Native account hold unavailable")
                state = conn.scalar(
                    _RECOVER,
                    {
                        "scope": scope,
                        "hold": UUID(info["context"]["hold"]),
                        "context": None if record is None else json.dumps(record),
                        "snapshot": snapshot,
                    },
                )
                if not isinstance(state, str):
                    raise AdmissionRecoveryPending("Native recovery state unavailable")
                if check is not None:
                    check()
            if check is not None:
                check()
            return state
    except (SQLAlchemyError, OSError):
        raise AdmissionRecoveryPending("Native account recovery unconfirmed") from None


def archive_cleared_marker(
    primary: Engine, marker: Path, scope: UUID, hold: UUID
) -> Path:
    """Archive only the exact locally retained marker for a durably cleared hold."""
    archive = marker.with_name(f"cleared-admission-{hold}.json")
    try:
        with _locked_directory(marker.parent), ExitStack() as locks:
            try:
                record, check = locks.enter_context(_locked_marker(marker))
                matching_path = marker
            except FileNotFoundError:
                record, check = locks.enter_context(_locked_marker(archive))
                matching_path = archive
            if record is None:
                raise AdmissionRecoveryPending("Native marker disposition refused")
            record.pop("snapshot", None)
            with _fresh_primary(primary, read_only=True) as conn:
                info = conn.scalar(_INSPECT, {"scope": scope, "hold": hold})
                if info != {"context": record, "state": "cleared"}:
                    raise AdmissionRecoveryPending("Native marker disposition refused")
            check()
            if matching_path == marker:
                try:
                    os.link(marker, archive, follow_symlinks=False)
                except FileExistsError:
                    if not os.path.samestat(marker.lstat(), archive.lstat()):
                        raise AdmissionRecoveryPending(
                            "Native marker archive conflicts"
                        ) from None
                sync_directory(marker.parent)
                check(archive, linked=True)
                check(marker, linked=True)
                marker.unlink()
                sync_directory(marker.parent)
    except (OSError, SQLAlchemyError, ValueError):
        raise AdmissionRecoveryPending(
            "Native marker disposition unconfirmed"
        ) from None
    return archive
