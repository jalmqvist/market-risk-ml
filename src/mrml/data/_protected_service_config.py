"""Administrator-installed configuration for the diagnostic socket service."""

import ipaddress
import json
import os
import re
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

from psycopg.conninfo import make_conninfo

from mrml.data.ig_eurusd_mini import MINI
from mrml.data.ig_mini_risk import MiniRiskPolicy
from mrml.data.protected_native_acquisition import ProtectedNativeAcquisitionConfig
from mrml.data.protected_native_evidence import decode_policy

SERVICE_ROLE = "mrml_admission_service"
CONFIG = Path("/etc/mrml/admission/service.json")
CREDENTIALS = Path("/etc/mrml/admission/credentials.json")
ADMIN_UID = 0


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def json_object(raw: bytes) -> dict[str, Any]:
    value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    if not isinstance(value, dict):
        raise ValueError
    return value


def exact(value: Any, *keys: str) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != set(keys):
        raise ValueError
    return value


def uuid(value: Any) -> UUID:
    if type(value) is not str:
        raise ValueError
    result = UUID(value)
    if not result.int or str(result) != value:
        raise ValueError
    return result


def absolute(value: Any) -> Path:
    if type(value) is not str or "\x00" in value or ".." in value.split("/"):
        raise ValueError
    path = Path(value)
    if not path.is_absolute() or path.anchor != "/" or path == Path("/"):
        raise ValueError
    return path


def token(value: Any, pattern: str) -> str:
    if type(value) is not str or not re.fullmatch(pattern, value, re.ASCII):
        raise ValueError
    return value


def _admin_directory(fd: int) -> None:
    info = os.fstat(fd)
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != ADMIN_UID
        or info.st_mode & 0o022
    ):
        raise ValueError


@contextmanager
def _admin_open(
    path: Path, *, directory: bool, root: Path = Path("/")
) -> Iterator[int]:
    """Walk held parent descriptors, rejecting symlinks and writable ancestors."""
    parts = absolute(str(path)).parts[1:]
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(root, flags)
    try:
        _admin_directory(fd)
        for part in parts[:-1]:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
            _admin_directory(fd)
        child = os.open(
            parts[-1],
            flags if directory else os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
            dir_fd=fd,
        )
        try:
            if directory:
                _admin_directory(child)
            yield child
        finally:
            os.close(child)
    finally:
        os.close(fd)


def admin_directory(path: Path) -> None:
    with _admin_open(path, directory=True):
        pass


def installed_revision(path: Path) -> str:
    with _admin_open(path / "REVISION", directory=False) as fd:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != ADMIN_UID
            or info.st_mode & 0o022
            or info.st_size != 41
        ):
            raise ValueError
        with os.fdopen(os.dup(fd), "rb") as file:
            data = file.read(42)
        return token(data.decode("ascii"), r"[0-9a-f]{40}\n").rstrip("\n")


def private_file(path: Path, gid: int, *, read: bool, limit: int = 32768) -> bytes:
    with _admin_open(path, directory=False) as fd:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != ADMIN_UID
            or info.st_gid != gid
            or stat.S_IMODE(info.st_mode) != 0o640
            or info.st_nlink != 1
        ):
            raise ValueError
        if not read:
            return b""
        with os.fdopen(os.dup(fd), "rb") as file:
            data = file.read(limit + 1)
        if len(data) > limit:
            raise ValueError
        return data


def private_state(path: Path, uid: int, gid: int) -> None:
    if path.parent != Path("/"):
        admin_directory(path.parent)
    info = path.lstat()
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != uid
        or info.st_gid != gid
        or stat.S_IMODE(info.st_mode) != 0o700
    ):
        raise ValueError


@dataclass(frozen=True, repr=False)
class AdministratorEndpoint:
    host: str
    port: int
    tls: str
    owner: str
    system_identifier: str
    database_oid: int


@dataclass(frozen=True, repr=False)
class ServiceConfig:
    revision: str
    installation: Path
    socket_path: Path
    state_directory: Path
    scope: UUID
    account: str
    operators: dict[int, UUID]
    policy: MiniRiskPolicy
    database: str
    host: str
    port: int
    tls: str
    administrator: AdministratorEndpoint

    def _dsn(self, role: str, password: str) -> str:
        return make_conninfo(
            host=self.host,
            port=self.port,
            dbname=self.database,
            user=role,
            password=password,
            sslmode=self.tls,
            **({"sslrootcert": "system"} if self.tls == "verify-full" else {}),
        )

    def reconciliation_dsn(self, path: Path, gid: int) -> str:
        from mrml.data._protected_service_inventory import RECONCILIATION_ROLE

        try:
            parts = exact(
                json_object(private_file(path, gid, read=True, limit=8192)),
                "database_password",
            )
            password = parts["database_password"]
            _secret(password)
            return self._dsn(RECONCILIATION_ROLE, password)
        except (OSError, ValueError, RecursionError):
            raise ValueError("Protected reconciliation credentials refused") from None

    def acquisition(self, path: Path, gid: int) -> ProtectedNativeAcquisitionConfig:
        try:
            parts = exact(
                json_object(private_file(path, gid, read=True, limit=8192)),
                "database_password",
                "ig_key",
                "ig_username",
                "ig_password",
            )
            for secret in parts.values():
                _secret(secret)
            if not parts["ig_key"].isascii():
                raise ValueError
            dsn = self._dsn(SERVICE_ROLE, parts["database_password"])
            return ProtectedNativeAcquisitionConfig(
                dsn,
                self.account,
                parts["ig_key"],
                parts["ig_username"],
                parts["ig_password"],
                self.operators,
                self.state_directory,
                self.policy,
                self.scope,
            )
        except (OSError, ValueError, RecursionError):
            raise ValueError("Protected credentials refused") from None


def _secret(value: Any) -> None:
    if (
        type(value) is not str
        or not value.strip()
        or value != value.strip()
        or len(value) > 1024
        or any(ord(char) < 32 or ord(char) == 127 for char in value)
    ):
        raise ValueError


def database_host(value: Any) -> tuple[str, bool]:
    host = token(value, r"[a-zA-Z0-9][a-zA-Z0-9.:-]{0,252}|::[0-9a-fA-F:]+")
    try:
        return host, ipaddress.ip_address(host).is_loopback
    except ValueError:
        return token(host, r"[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}"), False


def validate_transport(port: Any, tls: Any, loopback: bool) -> None:
    if (
        type(port) is not int
        or not 1 <= port <= 65535
        or not (tls == "verify-full" or tls == "disable" and loopback)
    ):
        raise ValueError


def load_config(path: Path, gid: int) -> ServiceConfig:
    try:
        data = exact(
            json_object(private_file(path, gid, read=True)),
            "version",
            "revision",
            "installation",
            "socket",
            "state",
            "scope",
            "account",
            "profile",
            "operators",
            "policy",
            "policy_digest",
            "database",
            "administrator",
        )
        if type(data["version"]) is not int or data["version"] != 1:
            raise ValueError
        if data["profile"] != f"IG/demo/{MINI.epic}" or not data["operators"]:
            raise ValueError
        if not isinstance(data["operators"], dict) or len(data["operators"]) > 32:
            raise ValueError
        operators = {
            int(token(uid, r"[1-9][0-9]{0,9}")): uuid(principal)
            for uid, principal in data["operators"].items()
        }
        if max(operators) >= 2**32 - 1 or len(set(operators.values())) != len(
            operators
        ):
            raise ValueError
        db = exact(data["database"], "name", "host", "port", "sslmode")
        host, loopback = database_host(db["host"])
        validate_transport(db["port"], db["sslmode"], loopback)
        admin = exact(
            data["administrator"],
            "host",
            "port",
            "sslmode",
            "owner",
            "system_identifier",
            "database_oid",
        )
        admin_host = admin["host"]
        if type(admin_host) is not str:
            raise ValueError
        if admin_host.startswith("/"):
            if str(absolute(admin_host)) != admin_host:
                raise ValueError
            admin_loopback = True
            if admin["sslmode"] != "disable":
                raise ValueError
        else:
            admin_host, admin_loopback = database_host(admin_host)
        validate_transport(admin["port"], admin["sslmode"], admin_loopback)
        system_identifier = token(admin["system_identifier"], r"[1-9][0-9]{0,19}")
        oid = admin["database_oid"]
        if (
            int(system_identifier) >= 2**64
            or type(oid) is not int
            or not 0 < oid < 2**32
        ):
            raise ValueError
        administrator = AdministratorEndpoint(
            admin_host,
            admin["port"],
            admin["sslmode"],
            token(admin["owner"], r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,62}"),
            system_identifier,
            oid,
        )
        policy = decode_policy(data["policy"], data["policy_digest"])
        return ServiceConfig(
            token(data["revision"], r"[0-9a-f]{40}"),
            absolute(data["installation"]),
            absolute(data["socket"]),
            absolute(data["state"]),
            uuid(data["scope"]),
            token(data["account"], r"[A-Za-z0-9_-]{1,64}"),
            operators,
            policy,
            token(db["name"], r"[a-zA-Z0-9_]{1,63}"),
            host,
            db["port"],
            db["sslmode"],
            administrator,
        )
    except (OSError, TypeError, ValueError, AttributeError, RecursionError):
        raise ValueError("Protected service configuration refused") from None
