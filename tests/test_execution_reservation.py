from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import UUID, uuid4

import pytest
import test_account_gate as gate_fixtures
from alembic import command
from sqlalchemy import event, text
from sqlalchemy.exc import DBAPIError, OperationalError
from test_approval import OPERATOR, isolated_db, issuer_db, opening  # noqa: F401
from test_broker_observations import POSITION, REF, accepted
from test_execution_journal import ACCOUNT, OTHER, REQUEST
from test_postgres_roles import assert_denied

from mrml.broker import journal
from mrml.broker.admission import AdmissionJournal, OfflineEvidence, Outcome
from mrml.broker.approval import ApprovalJournal
from mrml.broker.gate import GateJournal
from mrml.broker.journal import JournalConflict, JournalStorageError
from mrml.broker.reservation import (
    ReservationBinding,
    ReservationJournal,
    ReservationUncertain,
)
from mrml.data.ig_eurusd_mini import MINI


def binding(intent, *, revision=0):
    return ReservationBinding(
        uuid4(),
        UUID(intent.authorization_id),
        intent.id,
        intent.scope,
        intent.operation,
        intent.canonical_request,
        intent.fingerprint,
        OPERATOR,
        revision,
    )


def issued(runner, issuer):
    intent = opening(GateJournal(runner))
    approvals = ApprovalJournal(issuer, account=ACCOUNT.account_id, operator=OPERATOR)
    approvals.issue(*approvals.present(intent.id))
    return binding(intent)


def row_count(owner):
    with owner.connect() as conn:
        return conn.scalar(text("SELECT count(*) FROM execution_reservations"))


def test_concurrent_replay_is_single_use(issuer_db):  # noqa: F811
    owner, runner, issuer = issuer_db
    original = issued(runner, issuer)
    repo = ReservationJournal(owner)
    barrier = Barrier(2)

    def reserve(_):
        barrier.wait(timeout=10)
        return repo.reserve(original)

    with ThreadPoolExecutor(max_workers=2) as workers:
        first, second = workers.map(reserve, range(2))
    assert first == second
    assert first.approval_issued_at <= first.decided_at < first.approval_expires_at
    assert not GateJournal(runner).claim_history(ACCOUNT)
    for changes in ({"id": uuid4()}, {"gate_revision": 1}, {"operator": "other"}):
        with pytest.raises(JournalConflict):
            repo.reserve(replace(original, **changes))
    assert row_count(owner) == 1


def test_conflicting_intents_and_stale_gate_revision(issuer_db):  # noqa: F811
    owner, runner, issuer = issuer_db
    first, second, stale = (issued(runner, issuer) for _ in range(3))
    repo = ReservationJournal(owner)
    barrier = Barrier(2)

    def reserve(proposal):
        barrier.wait(timeout=10)
        try:
            return repo.reserve(proposal)
        except JournalConflict:
            return None

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(reserve, (first, second)))
    assert sum(result is not None for result in results) == 1
    GateJournal(runner).restrict(
        uuid4(),
        ACCOUNT,
        expected_revision=0,
        actor="test",
        decided_at=datetime.now(UTC),
    )
    with pytest.raises(JournalConflict):
        repo.reserve(stale)
    assert row_count(owner) == 1
    winner = next(result for result in results if result is not None)
    assert repo.reserve(winner.binding) == winner


def test_exact_binding_missing_and_expired_approval(issuer_db):  # noqa: F811
    owner, runner, issuer = issuer_db
    repo = ReservationJournal(owner)
    valid = issued(runner, issuer)
    for changes in (
        {"scope": OTHER},
        {"scope": replace(ACCOUNT, environment="live")},
        {"intent_id": uuid4()},
        {"authorization_id": uuid4()},
        {"canonical_request": "{}"},
        {"fingerprint": "0" * 64},
        {"operator": "other"},
        {"operation": "CLOSE"},
    ):
        with pytest.raises(JournalConflict):
            repo.reserve(replace(valid, **changes))

    expired = binding(opening(GateJournal(runner)))
    with owner.begin() as conn:
        conn.execute(
            text("""
                INSERT INTO execution_approvals
                    (authorization_id, intent_id, scope_id, account_id, operation,
                     canonical_request, fingerprint, operator, confirmation,
                     issued_at, expires_at)
                SELECT :auth, i.id, i.scope_id, :account, i.operation, :canonical,
                    i.fingerprint, :operator, 'CONFIRMED',
                    clock_timestamp() - interval '10 minutes',
                    clock_timestamp() - interval '5 minutes'
                FROM execution_intents i WHERE i.id = :intent
            """),
            {
                "auth": expired.authorization_id,
                "account": ACCOUNT.account_id,
                "canonical": expired.canonical_request,
                "operator": OPERATOR,
                "intent": expired.intent_id,
            },
        )
    with pytest.raises(JournalConflict):
        repo.reserve(expired)
    opening(GateJournal(runner), scope=OTHER)
    for authorization, scope_name, revision in (
        (uuid4(), ACCOUNT.account_id, 0),
        (valid.authorization_id, OTHER.account_id, 0),
        (expired.authorization_id, ACCOUNT.account_id, 0),
        (valid.authorization_id, ACCOUNT.account_id, 1),
    ):
        # Exercise the database guard directly, including a forged decision time.
        with owner.begin() as conn, pytest.raises(DBAPIError) as error:
            conn.execute(
                text("""
                    INSERT INTO execution_reservations
                        (id, authorization_id, scope_id, gate_revision, decided_at)
                    SELECT :id, :auth, id, :revision,
                        clock_timestamp() - interval '8 minutes'
                    FROM execution_accounts WHERE account_id = :account
                """),
                {
                    "id": uuid4(),
                    "auth": authorization,
                    "revision": revision,
                    "account": scope_name,
                },
            )
        assert error.value.orig.sqlstate == "22023"
    assert row_count(owner) == 0


@pytest.mark.parametrize("committed", [True, False])
def test_ambiguous_commit_reads_on_a_fresh_connection(issuer_db, committed):  # noqa: F811
    owner, runner, issuer = issuer_db
    proposal = issued(runner, issuer)
    repo = ReservationJournal(owner)
    uncertain = []

    def lose_connection(conn):
        raw = conn.connection.driver_connection
        uncertain.append(raw)
        if committed:
            raw.commit()
        raise OperationalError(None, None, OSError("synthetic disconnect"))

    event.listen(owner, "commit", lose_connection, once=True)
    if committed:
        result = repo.reserve(proposal)
        assert result.binding == proposal
        assert result == repo.reserve(proposal)
    else:
        with pytest.raises(ReservationUncertain, match="Stop for review"):
            repo.reserve(proposal)
    assert len(uncertain) == 1 and uncertain[0].closed
    assert row_count(owner) == int(committed)


def test_role_isolation_immutable_history_and_no_evidence_shortcut(issuer_db):  # noqa: F811
    owner, runner, issuer = issuer_db
    proposal = issued(runner, issuer)
    for service in (runner, issuer):
        with pytest.raises(JournalStorageError):
            ReservationJournal(service).reserve(proposal)
        for sql in (
            "SELECT * FROM execution_reservations",
            "INSERT INTO execution_reservations DEFAULT VALUES",
            "UPDATE execution_reservations SET gate_revision = 99",
            "DELETE FROM execution_reservations",
            "TRUNCATE execution_reservations",
        ):
            assert_denied(service, sql)
    repo = ReservationJournal(owner)
    for rejected in (uuid4(), datetime.now(UTC) - timedelta(days=1), True):
        with pytest.raises(TypeError, match="unexpected keyword"):
            repo.reserve(proposal, evidence=rejected)

    opening_request = GateJournal(runner).read_intent(ACCOUNT, proposal.intent_id)[0]
    # The existing evaluator still treats fixture data as offline only.

    request = replace(REQUEST, instrument=MINI.epic, quantity=opening_request.quantity)
    decision = AdmissionJournal(runner).evaluate_offline(
        ACCOUNT, proposal.intent_id, request, OfflineEvidence(), at=datetime.now(UTC)
    )
    assert decision.outcome in {Outcome.REFUSED, Outcome.INCOMPLETE}
    repo.reserve(proposal)
    for sql in (
        "UPDATE execution_reservations SET gate_revision = 99",
        "DELETE FROM execution_reservations",
        "TRUNCATE execution_reservations, execution_claims, "
        "mrml_authority.operational_decisions, mrml_authority.native_open_decisions, "
        "broker_gate_transitions CASCADE",
    ):
        assert_denied(owner, sql, code="55000")


def test_separate_close_approval_and_legacy_claim(issuer_db, monkeypatch):  # noqa: F811
    owner, runner, issuer = issuer_db
    repo = ReservationJournal(owner)
    gate = GateJournal(owner)
    position = replace(POSITION, instrument=MINI.epic)
    monkeypatch.setattr(gate_fixtures, "POSITION", position)
    monkeypatch.setattr(
        gate_fixtures, "accepted", lambda **kw: accepted(instrument=MINI.epic, **kw)
    )
    approvals = ApprovalJournal(issuer, account=ACCOUNT.account_id, operator=OPERATOR)
    runtime = GateJournal(runner)
    opened = opening(runtime, reference=REF)
    approvals.issue(*approvals.present(opened.id))
    first = repo.reserve(binding(opened))

    class EarlierClaimClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) - timedelta(seconds=10)

    with monkeypatch.context() as patch:
        patch.setattr(journal, "datetime", EarlierClaimClock)
        claim = gate.claim_dispatch(ACCOUNT, opened.id)
    assessment, moment = gate_fixtures.make_assessment(gate, claim)
    gate_fixtures.resolve(gate, claim, assessment, moment)
    close = gate_fixtures.closing(runtime, auth=str(uuid4()))
    proposal = binding(close, revision=1)
    for candidate in (
        proposal,
        replace(proposal, authorization_id=first.binding.authorization_id),
    ):
        with pytest.raises(JournalConflict):
            repo.reserve(candidate)
    approvals.issue(*approvals.present(close.id))
    final = repo.reserve(proposal)
    assert final.binding.operation == "CLOSE"
    assert final.binding.authorization_id != first.binding.authorization_id
    assert runtime.claim_history(ACCOUNT) == (claim,)
    assert row_count(owner) == 2


def test_reservation_rolls_back_with_rejected_claim(issuer_db):  # noqa: F811
    owner, runner, issuer = issuer_db
    proposal = issued(runner, issuer)
    params = {
        "reservation": proposal.id,
        "authorization": proposal.authorization_id,
        "intent": proposal.intent_id,
        "claim": uuid4(),
    }
    with pytest.raises(DBAPIError) as error, owner.begin() as conn:
        decided_at = conn.scalar(
            text("""
                INSERT INTO execution_reservations
                    (id, authorization_id, scope_id, gate_revision, decided_at)
                SELECT :reservation, :authorization, scope_id, 0, clock_timestamp()
                FROM execution_intents WHERE id = :intent
                RETURNING decided_at
            """),
            params,
        )
        assert decided_at is not None
        # The current schema has no operational claim path, even for the owner.
        conn.execute(
            text("""
                INSERT INTO execution_claims
                    (id, scope_id, intent_id, claim_number, claimed_at)
                SELECT :claim, scope_id, id, 2, clock_timestamp()
                FROM execution_intents WHERE id = :intent
            """),
            params,
        )
    assert error.value.orig.sqlstate == "23514"
    assert "Account claim admission is unavailable" in str(error.value.orig)
    assert row_count(owner) == 0
    assert not GateJournal(runner).claim_history(ACCOUNT)
    assert ReservationJournal(owner).reserve(proposal).binding == proposal


def test_downgrade_refuses_reservation_history(issuer_db, isolated_db):  # noqa: F811
    owner, runner, issuer = issuer_db
    _, _, config = isolated_db
    command.downgrade(config, "0009_exact_action_approvals")
    command.upgrade(config, "head")
    ReservationJournal(owner).reserve(issued(runner, issuer))
    with pytest.raises(RuntimeError, match="immutable reservation history"):
        command.downgrade(config, "0009_exact_action_approvals")
    assert row_count(owner) == 1
