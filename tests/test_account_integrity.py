"""Revision 0013 integrity and serialization on a disposable PostgreSQL cluster."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from time import monotonic, sleep
from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from test_approval import OPERATOR, issuer_db, opening  # noqa: F401
from test_atomic_admission_foundation import ACQUISITION, CONSUMPTION, acquisition
from test_execution_journal import ACCOUNT, OTHER
from test_execution_reservation import issued
from test_postgres_roles import isolated_db, provision  # noqa: F401

from mrml.broker.approval import ApprovalJournal
from mrml.broker.gate import GateJournal

PREVIOUS = "0012_protected_acquisition"
LOCK = text("SELECT id FROM public.execution_accounts WHERE id = :scope FOR UPDATE")
MAPPING = "mrml_authority.acquisition_service_scope"
DECISIONS = "mrml_authority.operational_decisions"

ATTESTATION = text("""
    INSERT INTO mrml_authority.acquisition_attestations (
        id, scope_id, intent_id, acquisition_id, request_id, session_id, operator_id,
        service_name, contract_version, attested_at, positions_sha256, orders_sha256,
        canonical_evidence
    )
    SELECT :attestation, scope_id, :intent, id, capture_id, session_id, :operator,
        'mrml_admission_service', 1, :attested, positions_sha256, orders_sha256,
        '{}'
    FROM mrml_authority.trusted_acquisitions WHERE id = :acquisition
""")

CLAIM_EVENT = text("""
    INSERT INTO public.execution_evidence
        (id, scope_id, intent_id, deduplication_key, kind, reason, observed_at,
        recorded_at)
    VALUES (:claim, :scope, :intent, :dedup, 'DISPATCH_CLAIM', 'FIXTURE',
        clock_timestamp(), clock_timestamp())
""")
CLAIM = text("""
    INSERT INTO public.execution_claims
        (id, scope_id, intent_id, claimed_at, operational_decision_id)
    VALUES (:claim, :scope, :intent, clock_timestamp(), :provenance)
""")
DECISION = text("""
    INSERT INTO mrml_authority.operational_decisions (
        id, scope_id, intent_id, authorization_id, acquisition_id, operation,
        gate_revision, policy_version, profile_version, fingerprint, decided_at,
        expires_at, attestation_id, reservation_id, claim_id, approval_issued_at,
        approval_expires_at, acquisition_captured_at, acquisition_attested_at,
        acquisition_valid_until
    ) VALUES (
        :decision, :scope, :intent, :approval, :acquisition, 'OPEN',
        :revision, 'synthetic', 'synthetic', :fingerprint, :decided,
        :deadline, :attestation, :reservation, :claim, :issued, :expires,
        :captured, :attested, :valid_until
    )
""")
FIXTURE_ACQUISITION = text(
    str(ACQUISITION)
    .replace("now()", "CAST(:captured AS timestamptz)")
    .replace("interval '1 second'", "interval '20 seconds'")
)


def scope_of(conn, intent):
    return conn.scalar(
        text("SELECT scope_id FROM public.execution_intents WHERE id = :intent"),
        {"intent": intent},
    )


def facts(conn, proposal, *, capture_offset=-2, attestation_offset=-1):
    capture = acquisition(proposal.intent_id)
    claim, decision, attestation = uuid4(), uuid4(), uuid4()
    params = {
        "scope": scope_of(conn, proposal.intent_id),
        "intent": proposal.intent_id,
        "approval": proposal.authorization_id,
        "reservation": proposal.id,
        "claim": claim,
        "dedup": str(claim),
        "acquisition": capture["id"],
        "attestation": attestation,
        "decision": decision,
        "provenance": decision,
        "operator": uuid4(),
        "revision": 0,
        "fingerprint": proposal.fingerprint,
    }
    conn.execute(CONSUMPTION, params | {"id": proposal.id})
    # Anchor synthetic source timestamps to the exact 0010 reservation clock.
    decided = conn.scalar(
        text("SELECT decided_at FROM public.execution_reservations WHERE id = :id"),
        {"id": proposal.id},
    )
    captured = decided + timedelta(microseconds=capture_offset)
    attested = decided + timedelta(microseconds=attestation_offset)
    conn.execute(FIXTURE_ACQUISITION, capture | {"captured": captured})
    conn.execute(ATTESTATION, params | {"attested": attested})
    bounds = (
        conn.execute(
            text("""
            SELECT r.decided_at AS decided, a.issued_at AS issued,
                a.expires_at AS expires, c.local_valid_until AS valid_until,
                c.captured_at AS captured, t.attested_at AS attested,
                least(c.local_valid_until, a.expires_at) AS deadline
            FROM public.execution_reservations r
            JOIN public.execution_approvals a USING (authorization_id)
            JOIN mrml_authority.trusted_acquisitions c ON c.id = :acquisition
            JOIN mrml_authority.acquisition_attestations t ON t.id = :attestation
            WHERE r.id = :reservation
        """),
            params,
        )
        .mappings()
        .one()
    )
    return params | dict(bounds)


def unlock_disposable_fixture(conn):
    conn.exec_driver_sql(
        f"ALTER TABLE {DECISIONS} DROP CONSTRAINT operational_decisions_disabled"
    )


@pytest.mark.parametrize("issuer_db", ["0013_account_integrity"], indirect=True)
@pytest.mark.parametrize(
    ("case", "constraint"),
    [
        ("valid", None),
        ("inclusive_lower_bounds", None),
        ("decision_before_capture", "ck_decision_acquisition_order"),
        ("decision_before_attestation", "ck_decision_acquisition_order"),
        ("attestation_before_capture", "ck_decision_acquisition_order"),
        ("substituted_capture_time", "fk_decision_acquisition_time"),
        ("substituted_attestation_time", "fk_decision_attestation"),
        ("exclusive_expiry", "check constraint"),
        ("missing_decision", "fk_claim_operational_decision"),
        ("missing_claim", "fk_decision_claim"),
        ("historical_claim", "fk_decision_claim"),
        ("wrong_claim", "fk_claim_operational_decision"),
        ("wrong_provenance", "fk_claim_operational_decision"),
        ("wrong_scope", "foreign key"),
        ("wrong_intent", "foreign key"),
        ("unattested_acquisition", "fk_decision_attestation"),
        ("wrong_attestation", "fk_decision_attestation"),
        ("wrong_authorization", "foreign key"),
        ("wrong_fingerprint", "foreign key"),
        ("wrong_reservation", "fk_decision_reservation"),
        ("wrong_revision", "fk_decision_reservation"),
        ("wrong_timestamp", "fk_decision_reservation"),
        ("wrong_original_expiry", "fk_decision_approval_time"),
        ("wrong_effective_expiry", "ck_decision_effective_window"),
    ],
)
def test_reciprocal_write_set(issuer_db, isolated_db, case, constraint):  # noqa: F811
    owner, runtime, issuer = issuer_db
    _, _, config = isolated_db
    proposal = issued(runtime, issuer)
    with owner.begin() as conn:
        unlock_disposable_fixture(conn)

    def write_set():
        with owner.begin() as conn:
            offsets = {
                "inclusive_lower_bounds": (0, 0),
                "decision_before_capture": (1, 2),
                "decision_before_attestation": (-1, 1),
                "attestation_before_capture": (-1, -2),
            }
            capture_offset, attestation_offset = offsets.get(case, (-2, -1))
            params = facts(
                conn,
                proposal,
                capture_offset=capture_offset,
                attestation_offset=attestation_offset,
            )
            if case != "missing_claim":
                conn.execute(CLAIM_EVENT, params)
                provenance = {
                    "historical_claim": None,
                    "wrong_provenance": uuid4(),
                }.get(case, params["decision"])
                conn.execute(CLAIM, params | {"provenance": provenance})
            if case != "missing_decision":
                if case == "unattested_acquisition":
                    unattested = acquisition(proposal.intent_id)
                    conn.execute(
                        FIXTURE_ACQUISITION,
                        unattested | {"captured": params["captured"]},
                    )
                    params["acquisition"] = unattested["id"]
                overrides = {
                    "exclusive_expiry": {"deadline": params["decided"]},
                    "substituted_capture_time": {
                        "captured": params["captured"] - timedelta(microseconds=1)
                    },
                    "substituted_attestation_time": {"attested": params["captured"]},
                    "wrong_claim": {"claim": uuid4()},
                    "wrong_scope": {"scope": scope_of(conn, other.id)},
                    "wrong_intent": {"intent": other.id},
                    "wrong_attestation": {"attestation": uuid4()},
                    "wrong_authorization": {"approval": uuid4()},
                    "wrong_fingerprint": {"fingerprint": "0" * 64},
                    "wrong_reservation": {"reservation": uuid4()},
                    "wrong_revision": {"revision": 1},
                    "wrong_timestamp": {
                        "decided": params["decided"] + timedelta(seconds=1)
                    },
                    "wrong_original_expiry": {
                        "expires": params["expires"] + timedelta(seconds=1)
                    },
                    "wrong_effective_expiry": {
                        "deadline": params["expires"] + timedelta(seconds=1)
                    },
                }
                conn.execute(DECISION, params | overrides.get(case, {}))
            executed.append(True)
        return params

    other = opening(GateJournal(runtime), scope=OTHER)
    executed = []
    if constraint is None:
        params = write_set()
        if case == "inclusive_lower_bounds":
            assert params["captured"] == params["attested"] == params["decided"]
        else:
            assert params["captured"] < params["attested"] < params["decided"]
        with (
            pytest.raises(DBAPIError, match="immutable") as error,
            owner.begin() as conn,
        ):
            conn.exec_driver_sql(
                "UPDATE public.execution_claims SET operational_decision_id = NULL"
            )
        assert error.value.orig.sqlstate == "55000"
        unique_fields = {
            "approval": "authorization_id",
            "acquisition": "acquisition_id",
            "attestation": "attestation_id",
            "reservation": "reservation_id",
            "claim": "claim_id",
        }
        for field, column in unique_fields.items():
            competing = {name: uuid4() for name in unique_fields}
            competing |= {"decision": uuid4(), "intent": other.id, field: params[field]}
            with (
                pytest.raises(DBAPIError, match=f"operational_decisions_{column}_key"),
                owner.begin() as conn,
            ):
                conn.execute(DECISION, params | competing)
        with pytest.raises(DBAPIError, match="Cannot downgrade with operational"):
            command.downgrade(config, PREVIOUS)
    else:
        with pytest.raises(DBAPIError, match=constraint):
            write_set()
        if case in {
            "missing_decision",
            "missing_claim",
            "historical_claim",
            "wrong_claim",
            "wrong_provenance",
        }:
            assert executed == [True], (
                "the write-set must fail when COMMIT checks the FKs"
            )
        with owner.connect() as conn:
            for table in (
                "public.execution_evidence",
                "public.execution_claims",
                "public.execution_reservations",
                "mrml_authority.trusted_acquisitions",
                "mrml_authority.acquisition_attestations",
                DECISIONS,
            ):
                assert conn.scalar(text(f"SELECT count(*) FROM {table}")) == 0


def test_shipped_barriers_and_roles(issuer_db):  # noqa: F811
    owner, runtime, issuer = issuer_db
    proposal = issued(runtime, issuer)
    with (
        pytest.raises(DBAPIError, match="operational_decisions_disabled"),
        owner.begin() as conn,
    ):
        conn.execute(DECISION, facts(conn, proposal))
    with (
        pytest.raises(DBAPIError, match="Account claim admission is unavailable"),
        owner.begin() as conn,
    ):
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
        assert conn.execute(
            text("""
            SELECT rolcanlogin,
                has_database_privilege(oid, current_database(), 'CONNECT')
            FROM pg_roles
            WHERE rolname IN ('mrml_admission_service', 'mrml_admission_owner')
        """)
        ).all() == [(False, False), (False, False)]
        assert (
            conn.execute(
                text("""
            SELECT rolname FROM pg_roles
            WHERE rolname IN ('mrml_runtime', 'mrml_issuer')
            AND (NOT has_schema_privilege(oid, 'mrml_authority', 'USAGE')
                OR has_schema_privilege(oid, 'mrml_authority', 'CREATE')
                OR has_schema_privilege(oid, 'mrml_acquisition_api', 'USAGE')
                OR has_function_privilege(
                    oid, 'mrml_authority.lock_account(uuid)', 'EXECUTE'))
        """)
            ).all()
            == []
        )
        assert set(
            conn.execute(
                text("""
            SELECT r.rolname, p.oid::regprocedure::text
            FROM pg_roles r CROSS JOIN pg_proc p
            WHERE r.rolname IN ('mrml_runtime', 'mrml_issuer')
                AND p.pronamespace = 'mrml_authority'::regnamespace
                AND has_function_privilege(r.oid, p.oid, 'EXECUTE')
        """)
            )
        ) == {
            (role, "mrml_authority.empirical_open_gate_replay(uuid,uuid)")
            for role in ("mrml_runtime", "mrml_issuer")
        } | {("mrml_runtime", "mrml_authority.empirical_close_gate_replay(uuid,uuid)")}
        assert not conn.scalar(
            text("""
            SELECT EXISTS (
                SELECT FROM pg_proc p
                CROSS JOIN LATERAL
                    aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) acl
                WHERE p.pronamespace IN ('mrml_authority'::regnamespace,
                    'mrml_acquisition_api'::regnamespace) AND acl.grantee = 0
            )
        """)
        )

        signatures = conn.execute(
            text("""
            SELECT p.oid::regprocedure::text,
                has_function_privilege('mrml_admission_service', p.oid, 'EXECUTE')
            FROM pg_proc p
            WHERE p.pronamespace = 'mrml_acquisition_api'::regnamespace
        """)
        ).all()
        assert {
            signature.removeprefix("mrml_acquisition_api.")
            for signature, executable in signatures
            if executable
        } == {
            "resolve_intent(uuid)",
            "record_capture(uuid,uuid,uuid,uuid,uuid,uuid,text)",
            "resolve_native_intent(uuid,uuid)",
            "record_native_capture(uuid,uuid,uuid,text,text)",
            "native_open_inputs(uuid,uuid)",
            "write_native_open(uuid,uuid,uuid,uuid,uuid,uuid,text,uuid,uuid,"
            "timestamp with time zone,timestamp with time zone,"
            "timestamp with time zone,text)",
            "read_native_open(uuid,uuid,uuid,uuid,uuid,uuid,uuid,uuid,uuid,text)",
            "establish_native_hold(jsonb,xid8,integer)",
            "inspect_native_hold(uuid,uuid)",
            "recover_native_hold(uuid,uuid,jsonb,text)",
            "read_empirical_open(uuid,uuid)",
            "establish_empirical_hold(uuid,uuid,uuid,uuid,xid8,integer,jsonb)",
            "inspect_empirical_hold(uuid,uuid,jsonb)",
            "empirical_dispatch_phase(jsonb,text,jsonb)",
            "empirical_reconciliation_snapshot(uuid,uuid,text)",
            "record_empirical_reconciliation_observation(uuid,uuid,text,uuid,text)",
            "reserve_empirical_reconciliation_read(uuid,uuid,text,uuid,text)",
            "empirical_reconciliation_scope_allowed(uuid)",
            "lock_empirical_reconciliation_scope(uuid,uuid,text)",
            "empirical_reconciliation_context(uuid,uuid,text)",
            "read_empirical_open_reconciliation(uuid,uuid,text)",
            "write_empirical_open(uuid,text,timestamp with time zone)",
            "archive_empirical_open_marker(uuid,uuid,jsonb,jsonb)",
            "read_empirical_close_predecessor(uuid,uuid)",
            "reserve_empirical_close_capture(uuid,uuid,uuid)",
            "empirical_dispatch_lane(uuid,uuid)",
            "actual_demo_status(uuid,uuid,text,uuid)",
        }
        assert {
            signature.removeprefix("mrml_acquisition_api.")
            for signature, executable in signatures
            if not executable
        } == {
            "record_empirical_open_reconciliation(uuid,uuid,text,text,text,uuid,"
            "integer,uuid,uuid,uuid,uuid,uuid,timestamp with time zone,"
            "timestamp with time zone,jsonb,jsonb)",
            "record_empirical_open_attribution(uuid,uuid,text,text,text)",
            "read_empirical_reconciliation_source(uuid,uuid,text)",
            "empirical_native_successor_predicate(uuid,uuid,text)",
            "finalize_empirical_open(uuid,uuid,text)",
            "finalize_empirical_non_execution(uuid,uuid,uuid,text)",
            "finalize_empirical_close(uuid,uuid,text)",
            "read_empirical_close_finalization(uuid,uuid,text)",
            "read_empirical_open_finalization(uuid,uuid,text)",
            "lock_empirical_open_finalization_scope(uuid,uuid,text)",
        }
        assert conn.execute(
            text("""
            SELECT r.rolname, acl.privilege_type, acl.is_grantable
            FROM pg_proc p
            CROSS JOIN LATERAL aclexplode(p.proacl) acl
            JOIN pg_roles r ON r.oid = acl.grantee
            WHERE p.oid = 'mrml_acquisition_api.finalize_empirical_non_execution'
                '(uuid,uuid,uuid,text)'::regprocedure
        """)
        ).all() == [("mrml_reconciliation_service", "EXECUTE", False)]
        assert not conn.scalar(
            text("""
            SELECT EXISTS (
                SELECT FROM pg_roles
                WHERE rolname IN (
                    'mrml_runtime', 'mrml_issuer', 'mrml_admission_service'
                )
                AND has_function_privilege(
                    oid, 'mrml_acquisition_api.finalize_empirical_non_execution'
                        '(uuid,uuid,uuid,text)', 'EXECUTE')
            )
        """)
        )
        assert not conn.scalar(
            text("""
            SELECT EXISTS (
                SELECT FROM pg_roles
                WHERE rolname IN (
                    'mrml_runtime', 'mrml_issuer', 'mrml_admission_service'
                )
                AND (has_table_privilege(
                    oid, 'mrml_authority.operator_principals', 'SELECT,INSERT,UPDATE'
                ) OR has_table_privilege(
                    oid, 'mrml_authority.approval_principals', 'SELECT,INSERT,UPDATE'
                ))
            )
        """)
        )

        for relation in ("operator_principals", "approval_principals"):
            grants = conn.execute(
                text("""
                    SELECT has_table_privilege(
                        'mrml_admission_owner', :relation, 'SELECT'
                    ),
                        has_table_privilege('mrml_admission_owner', :relation,
                            'INSERT,UPDATE,DELETE,TRUNCATE')
                """),
                {"relation": f"mrml_authority.{relation}"},
            ).one()
            assert grants == (True, False)


def wait_for_lock(observer, waiting_pid, blocker_pid):
    deadline = monotonic() + 5
    while blocker_pid not in observer.scalar(
        text("SELECT pg_blocking_pids(:pid)"), {"pid": waiting_pid}
    ):
        assert monotonic() < deadline, "writer never waited on the account row"
        sleep(0.01)


def test_runtime_sql_serializes_and_snapshot_is_fresh(issuer_db):  # noqa: F811
    owner, runtime, _ = issuer_db
    journal = GateJournal(runtime)
    intent = opening(journal)
    other = opening(journal, scope=OTHER)
    restriction = text("""
        INSERT INTO public.broker_gate_transitions (
            id, scope_id, revision, previous_revision, decided_at, policy,
            actor, recorded_at, reason, before_blockers, after_blockers
        ) VALUES (
            :id, :scope, 1, 0, clock_timestamp(), 'account-gate-v1',
            'fixture', clock_timestamp(), 'OPERATIONAL_RESTRICTION', '[]',
            '["OPERATIONAL_RESTRICTION"]'
        )
    """)
    count = text(
        "SELECT count(*) FROM public.broker_gate_transitions WHERE scope_id = :scope"
    )
    with (
        owner.connect() as reader,
        runtime.connect() as writer,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        scope = {"scope": scope_of(reader, intent.id)}
        independent = {"scope": scope_of(reader, other.id)}
        reader.execute(LOCK, scope)
        writer_pid = writer.scalar(text("SELECT pg_backend_pid()"))
        writer.exec_driver_sql("SET LOCAL lock_timeout = '10s'")
        result = pool.submit(writer.execute, restriction, scope | {"id": uuid4()})
        wait_for_lock(
            reader, writer_pid, reader.scalar(text("SELECT pg_backend_pid()"))
        )
        assert reader.scalar(count, scope) == 0
        with runtime.begin() as connection:
            connection.exec_driver_sql("SET LOCAL lock_timeout = '1s'")
            connection.execute(restriction, independent | {"id": uuid4()})
        reader.rollback()
        assert result.result(timeout=5).rowcount == 1
        assert reader.scalar(count, scope) == 0
        writer.commit()
        reader.execute(LOCK, scope)
        assert reader.scalar(count, scope) == 1


@pytest.mark.parametrize(
    ("table", "role"),
    [
        ("public.broker_observations", "runtime"),
        ("public.broker_assessments", "runtime"),
        ("public.broker_assessment_inputs", "runtime"),
        ("public.broker_gate_transitions", "runtime"),
        ("public.execution_claims", "owner"),
        ("public.execution_approvals", "owner"),
        ("public.execution_reservations", "owner"),
        ("mrml_authority.trusted_acquisitions", "owner"),
        ("mrml_authority.acquisition_attestations", "owner"),
        ("mrml_authority.operational_decisions", "owner"),
    ],
)
def test_each_scoped_insert_reaches_account_lock(issuer_db, table, role):  # noqa: F811
    owner, runtime, _ = issuer_db
    intent = opening(GateJournal(runtime))
    engine = runtime if role == "runtime" else owner
    with owner.begin() as holder, engine.begin() as writer:
        params = {"scope": scope_of(holder, intent.id)}
        holder.execute(LOCK, params)
        writer.exec_driver_sql("SET LOCAL lock_timeout = '100ms'")
        # Omit unrelated columns. Waiting before shape checks proves the SQL path
        # reaches the lock even outside the Python application APIs.
        with pytest.raises(DBAPIError) as error, writer.begin_nested():
            writer.execute(
                text(f"INSERT INTO {table} (scope_id) VALUES (:scope)"), params
            )
        assert error.value.orig.sqlstate == "55P03"


def test_issuer_confirmation_expires_while_waiting(issuer_db):  # noqa: F811
    owner, runtime, issuer = issuer_db
    intent = opening(GateJournal(runtime))
    approval = ApprovalJournal(issuer, account=ACCOUNT.account_id, operator=OPERATOR)
    presentation, _ = approval.present(intent.id)
    issue = text("""
        SELECT public.mrml_issue_approval(
            :intent, :approval, :account, :canonical, :fingerprint, :operator, :started
        )
    """)
    with (
        owner.connect() as holder,
        issuer.connect() as writer,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        holder.execute(LOCK, {"scope": scope_of(holder, intent.id)})
        writer_pid = writer.scalar(text("SELECT pg_backend_pid()"))
        writer.exec_driver_sql("SET LOCAL lock_timeout = '10s'")
        started = holder.scalar(
            text("SELECT clock_timestamp() - interval '58 seconds'")
        )
        result = pool.submit(
            writer.execute,
            issue,
            {
                "intent": intent.id,
                "approval": presentation.authorization_id,
                "account": presentation.account,
                "canonical": presentation.canonical,
                "fingerprint": presentation.fingerprint,
                "operator": OPERATOR,
                "started": started,
            },
        )
        wait_for_lock(
            holder, writer_pid, holder.scalar(text("SELECT pg_backend_pid()"))
        )
        holder.exec_driver_sql("SELECT pg_sleep(2.1)")
        holder.rollback()
        with pytest.raises(DBAPIError, match="Confirmation expired"):
            result.result(timeout=5)
        writer.rollback()
    assert approval.issue(*approval.present(intent.id))


def test_mapping_dml_and_reassignment(issuer_db):  # noqa: F811
    owner, runtime, _ = issuer_db
    journal = GateJournal(runtime)
    first, second = opening(journal), opening(journal, scope=OTHER)
    insert = text(f"INSERT INTO {MAPPING} VALUES ('mrml_admission_service', :scope)")
    update = text(f"UPDATE {MAPPING} SET scope_id = :scope")
    delete = text(f"DELETE FROM {MAPPING}")
    with owner.connect() as holder:
        old = {"scope": scope_of(holder, first.id)}
        new = {"scope": scope_of(holder, second.id)}
        for sql in (insert, update, delete):
            holder.execute(LOCK, old)
            with owner.begin() as writer, pytest.raises(DBAPIError) as error:
                writer.exec_driver_sql("SET LOCAL lock_timeout = '100ms'")
                writer.execute(sql, old)
            assert error.value.orig.sqlstate == "55P03"
            holder.rollback()
            if sql is insert:
                with owner.begin() as writer:
                    writer.execute(sql, old)
        with (
            pytest.raises(DBAPIError, match="reassignment requires delete/insert"),
            owner.begin() as writer,
        ):
            writer.execute(update, new)
        with owner.begin() as writer:
            for scope in sorted((old, new), key=lambda row: row["scope"]):
                writer.execute(LOCK, scope)
            writer.execute(delete)
            writer.execute(insert, new)
        assert holder.scalar(text(f"SELECT scope_id FROM {MAPPING}")) == new["scope"]


def test_populated_upgrade_and_downgrade_preserve_0012_history(isolated_db):  # noqa: F811
    owner, url, config = isolated_db
    command.upgrade(config, PREVIOUS)
    provision(owner)
    with owner.begin() as conn:
        conn.exec_driver_sql("ALTER ROLE mrml_issuer LOGIN")
    runtime = create_engine(url.set(username="mrml_runtime"))
    issuer = create_engine(url.set(username="mrml_issuer"))
    try:
        proposal = issued(runtime, issuer)
        journal = GateJournal(owner)
        claim = journal.claim_dispatch(ACCOUNT, proposal.intent_id)
        with owner.begin() as conn:
            # A historical administrative attestation can predate capture.
            params = facts(conn, proposal, capture_offset=-1, attestation_offset=-2)
            conn.execute(
                text(
                    f"INSERT INTO {MAPPING} VALUES ('mrml_admission_service', :scope)"
                ),
                params,
            )

        def snapshot():
            with owner.connect() as conn:
                return {
                    table: conn.execute(
                        text(f"""
                            SELECT to_jsonb(row) - 'operational_decision_id'
                                - 'native_decision_id' - 'empirical_decision_id'
                                - 'legacy_authorization_id'
                            FROM {table} AS row ORDER BY to_jsonb(row)::text
                        """)
                    )
                    .scalars()
                    .all()
                    for table in (
                        "public.execution_accounts",
                        "public.execution_intents",
                        "public.execution_evidence",
                        "public.execution_claims",
                        "public.execution_approvals",
                        "public.execution_reservations",
                        "mrml_authority.trusted_acquisitions",
                        "mrml_authority.acquisition_attestations",
                        MAPPING,
                    )
                }

        before = snapshot()
        command.upgrade(config, "head")
        provision(owner)
        command.check(config)
        assert before == snapshot()
        assert journal.claim_history(ACCOUNT) == (claim,)
        with owner.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT operational_decision_id FROM public.execution_claims")
                ).scalar_one()
                is None
            )
            assert (
                conn.scalar(
                    text("SELECT empirical_decision_id FROM public.execution_claims")
                )
                is None
            )
            assert conn.execute(
                text("""
                    SELECT empirical_decision_id,
                        legacy_authorization_id = authorization_id
                    FROM public.execution_reservations
                """)
            ).one() == (None, True)
        command.downgrade(config, PREVIOUS)
        provision(owner)
        assert before == snapshot()
        assert journal.claim_history(ACCOUNT) == (claim,)
    finally:
        runtime.dispose()
        issuer.dispose()


def test_reservation_rechecks_expiry_after_account_wait(issuer_db):  # noqa: F811
    owner, runtime, _ = issuer_db
    intent = opening(GateJournal(runtime))
    params = {
        "intent": intent.id,
        "approval": intent.authorization_id,
        "id": uuid4(),
        "canonical": intent.canonical_request,
        "operator": OPERATOR,
        "account": ACCOUNT.account_id,
    }
    with owner.begin() as conn:
        expires = conn.scalar(
            text("""
                INSERT INTO public.execution_approvals (
                    authorization_id, intent_id, scope_id, account_id, operation,
                    canonical_request, fingerprint, operator, confirmation,
                    issued_at, expires_at
                )
                SELECT :approval, id, scope_id, :account, operation, :canonical,
                    fingerprint, :operator, 'CONFIRMED',
                    clock_timestamp() - interval '1 minute',
                    clock_timestamp() + interval '3 seconds'
                FROM public.execution_intents WHERE id = :intent
                RETURNING expires_at
            """),
            params,
        )
    with (
        owner.connect() as holder,
        owner.connect() as writer,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        holder.execute(LOCK, {"scope": scope_of(holder, intent.id)})
        writer_pid = writer.scalar(text("SELECT pg_backend_pid()"))
        writer.exec_driver_sql("SET LOCAL lock_timeout = '10s'")
        result = pool.submit(writer.execute, CONSUMPTION, params)
        wait_for_lock(
            holder, writer_pid, holder.scalar(text("SELECT pg_backend_pid()"))
        )
        assert holder.scalar(text("SELECT clock_timestamp()")) < expires
        holder.execute(
            text("""
                SELECT pg_sleep(greatest(0, extract(epoch FROM
                    CAST(:expires AS timestamptz) - clock_timestamp())) + 0.02)
            """),
            {"expires": expires},
        )
        holder.rollback()
        with pytest.raises(
            DBAPIError, match="Reservation approval unavailable or expired"
        ):
            result.result(timeout=5)
        writer.rollback()
    with owner.connect() as conn:
        assert (
            conn.scalar(text("SELECT count(*) FROM public.execution_reservations")) == 0
        )
