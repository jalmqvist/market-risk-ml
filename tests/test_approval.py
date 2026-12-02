from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
import test_account_gate as gate_fixtures
from alembic import command
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import DBAPIError, OperationalError
from test_broker_observations import POSITION, REF, accepted
from test_execution_journal import ACCOUNT, OTHER, REQUEST
from test_postgres_roles import assert_denied, isolated_db, provision  # noqa: F401

from mrml.broker import journal
from mrml.broker.approval import (
    ApprovalJournal,
    ApprovalRefused,
    Presentation,
    confirm_one,
)
from mrml.broker.gate import GateJournal
from mrml.broker.journal import ApprovedRequest, JournalConflict
from mrml.data.ig_eurusd_mini import MINI

OPERATOR = "synthetic-operator"


@pytest.fixture
def issuer_db(isolated_db, request):  # noqa: F811
    owner, url, config = isolated_db
    command.upgrade(config, getattr(request, "param", "head"))
    provision(owner)
    with owner.begin() as conn:
        conn.exec_driver_sql("ALTER ROLE mrml_issuer LOGIN")
    issuer = create_engine(url.set(username="mrml_issuer"))
    runner = create_engine(url.set(username="mrml_runtime"))
    try:
        yield owner, runner, issuer
    finally:
        issuer.dispose()
        runner.dispose()


def opening(repo, *, scope=ACCOUNT, instrument=MINI.epic, reference=None, auth=None):
    return repo.create_intent(
        scope,
        idempotency_key=str(uuid4()),
        request=replace(
            REQUEST,
            instrument=instrument,
            request_reference=reference,
            quantity=POSITION.quantity,
        ),
        authorization_id=auth or str(uuid4()),
    )


def test_approval_grants_concurrency_and_replay(issuer_db):
    owner, runner, issuer = issuer_db
    intent = opening(GateJournal(runner))
    repo = ApprovalJournal(issuer, account=ACCOUNT.account_id, operator=OPERATOR)
    presentation, started = repo.present(intent.id)
    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(
            workers.map(lambda _: repo.issue(presentation, started), range(2))
        )
    first, second = results
    assert first == second
    assert repo.issue(presentation, repo.present(intent.id)[1]) == first
    with owner.connect() as conn:
        row = conn.execute(text("SELECT * FROM execution_approvals")).mappings().one()
        assert row["operator"] == OPERATOR and row["confirmation"] == "CONFIRMED"
        assert row["intent_id"] == intent.id
        assert row["canonical_request"] == intent.canonical_request
        assert row["fingerprint"] == intent.fingerprint and row["operation"] == "OPEN"
        assert row["issued_at"] >= started
        assert row["expires_at"] == started + timedelta(minutes=5)

    for statement in (
        "INSERT INTO execution_approvals DEFAULT VALUES",
        "UPDATE execution_approvals SET operator = 'fake'",
        "DELETE FROM execution_approvals",
    ):
        assert_denied(runner, statement)
        assert_denied(issuer, statement)
        if not statement.startswith("INSERT"):
            assert_denied(owner, statement, code="55000")
    assert_denied(issuer, "INSERT INTO execution_claims DEFAULT VALUES")
    assert_denied(runner, "SET ROLE mrml_issuer")
    assert_denied(
        runner,
        """
        SELECT public.mrml_issue_approval(
            NULL::uuid, NULL::uuid, NULL, NULL, NULL, NULL, NULL::timestamptz
        )
    """,
    )
    with pytest.raises(ApprovalRefused, match="dedicated issuer"):
        ApprovalJournal(runner, account=ACCOUNT.account_id, operator=OPERATOR).present(
            intent.id
        )


def test_wrong_scope_product_fingerprint_and_conflicting_reservation(issuer_db):
    _, runner, issuer = issuer_db
    repo = ApprovalJournal(issuer, account=ACCOUNT.account_id, operator=OPERATOR)
    runtime = GateJournal(runner)
    with pytest.raises(LookupError, match="unavailable"):
        repo.present(opening(runtime, scope=OTHER).id)
    with pytest.raises(ApprovalRefused, match="binding"):
        repo.present(opening(runtime, instrument="OTHER").id)
    intent = opening(runtime)
    presentation, started = repo.present(intent.id)
    for changes in ({"fingerprint": "0" * 64}, {"operation": "CLOSE"}):
        with pytest.raises(ApprovalRefused, match="changed"):
            repo.issue(replace(presentation, **changes), started)
    # Bypass the client check to exercise PostgreSQL's actual fingerprint guard.
    with issuer.begin() as conn, pytest.raises(DBAPIError) as error:
        conn.execute(
            text("""
            SELECT public.mrml_issue_approval(
                :intent, :auth, :account, :canonical, 'wrong', 'test', :started
            )
        """),
            dict(
                intent=intent.id,
                auth=presentation.authorization_id,
                account=ACCOUNT.account_id,
                canonical=presentation.canonical,
                started=started,
            ),
        )
    assert error.value.orig.sqlstate == "22023"
    repo.issue(presentation, started)
    duplicate, timestamp = repo.present(
        opening(runtime, auth=intent.authorization_id).id
    )
    with pytest.raises(ApprovalRefused, match="conflicting"):
        repo.issue(duplicate, timestamp)


def test_database_clock_and_ambiguous_commit_recovery(issuer_db):
    owner, runner, issuer = issuer_db
    repo = ApprovalJournal(issuer, account=ACCOUNT.account_id, operator=OPERATOR)
    presentation, started = repo.present(opening(GateJournal(runner)).id)
    with pytest.raises(DBAPIError) as error:
        repo.issue(presentation, started - timedelta(seconds=90))
    assert error.value.orig.sqlstate == "22023"

    # Simulate a lost commit response after PostgreSQL has persisted the result.
    def lost_response(connection):
        connection.connection.driver_connection.commit()
        raise OperationalError(None, None, OSError("synthetic disconnect"))

    event.listen(issuer, "commit", lost_response, once=True)
    original = repo.issue(presentation, started)
    assert repo.issue(presentation, started) == original

    # Seed a historical row as the trusted owner, then use real DB time for
    # expiry and replay checks without sleeping through the validity window.
    expired, expired_started = repo.present(opening(GateJournal(runner)).id)
    with owner.begin() as conn:
        conn.execute(
            text("""
                INSERT INTO execution_approvals (
                    authorization_id, intent_id, scope_id, account_id, operation,
                    canonical_request, fingerprint, operator, confirmation,
                    issued_at, expires_at
                ) SELECT :authorization, id, scope_id, :account, operation,
                    :canonical, fingerprint, :operator, 'CONFIRMED',
                    clock_timestamp() - interval '6 minutes',
                    clock_timestamp() - interval '1 minute'
                FROM execution_intents WHERE id = :intent
            """),
            dict(
                authorization=expired.authorization_id,
                account=expired.account,
                canonical=expired.canonical,
                operator=OPERATOR,
                intent=expired.intent_id,
            ),
        )
    with pytest.raises(ApprovalRefused, match="expired"):
        repo.issue(expired, expired_started)


def test_ambiguous_uncommitted_attempt_does_not_retry(issuer_db):
    owner, runner, issuer = issuer_db
    repo = ApprovalJournal(issuer, account=ACCOUNT.account_id, operator=OPERATOR)
    presentation, started = repo.present(opening(GateJournal(runner)).id)

    def lost_before_commit(_):
        raise OperationalError(None, None, OSError("synthetic disconnect"))

    event.listen(issuer, "commit", lost_before_commit, once=True)
    with pytest.raises(ApprovalRefused, match="unresolved"):
        repo.issue(presentation, started)
    with owner.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM execution_approvals")) == 0


def test_full_close_requires_separate_exact_intent(issuer_db, monkeypatch):
    owner, runner, issuer = issuer_db
    position = replace(POSITION, instrument=MINI.epic)
    monkeypatch.setattr(gate_fixtures, "POSITION", position)
    monkeypatch.setattr(
        gate_fixtures, "accepted", lambda **kw: accepted(instrument=MINI.epic, **kw)
    )
    repo = ApprovalJournal(issuer, account=ACCOUNT.account_id, operator=OPERATOR)
    runtime = GateJournal(runner)
    open_intent = opening(runtime, reference=REF)
    open_id, _ = repo.issue(*repo.present(open_intent.id))

    class EarlierClaimClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) - timedelta(seconds=10)

    gate = GateJournal(owner)
    with monkeypatch.context() as patch:
        patch.setattr(journal, "datetime", EarlierClaimClock)
        claim = gate.claim_dispatch(ACCOUNT, open_intent.id)
    assessment, moment = gate_fixtures.make_assessment(gate, claim)
    gate_fixtures.resolve(gate, claim, assessment, moment)
    wrong = runtime.create_intent(
        ACCOUNT,
        idempotency_key="wrong-close",
        request=ApprovedRequest(
            "CLOSE",
            MINI.epic,
            "SELL",
            position.quantity * 2,
            "MARKET",
            "-",
            target_deal_id=position.deal_id,
        ),
        authorization_id=str(uuid4()),
    )
    with pytest.raises(JournalConflict, match="full-close terms"):
        repo.present(wrong.id)
    closing = gate_fixtures.closing(runtime, auth=str(uuid4()))
    presented, at = repo.present(closing.id)
    assert presented.operation == "CLOSE"
    close_id, _ = repo.issue(presented, at)
    assert open_id != close_id
    assert runtime.claim_history(ACCOUNT) == (claim,)


@pytest.mark.parametrize("failure", ["cancelled", "wrong challenge", "timeout"])
def test_confirmation_failures_never_issue(failure):
    intent = uuid4()
    started = datetime.now(UTC)
    presented = Presentation(intent, uuid4(), "account", "OPEN", "{}", "hash", None)
    reads = iter([str(intent), failure])

    class FakeIssuer:
        def present(self, _):
            return presented, started

        def issue(self, *_):
            pytest.fail("issuance reached without confirmation")

    def read(prompt, deadline):
        value = next(reads)
        if value == "cancelled":
            raise KeyboardInterrupt
        if value == "timeout":
            raise ApprovalRefused("confirmation timed out")
        return value

    with pytest.raises((ApprovalRefused, KeyboardInterrupt)):
        confirm_one(FakeIssuer(), read, lambda _: None)


def test_confirmation_renders_before_issuing_one_bound_action():
    intent, reservation = uuid4(), uuid4()
    now = datetime.now(UTC)
    canonical = '{"instrument":"CS.D.EURUSD.CEEM.IP","operation":"OPEN","version":1}'
    presented = Presentation(
        intent, reservation, "account", "OPEN", canonical, "fp", None
    )
    shown = []
    issued = []

    class FakeIssuer:
        def present(self, selected):
            assert selected == intent
            return presented, now

        def issue(self, exact, started):
            assert exact == presented and started == now
            issued.append(exact)
            return reservation, now + timedelta(minutes=5)

    def read(prompt, _deadline):
        if not shown:
            return str(intent)
        assert canonical in shown[0]
        assert "Fingerprint fp" in shown[0]
        assert prompt.startswith("To confirm this exact action, type OPEN ")
        return prompt.removeprefix("To confirm this exact action, type ").removesuffix(
            ": "
        )

    assert confirm_one(FakeIssuer(), read, shown.append)[0] == reservation
    assert issued == [presented]


def test_full_confirmation_persists_approval_without_execution_claim(issuer_db):
    """Real issuer journal + confirmation, disposable PostgreSQL, no broker writes."""
    owner, runner, issuer = issuer_db
    intent = opening(GateJournal(runner))
    journal = ApprovalJournal(issuer, account=ACCOUNT.account_id, operator=OPERATOR)
    rendered = []

    def read(prompt, _deadline):
        if prompt == "Committed intent UUID: ":
            return str(intent.id)
        assert len(rendered) == 1
        assert intent.canonical_request in rendered[0]
        assert intent.fingerprint in rendered[0]
        assert prompt.startswith("To confirm this exact action, type OPEN ")
        return prompt.removeprefix("To confirm this exact action, type ").removesuffix(
            ": "
        )

    authorization_id, expires_at = confirm_one(journal, read, rendered.append)
    assert authorization_id == UUID(intent.authorization_id)
    with owner.connect() as conn:
        approval = (
            conn.execute(
                text("SELECT * FROM execution_approvals WHERE authorization_id = :id"),
                {"id": authorization_id},
            )
            .mappings()
            .one()
        )
        assert approval["intent_id"] == intent.id
        assert approval["canonical_request"] == intent.canonical_request
        assert approval["fingerprint"] == intent.fingerprint
        assert approval["account_id"] == ACCOUNT.account_id
        assert approval["operator"] == OPERATOR
        assert approval["operation"] == "OPEN"
        assert approval["confirmation"] == "CONFIRMED"
        assert approval["expires_at"] == expires_at
        assert approval["expires_at"] <= approval["issued_at"] + timedelta(minutes=5)
        assert conn.scalar(text("SELECT count(*) FROM execution_claims")) == 0


def test_wrong_confirmation_persists_nothing_on_disposable_database(issuer_db):
    owner, runner, issuer = issuer_db
    intent = opening(GateJournal(runner))
    journal = ApprovalJournal(issuer, account=ACCOUNT.account_id, operator=OPERATOR)
    rendered = []

    def read(prompt, _deadline):
        if prompt == "Committed intent UUID: ":
            return str(intent.id)
        return "REFUSE"

    with pytest.raises(ApprovalRefused, match="confirmation refused"):
        confirm_one(journal, read, rendered.append)
    assert len(rendered) == 1
    with owner.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM execution_approvals")) == 0
        assert conn.scalar(text("SELECT count(*) FROM execution_claims")) == 0
