"""Exact-action and approved-policy provenance in disposable PostgreSQL."""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from time import monotonic, sleep
from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import DBAPIError, OperationalError
from test_approval import OPERATOR, issuer_db, opening  # noqa: F401
from test_execution_journal import ACCOUNT, OTHER
from test_ig_mini_risk import POLICY
from test_postgres_roles import assert_denied, isolated_db, provision  # noqa: F401
from test_protected_native_evidence import REQUEST_V2

from mrml.broker.approval import ApprovalJournal, ApprovalRefused, confirm_one
from mrml.broker.gate import GateJournal
from mrml.broker.journal import DispatchHeld, _json
from mrml.broker.mini_policy_admin import approve_policy, publish_policy
from mrml.data.protected_native_evidence import (
    decode_policy,
    digest,
    encode_policy,
    policy_digest,
)

DEFINITIONS = "mrml_authority.mini_policy_definitions"
APPROVALS = "mrml_authority.mini_policy_approvals"
BINDINGS = "mrml_authority.approval_mini_policies"
ISSUE = text("""
    SELECT public.mrml_issue_approval_v2(
        :intent, :auth, :account, :canonical, :fingerprint, :operator,
        :started, :principal, :policy, :digest
    )
""")


def action(runner, *, account=ACCOUNT, authorization=None, **terms):
    return GateJournal(runner).create_intent(
        account,
        idempotency_key=str(uuid4()),
        request=replace(REQUEST_V2, **terms),
        authorization_id=str(authorization or uuid4()),
    )


def publish(owner, account=ACCOUNT, policy=POLICY):
    canonical = encode_policy(policy)
    with owner.begin() as conn:
        identity = publish_policy(
            conn, account.account_id, canonical, digest(canonical)
        )
        scope = conn.scalar(
            text(f"SELECT scope_id FROM {DEFINITIONS} WHERE id = :id"), {"id": identity}
        )
        return {
            "id": identity,
            "scope_id": scope,
            "account": account.account_id,
            "digest": digest(canonical),
        }


def approve(conn, definition):
    return approve_policy(
        conn, definition["account"], definition["id"], definition["digest"]
    )


def principal(owner, definition):
    principal_id = uuid4()
    with owner.begin() as conn:
        conn.execute(
            text("""
                INSERT INTO mrml_authority.operator_principals
                    (scope_id, issuer_operator, principal_id)
                VALUES (:scope, :operator, :principal)
            """),
            {
                "scope": definition["scope_id"],
                "operator": OPERATOR,
                "principal": principal_id,
            },
        )
    return principal_id


def retire(conn, policy_id):
    conn.execute(
        text(f"""
            UPDATE {APPROVALS} SET retired_at = clock_timestamp() WHERE policy_id = :id
        """),
        {"id": policy_id},
    )


def sql_args(presented, started):
    policy = presented.policy
    assert policy
    return {
        "intent": presented.intent_id,
        "auth": presented.authorization_id,
        "account": presented.account,
        "canonical": presented.canonical,
        "fingerprint": presented.fingerprint,
        "operator": OPERATOR,
        "started": started,
        "principal": policy.principal_id,
        "policy": policy.policy_id,
        "digest": policy.digest,
    }


@pytest.fixture
def ready(issuer_db):  # noqa: F811
    owner, runner, issuer = issuer_db
    intent = action(runner)
    definition = publish(owner)
    principal(owner, definition)
    with owner.begin() as conn:
        approve(conn, definition)
    repo = ApprovalJournal(issuer, account=ACCOUNT.account_id, operator=OPERATOR)
    return owner, runner, issuer, intent, repo, definition


def test_policy_codec_identity():
    canonical = encode_policy(POLICY)
    assert decode_policy(canonical, policy_digest(POLICY)) == POLICY
    assert policy_digest(POLICY) == digest(canonical)
    second = replace(POLICY, reserve_sek=POLICY.reserve_sek + 1)
    assert second.policy_id == POLICY.policy_id
    assert policy_digest(second) != policy_digest(POLICY)


@pytest.mark.parametrize(
    "change",
    [
        lambda s: s + " ",
        lambda s: s.replace("{", '{"unknown":1,', 1),
        lambda s: s.replace("{", '{"policy_id":"duplicate",', 1),
        lambda s: s.replace("{", '{"policy_id":NaN,', 1),
        lambda s: s.replace('"1000"', '"NaN"'),
        lambda s: s.replace('"1000"', '"-1"'),
        lambda s: s.replace("mini-diagnostic-policy-v1", "other"),
        lambda s: s.replace(
            '"balance_tolerance_sek":"0.01"', '"balance_tolerance_sek":"Infinity"'
        ),
    ],
)
def test_policy_codec_refuses_noncanonical_and_invalid_data(change):
    original = encode_policy(POLICY)
    with pytest.raises(ValueError, match="canonical Mini"):
        altered = change(original)
        assert altered != original
        decode_policy(altered, digest(altered))
    with pytest.raises(ValueError, match="canonical Mini"):
        decode_policy(original, "0" * 64)


def test_lifecycle_and_exact_scope(issuer_db):  # noqa: F811
    owner, runner, issuer = issuer_db
    intent = action(runner)
    other = action(runner, account=OTHER)
    repo = ApprovalJournal(issuer, account=ACCOUNT.account_id, operator=OPERATOR)
    other_repo = ApprovalJournal(issuer, account=OTHER.account_id, operator=OPERATOR)
    first = publish(owner)
    second = publish(owner, policy=replace(POLICY, reserve_sek=POLICY.reserve_sek + 1))
    other_definition = publish(owner, OTHER)
    principal(owner, other_definition)
    with owner.begin() as conn:
        approve(conn, other_definition)
        approved_by, _ = approve(conn, first)
        assert approved_by == conn.scalar(text("SELECT session_user"))
    with pytest.raises(ApprovalRefused, match="principal and applicable policy"):
        repo.present(intent.id)
    principal(owner, first)
    assert other_repo.present(other.id)[0].policy.policy_id == other_definition["id"]
    shown, started = repo.present(intent.id)
    assert shown.policy.policy_id == first["id"]
    with owner.begin() as conn, pytest.raises(DBAPIError) as error:
        approve(conn, second)
    assert error.value.orig.sqlstate == "23505"
    assert_denied(
        owner, f"UPDATE {DEFINITIONS} SET canonical = canonical", code="55000"
    )
    assert_denied(owner, f"UPDATE {APPROVALS} SET approved_by = 'label'", code="23514")
    with owner.begin() as conn:
        retire(conn, first["id"])
    with pytest.raises(ApprovalRefused, match="principal and applicable policy"):
        repo.present(intent.id)
    assert_denied(owner, f"UPDATE {APPROVALS} SET retired_at = NULL", code="23514")
    with owner.begin() as conn:
        approve(conn, second)
    with pytest.raises(ApprovalRefused, match="policy changed"):
        repo.issue(shown, started)
    assert repo.present(intent.id)[0].policy.policy_id == second["id"]


def test_publication_alone_with_active_principal(issuer_db):  # noqa: F811
    owner, runner, issuer = issuer_db
    intent = action(runner)
    principal(owner, publish(owner))
    repo = ApprovalJournal(issuer, account=ACCOUNT.account_id, operator=OPERATOR)
    with pytest.raises(ApprovalRefused, match="applicable policy"):
        repo.present(intent.id)


@pytest.mark.parametrize("side", ["BUY", "SELL"])
def test_confirmation_preserves_exact_action_and_policy(ready, side):
    owner, runner, _, _, repo, definition = ready
    intent = action(runner, side=side, request_reference="restricted-1")
    messages = []

    def read(prompt, _deadline):
        if prompt.startswith("Committed"):
            return str(intent.id)
        return prompt.removeprefix("To confirm this exact action, type ").removesuffix(
            ": "
        )

    authorization, expiry = confirm_one(repo, read, messages.append)
    assert str(authorization) == intent.authorization_id
    assert intent.canonical_request in messages[0]
    assert "100 conventional pips" in messages[1]
    assert definition["digest"] in messages[1]
    assert str(definition["id"]) in messages[1]
    with owner.connect() as conn:
        binding = conn.execute(text(f"SELECT * FROM {BINDINGS}")).mappings().one()
        assert binding["expires_at"] == expiry
        assert expiry == binding["confirmation_started_at"] + timedelta(minutes=5)
        assert binding["policy_id"] == definition["id"]
        assert binding["digest"] == definition["digest"]
        assert binding["principal_id"] == repo.present(intent.id)[0].policy.principal_id
        for table in (
            "execution_claims",
            "execution_reservations",
            "mrml_authority.operational_decisions",
        ):
            assert conn.scalar(text(f"SELECT count(*) FROM {table}")) == 0
    with pytest.raises(DispatchHeld):
        GateJournal(runner).claim_dispatch(ACCOUNT, intent.id)


@pytest.mark.parametrize(
    "terms",
    [
        {"quantity": Decimal("0.11")},
        {"stop_distance": Decimal("99")},
        {"guaranteed_stop": True},
        {"force_open": False},
        {"limit_distance": Decimal("3")},
        {"time_in_force": "FILL_OR_KILL"},
    ],
)
def test_outside_profile_is_refused_before_presentation(ready, terms):
    _, runner, issuer, intent, repo, _ = ready
    outside = action(runner, **terms)
    with pytest.raises(ApprovalRefused, match="version-2 terms"):
        repo.present(outside.id)
    shown, started = repo.present(intent.id)
    params = sql_args(shown, started) | {
        "intent": outside.id,
        "auth": outside.authorization_id,
        "canonical": outside.canonical_request,
        "fingerprint": outside.fingerprint,
    }
    with issuer.begin() as conn, pytest.raises(DBAPIError) as error:
        conn.execute(ISSUE, params)
    assert error.value.orig.sqlstate == "22023"


def test_v2_concurrent_replay_and_original_expiry(ready):
    _, runner, _, intent, repo, _ = ready
    shown, started = repo.present(intent.id)
    with ThreadPoolExecutor(max_workers=2) as workers:
        first, second = workers.map(lambda _: repo.issue(shown, started), range(2))
    assert first == second == (shown.authorization_id, started + timedelta(minutes=5))
    with pytest.raises(DBAPIError):
        repo.issue(*repo.present(intent.id))
    conflict = action(runner, authorization=shown.authorization_id)
    with pytest.raises(DBAPIError):
        repo.issue(*repo.present(conflict.id))


@pytest.mark.parametrize("target", ["policy", "principal"])
def test_eligibility_changes_while_waiting_for_account_lock(ready, target):
    owner, _, issuer, intent, repo, definition = ready
    shown, started = repo.present(intent.id)

    def issue():
        with issuer.begin() as conn, pytest.raises(DBAPIError) as error:
            conn.execute(ISSUE, sql_args(shown, started))
        return error.value.orig.sqlstate

    with ThreadPoolExecutor(max_workers=1) as pool, owner.connect() as blocker:
        with blocker.begin():
            blocker.execute(
                text("SELECT mrml_authority.lock_account(:scope)"),
                {"scope": definition["scope_id"]},
            )
            waiting = pool.submit(issue)
            # Synchronize with the server-side wait before committing retirement.
            with owner.connect().execution_options(
                isolation_level="AUTOCOMMIT"
            ) as monitor:
                deadline = monotonic() + 5
                while not monitor.scalar(
                    text("""
                    SELECT EXISTS (
                        SELECT FROM pg_stat_activity WHERE usename = 'mrml_issuer'
                            AND wait_event_type = 'Lock'
                    )
                """)
                ):
                    assert monotonic() < deadline
                    sleep(0.01)
            if target == "policy":
                retire(blocker, definition["id"])
            else:
                blocker.execute(
                    text("""
                    UPDATE mrml_authority.operator_principals SET active = false
                """)
                )
        assert waiting.result(timeout=5) == "P0002"
    with owner.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM execution_approvals")) == 0
        assert conn.scalar(text(f"SELECT count(*) FROM {BINDINGS}")) == 0


@pytest.mark.parametrize("committed", [True, False])
def test_read_only_recovery_of_uncertain_v2_commit(ready, committed):
    owner, _, issuer, intent, repo, definition = ready
    shown, started = repo.present(intent.id)

    def lost(connection):
        if committed:
            connection.connection.driver_connection.commit()
        raise OperationalError(None, None, OSError("synthetic disconnect"))

    event.listen(issuer, "commit", lost, once=True)
    if not committed:
        with pytest.raises(ApprovalRefused, match="unresolved"):
            repo.issue(shown, started)
        with owner.connect() as conn:
            assert conn.scalar(text("SELECT count(*) FROM execution_approvals")) == 0
            assert conn.scalar(text(f"SELECT count(*) FROM {BINDINGS}")) == 0
        return

    original = repo.issue(shown, started)
    assert original == (shown.authorization_id, started + timedelta(minutes=5))
    with owner.begin() as conn:
        retire(conn, definition["id"])
    assert repo._readback(shown, started=started) == original
    with pytest.raises(ApprovalRefused, match="applicable policy"):
        repo.present(intent.id)
    for field in ("policy_id", "principal_id"):
        mismatched = replace(shown, policy=replace(shown.policy, **{field: uuid4()}))
        with pytest.raises(ApprovalRefused, match="conflicting approval provenance"):
            repo._readback(mismatched, started=started)


def test_no_direct_v2_insertion_or_legacy_retrofit(ready):
    owner, runner, issuer, intent, repo, definition = ready
    shown, started = repo.present(intent.id)
    params = sql_args(shown, started)
    with issuer.begin() as conn, pytest.raises(DBAPIError) as legacy:
        conn.execute(
            text("""
            SELECT public.mrml_issue_approval(
                :intent, :auth, :account, :canonical, :fingerprint, :operator, :started
            )
        """),
            params,
        )
    assert legacy.value.orig.sqlstate == "22023"
    insert = text("""
        INSERT INTO execution_approvals
        SELECT :auth, :intent, scope_id, :account, 'OPEN', :canonical, :fingerprint,
            :operator, 'CONFIRMED', :started, :started + interval '5 minutes'
        FROM execution_intents WHERE id = :intent
    """)
    with owner.begin() as conn, pytest.raises(DBAPIError) as direct:
        conn.execute(insert, params)
    assert direct.value.orig.sqlstate == "23514"
    legacy_intent = opening(GateJournal(runner))
    legacy_shown, legacy_started = repo.present(legacy_intent.id)
    assert legacy_shown.policy is None
    repo.issue(legacy_shown, legacy_started)
    with owner.connect() as conn:
        assert conn.scalar(text(f"SELECT count(*) FROM {BINDINGS}")) == 0
        assert conn.scalar(text(f"SELECT count(*) FROM {APPROVALS}")) == 1
        assert definition["id"] == shown.policy.policy_id
    for role in (issuer, runner):
        assert_denied(role, f"INSERT INTO {DEFINITIONS} DEFAULT VALUES")
        assert_denied(role, f"UPDATE {APPROVALS} SET retired_at = clock_timestamp()")
        assert_denied(role, f"INSERT INTO {BINDINGS} DEFAULT VALUES")


def test_ambiguous_policy_fails_in_presentation_and_sql(ready):
    owner, _, issuer, intent, repo, _ = ready
    shown, started = repo.present(intent.id)
    other = publish(owner, policy=replace(POLICY, reserve_sek=POLICY.reserve_sek + 1))
    with owner.begin() as conn:
        # Simulate damaged applicability state despite the normal unique index.
        conn.exec_driver_sql("DROP INDEX mrml_authority.uq_applicable_mini_policy")
        approve(conn, other)
    with pytest.raises(ApprovalRefused, match="applicable policy"):
        repo.present(intent.id)
    with issuer.begin() as conn, pytest.raises(DBAPIError) as error:
        conn.execute(ISSUE, sql_args(shown, started))
    assert error.value.orig.sqlstate == "P0003"


def test_deferred_principal_check_rolls_back_both_writes(ready):
    owner, _, issuer, intent, repo, _ = ready
    shown, started = repo.present(intent.id)
    with owner.begin() as conn:
        conn.exec_driver_sql(
            "ALTER TABLE execution_approvals DISABLE TRIGGER bind_issued_principal"
        )
    with pytest.raises(DBAPIError) as error, issuer.begin() as conn:
        conn.execute(ISSUE, sql_args(shown, started))
        assert conn.scalar(text("SELECT count(*) FROM execution_approvals")) == 1
    assert error.value.orig.sqlstate == "23503"
    with owner.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM execution_approvals")) == 0
        assert conn.scalar(text(f"SELECT count(*) FROM {BINDINGS}")) == 0


@pytest.mark.parametrize(
    "table",
    [BINDINGS, "mrml_authority.approval_principals"],
)
def test_incomplete_historical_provenance_never_recovers(ready, table):
    owner, _, _, intent, repo, _ = ready
    shown, started = repo.present(intent.id)
    repo.issue(shown, started)
    with owner.begin() as conn:
        # Deliberate superuser corruption of the disposable fixture only.
        conn.exec_driver_sql("SET LOCAL session_replication_role = replica")
        conn.exec_driver_sql(f"DELETE FROM {table}")
    with pytest.raises(ApprovalRefused, match="conflicting approval provenance"):
        repo._readback(shown, started=started)


def test_policy_and_issuer_privileges(ready):
    owner, _, _, _, _, _ = ready
    with owner.connect() as conn:
        for role in (
            "mrml_issuer",
            "mrml_runtime",
            "mrml_admission_service",
            "mrml_admission_owner",
        ):
            for table in (DEFINITIONS, APPROVALS, BINDINGS):
                assert not conn.scalar(
                    text(
                        "SELECT has_table_privilege("
                        ":role, :table, 'INSERT, UPDATE, DELETE')"
                    ),
                    {"role": role, "table": table},
                )
        for signature in (
            "public.mrml_present_approval_policy(text,text)",
            "public.mrml_read_approval_v2(uuid,text,text)",
            "public.mrml_issue_approval_v2("
            "uuid,uuid,text,text,text,text,timestamptz,uuid,uuid,text)",
        ):
            assert conn.scalar(
                text("SELECT has_function_privilege('mrml_issuer', :fn, 'EXECUTE')"),
                {"fn": signature},
            )
            for role in (
                "mrml_runtime",
                "mrml_admission_service",
                "mrml_admission_owner",
            ):
                assert not conn.scalar(
                    text("SELECT has_function_privilege(:role, :fn, 'EXECUTE')"),
                    {"fn": signature, "role": role},
                )
        assert conn.execute(
            text("""
            SELECT rolcanlogin,
                has_database_privilege(oid, current_database(), 'CONNECT')
            FROM pg_roles
            WHERE rolname IN ('mrml_admission_service', 'mrml_admission_owner')
        """)
        ).all() == [(False, False), (False, False)]


def test_upgrade_preserves_original_diagnostic_approval(isolated_db):  # noqa: F811
    owner, url, migration = isolated_db
    command.upgrade(migration, "0015_native_evidence")
    provision(owner)
    with owner.begin() as conn:
        conn.exec_driver_sql("ALTER ROLE mrml_issuer LOGIN")
    issuer = create_engine(url.set(username="mrml_issuer"))
    try:
        # The original no-stop shape stays diagnostic on both schema versions.
        intent = action(
            owner,
            stop_distance=None,
            stop_distance_unit=None,
        )
        assert '"version":1' in intent.canonical_request
        assert '"stop_distance":null' in intent.canonical_request
        repo = ApprovalJournal(issuer, account=ACCOUNT.account_id, operator=OPERATOR)
        shown, started = repo.present(intent.id)
        original = repo.issue(shown, started)
        with owner.connect() as conn:
            before = conn.execute(text("SELECT * FROM execution_approvals")).one()
        command.upgrade(migration, "head")
        provision(owner)
        with owner.connect() as conn:
            assert (
                conn.execute(text("SELECT * FROM execution_approvals")).one() == before
            )
            for table in (DEFINITIONS, APPROVALS, BINDINGS):
                assert conn.scalar(text(f"SELECT count(*) FROM {table}")) == 0
        assert repo._readback(shown, started=started) == original
        command.downgrade(migration, "0015_native_evidence")
        assert repo._readback(shown, started=started) == original
    finally:
        issuer.dispose()


def test_wrong_stop_unit_cannot_bypass_v2_sql(ready):
    _, runner, issuer, intent, repo, _ = ready
    shown, started = repo.present(intent.id)
    alternate = _json(
        json.loads(shown.canonical) | {"stop_distance_unit": "NATIVE_POINTS"}
    )
    identity, authorization = uuid4(), uuid4()
    with runner.begin() as conn:
        conn.execute(
            text("""
                INSERT INTO execution_intents (
                    id, scope_id, idempotency_key, operation, request, fingerprint,
                    quantity, stop_distance, authorization_id, created_at
                )
                SELECT :id, scope_id, :key, 'OPEN', CAST(:canonical AS json), :digest,
                    quantity, stop_distance, :auth, clock_timestamp()
                FROM execution_intents WHERE id = :source
            """),
            {
                "id": identity,
                "key": str(identity),
                "canonical": alternate,
                "digest": digest(alternate),
                "auth": str(authorization),
                "source": intent.id,
            },
        )
    with pytest.raises(ApprovalRefused, match="committed request binding"):
        repo.present(identity)
    with issuer.begin() as conn, pytest.raises(DBAPIError) as error:
        conn.execute(
            ISSUE,
            sql_args(shown, started)
            | {
                "intent": identity,
                "auth": authorization,
                "canonical": alternate,
                "fingerprint": digest(alternate),
            },
        )
    assert error.value.orig.sqlstate == "22023"


@pytest.mark.parametrize("extra_key", [False, True])
def test_sql_rejects_missing_or_unknown_policy_fields(issuer_db, extra_key):  # noqa: F811
    owner, runner, _ = issuer_db
    action(runner)
    version, policy = json.loads(encode_policy(POLICY))
    if extra_key:
        policy["unknown"] = "limit"
    else:
        policy = {}
    canonical = json.dumps([version, policy])
    with owner.begin() as conn, pytest.raises(DBAPIError) as error:
        conn.execute(
            text(f"""
                INSERT INTO {DEFINITIONS} (scope_id, canonical)
                SELECT id, :canonical FROM execution_accounts
            """),
            {"canonical": canonical},
        )
    assert error.value.orig.sqlstate == "23514"


@pytest.mark.parametrize("fault", ["malformed", "noncanonical", "digest"])
def test_administrative_validation_refuses_invalid_applicability(issuer_db, fault):  # noqa: F811
    owner, runner, issuer = issuer_db
    intent = action(runner)
    canonical = encode_policy(POLICY)
    if fault == "malformed":
        canonical = canonical.replace('"1000"', '"NaN"')
    elif fault == "noncanonical":
        canonical += " "
    expected_digest = "0" * 64 if fault == "digest" else digest(canonical)
    with owner.begin() as conn, pytest.raises(ValueError, match="canonical Mini"):
        publish_policy(conn, ACCOUNT.account_id, canonical, expected_digest)
    with owner.begin() as conn:
        assert conn.scalar(text(f"SELECT count(*) FROM {DEFINITIONS}")) == 0
        # Simulate structural inventory entered outside the reviewed Python procedure.
        identity, scope = conn.execute(
            text(f"""
                INSERT INTO {DEFINITIONS} (scope_id, canonical)
                SELECT id, :canonical FROM execution_accounts RETURNING id, scope_id
            """),
            {"canonical": canonical},
        ).one()
    principal(owner, {"scope_id": scope})
    with owner.begin() as conn, pytest.raises(ValueError, match="policy"):
        approve_policy(conn, ACCOUNT.account_id, identity, expected_digest)
    repo = ApprovalJournal(issuer, account=ACCOUNT.account_id, operator=OPERATOR)
    with pytest.raises(ApprovalRefused, match="applicable policy"):
        repo.present(intent.id)
    with owner.connect() as conn:
        assert conn.scalar(text(f"SELECT count(*) FROM {APPROVALS}")) == 0


def test_policy_approval_refuses_clock_before_publication(issuer_db):  # noqa: F811
    owner, runner, _ = issuer_db
    action(runner)
    definition = publish(owner)
    with owner.begin() as conn:
        # Model wall-clock regression by moving the immutable publication into the
        # future under disposable fixture privileges only.
        conn.exec_driver_sql("SET LOCAL session_replication_role = replica")
        conn.execute(
            text(f"""
            UPDATE {DEFINITIONS}
                SET published_at = clock_timestamp() + interval '1 hour'
        """)
        )
    with owner.begin() as conn, pytest.raises(DBAPIError) as error:
        approve(conn, definition)
    assert error.value.orig.sqlstate == "23514"
    assert "must already be published" in str(error.value.orig)


@pytest.mark.parametrize("fault", ["before_policy", "future", "nonfinite"])
def test_v2_issuance_refuses_inconsistent_confirmation_time(ready, fault):
    owner, _, issuer, intent, repo, _ = ready
    shown, started = repo.present(intent.id)
    with owner.connect() as conn:
        approved = conn.scalar(text(f"SELECT approved_at FROM {APPROVALS}"))
        published = conn.scalar(text(f"SELECT published_at FROM {DEFINITIONS}"))
    assert published <= approved <= started
    if fault == "before_policy":
        invalid = approved - timedelta(microseconds=1)
    elif fault == "future":
        invalid = started + timedelta(hours=1)
    else:
        invalid = "-infinity"
    with issuer.begin() as conn, pytest.raises(DBAPIError) as error:
        conn.execute(ISSUE, sql_args(shown, invalid))
    assert error.value.orig.sqlstate == "22023"
    assert (
        "Confirmation expired" if fault == "future" else "before confirmation"
    ) in str(error.value.orig)
    with owner.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM execution_approvals")) == 0
        assert conn.scalar(text(f"SELECT count(*) FROM {BINDINGS}")) == 0
