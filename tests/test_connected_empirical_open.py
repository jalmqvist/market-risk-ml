"""Protected issuer and broker-read boundary for the empirical OPEN lane."""

from dataclasses import replace
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from test_ig_mini_risk import native_v2_payload
from test_operational_admission import commit
from test_postgres_roles import assert_denied, isolated_db  # noqa: F401
from test_protected_native_evidence import REQUEST_V2, transport
from test_protected_native_evidence import native_db as native_db
from test_protected_native_evidence import peer as peer

from mrml.broker.empirical_open_approval import (
    issue_empirical_open,
    present_empirical_open,
)
from mrml.broker.evidence import Scope
from mrml.broker.gate import GateJournal
from mrml.broker.mini_policy_admin import (
    approve_empirical_policy,
    publish_empirical_policy,
)
from mrml.data._empirical_open_capture import ProtectedEmpiricalOpenCapture
from mrml.data.ig_empirical_policy import CANONICAL, SHA256
from mrml.data.protected_acquisition import AcquisitionRefused


@pytest.fixture
def prepared(native_db):
    owner, url, _, _, _, _, config = native_db
    opening = commit(
        GateJournal(owner), replace(REQUEST_V2, request_reference="empirical-open")
    )
    scope = Scope("IG", "demo", config.account_id)
    with owner.begin() as conn:
        policy = publish_empirical_policy(conn, config.account_id, CANONICAL, SHA256)
        approve_empirical_policy(conn, config.account_id, policy, SHA256)
        conn.exec_driver_sql("ALTER ROLE mrml_issuer LOGIN")
    issuer = create_engine(url.set(username="mrml_issuer"))
    try:
        yield owner, url, config, opening, scope, issuer
    finally:
        issuer.dispose()


def issue(prepared):
    _, _, _, opening, scope, issuer = prepared
    with issuer.begin() as db:
        projection = present_empirical_open(db, scope, opening.id, "fixture-operator")
        expiry = projection.started_at + timedelta(seconds=90)
        issue_empirical_open(db, projection, expiry)
    return projection


def test_independent_issuer_to_protected_empirical_capture(prepared, peer, monkeypatch):
    owner, _, config, opening, _, _ = prepared
    presentation = issue(prepared)
    assert '"timeInForce":"FILL_OR_KILL"' in presentation.effective_terms
    assert '"size":0.10' in presentation.effective_terms
    assert '"stopDistance":100' in presentation.effective_terms
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    result = ProtectedEmpiricalOpenCapture(config).assess(opening.id, peer)
    assert result.eligibility.eligible, result.eligibility.refusals
    assert not result.eligibility.dispatch_authorized
    assert result.action.policy_sha256 == SHA256
    assert result.action.wire_sha256 == presentation.wire.digest
    assert result.action.wire_sha256 != result.action.fingerprint
    assert result.action.authorization == presentation.authorization_id
    by_kind = {reading.kind: reading for reading in result.capture.observations}
    assert by_kind["fx"].receipt_id == by_kind["quote"].receipt_id
    assert result.capture.fx is result.capture.quote
    assert {reading.session for reading in by_kind.values()} == {
        result.capture.session.generation,
    }
    assert len(broker.calls) == 8
    assert sum(call["method"] == "POST" for call in broker.calls) == 1
    assert all("/positions/otc" not in call["url"] for call in broker.calls)
    with owner.connect() as db:
        for table in (
            "public.execution_approvals",
            "public.execution_claims",
            "mrml_authority.dispatch_attempts",
            "mrml_authority.native_open_decisions",
        ):
            assert db.exec_driver_sql(f"SELECT count(*) FROM {table}").scalar_one() == 0


def test_wrong_principal_or_retired_policy_refuses_before_broker(
    prepared, peer, monkeypatch
):
    owner, _, config, opening, _, _ = prepared
    broker = transport(monkeypatch, market=native_v2_payload(), funds=2000)
    with pytest.raises(AcquisitionRefused, match="approval unavailable"):
        ProtectedEmpiricalOpenCapture(config).assess(opening.id, peer)
    approval = issue(prepared)
    changed = replace(config, operators={key: uuid4() for key in config.operators})
    with pytest.raises(AcquisitionRefused, match="approval unavailable"):
        ProtectedEmpiricalOpenCapture(changed).assess(opening.id, peer)
    with owner.begin() as db:
        db.execute(
            text("""
            UPDATE mrml_authority.mini_policy_approvals
            SET retired_at = clock_timestamp() WHERE policy_id = :policy
        """),
            {"policy": approval.policy_id},
        )
    with pytest.raises(AcquisitionRefused, match="approval unavailable"):
        ProtectedEmpiricalOpenCapture(config).assess(opening.id, peer)
    assert broker.calls == []


def test_mismatched_reviewed_wire_and_role_boundaries(prepared):
    _, url, _, opening, scope, issuer = prepared
    with issuer.connect() as db:
        approval = present_empirical_open(db, scope, opening.id, "fixture-operator")
    with issuer.begin() as db, pytest.raises(DBAPIError):
        changed = replace(approval, wire=replace(approval.wire, body=b"{}"))
        issue_empirical_open(db, changed, approval.started_at + timedelta(seconds=90))
    with issuer.begin() as db, pytest.raises(DBAPIError):
        issue_empirical_open(db, approval, approval.started_at + timedelta(seconds=120))
    with create_engine(url.set(username="mrml_admission_service")).connect() as db:
        with pytest.raises(DBAPIError):
            present_empirical_open(db, scope, opening.id, "fixture-operator")
    runtime = create_engine(url.set(username="mrml_runtime"))
    try:
        for engine in (runtime, issuer):
            assert_denied(
                engine,
                "INSERT INTO mrml_authority.empirical_open_approvals DEFAULT VALUES",
            )
    finally:
        runtime.dispose()
