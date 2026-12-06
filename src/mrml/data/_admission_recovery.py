"""Internal exact readback for parked admission.

The parked worker uses scoped database readback for version 3 markers.
Historical administrative rehearsals retain their original snapshot queries.
"""

import fcntl
import json
import os
import stat
from collections.abc import Mapping
from pathlib import Path
from tempfile import mkstemp
from typing import TextIO
from uuid import UUID

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import NullPool


class AdmissionRecoveryPending(RuntimeError):
    """The original transaction requires reconciliation."""


# One scoped snapshot. Return the PostgreSQL canonical JSONB text as bytes via
# ASCII JSON framing, so Python never rounds numbers in the evidence document.
SNAPSHOT = text("""
    SELECT jsonb_build_array(
        to_jsonb(d), to_jsonb(c), to_jsonb(t), to_jsonb(r) - 'native_decision_id',
        to_jsonb(j) - 'native_decision_id', to_jsonb(e),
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
        to_jsonb(d) - 'guarded_write_at', to_jsonb(n), to_jsonb(r),
        to_jsonb(j), to_jsonb(e),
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
        _require_private_directory(marker.parent)
        descriptor = os.open(marker, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, encoding="ascii") as file:
            info = os.fstat(file.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.geteuid()
                or info.st_mode & 0o077
            ):
                raise AdmissionRecoveryPending
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            expected = json.load(file)
            if expected["version"] != version or expected["principal"] != str(
                principal
            ):
                raise AdmissionRecoveryPending
            actual = _read_primary(primary, expected)
            if actual is None or actual != expected["snapshot"]:
                raise AdmissionRecoveryPending
            if not os.path.samestat(marker.lstat(), info):
                raise AdmissionRecoveryPending
            return UUID(expected["decision"])
    except (OSError, SQLAlchemyError, ValueError, KeyError, TypeError):
        # Do not let connection or filesystem details surface in a service API.
        pass
    raise AdmissionRecoveryPending("Admission outcome could not be verified")


def _read_primary(primary: Engine, expected: Mapping[str, object]) -> str | None:
    # Use a fresh physical session and confirm that it is on the writable primary.
    recovery = create_engine(
        primary.url, poolclass=NullPool, connect_args={"connect_timeout": 2}
    )
    try:
        with recovery.connect() as conn:
            conn.exec_driver_sql("SET TRANSACTION READ ONLY")
            conn.exec_driver_sql("SET LOCAL statement_timeout = '2s'")
            conn.exec_driver_sql("SET LOCAL timezone = 'UTC'")
            if conn.scalar(text("SELECT pg_is_in_recovery()")):
                raise AdmissionRecoveryPending
            version = expected["version"]
            if type(version) is not int:
                raise AdmissionRecoveryPending
            query = {1: SNAPSHOT, 2: NATIVE_SNAPSHOT, 3: PROTECTED_NATIVE_SNAPSHOT}[
                version
            ]
            snapshot: str | None = conn.scalar(query, expected)
            return snapshot
    finally:
        recovery.dispose()
