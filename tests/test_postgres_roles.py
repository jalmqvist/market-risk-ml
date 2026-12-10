"""Privilege provisioning on a dedicated, disposable PostgreSQL cluster."""

import os
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from test_broker_observations import assess, opening, saved_set
from test_execution_journal import ACCOUNT, NOW, create, evidence
from test_ig_ingestion import approve, source_only
from test_market_data_storage import ROOT, START, sample

from mrml.broker.gate import GateJournal
from mrml.broker.journal import ExecutionJournal
from mrml.journal.repository import JournalRepository

ROLES = (
    "mrml_runtime",
    "mrml_issuer",
    "mrml_admission_service",
    "mrml_admission_owner",
    "mrml_reconciliation_service",
)


@pytest.fixture
def isolated_db(monkeypatch):
    raw = os.environ.get("MRML_TEST_ROLE_ADMIN_URL")
    if not raw:
        pytest.skip("requires MRML_TEST_ROLE_ADMIN_URL for a disposable cluster")
    url = make_url(raw)
    if url.drivername != "postgresql+psycopg":
        pytest.fail("role provisioning tests require postgresql+psycopg")
    database = f"mrml_role_test_{uuid4().hex}"
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        assert not connection.scalar(
            text("SELECT count(*) FROM pg_roles WHERE rolname = ANY(:roles)"),
            {"roles": list(ROLES)},
        ), "role test requires a disposable cluster without MRML roles"
        connection.exec_driver_sql(f"CREATE DATABASE {database}")
    db_url = url.set(database=database)
    owner = create_engine(db_url)
    monkeypatch.setenv(
        "MRML_DATABASE_URL", db_url.render_as_string(hide_password=False)
    )
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    try:
        yield owner, db_url, config
    finally:
        owner.dispose()
        with admin.connect() as connection:
            connection.exec_driver_sql(f"DROP DATABASE {database} WITH (FORCE)")
            connection.exec_driver_sql("DROP ROLE IF EXISTS " + ", ".join(ROLES))
        admin.dispose()


def provision(owner):
    sql = (ROOT / "scripts/postgres/provision_roles.sql").read_text()
    with owner.connect() as connection:
        connection.connection.driver_connection.execute(sql)


def test_empirical_reconciliation_provisioning_tracks_revision(isolated_db):
    owner, _, config = isolated_db
    attribution = "mrml_acquisition_api.record_empirical_open_attribution"
    input_binding = "mrml_authority.bind_empirical_reconciliation_inputs"
    result_binding = "mrml_authority.bind_empirical_open_reconciliation_result"
    expected_functions = {attribution, input_binding, result_binding}
    input_trigger = "bind_empirical_reconciliation_inputs"
    result_trigger = "bind_empirical_open_reconciliation_result"
    for revision, present, attr_executable_expected in (
        ("0030_empirical_recon_service", {result_binding}, False),
        (
            "0031_empirical_recon_readback",
            {result_binding, input_binding},
            False,
        ),
        (
            "0032_empirical_recon_uncertain",
            {
                attribution,
                input_binding,
                result_binding,
            },
            True,
        ),
        ("head", set(expected_functions), False),
    ):
        command.upgrade(config, revision)
        provision(owner)
        provision(owner)
        with owner.connect() as connection:
            actual = set(
                connection.scalars(
                    text("""
                    SELECT n.nspname || '.' || p.proname
                    FROM pg_proc p
                    JOIN pg_namespace n ON n.oid = p.pronamespace
                    WHERE p.oid = ANY(ARRAY[
                        to_regprocedure(
                            'mrml_acquisition_api.record_empirical_open_attribution('
                            'uuid,uuid,text,text,text)'
                        ),
                        to_regprocedure(
                            'mrml_authority.bind_empirical_reconciliation_inputs()'
                        ),
                        to_regprocedure(
                            'mrml_authority.bind_empirical_open_reconciliation_result()'
                        )
                    ]::oid[])
                """)
                ).all()
            )
            owners = {
                f"{row[0]}": row[1]
                for row in connection.execute(
                    text("""
                    SELECT n.nspname || '.' || p.proname,
                        pg_get_userbyid(p.proowner)
                    FROM pg_proc p
                    JOIN pg_namespace n ON n.oid = p.pronamespace
                    WHERE p.oid = ANY(ARRAY[
                        to_regprocedure(
                            'mrml_acquisition_api.record_empirical_open_attribution('
                            'uuid,uuid,text,text,text)'
                        ),
                        to_regprocedure(
                            'mrml_authority.bind_empirical_reconciliation_inputs()'
                        ),
                        to_regprocedure(
                            'mrml_authority.bind_empirical_open_reconciliation_result()'
                        )
                    ]::oid[])
                """)
                ).all()
            }
            attr_executable = connection.scalar(
                text("""
                SELECT coalesce(has_function_privilege(
                    'mrml_admission_service',
                    to_regprocedure(
                        'mrml_acquisition_api.record_empirical_open_attribution('
                        'uuid,uuid,text,text,text)'
                    ),
                    'EXECUTE'
                ), false)
            """)
            )
            triggers = set(
                connection.scalars(
                    text("""
                    SELECT t.tgname
                    FROM pg_trigger t
                    WHERE NOT t.tgisinternal
                        AND t.tgfoid = ANY(ARRAY[
                            to_regprocedure(
                                'mrml_authority.bind_empirical_reconciliation_inputs()'
                            ),
                            to_regprocedure(
                                'mrml_authority.bind_empirical_open_reconciliation_result()'
                            )
                        ]::oid[])
                """)
                ).all()
            )
        assert actual == present
        assert set(owners) == present
        assert (
            set(owners.values()) == {"mrml_admission_owner"} if present else not owners
        )
        assert attr_executable == attr_executable_expected
        assert triggers == (
            {result_trigger, input_trigger}
            if input_binding in present
            else {result_trigger}
        )


def test_empirical_reconciliation_0033_reader_authority(isolated_db):
    owner, _, config = isolated_db
    command.upgrade(config, "head")
    provision(owner)
    provision(owner)
    with owner.connect() as connection:
        privileges = connection.execute(
            text("""
            SELECT
                (SELECT rolcanlogin FROM pg_roles
                    WHERE rolname = 'mrml_reconciliation_service') AS can_login,
                has_function_privilege(
                    'mrml_reconciliation_service',
                    'mrml_acquisition_api.read_empirical_reconciliation_source'
                        '(uuid,uuid,text)', 'EXECUTE'
                ) AS source_reader,
                has_function_privilege(
                    'mrml_reconciliation_service',
                    'mrml_acquisition_api.empirical_native_successor_predicate'
                        '(uuid,uuid,text)', 'EXECUTE'
                ) AS can_classify,
                has_function_privilege(
                    'mrml_admission_service',
                    'mrml_acquisition_api.empirical_native_successor_predicate'
                        '(uuid,uuid,text)', 'EXECUTE'
                ) AS admission_can_classify,
                has_function_privilege(
                    'mrml_admission_service',
                    'mrml_acquisition_api.record_empirical_open_reconciliation'
                        '(uuid,uuid,text,text,text,uuid,integer,uuid,uuid,uuid,uuid,uuid,'
                        'timestamptz,timestamptz,jsonb,jsonb)', 'EXECUTE'
                ) AS legacy_finalizer,
                has_function_privilege(
                    'mrml_admission_service',
                    'mrml_acquisition_api.record_empirical_open_attribution'
                        '(uuid,uuid,text,text,text)', 'EXECUTE'
                ) AS legacy_attribution,
                has_function_privilege(
                    'mrml_reconciliation_service',
                    'mrml_acquisition_api.reserve_empirical_reconciliation_read'
                        '(uuid,uuid,text,uuid,text)', 'EXECUTE'
                ) AS can_reserve,
                has_function_privilege(
                    'mrml_reconciliation_service',
                    'mrml_acquisition_api.record_empirical_reconciliation_observation'
                        '(uuid,uuid,text,uuid,text)', 'EXECUTE'
                ) AS can_record_source,
                has_table_privilege(
                    'mrml_reconciliation_service',
                    'mrml_authority.empirical_native_reconciliation_lineage',
                    'INSERT'
                ) AS can_write_lineage,
                has_table_privilege(
                    'mrml_reconciliation_service',
                    'public.broker_observations', 'INSERT'
                ) AS can_write_journal,
                has_table_privilege(
                    'mrml_admission_service',
                    'public.broker_observations', 'INSERT'
                ) AS admission_can_write_journal,
                (SELECT pg_get_userbyid(p.proowner)
                    FROM pg_proc p
                    WHERE p.oid = to_regprocedure(
                        'mrml_acquisition_api.read_empirical_reconciliation_source'
                        '(uuid,uuid,text)'
                    )) AS reader_owner
        """)
        ).one()
        memberships = connection.scalar(
            text("""
            SELECT count(*) FROM pg_auth_members m
            WHERE m.member = (
                SELECT oid FROM pg_roles WHERE rolname = 'mrml_reconciliation_service'
            ) OR m.roleid = (
                SELECT oid FROM pg_roles WHERE rolname = 'mrml_reconciliation_service'
            )
        """)
        )
    assert tuple(privileges) == (
        False,
        True,
        True,
        False,
        False,
        False,
        False,
        False,
        False,
        False,
        False,
        "mrml_admission_owner",
    )
    assert memberships == 0
    with owner.connect() as connection:
        connection.exec_driver_sql(
            "SET SESSION AUTHORIZATION mrml_reconciliation_service"
        )
        with pytest.raises(DBAPIError) as error:
            connection.execute(
                text("""
                SELECT mrml_acquisition_api.empirical_native_successor_predicate(
                    NULL, NULL, NULL
                )
            """)
            )
        assert error.value.orig.sqlstate == "P0001"


def assert_denied(engine, statement, *, code="42501"):
    with engine.connect() as connection, pytest.raises(DBAPIError) as error:
        # Autocommit lets CREATE DATABASE reach its authorization check.
        connection.execution_options(isolation_level="AUTOCOMMIT")
        connection.exec_driver_sql(statement)
    assert error.value.orig.sqlstate == code


@pytest.mark.parametrize("populated", [False, True])
def test_provisioned_runtime_and_issuer(isolated_db, populated):
    owner, url, config = isolated_db
    command.upgrade(config, "head")
    command.check(config)
    if populated:
        old_journal = ExecutionJournal(owner)
        old_intent = create(old_journal, key="previous")
        old_claim = old_journal.claim_dispatch(ACCOUNT, old_intent.id)

    provision(owner)
    # Explicitly reapply and remove a stale direct privilege.
    with owner.begin() as connection:
        connection.exec_driver_sql(
            "GRANT UPDATE (authorization_id) ON public.execution_intents "
            "TO mrml_runtime"
        )
    provision(owner)
    runtime = create_engine(url.set(username="mrml_runtime"))
    issuer = create_engine(url.update_query_dict({"options": "-c role=mrml_issuer"}))
    try:
        journal = GateJournal(runtime)
        intent = opening(journal)
        journal.append_evidence(ACCOUNT, intent.id, evidence())
        assessment = assess(journal, intent.id, saved_set(journal, intent.id))
        replay = journal.replay(ACCOUNT, assessment.id)
        assert replay.stored == assessment and replay.matches
        journal.restrict(
            uuid4(), ACCOUNT, expected_revision=0, actor="test", decided_at=NOW
        )
        assert journal.recover_gate(ACCOUNT, at=NOW).revision == 1
        if populated:
            assert journal.claim_history(ACCOUNT)[0].id == old_claim.id

        runs = JournalRepository(runtime)
        run = runs.create_run(
            run_date=NOW.date(),
            mode="dry_run",
            config_hash="test",
            bundle_hash="test",
            code_version="test",
            config_snapshot={},
        )
        runs.record_order(run.run_id, client_order_id="test", status="new", payload={})
        runs.update_order(run.run_id, client_order_id="test", status="done", payload={})
        runs.finish_run(run.run_id, status="done", summary={})

        approve(runtime)
        ingestion = source_only(runtime)
        plan, attempt = ingestion.run(
            lambda _epic, _start, _end, _points: sample(),
            start=START,
        )
        assert plan.request is not None and attempt is not None
        assert attempt.state == "committed"

        with runtime.connect() as connection:
            assert connection.scalar(text("SELECT session_user")) == "mrml_runtime"
            assert connection.execute(
                text(
                    "SELECT rolsuper, rolcreatedb, rolcreaterole, rolbypassrls "
                    "FROM pg_roles WHERE rolname = current_user"
                )
            ).one() == (False, False, False, False)
        with owner.begin() as connection:
            assert not connection.scalar(
                text("SELECT rolcanlogin FROM pg_roles WHERE rolname = 'mrml_issuer'")
            )
            connection.exec_driver_sql("CREATE TABLE public.test_rls (id int)")
            connection.exec_driver_sql("INSERT INTO public.test_rls VALUES (1)")
            connection.exec_driver_sql(
                "ALTER TABLE public.test_rls ENABLE ROW LEVEL SECURITY"
            )
            connection.exec_driver_sql(
                "GRANT SELECT ON public.test_rls TO mrml_runtime"
            )
        with runtime.connect() as connection:
            assert connection.scalar(text("SELECT count(*) FROM public.test_rls")) == 0

        for statement in (
            "CREATE ROLE mrml_test_escalation",
            "CREATE DATABASE mrml_test_escalation",
            "CREATE SCHEMA unauthorized",
            "CREATE TABLE public.unauthorized (id int)",
            "CREATE TEMP TABLE unauthorized (id int)",
            "SET ROLE mrml_issuer",
            "SET SESSION AUTHORIZATION mrml_issuer",
            "SET session_replication_role = replica",
            "ALTER TABLE public.execution_intents DISABLE TRIGGER ALL",
            "ALTER SCHEMA public OWNER TO mrml_runtime",
            "UPDATE public.execution_intents SET authorization_id = 'fake'",
            "UPDATE public.alembic_version SET version_num = 'fake'",
            "DELETE FROM public.execution_evidence",
            "INSERT INTO public.execution_claims DEFAULT VALUES",
        ):
            assert_denied(runtime, statement)
        assert_denied(
            runtime, "UPDATE public.execution_accounts SET id = id", code="55000"
        )
        with issuer.connect() as connection:
            assert connection.scalar(text("SELECT current_user")) == "mrml_issuer"
            assert connection.scalar(
                text("SELECT count(*) FROM public.execution_intents")
            )
        for statement in (
            "INSERT INTO public.execution_claims DEFAULT VALUES",
            "INSERT INTO public.execution_evidence DEFAULT VALUES",
            "UPDATE public.execution_intents SET authorization_id = 'fake'",
        ):
            assert_denied(issuer, statement)
    finally:
        issuer.dispose()
        runtime.dispose()
