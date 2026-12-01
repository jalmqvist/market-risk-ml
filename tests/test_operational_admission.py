from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
import requests
import test_account_gate as gate_fixtures
from sqlalchemy import text
from test_approval import OPERATOR, isolated_db, issuer_db  # noqa: F401
from test_broker_observations import POSITION
from test_execution_journal import REQUEST
from test_execution_reservation import binding, row_count
from test_ig_broker_state import POSITION as IG_POSITION
from test_ig_demo_execution_evidence import (
    CREDENTIALS,
    LOGIN,
    MINI_MARKET,
    SESSION_INFO,
    setup,
)

from mrml.broker import journal, operational_admission
from mrml.broker.approval import ApprovalJournal
from mrml.broker.evidence import PositionRead, Provenance, Scope, WorkingOrderRead
from mrml.broker.gate import MAX_AGE, Blocker, GateJournal
from mrml.broker.journal import ApprovedRequest
from mrml.broker.observations import Collection
from mrml.broker.operational_admission import (
    OperationalAdmissionEvaluator,
    OperationalOutcome,
)
from mrml.broker.reservation import ReservationJournal
from mrml.data import ig
from mrml.data.ig_demo_execution_evidence import _DemoExecutionEvidence
from mrml.data.ig_eurusd_mini import MINI

SCOPE = Scope("IG", "demo", CREDENTIALS["account_id"])
PROPOSAL = replace(
    REQUEST,
    instrument=MINI.epic,
    quantity=Decimal("0.10"),
    order_type="MARKET",
    level=None,
    limit_distance=None,
)


@pytest.fixture
def journals(issuer_db):  # noqa: F811
    owner, runner, issuer = issuer_db
    return (
        owner,
        GateJournal(runner),
        ApprovalJournal(issuer, account=SCOPE.account_id, operator=OPERATOR),
    )


def evaluator(engine):
    return OperationalAdmissionEvaluator(
        engine,
        **{key: value for key, value in CREDENTIALS.items() if key != "environment"},
    )


def stored_reads(gate, *, rows=(), ago=2, status="COMPLETE"):
    start = datetime.now(UTC) - timedelta(seconds=ago)
    end = start + timedelta(seconds=1)
    gate.record_collection(
        uuid4(),
        PositionRead(
            Provenance("positions", SCOPE, end, "test"), status == "COMPLETE", rows
        ),
        Collection(status, start, end),
    )
    gate.record_collection(
        uuid4(),
        WorkingOrderRead(Provenance("orders", SCOPE, end, "test"), True, ()),
        Collection("COMPLETE", start, end),
    )


def commit(gate, request=PROPOSAL):
    return gate.create_intent(
        SCOPE,
        idempotency_key=str(uuid4()),
        request=request,
        authorization_id=str(uuid4()),
    )


def approved(journals, *, request=PROPOSAL, **read_options):
    owner, gate, issuer = journals
    intent = commit(gate, request)
    issuer.issue(*issuer.present(intent.id))
    stored_reads(gate, **read_options)
    return owner, gate, intent


def test_trusted_acquisition_checks_real_gate_and_approval(monkeypatch, journals):
    owner, gate, intent = approved(journals)
    transport = setup(monkeypatch)
    result = evaluator(owner).evaluate(SCOPE, intent.id)

    assert result.outcome is OperationalOutcome.INCOMPLETE
    assert result.version == "ig-demo-operational-evaluation-v1"
    assert (result.scope, result.intent_id, result.fingerprint) == (
        SCOPE,
        intent.id,
        intent.fingerprint,
    )
    assert result.gate_revision == 0
    assert result.gate_blockers == (Blocker.IDENTITY_UNVERIFIED,)
    assert result.approval_verified
    assert str(result.authorization_id) == intent.authorization_id
    assert result.acquisition_status == "authenticated_sequential"
    assert result.exposure_complete and result.exposure_fresh
    assert result.evaluated_at < result.expires_at <= result.evaluated_at + MAX_AGE
    assert not result.contract_verified and not result.risk_verified
    assert not result.margin_verified and not result.dispatch_authorized
    assert {
        "broker_session_expiry_unknown",
        "mini_size_increment_unsupported",
        "mini_rest_size_acceptance_unverified",
        "native_quote_scaling_unverified",
        "broker_quote_update_freshness_unverified",
        "rest_protective_stop_conversion_unverified",
        "sek_execution_margin_unverified",
    }.issubset(result.native_findings)
    assert "native_order_rules_unavailable_or_unsupported" not in result.native_findings
    assert not result.refusals
    assert SCOPE.account_id not in repr(result)
    assert row_count(owner) == 0
    assert not gate.claim_history(SCOPE)
    with owner.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM execution_approvals")) == 1
    assert [(call["method"], call["url"]) for call in transport.calls] == [
        (method, ig.DEMO_GATEWAY + path)
        for method, path in (
            ("POST", "/session"),
            ("GET", "/session"),
            ("GET", "/accounts"),
            ("GET", f"/markets/{MINI.epic}"),
            ("GET", "/positions"),
            ("GET", "/workingorders"),
            ("GET", "/session"),
        )
    ]


def test_scope_epic_and_fabricated_evidence_refused_before_http(monkeypatch, journals):
    owner, gate, _ = journals
    wrong = commit(gate, replace(PROPOSAL, instrument="SYNTHETIC.EPIC"))
    transport = setup(monkeypatch)
    checker = evaluator(owner)
    for scope in (
        replace(SCOPE, environment="live"),
        replace(SCOPE, account_id="other"),
    ):
        result = checker.evaluate(scope, wrong.id)
        assert result.refusals == ("scope_not_configured_ig_demo_account",)
    result = checker.evaluate(SCOPE, wrong.id)
    assert result.refusals == ("committed_mini_intent_unverified",)
    fabricated = _DemoExecutionEvidence(SCOPE, None, ())
    with pytest.raises(TypeError):
        checker.evaluate(SCOPE, wrong.id, evidence=fabricated)
    with pytest.raises(TypeError):
        checker.evaluate(SCOPE, wrong.id, outcome="ADMISSIBLE")
    assert transport.calls == []


@pytest.mark.parametrize(
    "reply",
    [
        {"login_payload": {**LOGIN, "currentAccountId": "other"}},
        {"final_session": {**SESSION_INFO, "accountId": "other"}},
        {"positions": {"positions": [{"position": {}}]}},
        {"orders": {"workingOrders": [], "metadata": {"pageData": {"totalPages": 2}}}},
        {"market": b"not-json"},
    ],
)
def test_inconsistent_or_incomplete_capture_refuses(monkeypatch, journals, reply):
    owner, _, intent = approved(journals)
    setup(monkeypatch, **reply)
    result = evaluator(owner).evaluate(SCOPE, intent.id)
    assert result.outcome is OperationalOutcome.REFUSED
    assert result.acquisition_status == "failed"
    assert result.refusals == ("authenticated_acquisition_failed",)
    assert not result.dispatch_authorized


@pytest.mark.parametrize("error", [requests.ConnectionError, requests.Timeout])
def test_transport_failure_refuses_without_retry(monkeypatch, journals, error):
    owner, _, intent = approved(journals)
    transport = setup(monkeypatch)
    attempts = []

    def fail(*args, **kwargs):
        attempts.append(args)
        raise error("secret diagnostic")

    transport.request = fail
    result = evaluator(owner).evaluate(SCOPE, intent.id)
    assert result.refusals == ("authenticated_acquisition_failed",)
    assert len(attempts) == 1
    assert "secret" not in repr(result)


def test_session_generation_change_refuses(monkeypatch, journals):
    owner, _, intent = approved(journals)
    setup(monkeypatch)
    original = ig.IGClient._broker_request

    def request(client, path, version, **kwargs):
        response = original(client, path, version, **kwargs)
        if path == "/positions":
            client._session_observation = replace(
                client._session_observation, generation=uuid4()
            )
        return response

    monkeypatch.setattr(ig.IGClient, "_broker_request", request)
    result = evaluator(owner).evaluate(SCOPE, intent.id)
    assert result.refusals == ("authenticated_acquisition_failed",)


def test_rechecks_evidence_age_at_evaluation(monkeypatch, journals):
    owner, _, intent = approved(journals)
    setup(monkeypatch)
    now = operational_admission.monotonic
    monkeypatch.setattr(operational_admission, "monotonic", lambda: now() + 31)
    result = evaluator(owner).evaluate(SCOPE, intent.id)
    assert result.exposure_complete and not result.exposure_fresh
    assert "authenticated_evidence_stale_or_incomplete" in result.refusals
    assert Blocker.IDENTITY_UNVERIFIED in result.refusals
    assert result.expires_at is None


@pytest.mark.parametrize(
    ("read_options", "reason"),
    [
        ({"rows": (POSITION,)}, "stored_and_broker_exposure_disagree"),
        ({"status": "INCOMPLETE"}, "stored_account_exposure_unverified"),
        ({"ago": 60}, Blocker.EXPOSURE_STALE),
    ],
)
def test_refuses_unusable_stored_exposure(monkeypatch, journals, read_options, reason):
    owner, _, intent = approved(journals, **read_options)
    setup(monkeypatch)
    result = evaluator(owner).evaluate(SCOPE, intent.id)
    assert reason in result.refusals
    assert result.outcome is OperationalOutcome.REFUSED


def test_refuses_nonempty_capture_and_recovered_restriction(monkeypatch, journals):
    owner, gate, intent = approved(journals)
    transport = setup(monkeypatch, positions={"positions": [IG_POSITION]})
    original = transport.request

    def request(method, url, **kwargs):
        if url.endswith("/workingorders"):
            gate.restrict(
                uuid4(),
                SCOPE,
                expected_revision=0,
                actor=OPERATOR,
                decided_at=datetime.now(UTC),
            )
        return original(method, url, **kwargs)

    transport.request = request
    result = evaluator(owner).evaluate(SCOPE, intent.id)
    assert result.gate_revision == 1
    assert Blocker.OPERATIONAL_RESTRICTION in result.gate_blockers
    assert Blocker.OPERATIONAL_RESTRICTION in result.refusals
    assert "open_requires_flat_account" in result.refusals
    assert "stored_and_broker_exposure_disagree" in result.refusals


def test_historical_no_stop_diagnostic_refuses_even_with_exact_approval(
    monkeypatch, journals
):
    owner, gate, intent = approved(
        journals, request=replace(PROPOSAL, stop_distance=None)
    )
    setup(monkeypatch)
    result = evaluator(owner).evaluate(SCOPE, intent.id)
    assert result.approval_verified
    assert result.outcome is OperationalOutcome.REFUSED
    assert "protective_stop_required" in result.refusals
    assert not result.dispatch_authorized
    assert row_count(owner) == 0
    assert not gate.claim_history(SCOPE)


def test_already_reserved_approval_is_refused(monkeypatch, journals):
    owner, gate, intent = approved(journals)
    ReservationJournal(owner).reserve(binding(intent))
    setup(monkeypatch)
    result = evaluator(owner).evaluate(SCOPE, intent.id)
    assert "approval_already_reserved_or_claimed" in result.refusals
    assert not result.approval_verified
    assert row_count(owner) == 1
    assert not gate.claim_history(SCOPE)


def test_approval_expiration_uses_final_db_clock(monkeypatch, journals):
    owner, _, intent = approved(journals)
    setup(monkeypatch)
    clock = operational_admission._clock
    ticks = iter([0, 0, 301])
    monkeypatch.setattr(
        operational_admission,
        "_clock",
        lambda session: clock(session) + timedelta(seconds=next(ticks)),
    )
    result = evaluator(owner).evaluate(SCOPE, intent.id)
    assert "approval_outside_original_window" in result.refusals
    assert not result.approval_verified


def test_missing_approval_and_malformed_native_rules(monkeypatch, journals):
    owner, gate, _ = journals
    intent = commit(gate)
    stored_reads(gate)
    market = deepcopy(MINI_MARKET)
    market["instrument"]["forceOpenAllowed"] = "yes"
    market["dealingRules"]["minStepDistance"]["unit"] = "unexpected"
    setup(monkeypatch, market=market)
    result = evaluator(owner).evaluate(SCOPE, intent.id)
    assert "exact_approval_unverified" in result.refusals
    assert "native_order_rules_unavailable_or_unsupported" in result.native_findings
    assert "native_size_or_stop_limits_unavailable" in result.native_findings
    assert not result.dispatch_authorized


def test_unresolved_historical_claim_blocks_open(monkeypatch, journals):
    owner, gate, intent = approved(journals)
    claim = GateJournal(owner).claim_dispatch(SCOPE, intent.id)
    setup(monkeypatch)
    result = evaluator(owner).evaluate(SCOPE, intent.id)
    assert Blocker.CLAIM_UNRESOLVED in result.gate_blockers
    assert Blocker.CLAIM_UNRESOLVED in result.refusals
    assert "approval_already_reserved_or_claimed" in result.refusals
    assert "open_lifecycle_successor_unsupported" in result.refusals
    assert gate.claim_history(SCOPE) == (claim,)
    assert row_count(owner) == 0


@pytest.mark.parametrize("mismatch", ["canonical_request", "fingerprint", "operation"])
def test_mismatched_committed_approval_refuses(monkeypatch, journals, mismatch):
    owner, gate, _ = journals
    intent = commit(gate)
    stored_reads(gate)
    terms = {
        "canonical_request": intent.canonical_request,
        "fingerprint": intent.fingerprint,
        "operation": intent.operation,
    }
    terms[mismatch] = {
        "canonical_request": "{}",
        "fingerprint": "0" * 64,
        "operation": "CLOSE",
    }[mismatch]
    with owner.begin() as conn:
        conn.execute(
            text("""
                INSERT INTO execution_approvals
                    (authorization_id, intent_id, scope_id, account_id, operation,
                     canonical_request, fingerprint, operator, confirmation,
                     issued_at, expires_at)
                SELECT CAST(i.authorization_id AS uuid), i.id, i.scope_id, :account,
                    :operation, :canonical_request, :fingerprint, :operator,
                    'CONFIRMED', clock_timestamp(),
                    clock_timestamp() + interval '1 minute'
                FROM execution_intents i WHERE i.id = :intent
            """),
            dict(
                intent=intent.id, account=SCOPE.account_id, operator=OPERATOR, **terms
            ),
        )
    setup(monkeypatch)
    result = evaluator(owner).evaluate(SCOPE, intent.id)
    assert result.refusals == ("exact_approval_unverified",)
    assert not result.approval_verified


def test_full_close_rechecks_attributed_residual_and_separate_approval(
    monkeypatch, journals
):
    owner, gate, issuer = journals
    position = replace(POSITION, instrument=MINI.epic)
    opening = commit(
        gate,
        replace(
            PROPOSAL, request_reference=position.reference, quantity=position.quantity
        ),
    )

    issuer.issue(*issuer.present(opening.id))
    gate = GateJournal(owner)

    class ClaimClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) - timedelta(seconds=10)

    with monkeypatch.context() as patch:
        patch.setattr(journal, "datetime", ClaimClock)
        claim = gate.claim_dispatch(SCOPE, opening.id)

    accepted = gate_fixtures.accepted
    monkeypatch.setattr(gate_fixtures, "ACCOUNT", SCOPE)
    monkeypatch.setattr(gate_fixtures, "POSITION", position)
    monkeypatch.setattr(
        gate_fixtures,
        "accepted",
        lambda **fields: accepted(instrument=MINI.epic, **fields),
    )
    assessment, at = gate_fixtures.make_assessment(gate, claim)
    gate_fixtures.resolve(gate, claim, assessment, at)
    close = commit(
        gate,
        ApprovedRequest(
            "CLOSE",
            MINI.epic,
            "SELL",
            position.quantity,
            "MARKET",
            "-",
            target_deal_id=position.deal_id,
        ),
    )
    issuer.issue(*issuer.present(close.id))

    native = {
        "market": {"epic": MINI.epic, "marketStatus": "TRADEABLE"},
        "position": {
            "dealId": position.deal_id,
            "dealReference": position.reference,
            "dealSize": str(position.quantity),
            "direction": position.side,
            "openLevel": str(position.open_level),
        },
    }
    setup(monkeypatch, positions={"positions": [native]})
    result = evaluator(owner).evaluate(SCOPE, close.id)
    assert result.outcome is OperationalOutcome.INCOMPLETE
    assert Blocker.KNOWN_POSITION in result.gate_blockers
    assert (
        str(result.authorization_id)
        == close.authorization_id
        != opening.authorization_id
    )
    assert result.approval_verified and not result.dispatch_authorized

    native["position"]["dealSize"] = "0.5"
    setup(monkeypatch, positions={"positions": [native]})
    result = evaluator(owner).evaluate(SCOPE, close.id)
    assert result.outcome is OperationalOutcome.REFUSED
    assert "stored_and_broker_exposure_disagree" in result.refusals
    assert gate.claim_history(SCOPE) == (claim,)
    assert row_count(owner) == 0


def test_unreadable_reservation_ledger_fails_closed(
    monkeypatch,
    journals,
    issuer_db,  # noqa: F811
):
    owner, _, intent = approved(journals)
    _, runner, _ = issuer_db
    with owner.begin() as conn:
        conn.exec_driver_sql("GRANT SELECT ON execution_approvals TO mrml_runtime")
    setup(monkeypatch)
    result = evaluator(runner).evaluate(SCOPE, intent.id)
    assert result.refusals == ("account_evaluation_unverified",)
    assert not result.approval_verified and not result.dispatch_authorized
