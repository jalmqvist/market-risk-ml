"""Synthetic transport tests for E2C-2C.2A native broker reads."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from itertools import count

import pytest
from test_ig_broker_state import ACCOUNTS, activity_payload
from test_ig_h1_range import Stream
from test_ig_probe import ACCOUNT, LOGIN, client_for, login

from mrml.broker.evidence import Scope
from mrml.data import ig
from mrml.data.ig import IGError, IGMalformedResponse, IGMarketError, IGQuotaError
from mrml.data.protected_acquisition import _exposure

EPIC = "CS.D.EURUSD.CEEM.IP"
UPDATE = datetime(2026, 12, 3, 17, 42, 28, 523000, tzinfo=UTC)
STAMP = 1796319748523
SESSION = {"accountId": ACCOUNT, "currency": "EUR", "clientId": LOGIN["clientId"]}
START = UPDATE.replace(microsecond=0)
END = START + timedelta(minutes=5)
V2 = {
    "instrument": {
        "epic": EPIC,
        "type": "CURRENCIES",
        "name": "EUR/USD Mini",
        "unit": "CONTRACTS",
        "contractSize": 10000,
        "lotSize": "1.0",
        "currencies": [
            {
                "code": "USD",
                "baseExchangeRate": "0.09651955",
                "exchangeRate": "0.66",
                "isDefault": False,
                "symbol": "$",
            }
        ],
    },
    "snapshot": {
        "bid": "10811.8",
        "offer": "10813.1",
        "updateTime": "17:42:28",
        "marketStatus": "TRADEABLE",
        "delayTime": 0,
        "decimalPlacesFactor": 1,
        "scalingFactor": 1,
    },
}


def v4(*, stamp=STAMP, bid="10811.8", rate="0.09651955"):
    instrument = deepcopy(V2["instrument"])
    instrument["currencies"][0]["baseExchangeRate"] = rate
    return {
        "instrument": instrument,
        "snapshot": {
            "updateTimestampUTC": stamp,
            "priceLadder": [
                {"bid": bid, "ask": "10813.1"},
                {"bid": "10811.7", "ask": "10813.2"},
            ],
            "currencyLadders": [
                {
                    "currency": "USD",
                    "bidSizes": [320, "640.125"],
                    "askSizes": [321, 641],
                }
            ],
            "marketStatus": "TRADEABLE",
            "delayTime": 0,
        },
    }


def scoped(*reads, final=True, accounts=ACCOUNTS):
    return [SESSION, accounts, *reads, *([SESSION] if final else [])]


def connected(*payloads, account_id=ACCOUNT):
    login_reply = login()
    login_reply.payload = {**login_reply.payload, "currentAccountId": account_id}
    client, transport = client_for(
        login_reply,
        *(value if isinstance(value, Stream) else Stream(value) for value in payloads),
    )
    client.authenticate()
    return client, transport


def clock(monkeypatch, *times):
    observed = iter(times)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            assert tz == UTC
            return next(observed)

    monkeypatch.setattr(ig, "datetime", Clock)
    monkeypatch.setattr(ig.time, "monotonic", count(10, 0.125).__next__)


def test_market_versions_quote_and_currency_chronology(monkeypatch):
    client, transport = connected(
        *scoped(V2),
        *scoped(v4()),
        *scoped(v4(rate="0.09651")),
        *scoped(v4(stamp=STAMP - 1, bid="10811.9")),
        *scoped(v4(stamp=STAMP + 10_000)),
    )
    reads = [(-3, -2), (-0.02, 0.05), (2, 2.25), (3, 3.25), (4, 4.25)]
    offsets = [
        offset
        for start, end in reads
        for offset in (start - 0.2, start - 0.1, start, end)
    ]
    clock(monkeypatch, *(UPDATE + timedelta(seconds=x) for x in offsets))

    baseline = client.get_native_market(EPIC, account_id=ACCOUNT, version=2)
    first, repeated, regressed, future = [
        client.get_native_market(EPIC, account_id=ACCOUNT, version=4) for _ in range(4)
    ]

    assert baseline.v2_details.native_update_time.value == "17:42:28"
    assert baseline.v4_quote is None and first.v2_details is None
    assert (baseline.version, first.version) == (2, 4)
    assert baseline.compare_top_prices(first) == "matched"
    assert baseline.compare_top_prices(repeated) == "matched"
    assert baseline.compare_top_prices(regressed) == "differed"
    timing = first.timing
    stamp = first.v4_quote.timestamp
    assert timing.elapsed_seconds == 0.125
    assert (stamp.native_milliseconds, stamp.utc) == (STAMP, UPDATE)
    assert timing.started_at < stamp.utc < timing.received_at
    assert not stamp.future_at_receipt and stamp.apparent_age.total_seconds() == 0.05
    assert repeated.v4_quote.timestamp.progress_since(stamp) == "repeated"
    assert repeated.v4_quote.timestamp.apparent_age.total_seconds() == 2.25
    assert repeated.delay.value == Decimal(0)
    assert regressed.v4_quote.timestamp.progress_since(stamp) == "regressed"
    assert future.v4_quote.timestamp.progress_since(stamp) == "advanced"
    assert future.v4_quote.timestamp.future_at_receipt
    assert first.v4_quote.currency_ladders[0].bid_sizes == (
        Decimal("320"),
        Decimal("640.125"),
    )
    fx = first.currencies.currencies.value[0]
    assert (fx.code.value, fx.is_default.value, fx.symbol.value) == ("USD", False, "$")
    assert fx.exchange_rate.value == Decimal("0.66")
    assert fx.base_exchange_rate.value == Decimal("0.09651955")
    assert repeated.currencies.received_at == repeated.timing.received_at
    assert repeated.currencies.currencies.value[0].base_exchange_rate.value == Decimal(
        "0.09651"
    )
    assert [
        call["headers"]["VERSION"]
        for call in transport.calls
        if "/markets/" in call["url"]
    ] == ["2", "4", "4", "4", "4"]
    assert {call["method"] for call in transport.calls[1:]} == {"GET"}


@pytest.mark.parametrize(
    "stamp", [1796319748, 10**13, -1, True, None, str(STAMP), STAMP + 0.5, float("inf")]
)
def test_reject_unsupported_timestamp(stamp):
    client, _ = connected(*scoped(v4(stamp=stamp)))
    with pytest.raises(IGMalformedResponse, match="malformed native market"):
        client.get_native_market(EPIC, account_id=ACCOUNT, version=4)


@pytest.mark.parametrize(
    "kind", ["crossed", "unsorted", "length", "shape", "duplicate"]
)
def test_reject_inconsistent_ladders(kind):
    payload = v4()
    snapshot = payload["snapshot"]
    if kind == "crossed":
        snapshot["priceLadder"][0]["ask"] = "1"
    if kind == "unsorted":
        snapshot["priceLadder"].reverse()
    if kind == "length":
        snapshot["currencyLadders"][0]["bidSizes"].pop()
    if kind == "shape":
        snapshot["priceLadder"] = {"bid": "10811.8"}
    if kind == "duplicate":
        snapshot["currencyLadders"] *= 2
    client, _ = connected(*scoped(payload))
    with pytest.raises(IGMalformedResponse):
        client.get_native_market(EPIC, account_id=ACCOUNT, version=4)


def test_missing_and_unrecognized_currency_metadata():
    unrecognized = v4(rate="inapplicable")
    unrecognized["instrument"]["currencies"][0]["code"] = "unknown"
    absent = v4()
    del absent["instrument"]["currencies"]
    client, _ = connected(*scoped(unrecognized), *scoped(absent))
    bad = client.get_native_market(EPIC, account_id=ACCOUNT, version=4)
    missing = client.get_native_market(EPIC, account_id=ACCOUNT, version=4)
    [currency] = bad.currencies.currencies.value
    assert currency.code.status == currency.base_exchange_rate.status == "malformed"
    assert missing.currencies.currencies.status == "missing"


POSITION = {
    "position": {
        "dealId": "synthetic-position",
        "dealReference": "synthetic-reference",
        "direction": "BUY",
        "size": "0.10",
        "level": "10814.4",
        "contractSize": "1.0",
        "stopLevel": "10714.4",
        "limitLevel": None,
        "currency": "USD",
        "controlledRisk": False,
        "createdDate": "2026/12/03 19:05:45:000",
        "createdDateUTC": "2026-12-03T18:05:45",
    },
    "market": {"epic": EPIC, "bid": "10812.6", "offer": "10813.9"},
}
ORDER = {
    "workingOrderData": {
        "dealId": "synthetic-order-a",
        "epic": EPIC,
        "direction": "BUY",
        "orderSize": "0.10",
        "orderLevel": "10714.6",
        "orderType": "LIMIT",
        "timeInForce": "GOOD_TILL_CANCELLED",
        "goodTillDate": None,
        "currencyCode": "USD",
        "guaranteedStop": False,
        "stopDistance": "100.0",
        "limitDistance": None,
    }
}


def test_booked_position_and_independent_working_order_inventory():
    twin = deepcopy(ORDER)
    twin["workingOrderData"]["dealId"] = "synthetic-order-b"
    client, transport = connected(
        *scoped(V2),
        *scoped({"positions": [POSITION]}, {"workingOrders": []}),
        *scoped({"positions": []}, {"workingOrders": [ORDER, twin]}),
    )

    market = client.get_native_market(EPIC, account_id=ACCOUNT, version=2)
    booked = client.get_native_exposure(account_id=ACCOUNT)
    pending = client.get_native_exposure(account_id=ACCOUNT)
    [position] = booked.positions
    assert booked.working_orders == pending.positions == ()
    terms = position.booked_terms
    assert market.contract_size.value == Decimal("10000")
    assert terms.contract_size.value == Decimal("1.0")
    assert position.open_level == Decimal("10814.4")
    assert terms.stop_level.value == Decimal("10714.4")
    assert terms.controlled_risk.value is False
    assert terms.limit_level.status == terms.trailing_step.status == "missing"
    assert terms.market.bid.value == Decimal("10812.6")
    assert position.created_date.endswith("19:05:45:000")
    assert position.created_date_utc.endswith("18:05:45")
    assert (
        booked.positions_timing.received_tick
        <= booked.working_orders_timing.started_tick
    )
    first, second = pending.working_orders
    assert first.deal_id != second.deal_id
    assert first.deal_reference is second.deal_reference is None
    assert first.order_level == second.order_level == Decimal("10714.6")
    assert first.order_type == "LIMIT"
    assert first.time_in_force == "GOOD_TILL_CANCELLED" and first.good_till_date is None
    assert first.attached_terms.stop_distance.value == Decimal("100.0")
    assert first.attached_terms.currency_code.value == "USD"
    assert first.attached_terms.guaranteed_stop.value is False
    assert first.attached_terms.limit_distance.status == "missing"
    assert "attached_terms" not in _exposure(first)
    assert "booked_terms" not in _exposure(position)
    assert "stop_level" not in _exposure(position)
    assert [
        call["headers"]["VERSION"]
        for call in transport.calls
        if call["url"].endswith("/positions")
    ] == ["2", "2"]


@pytest.mark.parametrize(
    "positions,orders",
    [
        ({"positions": [], "truncated": True}, {"workingOrders": []}),
        ({"positions": []}, {"workingOrders": [], "metadata": {"next": "page2"}}),
        ({"positions": [POSITION, POSITION]}, {"workingOrders": []}),
    ],
)
def test_exposure_requires_independent_complete_inventory(positions, orders):
    client, _ = connected(*scoped(positions, orders))
    with pytest.raises(IGError):
        client.get_native_exposure(account_id=ACCOUNT)


def test_historical_native_terms_and_explicit_affected_identity():
    kinds = [
        ("open-pos", "synthetic-position", "POSITION_OPENED", "POSITION", None),
        ("close-pos", "synthetic-position", "POSITION_CLOSED", "POSITION", None),
        (
            "open-order",
            "synthetic-order-a",
            "LIMIT_ORDER_OPENED",
            "WORKING_ORDER",
            "GTC",
        ),
        (
            "delete-order",
            "synthetic-order-a",
            "WORKING_ORDER_DELETED",
            "WORKING_ORDER",
            None,
        ),
        ("unknown", "unclassified", "UNKNOWN", "FUTURE_TYPE", None),
    ]
    payload = activity_payload(
        [
            {
                "activityId": activity_id,
                "dealId": deal if index in (0, 2) else f"transaction-{index}",
                "epic": EPIC,
                "date": "2026-12-03T17:43:00",
                "period": "-",
                "channel": "WEB" if index < 4 else "FUTURE_CHANNEL",
                "type": activity_type,
                "status": "ACCEPTED" if index < 4 else "UNKNOWN",
                "details": {
                    "level": "10814.4",
                    "stopLevel": "10714.4",
                    "stopDistance": 100,
                    "goodTillDate": expiry,
                    "actions": [{"actionType": action, "affectedDealId": deal}],
                },
            }
            for index, (activity_id, deal, action, activity_type, expiry) in enumerate(
                kinds
            )
        ]
    )
    client, _ = connected(*scoped(payload))
    opened, closed, created, deleted, unknown = client.get_activity(
        START, END, account_id=ACCOUNT
    )
    assert [
        row.actions[0].action_type for row in (opened, closed, created, deleted)
    ] == [kind[2] for kind in kinds[:4]]
    assert closed.deal_id != closed.actions[0].affected_deal_id == opened.deal_id
    assert deleted.deal_id != deleted.actions[0].affected_deal_id == created.deal_id
    assert closed.channel == "WEB" and closed.status == "ACCEPTED"
    assert closed.terms.stop_level.value == Decimal("10714.4")
    assert created.terms.good_till_date.value == "GTC"
    assert deleted.terms.good_till_date.status == "missing"
    assert (
        unknown.channel == "FUTURE_CHANNEL"
        and unknown.actions[0].action_type == "UNKNOWN"
    )


def test_transactions_keep_localized_fields_opaque():
    payload = {
        "transactions": [
            {
                "reference": "synthetic-settlement",
                "currency": "SK",
                "profitAndLoss": "SK-1.77",
                "transactionType": "Handel",
                "size": "+0.10",
                "instrumentName": "EUR/USD Mini converted at 10.4125638",
                "cashTransaction": False,
            }
        ],
        "metadata": {
            "pageData": {"pageNumber": 1, "pageSize": 50, "totalPages": 1},
            "size": 1,
        },
    }
    client, _ = connected(*scoped(payload))
    [row] = client.get_transactions(START, END, account_id=ACCOUNT)
    assert (row.currency, row.profit_and_loss, row.size, row.transaction_type) == (
        "SK",
        "SK-1.77",
        "+0.10",
        "Handel",
    )
    assert row.instrument_name == "EUR/USD Mini converted at 10.4125638"
    payload["metadata"]["pageData"]["totalPages"] = 2
    client, _ = connected(*scoped(payload))
    with pytest.raises(IGMalformedResponse, match="incomplete transaction"):
        client.get_transactions(START, END, account_id=ACCOUNT)


@pytest.mark.parametrize(
    "code,category",
    [
        ("error.public-api.exceeded-account-allowance", IGQuotaError),
        ("sensitive-unknown-refusal", IGMarketError),
    ],
)
def test_sanitized_403_categories_without_retry(code, category):
    client, transport = connected(
        *scoped(
            Stream({"errorCode": code, "reason": "sensitive-detail"}, status=403),
            final=False,
        )
    )
    with pytest.raises(category) as raised:
        client.get_native_market(EPIC, account_id=ACCOUNT, version=4)
    assert code not in str(raised.value) and "sensitive-detail" not in str(raised.value)
    assert len(transport.calls) == 4


def test_native_market_scope_rechecks_session_and_rejects_mismatched_cfd():
    client, transport = connected(SESSION, ACCOUNTS, V2, {**SESSION, "currency": "USD"})
    with pytest.raises(ig.IGSessionError, match="currency changed"):
        client.get_native_market(EPIC, account_id=ACCOUNT, version=2)
    assert transport.calls[-1]["url"].endswith("/session")
    cash = deepcopy(ACCOUNTS)
    cash["accounts"][1]["accountType"] = "SPREADBET"
    client, transport = connected(*scoped(V2, accounts=cash))
    with pytest.raises(ig.IGSessionError, match="CFD"):
        client.get_native_market(EPIC, account_id=ACCOUNT, version=2)
    assert len(transport.calls) == 3


def read_for_scope(account_id, currency):
    accounts = {
        "accounts": [
            {
                **ACCOUNTS["accounts"][1],
                "accountId": account_id,
                "currency": currency,
            }
        ]
    }
    session = {**SESSION, "accountId": account_id, "currency": currency}
    client, _ = connected(session, accounts, V2, session, account_id=account_id)
    return client.get_native_market(EPIC, account_id=account_id, version=2)


def test_native_market_retains_verified_identity_and_currency():
    first = read_for_scope(ACCOUNT, "EUR")
    same = read_for_scope(ACCOUNT, "EUR")
    other_account = read_for_scope("different-private-account", "EUR")
    other_currency = read_for_scope(ACCOUNT, "USD")

    assert first.account_scope.scope == Scope("IG", "demo", ACCOUNT)
    assert first.account_scope.currency == "EUR"
    assert first.account_scope == same.account_scope
    assert first.currencies.account_scope == first.account_scope
    assert first.account_scope != other_account.currencies.account_scope
    assert first.account_scope != other_currency.currencies.account_scope
    assert first.compare_top_prices(other_account) == "matched"
    assert first.compare_top_prices(other_currency) == "matched"
    for observation in (first, other_account):
        private_id = observation.account_scope.scope.account_id
        for view in (observation, observation.currencies, observation.account_scope):
            assert private_id not in repr(view)


def test_native_market_refuses_account_currency_disagreement():
    client, transport = connected({**SESSION, "currency": "USD"}, ACCOUNTS)
    with pytest.raises(
        ig.IGSessionError, match="account and session did not agree"
    ) as error:
        client.get_native_market(EPIC, account_id=ACCOUNT, version=2)
    assert ACCOUNT not in str(error.value)
    assert len(transport.calls) == 3


def test_native_exposure_retains_independent_account_read_timing(monkeypatch):
    client, transport = connected(*scoped({"positions": []}, {"workingOrders": []}))
    walls = [START + timedelta(seconds=seconds) for seconds in (0, 1, 3, 5, 8, 11)]
    clock(monkeypatch, *walls)
    ticks = iter((20, 20.25, 21, 21.5, 22, 23))
    monkeypatch.setattr(ig.time, "monotonic", ticks.__next__)

    exposure = client.get_native_exposure(account_id=ACCOUNT)

    for index, timing in enumerate(
        (
            exposure.account_timing,
            exposure.positions_timing,
            exposure.working_orders_timing,
        )
    ):
        assert timing.started_at == walls[2 * index]
        assert timing.received_at == walls[2 * index + 1]
        assert timing.started_tick == 20 + index
        assert timing.elapsed_seconds == (0.25, 0.5, 1)[index]
    assert exposure.account.balances.available == Decimal("0.0001")
    assert exposure.account_scope.scope == Scope("IG", "demo", ACCOUNT)
    assert exposure.account_scope.currency == "EUR"
    assert [call["url"].rsplit("/", 1)[-1] for call in transport.calls] == [
        "session",
        "session",
        "accounts",
        "positions",
        "workingorders",
        "session",
    ]


@pytest.mark.parametrize("target", ["price", "ladder_size", "currency", "v2_price"])
@pytest.mark.parametrize("digits", [100, 101])
def test_native_market_decimal_coefficient_bound(target, digits):
    version = 2 if target == "v2_price" else 4
    payload = deepcopy(V2) if version == 2 else v4()
    native = "1." + "2" * (digits - 1)
    if target in {"price", "v2_price"}:
        # Keep the v4 bid ladder ordered while varying only coefficient length.
        native = "10811." + "8" * (digits - 5)
    if target == "price":
        payload["snapshot"]["priceLadder"][0]["bid"] = native
    elif target == "v2_price":
        payload["snapshot"]["bid"] = native
    elif target == "ladder_size":
        payload["snapshot"]["currencyLadders"][0]["bidSizes"][0] = native
    else:
        payload["instrument"]["currencies"][0]["baseExchangeRate"] = native

    client, _ = connected(*scoped(payload))
    if digits == 101 and target in {"price", "ladder_size"}:
        with pytest.raises(IGMalformedResponse, match="malformed native market"):
            client.get_native_market(EPIC, account_id=ACCOUNT, version=version)
        return

    market = client.get_native_market(EPIC, account_id=ACCOUNT, version=version)
    if target in {"currency", "v2_price"}:
        native_field = (
            market.currencies.currencies.value[0].base_exchange_rate
            if target == "currency"
            else market.v2_details.native_bid
        )
        if digits == 101:
            assert native_field.status == "malformed"
            assert native_field.value is None
            return
        value = native_field.value
    elif target == "price":
        value = market.top_prices.bid
    else:
        value = market.v4_quote.currency_ladders[0].bid_sizes[0]
    assert value.as_tuple() == Decimal(native).as_tuple()
