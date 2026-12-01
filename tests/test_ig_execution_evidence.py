from __future__ import annotations

import json
import logging
from copy import deepcopy
from decimal import Decimal
from types import SimpleNamespace

import pytest
from test_ig_broker_state import ACCOUNTS, AMOUNT, ORDER, POSITION
from test_ig_h1_range import Stream
from test_ig_probe import (
    ACCOUNT,
    CST,
    EPIC,
    KEY,
    LOGIN,
    PASSWORD,
    TOKEN,
    USER,
    client_for,
)

from mrml.data import ig, ig_broker_probe
from mrml.data.ig import DEMO_GATEWAY, IGError, IGSessionError

SESSION = {"accountId": ACCOUNT, "currency": "EUR", "clientId": "private-client"}
MARKET = {
    "instrument": {
        "name": "EUR/USD",
        "type": "CURRENCIES",
        "epic": EPIC,
        "expiry": "-",
        "unit": "CONTRACTS",
        "contractSize": "100000.00",
        "lotSize": "10.000000000000000001",
        "currencies": [{"code": "USD", "isDefault": True, "symbol": "private-symbol"}],
        "marginFactor": "3.33",
        "marginFactorUnit": "PERCENTAGE",
        "forceOpenAllowed": True,
        "stopsLimitsAllowed": True,
        "controlledRiskAllowed": False,
        "limitedRiskPremium": {"unit": "POINTS", "value": "1.2"},
        "slippageFactor": {"unit": "PERCENTAGE", "value": "25"},
        "marginDepositBands": [
            {"currency": "USD", "margin": "3.33", "min": 0, "max": 10}
        ],
        "specialInfo": ["private-special-info"],
    },
    "snapshot": {"marketStatus": "TRADEABLE", "decimalPlacesFactor": 2},
    "dealingRules": {
        "marketOrderPreference": "AVAILABLE_DEFAULT_ON",
        "minDealSize": {"unit": "POINTS", "value": "0.25"},
        "minNormalStopOrLimitDistance": {"unit": "POINTS", "value": "5.5"},
        "minControlledRiskStopDistance": {"unit": "PERCENTAGE", "value": "1.5"},
        "maxStopOrLimitDistance": {"unit": "PERCENTAGE", "value": 20},
        "minStepDistance": {"unit": "POINTS", "value": 1},
    },
}


def responses(
    *,
    login_payload=LOGIN,
    session=SESSION,
    accounts=ACCOUNTS,
    positions=None,
    orders=None,
    market=MARKET,
    final_session=SESSION,
):
    return (
        Stream(login_payload, cst=CST, **{"x-security-token": TOKEN}),
        Stream(session),
        Stream(accounts),
        Stream(market),
        Stream({"positions": []} if positions is None else positions),
        Stream({"workingOrders": []} if orders is None else orders),
        final_session if isinstance(final_session, Stream) else Stream(final_session),
    )


def configure(monkeypatch, client, **overrides):
    values = {
        "MRML_IG_ENVIRONMENT": "demo",
        "MRML_IG_API_KEY": KEY,
        "MRML_IG_USERNAME": USER,
        "MRML_IG_PASSWORD": PASSWORD,
        "MRML_IG_EXECUTION_ACCOUNT_ID": ACCOUNT,
        "MRML_IG_EPIC": EPIC,
        **overrides,
    }
    monkeypatch.setattr(ig_broker_probe, "load_probe_values", lambda: values)
    monkeypatch.setattr(ig_broker_probe, "IGClient", lambda *_: client)


def test_bounded_diagnostic_and_redaction(monkeypatch, capsys, caplog):
    caplog.set_level(logging.DEBUG)
    client, transport = client_for(
        *responses(
            login_payload={**LOGIN, "dealingEnabled": True},
            positions={"positions": [POSITION]},
            orders={"workingOrders": [ORDER]},
        )
    )
    configure(monkeypatch, client)
    assert ig_broker_probe.main(["execution-evidence"]) == 0
    output = capsys.readouterr().out
    report = json.loads(output)
    assert report["result"] == "observed"
    assert report["session"]["dealing_enabled"] == "enabled"
    assert report["session"]["active_account_matched_before_and_after"] is True
    assert report["account"]["balance_fields"]["available"] == "available"
    assert report["exposure"]["positions"]["count"] == 1
    assert report["exposure"]["working_orders"]["count"] == 1
    native = report["market"]
    assert native["size_unit"]["value"] == "CONTRACTS"
    assert native["size_increment"] == {"status": "unsupported", "value": None}
    assert native["size_precision"] == {"status": "unsupported", "value": None}
    assert native["lot_size"]["value"] == "10.000000000000000001"
    assert native["minimum_normal_stop_or_limit"]["value"]["unit"]["value"] == "POINTS"
    assert (
        native["minimum_controlled_risk_stop"]["value"]["unit"]["value"] == "PERCENTAGE"
    )
    assert native["margin_bands"]["value"][0]["margin_percent"]["value"] == "3.33"
    for secret in (
        ACCOUNT,
        CST,
        TOKEN,
        KEY,
        USER,
        PASSWORD,
        AMOUNT,
        "private-client",
        "private-symbol",
        "private-special-info",
        POSITION["position"]["dealId"],
        ORDER["workingOrderData"]["dealId"],
    ):
        assert secret not in output
        assert secret not in caplog.text
    assert [
        (
            row["method"],
            row["url"].removeprefix(DEMO_GATEWAY),
            row["headers"]["VERSION"],
        )
        for row in transport.calls
    ] == [
        ("POST", "/session", "2"),
        ("GET", "/session", "1"),
        ("GET", "/accounts", "1"),
        ("GET", f"/markets/{EPIC}", "2"),
        ("GET", "/positions", "1"),
        ("GET", "/workingorders", "2"),
        ("GET", "/session", "1"),
    ]
    assert all(row["stream"] and not row["allow_redirects"] for row in transport.calls)
    assert all(row["json"] is None for row in transport.calls[1:])
    for index in (1, 6):
        assert transport.calls[index]["params"] == {"fetchSessionTokens": "false"}
    assert all(row["url"].startswith(DEMO_GATEWAY) for row in transport.calls)


@pytest.mark.parametrize(
    "override",
    [
        {"MRML_IG_ENVIRONMENT": "live"},
        {"MRML_IG_EPIC": ""},
        {"MRML_IG_EPIC": "../orders"},
        {"MRML_IG_EXECUTION_ACCOUNT_ID": ""},
    ],
)
def test_invalid_configuration_fails_before_authentication(
    monkeypatch, capsys, override
):
    client, transport = client_for()
    configure(monkeypatch, client, **override)
    assert ig_broker_probe.main(["execution-evidence"]) == 1
    assert json.loads(capsys.readouterr().out)["result"] == "fail"
    assert not transport.calls


@pytest.mark.parametrize(
    "case", ["login", "disabled", "switched", "expired", "currency"]
)
def test_invalid_account_scope_stops_or_invalidates_capture(case):
    login_payload, accounts, final_session = LOGIN, ACCOUNTS, SESSION
    if case == "login":
        login_payload = {**LOGIN, "currentAccountId": "other-account"}
    if case == "disabled":
        accounts = {"accounts": [{**ACCOUNTS["accounts"][1], "status": "DISABLED"}]}
    if case == "switched":
        final_session = {**SESSION, "accountId": "other-account"}
    if case == "expired":
        final_session = Stream(
            {"errorCode": "error.security.account-token-invalid"}, 401
        )
    if case == "currency":
        final_session = {**SESSION, "currency": "USD"}
    client, transport = client_for(
        *responses(
            login_payload=login_payload,
            accounts=accounts,
            final_session=final_session,
        )
    )
    client.authenticate(bounded=True)
    with pytest.raises(IGSessionError):
        client.discover_execution_evidence(EPIC, account_id=ACCOUNT)
    previous = len(transport.calls)
    with pytest.raises(IGSessionError):
        client.discover_execution_evidence(EPIC, account_id=ACCOUNT)
    assert len(transport.calls) == previous


def test_missing_dealing_status_and_unmapped_fields_remain_explicit(
    monkeypatch, capsys
):
    market = deepcopy(MARKET)
    market["instrument"].update(unit="UNKNOWN_UNIT", lotSize=True)
    market["instrument"].pop("marginDepositBands")
    market["dealingRules"]["minNormalStopOrLimitDistance"] = {"value": "invalid"}
    client, _ = client_for(*responses(market=market))
    configure(monkeypatch, client)
    assert ig_broker_probe.main(["execution-evidence"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["session"]["dealing_enabled"] == "missing"
    native = report["market"]
    assert native["size_unit"]["status"] == "unsupported"
    assert native["lot_size"]["status"] == "malformed"
    assert native["margin_bands"]["status"] == "missing"
    rule = native["minimum_normal_stop_or_limit"]["value"]
    assert rule["unit"]["status"] == "missing"
    assert rule["value"]["status"] == "malformed"


def test_native_numeric_types_and_fresh_session_generation():
    client, _ = client_for(*responses(), *responses())
    client.authenticate(bounded=True)
    initial = client.discover_execution_evidence(EPIC, account_id=ACCOUNT)
    client.authenticate(bounded=True)
    renewed = client.discover_execution_evidence(EPIC, account_id=ACCOUNT)
    assert initial.session.generation != renewed.session.generation
    assert renewed.market.lot_size.value == Decimal("10.000000000000000001")
    assert renewed.market.margin_bands.value[0].margin_percent.value == Decimal("3.33")


@pytest.mark.parametrize(
    ("key", "payload"),
    [
        ("positions", {"positions": [], "metadata": {"paging": {"next": "opaque"}}}),
        ("positions", {"positions": [POSITION, POSITION]}),
        ("orders", {"workingOrders": [], "accountId": "conflicting-account"}),
        ("orders", {}),
    ],
)
def test_incomplete_or_conflicting_exposure_fails_closed(key, payload):
    client, _ = client_for(*responses(**{key: payload}))
    client.authenticate(bounded=True)
    with pytest.raises(IGError):
        client.discover_execution_evidence(EPIC, account_id=ACCOUNT)


@pytest.mark.parametrize("parent", ["instrument", "snapshot"])
def test_rejects_conflicting_market_identity(parent):
    market = deepcopy(MARKET)
    market[parent]["epic"] = "CS.D.OTHER.IP"
    client, _ = client_for(*responses(market=market))
    client.authenticate(bounded=True)
    with pytest.raises(IGError, match="did not validate"):
        client.discover_execution_evidence(EPIC, account_id=ACCOUNT)


@pytest.mark.parametrize(
    "ticks",
    [
        [0, 1, 9, 12, 13],  # Exposure collection span exceeds ten seconds.
        [0, 1, 2, 3, 32],  # Report is stale even though reads are close together.
        [0, 25, 26, 27, 31],  # The session itself is outside the window.
    ],
)
def test_stale_evidence_is_inconclusive(monkeypatch, capsys, ticks):
    clock = iter(ticks)
    monkeypatch.setattr(ig, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    client, _ = client_for(*responses())
    configure(monkeypatch, client)
    assert ig_broker_probe.main(["execution-evidence"]) == 2
    report = json.loads(capsys.readouterr().out)
    assert report["result"] == "inconclusive"
    assert report["exposure"]["freshness"] == "outside_window"


def test_market_response_size_is_bounded(monkeypatch, capsys):
    client, transport = client_for(*responses(market=b"x" * (262_144 + 1)))
    configure(monkeypatch, client)
    assert ig_broker_probe.main(["execution-evidence"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["error"] == "IG broker-state response exceeds the byte budget"
    assert len(transport.calls) == 4


@pytest.mark.parametrize(
    "label", ["0.0001", "0.0001 USD/EUR", " 0.000100 USD / EUR ", "0.0001 USD per EUR"]
)
def test_pip_label_preserves_safe_native_text(monkeypatch, capsys, label):
    market = deepcopy(MARKET)
    market["instrument"]["onePipMeans"] = label
    client, _ = client_for(*responses(market=market))
    configure(monkeypatch, client)

    assert ig_broker_probe.main(["execution-evidence"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["schema"] == "ig-demo-execution-evidence-v1"
    assert report["market"]["one_pip_means"] == {
        "status": "available",
        "value": label,
    }


@pytest.mark.parametrize(
    "label",
    [
        "",
        "   ",
        0.0001,
        True,
        {"value": "0.0001"},
        "0.0001 USD/EUR\n",
        "0.0001 USD/EUR\u001b",
        "０.０００１ USD/EUR",
        "0.0001 USD/GBP",
        "0.0001 USD/EUR private-info",
        "1" * 49,
    ],
)
def test_pip_label_rejects_malformed_or_unsafe_values(monkeypatch, capsys, label):
    market = deepcopy(MARKET)
    market["instrument"]["onePipMeans"] = label
    client, _ = client_for(*responses(market=market))
    configure(monkeypatch, client)

    assert ig_broker_probe.main(["execution-evidence"]) == 0
    output = capsys.readouterr().out
    assert json.loads(output)["market"]["one_pip_means"] == {
        "status": "malformed",
        "value": None,
    }
    assert "private-info" not in output


@pytest.mark.parametrize("instrument_fields", [{}, {"onePipMeans": None}])
def test_pip_label_absence_stays_missing(instrument_fields):
    market = deepcopy(MARKET)
    market["instrument"].update(instrument_fields)
    client, _ = client_for(*responses(market=market))
    client.authenticate(bounded=True)

    native = client.discover_execution_evidence(EPIC, account_id=ACCOUNT).market
    assert native.one_pip_means.status == "missing"
    assert native.one_pip_means.value is None


@pytest.mark.parametrize(
    ("token", "status", "value"),
    [
        ("pct", "available", "pct"),
        ("PCT", "unsupported", None),
        ("unexpected", "malformed", None),
    ],
)
def test_slippage_units_are_field_specific(monkeypatch, capsys, token, status, value):
    market = deepcopy(MARKET)
    market["instrument"]["slippageFactor"] = {"value": 50.0, "unit": token}
    market["dealingRules"]["minStepDistance"]["unit"] = "pct"
    client, _ = client_for(*responses(market=market))
    configure(monkeypatch, client)

    assert ig_broker_probe.main(["execution-evidence"]) == 0
    native = json.loads(capsys.readouterr().out)["market"]
    assert native["slippage_factor"]["value"] == {
        "value": {"status": "available", "value": "50.0"},
        "unit": {"status": status, "value": value},
    }
    for field, unit in (
        ("minimum_deal_size", "POINTS"),
        ("minimum_normal_stop_or_limit", "POINTS"),
        ("maximum_stop_or_limit", "PERCENTAGE"),
    ):
        assert native[field]["value"]["unit"] == {"status": "available", "value": unit}
    assert native["minimum_step_distance"]["value"]["unit"] == {
        "status": "malformed",
        "value": None,
    }


@pytest.mark.parametrize("as_number", [True, False])
@pytest.mark.parametrize(
    "factor",
    ["3.33", "3.3300000000000000710542735760100185871124267578125"],
)
def test_margin_factor_diagnostic_preserves_source_decimal(
    monkeypatch, capsys, as_number, factor
):
    market = deepcopy(MARKET)
    market["instrument"]["marginFactor"] = factor
    wire = json.dumps(market)
    if as_number:
        wire = wire.replace(f'"marginFactor": "{factor}"', f'"marginFactor": {factor}')
    client, _ = client_for(*responses(market=wire.encode()))
    configure(monkeypatch, client)

    assert ig_broker_probe.main(["execution-evidence"]) == 0
    native = json.loads(capsys.readouterr().out)["market"]
    assert native["margin_factor"] == {"status": "available", "value": factor}
    assert native["margin_factor_unit"] == {
        "status": "available",
        "value": "PERCENTAGE",
    }


def test_capture_retains_exact_margin_and_keeps_conflicting_rules_explicit(
    monkeypatch, capsys
):
    factor = "3.3300000000000000710542735760100185871124267578125"
    market = deepcopy(MARKET)
    market["instrument"].update(
        marginFactor=factor,
        currencies=[
            {"code": "USD", "isDefault": True},
            {"code": "EUR", "isDefault": True},
        ],
        marginDepositBands=[{"currency": "USD", "margin": "3.33", "min": 10, "max": 0}],
    )
    market["dealingRules"]["minDealSize"] = {"value": "0.1", "unit": "POINTS"}
    market["dealingRules"]["minStepDistance"] = {"value": "5.0", "unit": "POINTS"}
    # Use a JSON number so binary float parsing would lose the original decimal.
    wire = json.dumps(market).replace(f'"{factor}"', factor).encode()
    client, _ = client_for(*responses(market=wire))
    configure(monkeypatch, client)

    assert ig_broker_probe.main(["execution-evidence"]) == 0
    native = json.loads(capsys.readouterr().out)["market"]
    assert native["margin_factor"] == {"status": "available", "value": factor}
    assert native["margin_bands"]["status"] == "ambiguous"
    assert native["currencies"]["status"] == "ambiguous"
    assert native["size_increment"]["status"] == "unsupported"
    assert native["size_precision"]["status"] == "unsupported"


def test_native_quote_capture_preserves_source_values_without_normalization(
    monkeypatch, capsys
):
    market = deepcopy(MARKET)
    market["snapshot"].update(bid="10900.7", offer="10902.0")
    client, transport = client_for(*responses(market=market))
    configure(monkeypatch, client)
    assert ig_broker_probe.main(["execution-evidence"]) == 0
    report = json.loads(capsys.readouterr().out)
    native = report["market"]
    assert native["native_bid"] == {"status": "available", "value": "10900.7"}
    assert native["native_offer"] == {"status": "available", "value": "10902.0"}
    assert native["observed_at"]
    readiness = report["mini_execution_contract"]
    assert readiness["status"] == "incomplete"
    assert readiness["broker_write_authorized"] is False
    assert "rest_stop_distance_mapping_unverified" in readiness["blockers"]
    assert "api_order_size_increment_unverified" in readiness["blockers"]
    assert "native_bid_offer_unavailable" not in readiness["blockers"]
    assert all(call["method"] in {"GET", "POST"} for call in transport.calls)
    assert all(
        call["method"] != "POST" or call["url"].endswith("/session")
        for call in transport.calls
    )


@pytest.mark.parametrize(
    ("bid", "offer", "status"),
    [
        (None, None, "missing"),
        ("not-a-quote", "10902.0", "malformed"),
        ("10902.0", "10900.7", "ambiguous"),
        ("0", "10902.0", "malformed"),
    ],
)
def test_native_quote_failure_never_enables_execution(
    monkeypatch, capsys, bid, offer, status
):
    market = deepcopy(MARKET)
    if bid is not None:
        market["snapshot"]["bid"] = bid
    if offer is not None:
        market["snapshot"]["offer"] = offer
    client, _ = client_for(*responses(market=market))
    configure(monkeypatch, client)
    assert ig_broker_probe.main(["execution-evidence"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["market"]["native_bid"]["status"] == status
    readiness = report["mini_execution_contract"]
    assert readiness["status"] == "incomplete"
    assert readiness["broker_write_authorized"] is False
    assert "native_bid_offer_unavailable" in readiness["blockers"]
