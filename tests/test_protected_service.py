"""Linux peers, isolated configuration and disposable PostgreSQL deployment."""

import json
import os
import socket
import subprocess
import sys
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import psycopg
import pytest
from psycopg.conninfo import make_conninfo
from sqlalchemy import create_engine, text
from test_ig_mini_risk import POLICY, native_v2_payload
from test_postgres_roles import assert_denied, provision
from test_postgres_roles import isolated_db as isolated_db  # noqa: F401
from test_protected_native_evidence import native_db as native_db  # noqa: F401
from test_protected_native_evidence import stored_evidence, transport

from mrml.data import _native_admission as admission
from mrml.data import _protected_service_config as protected_config
from mrml.data import protected_native_acquisition as native
from mrml.data import protected_service as service
from mrml.data import protected_service_admin as admin
from mrml.data._protected_service_inventory import catalog_checks, catalog_inventory
from mrml.data.protected_native_evidence import (
    BLOCKERS,
    decode_native_evidence,
    encode_policy,
    policy_digest,
)

pytestmark = pytest.mark.skipif(
    not hasattr(socket, "SO_PEERCRED"), reason="requires Linux Unix peer credentials"
)


def metadata(path, *, account="DEMO123", operators=None, scope=None, url=None):
    administrator = protected_config.AdministratorEndpoint(
        "127.0.0.1", 5432, "disable", "postgres", "1", 1
    )
    if url is not None:
        with psycopg.connect(
            url.set(drivername="postgresql").render_as_string(False)
        ) as db:
            system_id, oid = db.execute("""
                SELECT system_identifier::text, oid
                FROM pg_control_system(), pg_database WHERE datname = current_database()
            """).fetchone()
        administrator = replace(
            administrator,
            host=url.host,
            port=url.port,
            owner=url.username,
            system_identifier=system_id,
            database_oid=oid,
        )
    return protected_config.ServiceConfig(
        "a" * 40,
        Path("/opt/mrml-admission"),
        path / "socket",
        path,
        scope or uuid4(),
        account,
        operators or {os.geteuid(): uuid4()},
        POLICY,
        "mrml" if url is None else url.database,
        "127.0.0.1" if url is None else url.host,
        5432 if url is None else url.port,
        "disable",
        administrator,
    )


@contextmanager
def listening(server):
    with TemporaryDirectory(prefix="mrml-sock-") as directory:
        path = Path(directory) / "s"
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
            listener.bind(str(path))
            listener.listen(8)
            stop = Event()
            thread = Thread(target=service.serve, args=(listener, server, stop))
            thread.start()
            try:
                yield path
            finally:
                stop.set()
                thread.join(6)
                assert not thread.is_alive()


def wire(path, payload):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
        peer.settimeout(4)
        peer.connect(str(path))
        peer.sendall(payload)
        return service.receive(peer, 4)


@pytest.fixture
def offline(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "private_file", lambda *a, **kw: b"")
    monkeypatch.setattr(service, "private_state", lambda *a: None)
    config = metadata(tmp_path)
    return service.DiagnosticServer(config, tmp_path / "secret")


def test_offline_socket_health_and_unmapped_kernel_peer(offline, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Offline service touched a credentialed dependency")

    monkeypatch.setattr(native, "IGClient", forbidden)
    monkeypatch.setattr(psycopg, "connect", forbidden)
    with listening(offline) as path:
        health = service.client(path, "health")
        assert health["mode"] == "offline"
        assert health["database"] == "unverified"
        assert health["service_uid"] == os.geteuid()
        assert service.client(path, "acquire", str(uuid4()))["code"] == "offline"
    other_uid = os.geteuid() + 1
    other = service.DiagnosticServer(
        replace(offline.config, operators={other_uid: uuid4()}), Path("/unused")
    )
    with listening(other) as path:
        assert service.client(path, "health") == service.error("unauthorized")


@pytest.mark.parametrize(
    "payload",
    [
        b'{"version":1,"operation":"health","uid":1000}\n',
        b'{"version":1,"operation":"acquire","principal":"caller","intent":"bogus"}\n',
        b'{"version":1,"operation":"acquire","intent":"bogus"}\n',
        b'{"version":1,"operation":"acquire","intent":"00000000-0000-0000-0000-000000000000"}\n',
        b'{"version":1,"version":1,"operation":"health"}\n',
        b'{"version":true,"operation":"health"}\n',
        b'{"version":2,"operation":"health"}\n',
        b'{"version":1,"operation":"clear"}\n',
        b'{"version":1,"operation":"dispatch"}\n',
        b'{"version":1,"operation":"admit"}\n',
        b"{invalid\n",
        b" " * service.FRAME_LIMIT + b"\n",
    ],
)
def test_socket_rejects_bad_frames_and_authority_operations(offline, payload):
    with listening(offline) as path:
        assert wire(path, payload) == service.error("invalid_request")


def test_busy_connection_is_refused_without_dispatch(offline, monkeypatch):
    entered, finish = Event(), Event()
    request = offline.request

    def paused(peer):
        entered.set()
        assert finish.wait(3)
        return request(peer)

    monkeypatch.setattr(offline, "request", paused)
    with listening(offline) as path:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
            peer.connect(str(path))
            service.send(peer, {"version": 1, "operation": "health"})
            assert entered.wait(2)
            try:
                assert service.client(path, "health") == service.error("busy")
            finally:
                finish.set()
            assert service.receive(peer, 3)["status"] == "ok"


@pytest.fixture
def protected_files(tmp_path, monkeypatch):
    uid, gid = os.geteuid(), os.getegid()
    monkeypatch.setattr(protected_config, "ADMIN_UID", uid)
    original = protected_config._admin_open

    def confined(path, *, directory):
        return original(path, directory=directory, root=tmp_path)

    monkeypatch.setattr(protected_config, "_admin_open", confined)
    config = {
        "version": 1,
        "revision": "a" * 40,
        "installation": "/opt/admission",
        "socket": "/run/admission.sock",
        "state": "/var/lib/admission",
        "scope": str(uuid4()),
        "account": "DEMO123",
        "profile": "IG/demo/CS.D.EURUSD.CEEM.IP",
        "operators": {"1001": str(uuid4())},
        "policy": encode_policy(POLICY),
        "policy_digest": policy_digest(POLICY),
        "database": {
            "name": "mrml",
            "host": "127.0.0.1",
            "port": 5432,
            "sslmode": "disable",
        },
        "administrator": {
            "host": "/var/run/postgresql",
            "port": 5432,
            "sslmode": "disable",
            "owner": "postgres",
            "system_identifier": "123",
            "database_oid": 456,
        },
    }
    folder = tmp_path / "admission"
    folder.mkdir(mode=0o700)
    file = folder / "service.json"
    file.touch(mode=0o640)
    file.chmod(0o640)
    file.write_text(json.dumps(config))
    return file, config, gid


@pytest.mark.parametrize(
    "fault",
    [
        "mode",
        "owner",
        "symlink",
        "parent_symlink",
        "parent_writable",
        "scope",
        "digest",
        "live",
        "operator",
        "db",
    ],
)
def test_protected_configuration_rejects_unsafe_inputs(
    protected_files, monkeypatch, fault
):
    file, config, gid = protected_files
    path = Path("/admission/service.json")
    assert protected_config.load_config(path, gid).policy == POLICY
    if fault == "mode":
        file.chmod(0o644)
    elif fault == "owner":
        monkeypatch.setattr(protected_config, "ADMIN_UID", os.geteuid() + 1)
    elif fault == "symlink":
        target = file.rename(file.with_suffix(".original"))
        file.symlink_to(target)
    elif fault == "parent_symlink":
        target = file.parent.rename(file.parent.with_name("original"))
        file.parent.symlink_to(target)
    elif fault == "parent_writable":
        file.parent.chmod(0o770)
    else:
        changes = {
            "scope": {"scope": "unreviewed"},
            "digest": {"policy_digest": "0" * 64},
            "live": {"profile": "IG/live/CS.D.EURUSD.CEEM.IP"},
            "operator": {"operators": {"0": str(uuid4())}},
            "db": {"database": config["database"] | {"host": "untrusted.test"}},
        }
        file.write_text(json.dumps(config | changes[fault]))
    with pytest.raises(ValueError, match="Protected service configuration refused"):
        protected_config.load_config(path, gid)


def test_secrets_and_error_messages_are_sanitized(
    protected_files, offline, monkeypatch
):
    file, _, gid = protected_files
    config = protected_config.load_config(Path("/admission/service.json"), gid)
    credentials = file.with_name("credentials.json")
    credentials.touch(mode=0o640)
    credentials.chmod(0o640)
    credentials.write_text(
        json.dumps(
            {
                "database_password": "synthetic-secret",
                "ig_key": "synthetic-key",
                "ig_username": "synthetic-user",
                "ig_password": "synthetic-password",
            }
        )
    )
    values = config.acquisition(Path("/admission/credentials.json"), gid)
    assert "synthetic-secret" not in repr(values)
    credentials.write_text('{"database_password":"synthetic-secret"}')
    with pytest.raises(ValueError, match="^Protected credentials refused$") as caught:
        config.acquisition(Path("/admission/credentials.json"), gid)
    assert "synthetic-secret" not in str(caught.value)

    dsn = config.reconciliation_dsn(Path("/admission/credentials.json"), gid)
    assert "user=mrml_reconciliation_service" in dsn
    credentials.write_text(
        '{"database_password":"synthetic-secret","ig_key":"unexpected"}'
    )
    with pytest.raises(
        ValueError, match="Protected reconciliation credentials refused"
    ):
        config.reconciliation_dsn(Path("/admission/credentials.json"), gid)

    def unexpected(_):
        raise RuntimeError("synthetic-secret")

    monkeypatch.setattr(offline, "request", unexpected)
    with listening(offline) as path:
        assert service.client(path, "health") == service.error("refused")


def test_timing_separates_measured_and_unavailable_evidence(tmp_path, monkeypatch):
    @contextmanager
    def unavailable(*_):
        raise OSError
        yield

    monkeypatch.setattr(admin, "_admin", unavailable)
    report = admin.timing(metadata(tmp_path), synchronization=False)
    assert report["local_sync"] == report["quantitative_reference"] == "unverified"
    assert report["broker"] == "unverified"
    assert report["postgres"] == "failed"
    assert all(
        0 < before <= after and wall > 0
        for before, wall, after in report["local_samples"]
    )


# These tests verify the reviewed deployment inventory pinned to revision 0019.
@pytest.mark.parametrize("native_db", ["0019_protected_recovery"], indirect=True)
def test_deployed_login_and_diagnostic_recording(native_db, monkeypatch, tmp_path):
    owner, url, _, _, intent, scope, acquisition = native_db
    config = metadata(
        acquisition.state_directory,
        account=acquisition.account_id,
        operators=dict(acquisition.operators),
        scope=scope,
        url=url,
    )
    with psycopg.connect(
        url.set(drivername="postgresql").render_as_string(False)
    ) as db:
        admin.deactivate(db, config)
    provision(owner)
    with psycopg.connect(
        url.set(drivername="postgresql").render_as_string(False)
    ) as db:
        db.execute("SET LOCAL password_encryption = 'scram-sha-256'")
        db.execute("ALTER ROLE mrml_admission_service PASSWORD 'synthetic-only'")
        staged_checks = admin.database_checks(db, config, deployed=False)
        assert all(staged_checks.values()), staged_checks
        admin.activate(db, config)
        assert all(admin.database_checks(db, config, deployed=True).values())
        db.execute("CREATE SEQUENCE public.protected_service_test_seq")
    with pytest.raises(psycopg.Error, match="Unsafe existing role"):
        provision(owner)
    login = create_engine(
        url.set(username="mrml_admission_service", password="synthetic-only")
    )
    try:
        for statement in (
            "SELECT count(*) FROM mrml_authority.native_evidence",
            "SELECT nextval('public.protected_service_test_seq')",
            "SELECT mrml_authority.clear_native_hold(NULL, NULL, NULL)",
            "CREATE TEMP TABLE forbidden(test integer)",
            "CREATE SCHEMA forbidden",
        ):
            assert_denied(login, statement)
    finally:
        login.dispose()

    monkeypatch.setattr(service, "private_state", lambda *a: None)
    monkeypatch.setattr(
        protected_config.ServiceConfig,
        "acquisition",
        lambda settings, *args: replace(
            acquisition,
            database_dsn=make_conninfo(
                acquisition.database_dsn, password="synthetic-only"
            ),
            expected_scope=settings.scope,
        ),
    )
    if url.password:
        passfile = tmp_path / "admin-passfile"
        passfile.write_text(
            f"{url.host}:{url.port}:{url.database}:{url.username}:{url.password}\n"
        )
        passfile.chmod(0o600)
        monkeypatch.setenv("PGPASSFILE", str(passfile))
    timings = admin.timing(config, synchronization=False)
    assert timings["postgres"] == "observed"
    assert timings["broker"] == "unverified"
    assert len(timings["postgres_samples"]) == 3
    assert all(
        sample["end_monotonic_ns"] >= sample["start_monotonic_ns"]
        for sample in timings["postgres_samples"]
    )
    assert admission._clock_error() is None
    wire_ig = transport(monkeypatch, market=native_v2_payload())
    wrong_scope = service.DiagnosticServer(
        replace(config, scope=uuid4()), Path("/unused"), enabled=True
    )
    with listening(wrong_scope) as path:
        assert service.client(path, "acquire", str(intent.id)) == service.error(
            "refused"
        )
    assert not wire_ig.calls
    with listening(wrong_scope) as path:
        assert service.client(path, "health")["database"] == "no_visible_hold"
    daemon = service.DiagnosticServer(config, Path("/unused"), enabled=True)
    with owner.begin() as conn:
        conn.exec_driver_sql("DELETE FROM mrml_authority.acquisition_service_scope")
    with listening(daemon) as path:
        assert service.client(path, "health")["database"] == "no_visible_hold"
        assert service.client(path, "acquire", str(intent.id)) == service.error(
            "refused"
        )
    assert not wire_ig.calls
    with owner.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO mrml_authority.acquisition_service_scope VALUES "
                "('mrml_admission_service', :scope)"
            ),
            {"scope": scope},
        )
    with listening(daemon) as path:
        assert service.client(path, "health")["database"] == "no_visible_hold"
        assert not wire_ig.calls
        result = service.client(path, "acquire", str(intent.id))
    assert result["status"] == "ok"
    row = stored_evidence(owner)
    recorded = decode_native_evidence(row.canonical_evidence, row.evidence_sha256)
    assert recorded.blockers == BLOCKERS
    assert {
        key: result[key] for key in ("acquisition", "request", "session", "attestation")
    } == {
        "acquisition": str(row.acquisition_id),
        "request": str(row.request_id),
        "session": str(row.session_id),
        "attestation": str(row.id),
    }
    assert recorded.identity.intent_id == intent.id
    assert wire_ig.calls[0]["method"] == "POST"
    assert all(call["method"] == "GET" for call in wire_ig.calls[1:])
    assert not (config.state_directory / "pending-acquisition.json").exists()

    def uncertain(*_):
        raise psycopg.OperationalError("uncertain synthetic-private-error")

    monkeypatch.setattr(native, "_record_native_capture", uncertain)
    wire_ig = transport(monkeypatch, market=native_v2_payload())
    with listening(daemon) as path:
        assert service.client(path, "acquire", str(intent.id)) == service.error(
            "pending_or_unavailable"
        )
    marker = config.state_directory / "pending-acquisition.json"
    original_bytes = marker.read_bytes()
    count = len(wire_ig.calls)
    restarted = service.DiagnosticServer(config, Path("/unused"), enabled=True)
    with listening(restarted) as path:
        assert service.client(path, "health")["local_state"] == "pending"
        assert service.client(path, "acquire", str(intent.id)) == service.error(
            "pending_or_unavailable"
        )
    assert marker.read_bytes() == original_bytes
    assert len(wire_ig.calls) == count
    with owner.connect() as conn:
        assert (
            conn.scalar(
                text("SELECT count(*) FROM mrml_authority.native_recovery_holds")
            )
            == 0
        )
    with owner.begin() as conn:
        conn.execute(
            text("""
            INSERT INTO mrml_authority.native_recovery_holds
            (id, scope_id, service_name, original_xid, request_context)
            VALUES (:hold, :scope, 'mrml_admission_service', pg_current_xact_id(), '{}')
        """),
            {"hold": uuid4(), "scope": scope},
        )
    with listening(daemon) as path:
        assert service.client(path, "health")["database"] == "pending"
    assert marker.read_bytes() == original_bytes

    with psycopg.connect(
        url.set(drivername="postgresql").render_as_string(False)
    ) as db:
        admin.deactivate(db, config)
        assert all(admin.role_checks(db, deployed=False).values())
    provision(owner)


def test_marker_inventory_reports_unavailable_and_preserves_marker(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(admin, "admin_directory", lambda path: None)
    clean = tmp_path / "clean"
    clean.mkdir()
    held = tmp_path / "held"
    held.mkdir()
    marker = held / "pending-acquisition.json"
    marker.write_text("private historical marker", encoding="ascii")
    link = tmp_path / "link"
    link.symlink_to(held)
    result = admin.inventory([clean, held, link, tmp_path / "absent"])
    assert [row["state"] for row in result["directories"]] == [
        "clear",
        "unresolved",
        "unavailable",
        "unavailable",
    ]
    assert "private historical marker" not in repr(result)
    assert marker.read_text(encoding="ascii") == "private historical marker"


def test_diagnostic_health_reports_database_unavailable(offline, monkeypatch):
    def unavailable(*_):
        raise psycopg.OperationalError("private database detail")

    offline.enabled = True
    monkeypatch.setattr(offline, "local_state", lambda: "clear")
    monkeypatch.setattr(offline, "_inspect_database", unavailable)
    with listening(offline) as path:
        assert service.client(path, "health")["database"] == "unavailable"
        assert service.client(path, "acquire", str(uuid4())) == service.error(
            "database_or_hold_unavailable"
        )


@pytest.mark.parametrize("native_db", ["0019_protected_recovery"], indirect=True)
def test_staged_activation_rejects_endpoint_identity_and_catalog_drift(
    native_db, monkeypatch
):
    owner, url, _, _, _, scope, acquisition = native_db
    config = metadata(
        acquisition.state_directory,
        account=acquisition.account_id,
        operators=dict(acquisition.operators),
        scope=scope,
        url=url,
    )
    with psycopg.connect(
        url.set(drivername="postgresql").render_as_string(False)
    ) as db:
        with pytest.raises(ValueError, match="endpoint"):
            admin.deactivate(
                db,
                replace(
                    config,
                    administrator=replace(
                        config.administrator, port=config.administrator.port + 1
                    ),
                ),
            )
        assert admin.role_checks(db, deployed=True)["service_login"] is False
        assert db.execute(
            "SELECT rolcanlogin FROM pg_roles WHERE rolname = 'mrml_admission_service'"
        ).fetchone() == (True,)
        admin.deactivate(db, config)
        db.execute("ALTER ROLE mrml_admission_service PASSWORD 'synthetic-only'")
    for change in (
        {"database_oid": config.administrator.database_oid + 1},
        {"system_identifier": "1"},
    ):
        with psycopg.connect(
            url.set(drivername="postgresql").render_as_string(False)
        ) as db:
            with pytest.raises(ValueError, match="identity"):
                admin.activate(
                    db,
                    replace(
                        config, administrator=replace(config.administrator, **change)
                    ),
                )
            assert db.execute(
                "SELECT rolcanlogin FROM pg_roles WHERE rolname = "
                "'mrml_admission_service'"
            ).fetchone() == (False,)
    with monkeypatch.context() as environment:
        environment.setenv("PGHOSTADDR", "192.0.2.1")
        with pytest.raises(ValueError, match="Ambient"):
            with admin._admin(config):
                pytest.fail("ambient endpoint override reached the database")
    for ddl, category in (
        (
            "GRANT SELECT ON mrml_authority.native_recovery_holds TO mrml_runtime",
            "privileges",
        ),
        (
            "GRANT INSERT ON mrml_authority.native_recovery_events "
            "TO mrml_admission_owner WITH GRANT OPTION",
            "privileges",
        ),
        (
            "GRANT EXECUTE ON FUNCTION "
            "mrml_authority.clear_native_hold(uuid,text,text) TO PUBLIC",
            "privileges",
        ),
        (
            "ALTER FUNCTION mrml_acquisition_api.inspect_native_hold(uuid,uuid) "
            "SET search_path = public",
            "protected_routines",
        ),
        (
            "ALTER TABLE mrml_authority.native_open_decisions DISABLE TRIGGER "
            "fence_native_decision",
            "claim_and_recovery_guards",
        ),
        (
            "CREATE FUNCTION public.extra_owner() RETURNS integer LANGUAGE sql "
            "AS 'SELECT 1'; ALTER FUNCTION public.extra_owner() "
            "OWNER TO mrml_admission_owner",
            "ownership",
        ),
    ):
        with psycopg.connect(
            url.set(drivername="postgresql").render_as_string(False)
        ) as db:
            db.execute(ddl)
            assert admin.database_checks(db, config, deployed=False)[category] is False
            with pytest.raises(ValueError):
                admin.activate(db, config)
            assert db.execute(
                "SELECT rolcanlogin FROM pg_roles WHERE rolname = "
                "'mrml_admission_service'"
            ).fetchone() == (False,)
            db.rollback()
    with owner.connect() as conn:
        assert (
            conn.scalar(
                text(
                    "SELECT rolcanlogin FROM pg_roles WHERE rolname = "
                    "'mrml_admission_service'"
                )
            )
            is False
        )


def test_acl_inventory_preserves_full_native_open_signatures(native_db):
    _, url, *_ = native_db
    with psycopg.connect(
        url.set(drivername="postgresql").render_as_string(False)
    ) as db:
        privileges = catalog_inventory(db)["privileges"]
    signatures = (
        "write_native_open(uuid,uuid,uuid,uuid,uuid,uuid,text,uuid,uuid,"
        "timestamp with time zone,timestamp with time zone,"
        "timestamp with time zone,text)",
        "read_native_open(uuid,uuid,uuid,uuid,uuid,uuid,uuid,uuid,uuid,text)",
    )
    for signature in signatures:
        identity = f"mrml_acquisition_api.{signature}"
        for role in ("mrml_admission_owner", "mrml_admission_service"):
            assert f"routine\t{identity}\t{role}\tEXECUTE" in privileges


@pytest.mark.parametrize("native_db", ["0019_protected_recovery"], indirect=True)
def test_acl_inventory_distinguishes_overloads_with_a_shared_prefix(native_db):
    _, url, *_ = native_db
    name = "acl_inventory_collision_" + "x" * 32
    first = f"public.{name}(integer)"
    second = f"public.{name}(text)"
    assert first.encode()[:63] == second.encode()[:63]

    with psycopg.connect(
        url.set(drivername="postgresql").render_as_string(False)
    ) as db:
        for identity in (first, second):
            db.execute(
                f"CREATE FUNCTION {identity} RETURNS void LANGUAGE sql AS 'SELECT'"
            )
            db.execute(f"REVOKE EXECUTE ON FUNCTION {identity} FROM PUBLIC")
        assert catalog_checks(db, deployed=True)["privileges"]

        db.execute(f"GRANT EXECUTE ON FUNCTION {first} TO mrml_runtime")
        db.execute(f"GRANT EXECUTE ON FUNCTION {second} TO mrml_runtime")
        first_grant = f"routine\t{first}\tmrml_runtime\tEXECUTE"
        second_grant = f"routine\t{second}\tmrml_runtime\tEXECUTE"
        assert {first_grant, second_grant} <= catalog_inventory(db)["privileges"]
        assert not catalog_checks(db, deployed=True)["privileges"]

        db.execute(f"REVOKE EXECUTE ON FUNCTION {first} FROM mrml_runtime")
        privileges = catalog_inventory(db)["privileges"]
        assert first_grant not in privileges
        assert second_grant in privileges
        assert not catalog_checks(db, deployed=True)["privileges"]
        db.rollback()


def test_consolidated_independent_role_lifecycle(isolated_db, tmp_path):
    from alembic import command
    from test_protected_native_evidence import ACCOUNT, REQUEST_V2, create

    from mrml.broker.journal import ExecutionJournal
    from mrml.broker.mini_policy_admin import (
        approve_empirical_policy,
        publish_empirical_policy,
    )
    from mrml.data.ig_empirical_policy import SUCCESSOR_CANONICAL, SUCCESSOR_SHA256

    owner, url, migration = isolated_db
    command.upgrade(migration, "0019_protected_recovery")
    provision(owner)
    config = metadata(tmp_path, account=ACCOUNT.account_id, url=url)
    with admin._admin(config) as db:
        assert all(admin.role_checks(db, deployed=False).values())
    command.upgrade(migration, "0040_empirical_close_override")
    provision(owner)
    create(ExecutionJournal(owner), scope=ACCOUNT, request=REQUEST_V2)
    with owner.begin() as db:
        scope = db.scalar(text("SELECT id FROM public.execution_accounts"))
        config = replace(config, scope=scope)
        db.execute(
            text(
                "INSERT INTO mrml_authority.acquisition_service_scope VALUES "
                "('mrml_admission_service', :scope)"
            ),
            {"scope": scope},
        )
        db.execute(
            text("""
            INSERT INTO mrml_authority.operator_principals
                (scope_id, issuer_operator, principal_id)
            VALUES (:scope, 'fixture-operator', :principal)
        """),
            {"scope": scope, "principal": next(iter(config.operators.values()))},
        )
        policy = publish_empirical_policy(
            db, config.account, SUCCESSOR_CANONICAL, SUCCESSOR_SHA256
        )
        approve_empirical_policy(db, config.account, policy, SUCCESSOR_SHA256)

    admission_role, reconciler = (
        protected_config.SERVICE_ROLE,
        admin.RECONCILIATION_ROLE,
    )
    password = "disposable-fixture-password"

    def session(role, secret=password):
        return psycopg.connect(
            url.set(
                drivername="postgresql", username=role, password=secret
            ).render_as_string(False)
        )

    with admin._admin(config) as db:
        assert all(admin.database_checks(db, config, deployed=False).values())
        assert admin._service_logins(db) == dict.fromkeys(
            (admission_role, reconciler), False
        )
    for role in (reconciler, admission_role):
        with pytest.raises(psycopg.OperationalError):
            session(role)
        with admin._admin(config, writable=True) as db:
            admin.stage_login(db, config, role, password)
            admin.change_login(db, config, role, enabled=True)
        with session(role) as db:
            assert db.execute("SELECT session_user").fetchone() == (role,)
        if os.environ.get("MRML_TEST_REQUIRE_SCRAM") == "1":
            with pytest.raises(
                psycopg.OperationalError, match="password authentication"
            ):
                session(role, "wrong-fixture-password")
    with session(reconciler) as db:
        assert db.execute("""
            SELECT has_function_privilege(
                'mrml_acquisition_api.finalize_empirical_close(uuid,uuid,text)',
                'EXECUTE'),
                has_function_privilege(
                'mrml_acquisition_api.empirical_dispatch_phase(jsonb,text,jsonb)',
                'EXECUTE')
        """).fetchone() == (True, False)
    with admin._admin(config) as db:
        assert db.execute(
            "SELECT count(*) FROM mrml_authority.empirical_actual_demo_enabled"
        ).fetchone() == (0,)
        assert all(admin.database_checks(db, config, deployed=True).values())
    with session(admission_role) as prior:
        with admin._admin(config, writable=True) as db:
            admin.change_login(db, config, admission_role, enabled=False)
        with pytest.raises(psycopg.OperationalError):
            session(admission_role)
        assert prior.execute("SELECT 1").fetchone() == (1,)
        with admin._admin(config) as db:
            assert admin._remaining_sessions(db, admission_role) == 1
            assert admin._service_logins(db) == {
                admission_role: False,
                reconciler: True,
            }
    with session(reconciler) as db:
        assert db.execute("SELECT 1").fetchone() == (1,)
    with admin._admin(config, writable=True) as db:
        assert admin._remaining_sessions(db, admission_role) == 0
        admin.change_login(db, config, reconciler, enabled=False)
    provision(owner)
    with admin._admin(config) as db:
        assert all(admin.database_checks(db, config, deployed=False).values())


def test_consolidated_distinct_installations(tmp_path, monkeypatch):
    revision = "a" * 40
    admission_root = tmp_path / "admission"
    other = tmp_path / "reconciliation"
    admission_root.mkdir()
    subprocess.run(
        [
            "/usr/bin/python3",
            "-I",
            "-m",
            "venv",
            "--copies",
            "--without-pip",
            str(other),
        ],
        check=True,
    )
    (other / "lib64").unlink(missing_ok=True)
    package = next(other.glob("lib/python*/site-packages")) / "mrml/data"
    package.mkdir(parents=True)
    module = package / "protected_service_admin.py"
    module.touch()
    (package / "protected_service.py").touch()
    for root in (admission_root, other):
        (root / "REVISION").write_text(revision + "\n")

    for path in tmp_path.rglob("*"):
        path.chmod(path.stat().st_mode & ~0o022)

    # Confine the real descriptor walk to the test user's temporary tree.
    original = protected_config._admin_open
    monkeypatch.setattr(
        protected_config,
        "_admin_open",
        lambda path, *, directory: original(
            Path("/") / path.relative_to(tmp_path), directory=directory, root=tmp_path
        ),
    )
    for target in (admin, protected_config):
        monkeypatch.setattr(target, "ADMIN_UID", os.geteuid())
    monkeypatch.setattr(sys, "prefix", str(admission_root))
    monkeypatch.setattr(admin, "__file__", str(admission_root / module.name))
    assert not admin._installed_tree(other, revision)

    def identity(name):
        uid = 101 if name == "admission" else 102
        return SimpleNamespace(
            pw_name=name, pw_uid=uid, pw_gid=uid, pw_shell="/bin/false"
        )

    monkeypatch.setattr(admin.pwd, "getpwnam", identity)
    monkeypatch.setattr(admin.pwd, "getpwall", lambda: [])
    monkeypatch.setattr(admin.grp, "getgrgid", lambda gid: SimpleNamespace(gr_mem=[]))
    monkeypatch.setattr(os, "getgrouplist", lambda name, gid: [gid])
    run = admin.subprocess.run

    def unprivileged(command, *, user, group, extra_groups, **kwargs):
        assert user == group == 102 and extra_groups == [102]
        return run(command, **kwargs)

    monkeypatch.setattr(admin.subprocess, "run", unprivileged)
    scope = dict(
        revision=revision,
        scope=1,
        account=1,
        operators={},
        database=1,
        host=1,
        port=1,
        tls=1,
        administrator=1,
        state_directory=tmp_path,
        socket_path=admission_root / "socket",
    )
    config = SimpleNamespace(installation=admission_root, **scope)
    reconciliation = SimpleNamespace(installation=other, **scope)
    config.socket_path.touch()
    monkeypatch.setattr(admin, "load_config", lambda *args: reconciliation)
    for name in (
        "private_state",
        "private_file",
        "_access_probe",
        "_filesystem_access",
        "_admin",
        "database_checks",
        "_service_logins",
    ):
        monkeypatch.setattr(admin, name, MagicMock())
    monkeypatch.setattr(admin, "_revision", lambda db: admin.CONSOLIDATED)
    args = SimpleNamespace(
        service_user="admission",
        socket_gid=103,
        config=None,
        credentials=None,
        runtime_user=None,
        unauthorized_user=None,
    )

    def check():
        checks = admin.consolidated_acceptance(config, args)["checks"]
        assert checks["admission_installation"] == "observed"
        return checks["reconciliation_installation"]

    assert check() == "observed"
    module.chmod(0o666)
    assert check() == "failed"
    module.chmod(0o644)
    reconciliation.revision = "b" * 40
    assert check() == "failed"
    reconciliation.revision = revision
    module.write_text(f"__file__ = {str(admission_root / 'REVISION')!r}")
    assert check() == "failed"
    module.unlink()
    module.symlink_to(admission_root / "REVISION")
    assert check() == "failed"
