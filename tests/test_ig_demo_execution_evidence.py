from copy import deepcopy
from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_ig_broker_state import ACCOUNTS, AMOUNT, ORDER, POSITION
from test_ig_execution_evidence import MARKET, SESSION, responses
from test_ig_h1_range import Stream
from test_ig_probe import (
    ACCOUNT,
    CST,
    KEY,
    LOGIN,
    PASSWORD,
    TOKEN,
    USER,
    FakeSession,
)

from mrml.broker.approval import ApprovalJournal
from mrml.broker.journal import ExecutionJournal
from mrml.broker.reservation import ReservationJournal
from mrml.data import ig
from mrml.data.ig_demo_execution_evidence import acquire_demo_execution_evidence
from mrml.data.ig_eurusd_mini import MINI

CREDENTIALS = {
    "environment": "demo",
    "account_id": ACCOUNT,
    "api_key": KEY,
    "username": USER,
    "password": PASSWORD,
}
SESSION_INFO = {**SESSION, "clientId": LOGIN["clientId"], "currency": "SEK"}
MINI_MARKET = {
    **MARKET,
    "instrument": {
        **MARKET["instrument"],
        "name": MINI.instrument,
        "epic": MINI.epic,
        "contractSize": "10000",
        "slippageFactor": {"value": 50.0, "unit": "pct"},
        "marginFactor": 3.33,
        "marginDepositBands": [
            {"currency": "USD", "margin": 3.33, "min": 0, "max": 578},
            {"currency": "USD", "margin": 3.33, "min": 578, "max": 2890},
            {"currency": "USD", "margin": 3.33, "min": 2890, "max": 4624},
            {"currency": "USD", "margin": 15, "min": 4624},
        ],
    },
    "snapshot": {
        **MARKET["snapshot"],
        "bid": "10902.0",
        "offer": "10903.1",
        "updateTime": "12:04:15",
        "delayTime": 0,
        "decimalPlacesFactor": 1,
        "scalingFactor": 1,
    },
}
NOW = datetime(2026, 11, 30, 12, 4, 17, tzinfo=UTC)


def setup(monkeypatch, **overrides):
    options = {
        "market": MINI_MARKET,
        "login_payload": {**LOGIN, "dealingEnabled": True},
        "session": SESSION_INFO,
        "final_session": SESSION_INFO,
        "accounts": {
            "accounts": [
                ACCOUNTS["accounts"][0],
                {**ACCOUNTS["accounts"][1], "currency": "SEK"},
            ]
        },
        **overrides,
    }
    transport = FakeSession(responses(**options))
    transport.cookies = SimpleNamespace(clear=lambda: None)
    transport.close = lambda: None
    monkeypatch.setattr(ig.requests, "Session", lambda: transport)
    return transport


@pytest.mark.parametrize("nonempty", [False, True])
def test_controlled_acquisition_preserves_exposure_and_http_allowlist(
    monkeypatch, nonempty
):
    position = deepcopy(POSITION)
    position["position"]["createdDateUTC"] = "2026-11-29T14:00:00"
    positions = [position] if nonempty else []
    orders = [ORDER] if nonempty else []
    transport = setup(
        monkeypatch,
        positions={"positions": positions},
        orders={"workingOrders": orders},
    )
    result = acquire_demo_execution_evidence(**CREDENTIALS)
    capture = result.capture
    assert result.scope.account_id == capture.account.account_id == ACCOUNT
    assert (result.scope.provider, result.scope.environment) == ("IG", "demo")
    assert (
        capture.account.currency,
        capture.account.account_type,
        capture.account.status,
    ) == ("SEK", "CFD", "ENABLED")
    assert capture.session.dealing_enabled is True
    assert capture.market.epic == MINI.epic
    assert capture.market.native_bid.value == Decimal("10902.0")
    assert capture.market.native_offer.value == Decimal("10903.1")
    assert capture.market.native_update_time.value == "12:04:15"
    assert capture.market.native_delay.value == 0
    assert capture.market.quote_decimal_places_factor.value == Decimal(1)
    assert capture.market.scaling_factor.value == Decimal(1)
    assert capture.market.size_increment.status == "unsupported"
    slippage = capture.market.slippage_factor.value
    assert slippage is not None
    assert slippage.unit.value == "pct"
    assert slippage.value.value.as_tuple() == Decimal("50.0").as_tuple()
    assert capture.market.margin_factor.value == Decimal("3.33")
    assert [
        (
            band.currency.value,
            band.minimum.value,
            band.maximum.value,
            band.margin_percent.value,
        )
        for band in capture.market.margin_bands.value
    ] == [
        ("USD", 0, 578, Decimal("3.33")),
        ("USD", 578, 2890, Decimal("3.33")),
        ("USD", 2890, 4624, Decimal("3.33")),
        ("USD", 4624, None, Decimal(15)),
    ]
    assert capture.session.authenticated_at <= capture.market_started_at
    assert (
        capture.account_started_at
        <= capture.account_observed_at
        <= capture.market_started_at
        <= capture.market_observed_at
        <= capture.finished_at
    )
    assert len(capture.position_rows) == capture.positions.count == int(nonempty)
    assert (
        len(capture.working_order_rows) == capture.working_orders.count == int(nonempty)
    )
    if nonempty:
        assert capture.position_rows[0].size == Decimal(AMOUNT)
        assert capture.position_rows[0].created_date_utc == "2026-11-29T14:00:00"
        assert (
            capture.working_order_rows[0].deal_id == ORDER["workingOrderData"]["dealId"]
        )
    assert {
        "broker_session_expiry_unknown",
        "mini_size_increment_unsupported",
        "mini_rest_size_acceptance_unverified",
        "native_quote_scaling_unverified",
        "broker_quote_update_freshness_unverified",
        "rest_protective_stop_conversion_unverified",
        "sek_execution_margin_unverified",
    }.issubset(result.blockers)
    assert "native_order_rules_unavailable_or_unsupported" not in result.blockers
    assert "native_margin_rules_unavailable" not in result.blockers
    for secret in (ACCOUNT, AMOUNT, KEY, USER, PASSWORD, CST, TOKEN):
        assert secret not in repr(result)
    with pytest.raises(FrozenInstanceError):
        result.blockers = ()
    assert [
        (call["method"], call["url"], call["headers"]["VERSION"])
        for call in transport.calls
    ] == [
        (method, ig.DEMO_GATEWAY + path, version)
        for method, path, version in (
            ("POST", "/session", "2"),
            ("GET", "/session", "1"),
            ("GET", "/accounts", "1"),
            ("GET", f"/markets/{MINI.epic}", "2"),
            ("GET", "/positions", "1"),
            ("GET", "/workingorders", "2"),
            ("GET", "/session", "1"),
        )
    ]
    assert all(call["json"] is None for call in transport.calls[1:])
    assert all(
        call["stream"] and not call["allow_redirects"] for call in transport.calls
    )
    assert all(
        transport.calls[i]["params"] == {"fetchSessionTokens": "false"} for i in (1, 6)
    )
    assert transport.trust_env is False


@pytest.mark.parametrize(
    "change",
    [
        {"login_payload": {**LOGIN, "currentAccountId": "other"}},
        {"session": {**SESSION_INFO, "accountId": "other"}},
        {"session": {**SESSION_INFO, "clientId": None}},
        {"accounts": {"accounts": [ACCOUNTS["accounts"][0]]}},
        {"final_session": {**SESSION_INFO, "accountId": "other"}},
        {"final_session": {**SESSION_INFO, "clientId": "other"}},
        {"final_session": {**SESSION_INFO, "currency": "USD"}},
        {"positions": {"positions": [], "accountId": "other"}},
        {"orders": {"workingOrders": [], "metadata": {"accountId": "other"}}},
        {"market": MARKET},
    ],
)
def test_conflicting_account_session_or_market_is_rejected(monkeypatch, change):
    setup(monkeypatch, **change)
    with pytest.raises(ig.IGError):
        acquire_demo_execution_evidence(**CREDENTIALS)


def test_local_session_generation_change_is_rejected(monkeypatch):
    setup(monkeypatch)
    original = ig.IGClient._broker_request

    def request(client, path, version, **kwargs):
        response = original(client, path, version, **kwargs)
        if path == "/positions":
            current = client._session_observation
            client._session_observation = replace(current, generation=uuid4())
        return response

    monkeypatch.setattr(ig.IGClient, "_broker_request", request)
    with pytest.raises(ig.IGSessionError, match="did not confirm"):
        acquire_demo_execution_evidence(**CREDENTIALS)


@pytest.mark.parametrize(
    "overrides",
    [
        {"positions": {}},
        {"orders": {"workingOrders": [], "metadata": {"paging": {"next": None}}}},
        {"positions": {"positions": [], "totalCount": 1}},
        {"positions": {"positions": [POSITION, POSITION]}},
        {"orders": {"workingOrders": [ORDER, ORDER]}},
        {
            "positions": {"positions": [POSITION]},
            "orders": {
                "workingOrders": [
                    {
                        **ORDER,
                        "workingOrderData": {
                            **ORDER["workingOrderData"],
                            "dealId": POSITION["position"]["dealId"],
                        },
                    }
                ]
            },
        },
        {
            "positions": {
                "positions": [
                    {
                        **POSITION,
                        "position": {**POSITION["position"], "dealSize": 0},
                    }
                ]
            }
        },
    ],
)
def test_incomplete_and_duplicate_exposure_is_rejected(monkeypatch, overrides):
    setup(monkeypatch, **overrides)
    with pytest.raises(ig.IGError):
        acquire_demo_execution_evidence(**CREDENTIALS)


@pytest.mark.parametrize(
    "ticks", [[0, 1, 9, 12, 13], [0, 25, 26, 27, 31], [0, 2, 1, 3, 5]]
)
def test_slow_or_inconsistent_monotonic_window_is_rejected(monkeypatch, ticks):
    setup(monkeypatch)
    clock = iter(ticks)
    monkeypatch.setattr(ig, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    with pytest.raises(ig.IGEvidenceConflict, match="window"):
        acquire_demo_execution_evidence(**CREDENTIALS)


@pytest.mark.parametrize("first, market_receipt", [(0, 40), (10, 0), (0, -1)])
def test_stale_or_future_wall_observation_is_rejected(
    monkeypatch, first, market_receipt
):
    setup(monkeypatch)
    # For the stale case keep the whole wall timeline ordered.
    following = range(41, 46) if market_receipt == 40 else range(4, 9)
    seconds = iter((first, 1, 2, 2, 3, market_receipt, *following))
    monkeypatch.setattr(
        ig,
        "datetime",
        SimpleNamespace(now=lambda zone: NOW + timedelta(seconds=next(seconds))),
    )
    with pytest.raises(ig.IGEvidenceConflict, match="window|clock order"):
        acquire_demo_execution_evidence(**CREDENTIALS)


@pytest.mark.parametrize("dealing", [None, False, "true"])
@pytest.mark.parametrize("update_time", [None, "bad-time", "23:59:59"])
def test_authenticated_receipt_can_have_incomplete_execution_fields(
    monkeypatch, dealing, update_time
):
    market = deepcopy(MINI_MARKET)
    market["snapshot"] = {
        "marketStatus": "EDITS_ONLY",
        "bid": "NaN",
        "delayTime": 15,
        "updateTime": update_time,
    }
    market["dealingRules"] = {}
    del market["instrument"]["marginDepositBands"]
    setup(
        monkeypatch, market=market, login_payload={**LOGIN, "dealingEnabled": dealing}
    )
    result = acquire_demo_execution_evidence(**CREDENTIALS)
    assert result.capture.market.native_bid.status == "malformed"
    assert result.capture.market.native_offer.status == "missing"
    assert (
        result.capture.market.native_update_time.status
        == {
            None: "missing",
            "bad-time": "malformed",
            "23:59:59": "available",
        }[update_time]
    )
    assert {
        "session_dealing_permission_unavailable_or_disabled",
        "market_not_tradeable_at_receipt",
        "native_bid_offer_unavailable",
        "native_quote_reported_delayed",
        "broker_quote_update_freshness_unverified",
        "native_order_rules_unavailable_or_unsupported",
        "native_size_or_stop_limits_unavailable",
        "native_margin_rules_unavailable",
    }.issubset(result.blockers)


def test_live_and_fixture_inputs_are_refused_before_transport(monkeypatch):
    transport = setup(monkeypatch)
    with pytest.raises(ig.IGError, match="demo environment"):
        acquire_demo_execution_evidence(**{**CREDENTIALS, "environment": "live"})
    with pytest.raises(TypeError, match="unexpected keyword"):
        acquire_demo_execution_evidence(**CREDENTIALS, payload=MINI_MARKET)
    assert transport.calls == []


def test_broker_rejects_expired_session(monkeypatch):
    transport = setup(
        monkeypatch, final_session=Stream({"errorCode": "expired"}, status=401)
    )
    with pytest.raises(ig.IGSessionError, match="rejected the session"):
        acquire_demo_execution_evidence(**CREDENTIALS)
    assert len(transport.calls) == 7


def test_separate_acquisitions_have_distinct_local_session_generations(monkeypatch):
    setup(monkeypatch)
    first = acquire_demo_execution_evidence(**CREDENTIALS)
    setup(monkeypatch)
    second = acquire_demo_execution_evidence(**CREDENTIALS)
    assert first.capture.session.generation != second.capture.session.generation


def test_acquisition_has_no_approval_reservation_or_dispatch_side_effect(monkeypatch):
    setup(monkeypatch)

    def unexpected(*args, **kwargs):
        pytest.fail("acquisition reached a journal mutation")

    monkeypatch.setattr(ApprovalJournal, "issue", unexpected)
    monkeypatch.setattr(ReservationJournal, "reserve", unexpected)
    monkeypatch.setattr(ExecutionJournal, "claim_dispatch", unexpected)
    assert acquire_demo_execution_evidence(**CREDENTIALS).blockers
