"""Owner-controlled offline deployment checks and role lifecycle for revision 0019."""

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
from pathlib import Path
from time import monotonic_ns, time_ns
from typing import Any

import psycopg
from psycopg import sql

from mrml.data._protected_service_config import (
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

_REVISION = "0019_protected_recovery"
_API = {
    "resolve_intent(uuid)",
    "record_capture(uuid,uuid,uuid,uuid,uuid,uuid,text)",
    "resolve_native_intent(uuid,uuid)",
    "record_native_capture(uuid,uuid,uuid,text,text)",
    "native_open_inputs(uuid,uuid)",
    "write_native_open(uuid,uuid,uuid,uuid,uuid,uuid,text,uuid,uuid,"
    "timestamp with time zone,timestamp with time zone,timestamp with time zone,text)",
    "read_native_open(uuid,uuid,uuid,uuid,uuid,uuid,uuid,uuid,uuid,text)",
    "establish_native_hold(jsonb,xid8,integer)",
    "inspect_native_hold(uuid,uuid)",
    "recover_native_hold(uuid,uuid,jsonb,text)",
}


@contextlib.contextmanager
def _admin(
    config: ServiceConfig, *, writable: bool = False
) -> Iterator[psycopg.Connection]:
    with psycopg.connect(
        dbname=config.database,
        connect_timeout=4,
        options="-c statement_timeout=5000 -c lock_timeout=1500",
    ) as db:
        if not writable:
            db.execute("SET TRANSACTION READ ONLY")
        db.execute("SET LOCAL search_path = pg_catalog, pg_temp")
        if db.execute(
            """
            SELECT NOT pg_is_in_recovery() AND current_database() = %s
              AND session_user = current_user AND pg_get_userbyid(datdba) = session_user
              AND (SELECT rolsuper FROM pg_roles WHERE rolname = session_user)
            FROM pg_database WHERE datname = current_database()
        """,
            (config.database,),
        ).fetchone() != (True,):
            raise ValueError
        yield db


def role_checks(db: psycopg.Connection, *, deployed: bool) -> dict[str, bool]:
    role_rows = db.execute("""
        SELECT rolname, rolcanlogin, NOT (
            rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls
            OR EXISTS (SELECT FROM pg_auth_members WHERE r.oid IN (member, roleid))
            OR (rolname = 'mrml_admission_service' AND EXISTS (
                SELECT FROM pg_shdepend WHERE refclassid = 'pg_authid'::regclass
                    AND refobjid = r.oid AND deptype = 'o'
            ))
        ), has_database_privilege(oid, current_database(), 'CONNECT'),
        NOT has_database_privilege(oid, current_database(), 'CREATE,TEMP'),
        rolpassword LIKE 'SCRAM-SHA-256$%%'
        FROM pg_authid r
        WHERE rolname IN ('mrml_admission_service', 'mrml_admission_owner')
    """).fetchall()
    roles = {row[0]: row[1:] for row in role_rows}
    service = roles.get(SERVICE_ROLE)
    owner = roles.get("mrml_admission_owner")
    routines = db.execute("""
        SELECT p.oid::regprocedure::text, n.nspname, p.prosecdef,
            pg_get_userbyid(p.proowner)
        FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname NOT IN ('pg_catalog', 'information_schema')
          AND left(n.nspname, 3) <> 'pg_'
          AND has_function_privilege('mrml_admission_service', p.oid, 'EXECUTE')
    """).fetchall()
    function_names = {row[0].removeprefix("mrml_acquisition_api.") for row in routines}
    return {
        "service_login": bool(
            service
            and service[:4] == (deployed, True, deployed, True)
            and (not deployed or service[4])
        ),
        "function_owner_no_login": bool(
            owner and owner[:4] == (False, True, False, True)
        ),
        "protected_api_allowlist": function_names == _API
        and all(
            row[1:] == ("mrml_acquisition_api", True, "mrml_admission_owner")
            for row in routines
        ),
        "no_direct_authority": db.execute(
            """
            SELECT NOT EXISTS (
                SELECT FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname NOT IN ('pg_catalog', 'information_schema')
                    AND left(n.nspname, 3) <> 'pg_'
                    AND CASE WHEN c.relkind = 'S' THEN
                        has_sequence_privilege(%(service)s, c.oid,
                            'USAGE,SELECT,UPDATE')
                    WHEN c.relkind IN ('r','p','v','m','f') THEN
                        has_table_privilege(%(service)s, c.oid,
                            'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
                        OR has_any_column_privilege(%(service)s, c.oid,
                            'SELECT,INSERT,UPDATE,REFERENCES')
                    ELSE false END
            ) AND NOT EXISTS (
                SELECT FROM pg_namespace n
                WHERE n.nspname NOT IN ('pg_catalog','information_schema')
                    AND left(n.nspname, 3) <> 'pg_'
                    AND (
                        has_schema_privilege(%(service)s, n.oid, 'CREATE')
                        OR has_schema_privilege(%(service)s, n.oid, 'USAGE')
                            <> (n.nspname = 'mrml_acquisition_api')
                    )
            )
        """,
            {"service": SERVICE_ROLE},
        ).fetchone()
        == (True,),
    }


def database_checks(
    db: psycopg.Connection, config: ServiceConfig, *, deployed: bool
) -> dict[str, bool]:
    correct_revision = db.execute(
        "SELECT version_num FROM public.alembic_version"
    ).fetchall()
    if correct_revision != [(_REVISION,)]:
        return {"database_revision_0019": False}
    checks = {"database_revision_0019": True, **role_checks(db, deployed=deployed)}
    scopes = db.execute(
        """
        SELECT a.id, a.provider, a.environment, a.account_id
        FROM mrml_authority.acquisition_service_scope m
        JOIN public.execution_accounts a ON a.id = m.scope_id
        WHERE m.service_name = %s
    """,
        (SERVICE_ROLE,),
    ).fetchall()
    operators = db.execute(
        """
        SELECT principal_id FROM mrml_authority.operator_principals
        WHERE scope_id = %s AND active
    """,
        (config.scope,),
    ).fetchall()
    checks["service_scope"] = scopes == [(config.scope, "IG", "demo", config.account)]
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
    guards = db.execute("""
        SELECT n.nspname, c.relname, t.tgname
        FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE t.tgenabled IN ('O','A') AND NOT t.tgisinternal
          AND t.tgname IN ('broker_claim_successive_admission', 'refuse_native_claim',
            'protect_native_claim_event', 'fence_native_decision')
    """).fetchall()
    checks["claim_and_recovery_guards"] = set(guards) == {
        ("public", "execution_claims", "broker_claim_successive_admission"),
        ("public", "execution_claims", "refuse_native_claim"),
        ("public", "execution_evidence", "protect_native_claim_event"),
        ("mrml_authority", "native_open_decisions", "fence_native_decision"),
    }
    checks["no_operational_policy_or_approval"] = db.execute("""
        SELECT NOT EXISTS (SELECT FROM mrml_authority.mini_policy_approvals)
          AND NOT EXISTS (SELECT FROM mrml_authority.approval_mini_policies)
          AND NOT EXISTS (
            SELECT FROM public.execution_approvals a JOIN public.execution_intents i
              ON i.id = a.intent_id WHERE i.request->>'version' = '2'
          )
    """).fetchone() == (True,)
    return checks


def activate(db: psycopg.Connection, config: ServiceConfig) -> None:
    db.execute("SELECT pg_advisory_xact_lock(353510033)")
    if (
        not all(database_checks(db, config, deployed=False).values())
        or db.execute("SELECT version_num FROM public.alembic_version").fetchall()
        != [(_REVISION,)]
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
    db.execute("SELECT pg_advisory_xact_lock(353510033)")
    if db.execute("SELECT version_num FROM public.alembic_version").fetchall() != [
        (_REVISION,)
    ]:
        raise ValueError
    db.execute("ALTER ROLE mrml_admission_service NOLOGIN PASSWORD NULL")
    db.execute(
        sql.SQL("REVOKE CONNECT ON DATABASE {} FROM mrml_admission_service").format(
            sql.Identifier(config.database)
        )
    )


def _installed_tree(installation: Path, revision: str) -> bool:
    admin_directory(installation)
    if Path(sys.prefix) != installation or not Path(__file__).is_relative_to(
        installation
    ):
        return False

    def inaccessible(error: OSError) -> None:
        raise error

    for directory, dirs, files in os.walk(installation, onerror=inaccessible):
        for name in dirs + files:
            info = (Path(directory) / name).lstat()
            if (
                info.st_uid != 0
                or info.st_mode & 0o022
                or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode))
            ):
                return False
    return installed_revision(installation) == revision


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
    check = commands.add_parser("check")
    check.add_argument("--credentials", type=Path, default=CREDENTIALS)
    check.add_argument("--socket-gid", type=int, required=True)
    check.add_argument("--unauthorized-user")
    check.add_argument("--previous", type=Path)
    commands.add_parser("activate")
    commands.add_parser("deactivate")
    commands.add_parser("timing")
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
        elif args.command == "timing":
            report = timing(config)
        else:
            with _admin(config, writable=True) as db:
                if args.command == "activate":
                    activate(db, config)
                else:
                    deactivate(db, config)
            report = {
                "schema": "mrml-protected-role-deployment-v1",
                "result": args.command,
            }
        print(json.dumps(report, sort_keys=True))
        return 1 if "failed" in report.get("checks", {}).values() else 0
    except Exception:
        print(
            json.dumps({"schema": "mrml-protected-deployment-v1", "result": "failed"})
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
