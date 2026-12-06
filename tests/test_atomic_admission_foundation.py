"""Non-dispatchable admission storage on disposable PostgreSQL."""

import hashlib
from concurrent.futures import ThreadPoolExecutor
from queue import Queue
from time import monotonic, sleep
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from test_approval import isolated_db, issuer_db  # noqa: F401
from test_execution_journal import ACCOUNT, OTHER, create
from test_execution_reservation import issued
from test_postgres_roles import assert_denied, provision

from mrml.broker.gate import GateJournal
from mrml.broker.reservation import ReservationJournal

PREVIOUS = "0010_execution_reservations"
ACQUISITION = text("""
    INSERT INTO mrml_authority.trusted_acquisitions (
        id, scope_id, epic, contract_version, capture_id, session_id,
        bound_account_id, account_type, account_currency, account_active,
        authenticated_at, positions_started_at, positions_received_at,
        orders_started_at, orders_received_at, captured_at, local_valid_until,
        positions_count, orders_count, positions, working_orders, evidence_limitations
    )
    SELECT :id, scope_id, 'CS.D.EURUSD.CEEM.IP', 1, :capture, :session,
        :account, 'CFD', 'SEK', true, now(), now(), now(), now(), now(), now(),
        now() + interval '1 second', :positions_count, :orders_count,
        CAST(:positions AS jsonb), CAST(:orders AS jsonb),
        ARRAY['UNATTESTED_PROVENANCE']
    FROM public.execution_intents WHERE id = :intent
    RETURNING positions_sha256
""")
CONSUMPTION = text("""
    INSERT INTO public.execution_reservations
        (id, authorization_id, scope_id, gate_revision, decided_at)
    SELECT :id, :approval, scope_id, 0, clock_timestamp()
    FROM public.execution_intents WHERE id = :intent
""")


def acquisition(intent_id, **overrides):
    args = {
        "id": uuid4(),
        "capture": uuid4(),
        "session": uuid4(),
        "account": ACCOUNT.account_id,
        "positions_count": 0,
        "orders_count": 0,
        "positions": "[]",
        "orders": "[]",
        "intent": intent_id,
    }
    return args | overrides


def assert_counts(conn, *, acquisitions=0, reservations=0, claims=0):
    for table, count in (
        ("mrml_authority.trusted_acquisitions", acquisitions),
        ("mrml_authority.operational_decisions", 0),
        ("public.execution_reservations", reservations),
        ("public.execution_claims", claims),
    ):
        assert conn.scalar(text(f"SELECT count(*) FROM {table}")) == count


@pytest.mark.parametrize("historical", [False, True])
def test_upgrade_provision_and_empty_downgrade(isolated_db, historical):  # noqa: F811
    owner, url, config = isolated_db
    command.upgrade(config, PREVIOUS)
    provision(owner)
    if historical:
        with owner.begin() as conn:
            conn.exec_driver_sql("ALTER ROLE mrml_issuer LOGIN")
        issuer = create_engine(url.set(username="mrml_issuer"))
        runtime = create_engine(url.set(username="mrml_runtime"))
        try:
            proposal = issued(runtime, issuer)
            ReservationJournal(owner).reserve(proposal)
            claim = GateJournal(owner).claim_dispatch(ACCOUNT, proposal.intent_id)
        finally:
            issuer.dispose()
            runtime.dispose()
    command.upgrade(config, "head")
    provision(owner)
    provision(owner)
    with owner.connect() as conn:
        assert_counts(conn, reservations=int(historical), claims=int(historical))
    if historical:
        assert ReservationJournal(owner).reserve(proposal).binding == proposal
        assert GateJournal(owner).claim_history(ACCOUNT) == (claim,)
    command.downgrade(config, PREVIOUS)
    provision(owner)
    with owner.connect() as conn:
        assert conn.scalar(text("SELECT to_regnamespace('mrml_authority')")) is None


def test_private_boundary_and_provisioning_refuses_unsafe_state(isolated_db):  # noqa: F811
    owner, url, config = isolated_db
    command.upgrade(config, "0011_atomic_admission_foundation")
    provision(owner)
    runner = create_engine(url.set(username="mrml_runtime"))
    issuer = create_engine(url.update_query_dict({"options": "-c role=mrml_issuer"}))
    for engine in (runner, issuer):
        for sql in (
            "SELECT * FROM mrml_authority.trusted_acquisitions",
            "INSERT INTO mrml_authority.operational_decisions DEFAULT VALUES",
            "SELECT mrml_authority.collection_digest('[]'::jsonb)",
            "CREATE TABLE mrml_authority.shadow (id int)",
        ):
            assert_denied(engine, sql)
    runner.dispose()
    issuer.dispose()
    with owner.begin() as conn:
        conn.exec_driver_sql("GRANT USAGE ON SCHEMA mrml_authority TO PUBLIC")
        conn.exec_driver_sql(
            "GRANT SELECT ON mrml_authority.trusted_acquisitions "
            "TO mrml_admission_service"
        )
    provision(owner)
    with owner.connect() as conn:
        rows = conn.execute(
            text("""
                SELECT rolcanlogin, rolsuper,
                    has_database_privilege(oid, current_database(), 'CONNECT'),
                    has_schema_privilege(oid, 'mrml_authority', 'USAGE'),
                    has_table_privilege(
                        oid, 'mrml_authority.trusted_acquisitions', 'SELECT'
                    ),
                    has_function_privilege(
                        oid, 'mrml_authority.collection_digest(jsonb)', 'EXECUTE'
                    )
                FROM pg_roles WHERE rolname IN (
                    'mrml_admission_service', 'mrml_admission_owner'
                )
            """)
        ).all()
        assert rows == [(False,) * 6] * 2
        for role in ("mrml_admission_service", "mrml_admission_owner"):
            with pytest.raises(DBAPIError) as error, conn.begin_nested():
                conn.exec_driver_sql(f"SET LOCAL ROLE {role}")
                conn.exec_driver_sql(
                    "INSERT INTO mrml_authority.operational_decisions DEFAULT VALUES"
                )
            assert error.value.orig.sqlstate == "42501"
        assert not conn.scalar(
            text("""
                SELECT count(*) FROM pg_proc
                WHERE pronamespace = 'mrml_authority'::regnamespace
                AND (prosecdef OR proconfig IS DISTINCT FROM
                    ARRAY['search_path=pg_catalog, pg_temp'])
            """)
        )
    with owner.begin() as conn:
        conn.exec_driver_sql("CREATE SCHEMA unexpected")
    with pytest.raises(psycopg.errors.RaiseException, match="Unexpected schema"):
        provision(owner)
    with owner.begin() as conn:
        conn.exec_driver_sql("DROP SCHEMA unexpected")
        conn.exec_driver_sql("ALTER ROLE mrml_admission_owner LOGIN")
    with pytest.raises(psycopg.errors.RaiseException, match="Unsafe existing role"):
        provision(owner)


def test_evidence_bindings_and_database_insert_barrier(issuer_db, isolated_db):  # noqa: F811
    owner, runner, issuer = issuer_db
    _, _, config = isolated_db
    proposal = issued(runner, issuer)
    foreign = create(GateJournal(runner), scope=OTHER)
    params = acquisition(proposal.intent_id)
    row = '{"deal_id":"synthetic","epic":"SYNTHETIC.EPIC","side":"BUY","quantity":1}'
    for changes, state in (
        ({"intent": foreign.id}, "23503"),
        ({"positions_count": 1}, "23514"),
        ({"positions": "{}"}, "23514"),
        ({"positions": '[{"token":"fact"}]', "positions_count": 1}, "23514"),
        (
            {
                "positions": f"[{row}]",
                "orders": f"[{row}]",
                "positions_count": 1,
                "orders_count": 1,
            },
            "23514",
        ),
    ):
        with pytest.raises(DBAPIError) as error, owner.begin() as conn:
            conn.execute(ACQUISITION, params | changes)
        assert error.value.orig.sqlstate == state
    with owner.begin() as conn:
        assert_counts(conn)
        conn.exec_driver_sql("CREATE TEMP TABLE execution_accounts (id uuid)")
        conn.exec_driver_sql("SET LOCAL search_path = pg_temp, public")
        assert conn.scalar(ACQUISITION, params) == hashlib.sha256(b"[]").hexdigest()
        assert (
            conn.scalar(
                text("SELECT provenance FROM mrml_authority.trusted_acquisitions")
            )
            == "UNTRUSTED"
        )
    with pytest.raises(DBAPIError) as error, owner.begin() as conn:
        conn.execute(
            ACQUISITION, acquisition(proposal.intent_id, capture=params["capture"])
        )
    assert error.value.orig.sqlstate == "23505"
    with (
        pytest.raises(DBAPIError, match="operational_decisions_disabled"),
        owner.begin() as conn,
    ):
        conn.execute(
            text("""
                INSERT INTO mrml_authority.operational_decisions (
                    id, scope_id, intent_id, authorization_id, acquisition_id,
                    operation, gate_revision, policy_version, profile_version,
                    fingerprint, decided_at, expires_at, attestation_id, reservation_id,
                    claim_id, approval_issued_at, approval_expires_at,
                    acquisition_captured_at, acquisition_attested_at,
                    acquisition_valid_until
                )
                SELECT :id, scope_id, intent_id, authorization_id, :capture,
                    operation, 0, 'synthetic', 'synthetic', fingerprint,
                    now(), now() + interval '1 second', :id, :id, :id,
                    issued_at, expires_at, now(), now(), now() + interval '1 second'
                FROM public.execution_approvals WHERE authorization_id = :approval
            """),
            {
                "id": uuid4(),
                "capture": params["id"],
                "approval": proposal.authorization_id,
            },
        )
    with owner.begin() as conn:
        assert_counts(conn, acquisitions=1)
        nonempty = acquisition(
            proposal.intent_id, positions=f"[{row}]", positions_count=1
        )
        digest = conn.scalar(ACQUISITION, nonempty)
        canonical = conn.scalar(
            text("""
                SELECT positions::text FROM mrml_authority.trusted_acquisitions
                WHERE id = :id
            """),
            nonempty,
        )
        assert digest == hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    for table in ("trusted_acquisitions", "operational_decisions"):
        qualified = f"mrml_authority.{table}"
        for sql in (
            f"UPDATE {qualified} SET id = id",
            f"DELETE FROM {qualified}",
        ):
            assert_denied(owner, sql, code="55000")
    assert_denied(
        owner,
        "TRUNCATE mrml_authority.operational_decisions, "
        "mrml_authority.native_open_decisions, "
        "mrml_authority.trusted_acquisitions, mrml_authority.acquisition_attestations, "
        "execution_claims, broker_gate_transitions CASCADE",
        code="55000",
    )
    with pytest.raises(DBAPIError, match="immutable admission history"):
        command.downgrade(config, PREVIOUS)


def test_failed_successor_rolls_back_all_writes(issuer_db):  # noqa: F811
    owner, runner, issuer = issuer_db
    proposal = issued(runner, issuer)
    with (
        pytest.raises(DBAPIError, match="Account claim admission is unavailable"),
        owner.begin() as conn,
    ):
        assert conn.scalar(ACQUISITION, acquisition(proposal.intent_id))
        conn.execute(
            CONSUMPTION,
            {
                "id": proposal.id,
                "approval": proposal.authorization_id,
                "intent": proposal.intent_id,
            },
        )
        conn.execute(
            text("""
                INSERT INTO public.execution_claims
                    (id, scope_id, intent_id, claim_number, claimed_at)
                SELECT :id, scope_id, id, 2, clock_timestamp()
                FROM public.execution_intents WHERE id = :intent
            """),
            {"id": uuid4(), "intent": proposal.intent_id},
        )
    with owner.connect() as conn:
        assert_counts(conn)
    assert ReservationJournal(owner).reserve(proposal).binding == proposal


def test_read_committed_reads_fresh_snapshot_after_real_account_lock_wait(issuer_db):  # noqa: F811
    owner, runner, issuer = issuer_db
    proposal = issued(runner, issuer)
    params = {
        "id": proposal.id,
        "approval": proposal.authorization_id,
        "intent": proposal.intent_id,
    }
    pids: Queue[int] = Queue()
    count = text("SELECT count(*) FROM public.execution_reservations")

    def read_after_lock():
        with owner.begin() as conn:
            conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
            conn.exec_driver_sql("SET LOCAL lock_timeout = '10s'")
            assert conn.scalar(count) == 0
            pids.put(conn.scalar(text("SELECT pg_backend_pid()")))
            conn.execute(
                text("""
                    SELECT a.id FROM public.execution_accounts a
                    JOIN public.execution_intents i ON i.scope_id = a.id
                    WHERE i.id = :intent FOR UPDATE OF a
                """),
                params,
            )
            return conn.scalar(count)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with owner.begin() as holder:
            holder_pid = holder.scalar(text("SELECT pg_backend_pid()"))
            holder.execute(CONSUMPTION, params)
            reader = pool.submit(read_after_lock)
            reader_pid = pids.get(timeout=5)
            deadline = monotonic() + 5
            while holder_pid not in holder.scalar(
                text("SELECT pg_blocking_pids(:pid)"), {"pid": reader_pid}
            ):
                assert monotonic() < deadline, "reader never waited on account row"
                sleep(0.01)
        assert reader.result(timeout=5) == 1
