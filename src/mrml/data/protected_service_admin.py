"""Owner-controlled offline deployment checks and service role lifecycle."""

import argparse
import contextlib
import grp
import json
import os
import pwd
import shutil
import stat
import subprocess
import sys
from collections.abc import Iterator
from getpass import getpass
from pathlib import Path
from time import monotonic_ns, time_ns
from typing import Any

import psycopg
from psycopg import sql

from mrml.data._actual_demo_service import (
    RECONCILIATION_CONFIG,
    RECONCILIATION_CREDENTIALS,
    RECONCILIATION_SOCKET,
)
from mrml.data._protected_service_config import (
    ADMIN_UID,
    CONFIG,
    CREDENTIALS,
    SERVICE_ROLE,
    ServiceConfig,
    absolute,
    admin_directory,
    installed_revision,
    json_object,
    load_config,
    private_file,
    private_state,
    uuid,
)
from mrml.data._protected_service_inventory import (
    CONSOLIDATED,
    RECONCILIATION_ROLE,
    catalog_checks,
)
from mrml.data.ig_empirical_policy import SUCCESSOR_CANONICAL, SUCCESSOR_SHA256

_REVISION = "0019_protected_recovery"


def _require_database_identity(db: psycopg.Connection, config: ServiceConfig) -> None:
    endpoint = config.administrator
    if (
        db.info.host != endpoint.host
        or db.info.port != endpoint.port
        or db.info.dbname != config.database
        or db.info.user != endpoint.owner
        or (
            endpoint.tls == "verify-full"
            and (
                not db.pgconn.ssl_in_use
                or db.info.get_parameters().get("sslmode") != "verify-full"
            )
        )
    ):
        raise ValueError("Administrator database endpoint refused")
    identity = db.execute("""
        SELECT current_database(), d.oid, system_identifier::text,
            session_user, current_user, pg_get_userbyid(d.datdba),
            NOT pg_is_in_recovery(), (SELECT rolsuper FROM pg_roles WHERE
                rolname = session_user)
        FROM pg_database d CROSS JOIN pg_control_system()
        WHERE datname = current_database()
    """).fetchone()
    if identity != (
        config.database,
        endpoint.database_oid,
        endpoint.system_identifier,
        endpoint.owner,
        endpoint.owner,
        endpoint.owner,
        True,
        True,
    ):
        raise ValueError("Administrator database identity refused")


@contextlib.contextmanager
def _admin(
    config: ServiceConfig, *, writable: bool = False
) -> Iterator[psycopg.Connection]:
    # Only the administrator's private passfile may come from libpq's
    # environment. For example, PGHOSTADDR would otherwise override DNS.
    if any(key.startswith("PG") and key != "PGPASSFILE" for key in os.environ):
        raise ValueError("Ambient libpq configuration refused")
    endpoint = config.administrator
    with psycopg.connect(
        host=endpoint.host,
        port=endpoint.port,
        user=endpoint.owner,
        dbname=config.database,
        sslmode=endpoint.tls,
        connect_timeout=4,
        options="-c statement_timeout=5000 -c lock_timeout=1500",
        sslrootcert="system" if endpoint.tls == "verify-full" else None,
    ) as db:
        if not writable:
            db.execute("SET TRANSACTION READ ONLY")
        db.execute("SET LOCAL search_path = pg_catalog, pg_temp")
        _require_database_identity(db, config)
        yield db


def role_checks(db: psycopg.Connection, *, deployed: bool) -> dict[str, bool]:
    role_rows = db.execute("""
        SELECT rolname, rolcanlogin, NOT (
            rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls
            OR EXISTS (SELECT FROM pg_auth_members WHERE r.oid IN (member, roleid))
        ), coalesce(rolpassword LIKE 'SCRAM-SHA-256$%', false)
        FROM pg_authid r
        WHERE rolname IN (
            'mrml_runtime', 'mrml_issuer',
            'mrml_admission_service', 'mrml_admission_owner'
        )
    """).fetchall()
    roles = {row[0]: row[1:] for row in role_rows}
    service = roles.get(SERVICE_ROLE)
    owner = roles.get("mrml_admission_owner")
    return {
        "service_login": bool(
            service and service[:2] == (deployed, True) and (not deployed or service[2])
        ),
        "function_owner_no_login": bool(owner and owner[:2] == (False, True)),
        "runtime_and_issuer_attributes": all(
            roles.get(name, (None, False))[1]
            for name in ("mrml_runtime", "mrml_issuer")
        )
        and roles.get("mrml_runtime", (False,))[0],
        **catalog_checks(db, deployed=deployed),
    }


def _scope_matches(db: psycopg.Connection, config: ServiceConfig) -> bool:
    scopes = db.execute(
        """
        SELECT a.id, a.provider, a.environment, a.account_id
        FROM mrml_authority.acquisition_service_scope m
        JOIN public.execution_accounts a ON a.id = m.scope_id
        WHERE m.service_name = %s
    """,
        (SERVICE_ROLE,),
    ).fetchall()
    return scopes == [(config.scope, "IG", "demo", config.account)]


def _revision(db: psycopg.Connection) -> str:
    rows = db.execute("SELECT version_num FROM public.alembic_version").fetchall()
    if rows not in ([(_REVISION,)], [(CONSOLIDATED,)]):
        raise ValueError("Unsupported protected database revision")
    return str(rows[0][0])


def _service_logins(db: psycopg.Connection) -> dict[str, bool]:
    return dict(
        db.execute(
            "SELECT rolname, rolcanlogin FROM pg_roles WHERE rolname IN (%s, %s)",
            (SERVICE_ROLE, RECONCILIATION_ROLE),
        ).fetchall()
    )


def _consolidated_roles(db: psycopg.Connection) -> dict[str, bool]:
    logins = _service_logins(db)
    rows = db.execute(
        """
        SELECT rolname, rolcanlogin, NOT (
            rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls
            OR EXISTS (SELECT FROM pg_auth_members WHERE r.oid IN (member, roleid))
        ), coalesce(rolpassword LIKE 'SCRAM-SHA-256$%%', false)
        FROM pg_authid r WHERE rolname = ANY(%s)
    """,
        (
            [
                SERVICE_ROLE,
                RECONCILIATION_ROLE,
                "mrml_admission_owner",
                "mrml_runtime",
                "mrml_issuer",
            ],
        ),
    ).fetchall()
    return {
        "restricted_role_attributes": len(rows) == 5
        and all(
            clean
            and (not login or scram or name == "mrml_runtime")
            and (name != "mrml_admission_owner" or not login)
            and (name != "mrml_runtime" or login)
            for name, login, clean, scram in rows
        ),
        **catalog_checks(
            db,
            deployed=logins[SERVICE_ROLE],
            consolidated=True,
            reconciliation_login=logins[RECONCILIATION_ROLE],
        ),
    }


def _empirical_policy_matches(db: psycopg.Connection, config: ServiceConfig) -> bool:
    return db.execute("""
        SELECT p.scope_id, p.profile, p.digest, d.canonical
        FROM mrml_authority.mini_policy_approvals p
        JOIN mrml_authority.mini_policy_definitions d ON d.id = p.policy_id
        WHERE p.retired_at IS NULL
    """).fetchall() == [
        (
            config.scope,
            "ig-demo-sek-eurusd-mini-rc1",
            SUCCESSOR_SHA256,
            SUCCESSOR_CANONICAL,
        )
    ]


def _remaining_sessions(db: psycopg.Connection, role: str) -> int:
    db.execute("SELECT pg_stat_clear_snapshot()")
    row = db.execute(
        "SELECT count(*) FROM pg_stat_activity WHERE usename = %s", (role,)
    ).fetchone()
    if row is None:
        raise ValueError
    return int(row[0])


def _role_preconditions(
    db: psycopg.Connection, config: ServiceConfig, role: str
) -> None:
    _require_database_identity(db, config)
    db.execute("SELECT pg_advisory_xact_lock(353510033)")
    if (
        role not in (SERVICE_ROLE, RECONCILIATION_ROLE)
        or _revision(db) != CONSOLIDATED
        or not _scope_matches(db, config)
    ):
        raise ValueError("Consolidated protected role scope refused")


def stage_login(
    db: psycopg.Connection, config: ServiceConfig, role: str, password: str
) -> None:
    _role_preconditions(db, config, role)
    if (
        not password
        or len(password) > 1024
        or password != password.strip()
        or any(ord(char) < 32 or ord(char) == 127 for char in password)
        or _service_logins(db)[role]
        or _remaining_sessions(db, role)
        or not all(_consolidated_roles(db).values())
    ):
        raise ValueError("Service credential staging refused")
    verifier = db.pgconn.encrypt_password(
        password.encode(), role.encode(), b"scram-sha-256"
    )
    db.execute(
        sql.SQL("ALTER ROLE {} PASSWORD {}").format(
            sql.Identifier(role), sql.Literal(verifier.decode("ascii"))
        )
    )


def change_login(
    db: psycopg.Connection, config: ServiceConfig, role: str, *, enabled: bool
) -> None:
    _role_preconditions(db, config, role)
    if enabled:
        if (
            _service_logins(db)[role]
            or _remaining_sessions(db, role)
            or not all(_consolidated_roles(db).values())
            or db.execute(
                "SELECT rolpassword LIKE 'SCRAM-SHA-256$%%' "
                "FROM pg_authid WHERE rolname = %s",
                (role,),
            ).fetchone()
            != (True,)
        ):
            raise ValueError("Service login activation refused")
        db.execute(sql.SQL("ALTER ROLE {} LOGIN").format(sql.Identifier(role)))
        db.execute(
            sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                sql.Identifier(config.database), sql.Identifier(role)
            )
        )
        if not all(_consolidated_roles(db).values()):
            raise ValueError("Activated role catalog verification failed")
    else:
        db.execute(
            sql.SQL("ALTER ROLE {} NOLOGIN PASSWORD NULL").format(sql.Identifier(role))
        )
        db.execute(
            sql.SQL("REVOKE CONNECT ON DATABASE {} FROM {}").format(
                sql.Identifier(config.database), sql.Identifier(role)
            )
        )


def database_checks(
    db: psycopg.Connection, config: ServiceConfig, *, deployed: bool
) -> dict[str, bool]:
    correct_revision = db.execute(
        "SELECT version_num FROM public.alembic_version"
    ).fetchall()
    consolidated = correct_revision == [(CONSOLIDATED,)]
    if not consolidated and correct_revision != [(_REVISION,)]:
        return {"database_revision_0019": False}
    checks = (
        {"database_revision_0040": True, **_consolidated_roles(db)}
        if consolidated
        else {"database_revision_0019": True, **role_checks(db, deployed=deployed)}
    )
    operators = db.execute(
        """
        SELECT principal_id FROM mrml_authority.operator_principals
        WHERE scope_id = %s AND active
    """,
        (config.scope,),
    ).fetchall()
    checks["service_scope"] = _scope_matches(db, config)
    checks["active_operator_principals"] = {row[0] for row in operators} == set(
        config.operators.values()
    )
    checks["account_hold_clear"] = db.execute(
        """
        SELECT NOT EXISTS (
            SELECT FROM mrml_authority.native_recovery_holds h
            WHERE h.scope_id = %s
              AND mrml_authority.native_hold_state(h.id) <> 'cleared'
        )
    """,
        (config.scope,),
    ).fetchone() == (True,)
    checks["legacy_and_native_decision_barriers"] = db.execute("""
        SELECT count(*) = 2
          AND bool_and(convalidated AND pg_get_expr(conbin, conrelid) = 'false')
        FROM pg_constraint WHERE
            (conrelid = 'mrml_authority.operational_decisions'::regclass
                AND conname = 'operational_decisions_disabled')
            OR (conrelid = 'mrml_authority.native_open_decisions'::regclass
                AND conname = 'native_operational_decisions_disabled')
    """).fetchone() == (True,)
    checks["no_operational_policy_or_approval"] = db.execute("""
        SELECT NOT EXISTS (SELECT FROM mrml_authority.mini_policy_approvals)
          AND NOT EXISTS (SELECT FROM mrml_authority.approval_mini_policies)
          AND NOT EXISTS (
            SELECT FROM public.execution_approvals a JOIN public.execution_intents i
              ON i.id = a.intent_id WHERE i.request->>'version' = '2'
          )
    """).fetchone() == (True,)
    if consolidated:
        checks["reviewed_empirical_policy"] = _empirical_policy_matches(db, config)
        checks["no_operational_policy_or_approval"] = db.execute("""
            SELECT NOT EXISTS (SELECT FROM mrml_authority.approval_mini_policies)
              AND NOT EXISTS (
                SELECT FROM public.execution_approvals a JOIN public.execution_intents i
                  ON i.id = a.intent_id WHERE i.request->>'version' = '2'
              )
        """).fetchone() == (True,)
        checks["account_hold_clear"] = db.execute(
            """
            SELECT NOT EXISTS (
                SELECT FROM mrml_authority.native_recovery_holds h
                WHERE h.scope_id = %s
                  AND mrml_authority.native_hold_state(h.id) <> 'cleared'
                  AND NOT (
                    mrml_authority.native_hold_state(h.id) = 'committed'
                    AND (
                      EXISTS (SELECT FROM
                        mrml_authority.empirical_open_reconciliation_results r
                        WHERE r.scope_id = h.scope_id AND r.hold_id = h.id
                          AND mrml_authority.empirical_open_gate_replay(
                            r.claim_id, r.transition_id) IS NOT NULL)
                      OR EXISTS (SELECT FROM mrml_authority.empirical_non_execution n
                        JOIN mrml_authority.dispatch_attempts a ON a.id = n.attempt_id
                        WHERE a.scope_id = h.scope_id AND n.hold_id = h.id
                          AND a.admission_hold_id = h.id
                          AND n.source_digest = a.evidence_digest)
                      OR EXISTS (SELECT FROM mrml_authority.empirical_close_results r
                        WHERE r.scope_id = h.scope_id AND r.hold_id = h.id
                          AND mrml_authority.empirical_close_gate_replay(
                            r.claim_id, r.transition_id) IS NOT NULL)
                    )
                  )
            )
        """,
            (config.scope,),
        ).fetchone() == (True,)
    return checks


def activate(db: psycopg.Connection, config: ServiceConfig) -> None:
    _require_database_identity(db, config)
    db.execute("SELECT pg_advisory_xact_lock(353510033)")
    if (
        not all(database_checks(db, config, deployed=False).values())
        or db.execute("""
            SELECT EXISTS (
                SELECT FROM pg_stat_activity WHERE usename = 'mrml_admission_service'
            )
        """).fetchone()
        != (False,)
        or db.execute("""
            SELECT rolpassword LIKE 'SCRAM-SHA-256$%'
            FROM pg_authid WHERE rolname = 'mrml_admission_service'
        """).fetchone()
        != (True,)
    ):
        raise ValueError
    db.execute("ALTER ROLE mrml_admission_service LOGIN")
    db.execute(
        sql.SQL("GRANT CONNECT ON DATABASE {} TO mrml_admission_service").format(
            sql.Identifier(config.database)
        )
    )
    if not all(role_checks(db, deployed=True).values()):
        raise ValueError


def deactivate(db: psycopg.Connection, config: ServiceConfig) -> None:
    _require_database_identity(db, config)
    db.execute("SELECT pg_advisory_xact_lock(353510033)")
    if db.execute("SELECT version_num FROM public.alembic_version").fetchall() != [
        (_REVISION,)
    ] or not _scope_matches(db, config):
        raise ValueError
    db.execute("ALTER ROLE mrml_admission_service NOLOGIN PASSWORD NULL")
    db.execute(
        sql.SQL("REVOKE CONNECT ON DATABASE {} FROM mrml_admission_service").format(
            sql.Identifier(config.database)
        )
    )


def _installed_tree(installation: Path, revision: str) -> bool:
    return (
        Path(sys.prefix) == installation
        and Path(__file__).is_relative_to(installation)
        and _installation_files(installation, revision)
    )


def _installation_files(installation: Path, revision: str) -> bool:
    admin_directory(installation)

    def inaccessible(error: OSError) -> None:
        raise error

    for directory, dirs, files in os.walk(installation, onerror=inaccessible):
        for name in dirs + files:
            info = (Path(directory) / name).lstat()
            if (
                info.st_uid != ADMIN_UID
                or info.st_mode & 0o022
                or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode))
            ):
                return False
    return installed_revision(installation) == revision


_RECONCILIATION_PROBE = """
import sys
from pathlib import Path
from mrml.data import protected_service, protected_service_admin

root = Path(sys.argv[1])
if Path(sys.prefix) == root and all(
    Path(module.__file__).resolve(strict=True).is_relative_to(root)
    for module in (protected_service, protected_service_admin)
):
    print("verified")
"""


def _reconciliation_installation(
    installation: Path, revision: str, identity: pwd.struct_passwd
) -> bool:
    try:
        if identity.pw_uid == 0 or not _installation_files(installation, revision):
            return False
        result = subprocess.run(
            [
                str(installation / "bin/python"),
                "-I",
                "-B",
                "-c",
                _RECONCILIATION_PROBE,
                str(installation),
            ],
            user=identity.pw_uid,
            group=identity.pw_gid,
            extra_groups=os.getgrouplist(identity.pw_name, identity.pw_gid),
            env={},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=8,
            check=False,
        )
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
    return result.returncode == 0 and result.stdout == b"verified\n"


def _probe(config: ServiceConfig, identity: pwd.struct_passwd) -> dict[str, Any]:
    groups = os.getgrouplist(identity.pw_name, identity.pw_gid)
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-m",
            "mrml.data.protected_service",
            "health",
            "--socket",
            str(config.socket_path),
        ],
        user=identity.pw_uid,
        group=identity.pw_gid,
        extra_groups=groups,
        env={},
        capture_output=True,
        timeout=8,
        check=False,
    )
    if len(result.stdout) > 1024:
        raise ValueError
    return json_object(result.stdout)


_ACCESS_PROBE = """
import os
import sys

configuration, credentials, state, expectation = sys.argv[1:]
files = (configuration, credentials)
if os.access not in os.supports_effective_ids:
    sys.exit(2)
if expectation == "required":
    for path in files:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        os.close(fd)
    fd = os.open(state, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    os.close(fd)
    allowed = os.access(state, os.R_OK | os.W_OK | os.X_OK, effective_ids=True)
else:
    allowed = not any(
        os.access(path, mode, effective_ids=True)
        for path, modes in ((configuration, (os.R_OK, os.W_OK)),
                            (credentials, (os.R_OK, os.W_OK)),
                            (state, (os.R_OK, os.W_OK, os.X_OK)))
        for mode in modes
    )
sys.exit(0 if allowed else 1)
"""


def _access_probe(
    identity: pwd.struct_passwd,
    config: Path,
    credentials: Path,
    state: Path,
    *,
    required: bool,
) -> str:
    # Execute only a trusted OS interpreter, with the subject's full group list.
    # No credential bytes are read. Permission checks include any effective ACLs.
    try:
        result = subprocess.run(
            [
                "/usr/bin/python3",
                "-I",
                "-B",
                "-c",
                _ACCESS_PROBE,
                str(config),
                str(credentials),
                str(state),
                "required" if required else "denied",
            ],
            user=identity.pw_uid,
            group=identity.pw_gid,
            extra_groups=os.getgrouplist(identity.pw_name, identity.pw_gid),
            env={},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return "unverified"
    return "unverified" if result.returncode == 2 else _status(result.returncode == 0)


def _filesystem_access(
    config: ServiceConfig, args: argparse.Namespace, service: pwd.struct_passwd
) -> dict[str, str]:
    def probe(identity: pwd.struct_passwd, *, required: bool = False) -> str:
        # Privileged identities are explicitly outside this negative check.
        if identity.pw_uid == 0 or (not required and identity.pw_uid == service.pw_uid):
            return "failed"
        return _access_probe(
            identity,
            args.config,
            args.credentials,
            config.state_directory,
            required=required,
        )

    try:
        operators = [probe(pwd.getpwuid(uid)) for uid in config.operators]
        operator_status = (
            "failed"
            if "failed" in operators
            else "unverified"
            if "unverified" in operators
            else "observed"
        )
    except KeyError:
        operator_status = "unverified"
    checks = {
        "service_effective_access": probe(service, required=True),
        "operators_effective_denial": operator_status,
    }
    for option, name in (
        (args.runtime_user, "runtime_effective_denial"),
        (args.unauthorized_user, "unauthorized_effective_denial"),
    ):
        try:
            checks[name] = probe(pwd.getpwnam(option)) if option else "unverified"
        except KeyError:
            checks[name] = "unverified"
    return checks


def consolidated_acceptance(
    config: ServiceConfig, args: argparse.Namespace
) -> dict[str, Any]:
    admission = pwd.getpwnam(args.service_user)
    reconciliation = pwd.getpwnam("mrml-reconciliation")
    other = load_config(RECONCILIATION_CONFIG, reconciliation.pw_gid)
    checks: dict[str, str] = {}
    checks["matching_service_scope"] = _status(
        (
            config.revision,
            config.scope,
            config.account,
            config.operators,
            config.database,
            config.host,
            config.port,
            config.tls,
            config.administrator,
        )
        == (
            other.revision,
            other.scope,
            other.account,
            other.operators,
            other.database,
            other.host,
            other.port,
            other.tls,
            other.administrator,
        )
        and other.socket_path == RECONCILIATION_SOCKET
    )
    checks["distinct_service_identities"] = _status(
        admission.pw_uid != reconciliation.pw_uid
        and len({admission.pw_gid, reconciliation.pw_gid, args.socket_gid}) == 3
    )
    pairs = (
        ("admission", admission, reconciliation, config, args.config, args.credentials),
        (
            "reconciliation",
            reconciliation,
            admission,
            other,
            RECONCILIATION_CONFIG,
            RECONCILIATION_CREDENTIALS,
        ),
    )
    for name, identity, counterpart, settings, path, credentials in pairs:
        members = {
            user.pw_name for user in pwd.getpwall() if user.pw_gid == identity.pw_gid
        } | set(grp.getgrgid(identity.pw_gid).gr_mem)
        checks[f"{name}_identity"] = _status(
            identity.pw_uid != 0
            and identity.pw_uid not in config.operators
            and identity.pw_shell
            in ("/usr/sbin/nologin", "/sbin/nologin", "/bin/false")
            and members == {identity.pw_name}
        )
        private_state(settings.state_directory, identity.pw_uid, identity.pw_gid)
        private_file(credentials, identity.pw_gid, read=False)
        checks[f"{name}_installation"] = _status(
            _installed_tree(settings.installation, settings.revision)
            if name == "admission"
            else _reconciliation_installation(
                settings.installation, settings.revision, identity
            )
        )
        admin_directory(settings.socket_path.parent)
        info = settings.socket_path.lstat()
        checks[f"{name}_socket"] = _status(
            info.st_uid == 0
            and info.st_gid == args.socket_gid
            and stat.S_ISSOCK(info.st_mode)
            and stat.S_IMODE(info.st_mode) == 0o660
        )
        checks[f"{name}_counterpart_denial"] = _access_probe(
            counterpart, path, credentials, settings.state_directory, required=False
        )
        checks.update(
            {
                f"{name}_{key}": result
                for key, result in _filesystem_access(
                    settings,
                    argparse.Namespace(
                        config=path,
                        credentials=credentials,
                        runtime_user=args.runtime_user,
                        unauthorized_user=args.unauthorized_user,
                    ),
                    identity,
                ).items()
            }
        )
    with _admin(config) as db:
        if _revision(db) != CONSOLIDATED:
            raise ValueError
        checks.update(
            {
                key: _status(value)
                for key, value in database_checks(db, config, deployed=False).items()
            }
        )
        active = db.execute(
            "SELECT EXISTS(SELECT FROM mrml_authority.empirical_actual_demo_enabled)"
        ).fetchone()
        checks["actual_execution_disabled"] = _status(active == (False,))
        logins = _service_logins(db)
    return {
        "schema": "mrml-consolidated-offline-deployment-v1",
        "revision": config.revision,
        "logins": logins,
        "checks": checks,
    }


def _assert_health(
    response: dict[str, Any], config: ServiceConfig, pending: str, uid: int
) -> str:
    if (
        response.get("version") != 1
        or response.get("status") != "ok"
        or response.get("operation") != "health"
        or response.get("mode") != "offline"
        or response.get("revision") != config.revision
        or response.get("local_state") != pending
        or response.get("service_uid") != uid
        or response.get("database") != "unverified"
    ):
        raise ValueError
    return str(uuid(response.get("instance")))


def acceptance(config: ServiceConfig, args: argparse.Namespace) -> dict[str, Any]:
    checks = dict.fromkeys(
        (
            "installation_ownership",
            "service_identity",
            "private_state",
            "credential_mode",
            "socket_boundary",
            "offline_health",
            "authorized_peers",
            "unauthorized_peer",
            "pending_marker_clear",
            "database_inventory",
            "restart",
            "hba_order",
            "service_password_authentication",
        ),
        "unverified",
    )
    report: dict[str, Any] = {
        "schema": "mrml-protected-service-offline-v1",
        "revision": config.revision,
        "checks": checks,
    }
    try:
        checks["installation_ownership"] = _status(
            _installed_tree(config.installation, config.revision)
        )
    except (OSError, ValueError):
        checks["installation_ownership"] = "failed"
    service = pwd.getpwnam(args.service_user)
    socket_group = args.socket_gid
    credential_members = {
        user.pw_name for user in pwd.getpwall() if user.pw_gid == service.pw_gid
    } | set(grp.getgrgid(service.pw_gid).gr_mem)
    checks["service_identity"] = _status(
        service.pw_uid != 0
        and service.pw_uid not in config.operators
        and service.pw_shell in ("/usr/sbin/nologin", "/sbin/nologin", "/bin/false")
        and service.pw_gid != socket_group
        and credential_members == {service.pw_name}
    )
    pending = "unavailable"
    try:
        private_state(config.state_directory, service.pw_uid, service.pw_gid)
        checks["private_state"] = "observed"
        marker = config.state_directory / "pending-acquisition.json"
        try:
            marker.lstat()
        except FileNotFoundError:
            pending = "clear"
        else:
            pending = "pending"
        checks["pending_marker_clear"] = _status(pending == "clear")
    except (OSError, ValueError):
        checks["private_state"] = "failed"
    try:
        private_file(args.credentials, service.pw_gid, read=False)
        checks["credential_mode"] = "observed"
    except (OSError, ValueError):
        checks["credential_mode"] = "failed"
    try:
        admin_directory(config.socket_path.parent)
        info = config.socket_path.lstat()
        checks["socket_boundary"] = _status(
            info.st_uid == 0
            and info.st_gid == socket_group
            and stat.S_ISSOCK(info.st_mode)
            and stat.S_IMODE(info.st_mode) == 0o660
        )
    except (OSError, ValueError):
        checks["socket_boundary"] = "failed"
    if checks["credential_mode"] == checks["private_state"] == "observed":
        checks.update(_filesystem_access(config, args, service))
    else:
        checks.update(
            dict.fromkeys(
                (
                    "service_effective_access",
                    "operators_effective_denial",
                    "runtime_effective_denial",
                    "unauthorized_effective_denial",
                ),
                "unverified",
            )
        )
    if checks["socket_boundary"] == checks["installation_ownership"] == "observed":
        try:
            instances = {
                _assert_health(
                    _probe(config, pwd.getpwuid(uid)), config, pending, service.pw_uid
                )
                for uid in config.operators
            }
            if len(instances) != 1:
                raise ValueError
            report["instance"] = instances.pop()
            checks["offline_health"] = checks["authorized_peers"] = "observed"
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            checks["offline_health"] = checks["authorized_peers"] = "failed"
        if args.unauthorized_user:
            try:
                outsider = pwd.getpwnam(args.unauthorized_user)
                if outsider.pw_uid in config.operators or outsider.pw_uid == 0:
                    raise ValueError
                result = _probe(config, outsider)
                checks["unauthorized_peer"] = _status(
                    result == {"version": 1, "status": "error", "code": "unauthorized"}
                )
            except (OSError, ValueError, KeyError, subprocess.SubprocessError):
                checks["unauthorized_peer"] = "failed"
    if args.previous:
        try:
            with args.previous.open("rb") as file:
                previous = json_object(file.read(8193))
            checks["restart"] = _status(
                previous.get("schema") == report["schema"]
                and previous.get("revision") == report["revision"]
                and previous["checks"].get("offline_health") == "observed"
                and previous["checks"].get("pending_marker_clear")
                == checks["pending_marker_clear"]
                == "observed"
                and uuid(previous["instance"]) != uuid(report["instance"])
            )
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            RecursionError,
            AttributeError,
        ):
            checks["restart"] = "failed"
    try:
        with _admin(config) as db:
            inventory = database_checks(db, config, deployed=True)
        checks.update({name: _status(value) for name, value in inventory.items()})
        checks["database_inventory"] = _status(all(inventory.values()))
    except (OSError, ValueError, psycopg.Error):
        checks["database_inventory"] = "failed"
    return report


def _status(value: bool) -> str:
    return "observed" if value else "failed"


def inventory(directories: list[Path]) -> dict[str, Any]:
    """Inspect known directories in caller order without opening marker contents."""
    observations: list[dict[str, int | str]] = []
    for directory in directories:
        try:
            path = absolute(str(directory))
            if path.parent != Path("/"):
                admin_directory(path.parent)
            fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                try:
                    os.stat(
                        "pending-acquisition.json", dir_fd=fd, follow_symlinks=False
                    )
                except FileNotFoundError:
                    state = "clear"
                else:
                    state = "unresolved"
            finally:
                os.close(fd)
        except (OSError, ValueError):
            state = "unavailable"
        observations.append({"index": len(observations) + 1, "state": state})
    return {"schema": "mrml-protected-marker-inventory-v1", "directories": observations}


def timing(config: ServiceConfig, *, synchronization: bool = True) -> dict[str, Any]:
    report: dict[str, Any] = {
        "schema": "mrml-protected-service-timing-v1",
        "local_sync": "unverified",
        "quantitative_reference": "unverified",
        "postgres": "unverified",
        "broker": "unverified",
        "local_samples": [],
        "postgres_samples": [],
    }
    # Monotonic brackets bound the local wall read, independent of synchronization.
    for _ in range(3):
        before = monotonic_ns()
        wall = time_ns()
        report["local_samples"].append([before, wall, monotonic_ns()])
    if synchronization and (
        binary := shutil.which("timedatectl", path="/usr/bin:/bin")
    ):
        try:
            sync = subprocess.run(
                [binary, "show", "-p", "NTPSynchronized", "--value"],
                capture_output=True,
                timeout=2,
                check=False,
            )
            if sync.returncode == 0 and sync.stdout.strip() in (b"yes", b"no"):
                report["local_sync"] = (
                    "synchronized"
                    if sync.stdout.strip() == b"yes"
                    else "unsynchronized"
                )
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        with _admin(config) as db:
            for _ in range(3):
                tick, wall = monotonic_ns(), time_ns()
                row = db.execute("SELECT clock_timestamp()").fetchone()
                end_wall, end_tick = time_ns(), monotonic_ns()
                if row is None:
                    raise ValueError
                report["postgres_samples"].append(
                    {
                        "start_monotonic_ns": tick,
                        "start_wall_ns": wall,
                        "database_wall": row[0].isoformat(),
                        "end_wall_ns": end_wall,
                        "end_monotonic_ns": end_tick,
                    }
                )
        report["postgres"] = "observed"
    except (OSError, ValueError, psycopg.Error):
        report["postgres"] = "failed"
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=CONFIG)
    parser.add_argument("--service-user", default="mrml-admission")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "check-consolidated"):
        check = commands.add_parser(name)
        check.add_argument("--credentials", type=Path, default=CREDENTIALS)
        check.add_argument("--socket-gid", type=int, required=True)
        check.add_argument("--unauthorized-user")
        check.add_argument("--runtime-user")
        if name == "check":
            check.add_argument("--previous", type=Path)
    commands.add_parser("activate")
    commands.add_parser("deactivate")
    commands.add_parser("timing")
    for action in ("stage-login", "enable-login", "revoke-login", "login-status"):
        commands.add_parser(action).add_argument(
            "role", choices=(SERVICE_ROLE, RECONCILIATION_ROLE)
        )
    markers = commands.add_parser("inventory")
    markers.add_argument("directories", type=Path, nargs="+")
    args = parser.parse_args()
    try:
        if os.geteuid() != 0:
            raise ValueError
        if args.command == "inventory":
            report = inventory(args.directories)
            print(json.dumps(report, sort_keys=True))
            return (
                0
                if all(row["state"] == "clear" for row in report["directories"])
                else 1
            )
        identity = pwd.getpwnam(args.service_user)
        config = load_config(args.config, identity.pw_gid)
        if args.command == "check":
            report = acceptance(config, args)
        elif args.command == "check-consolidated":
            report = consolidated_acceptance(config, args)
        elif args.command == "timing":
            report = timing(config)
        elif args.command.endswith("-login") or args.command == "login-status":
            if not _installed_tree(config.installation, config.revision):
                raise ValueError
            if args.command == "stage-login":
                if not sys.stdin.isatty() or not sys.stderr.isatty():
                    raise ValueError
                password = getpass("Database password: ")
                if password != getpass("Confirm database password: "):
                    raise ValueError
                with _admin(config, writable=True) as db:
                    stage_login(db, config, args.role, password)
                del password
            elif args.command in ("enable-login", "revoke-login"):
                with _admin(config, writable=True) as db:
                    change_login(
                        db, config, args.role, enabled=args.command == "enable-login"
                    )
            with _admin(config) as db:
                if _revision(db) != CONSOLIDATED or not _scope_matches(db, config):
                    raise ValueError
                report = {
                    "role": args.role,
                    "login_enabled": _service_logins(db)[args.role],
                    "remaining_sessions": _remaining_sessions(db, args.role),
                    "checks": {
                        key: _status(value)
                        for key, value in _consolidated_roles(db).items()
                    },
                }
        else:
            with _admin(config, writable=True) as db:
                if args.command == "activate":
                    activate(db, config)
                else:
                    deactivate(db, config)
            report = {
                "schema": "mrml-protected-role-deployment-v1",
                "result": "login_enabled"
                if args.command == "activate"
                else "login_disabled",
            }
            if args.command == "deactivate":
                report["service_shutdown"] = report["remaining_sessions"] = "unverified"
        print(json.dumps(report, sort_keys=True))
        return 1 if "failed" in report.get("checks", {}).values() else 0
    except Exception:
        print(
            json.dumps({"schema": "mrml-protected-deployment-v1", "result": "failed"})
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
