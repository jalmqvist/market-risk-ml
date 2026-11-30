"""Acquire bounded Mini evidence through the read-only IG demo client."""

from dataclasses import dataclass

from mrml.broker.admission import MAX_COLLECTION_SPAN
from mrml.broker.evidence import Scope
from mrml.broker.gate import MAX_AGE
from mrml.data.ig import (
    IGClient,
    IGError,
    IGEvidenceConflict,
    IGExecutionCapture,
    validate_epic,
)
from mrml.data.ig_broker_state import IGPosition, IGWorkingOrder
from mrml.data.ig_eurusd_mini import MINI


@dataclass(frozen=True, repr=False)
class _DemoExecutionEvidence:
    """An authenticated collection on return. Execution verification is incomplete."""

    scope: Scope
    capture: IGExecutionCapture
    blockers: tuple[str, ...]


def acquire_demo_execution_evidence(
    *,
    environment: str,
    account_id: str,
    api_key: str,
    username: str,
    password: str,
) -> _DemoExecutionEvidence:
    """Use one new demo login and return private, in-memory evidence only."""
    if environment != "demo":
        raise IGError("Execution evidence requires the IG demo environment")
    if not isinstance(account_id, str) or not account_id.strip():
        raise IGError("Execution evidence requires an explicit IG demo account")
    # Production always owns the transport and cannot take a payload or session
    # supplied by the caller. The client clears the login state on exit.
    with IGClient(api_key, username, password) as client:
        client.authenticate(bounded=True)
        capture = client._collect_execution_evidence(
            MINI.epic, account_id=account_id, confirm_client=True
        )
        _validate_capture(capture)
        return _DemoExecutionEvidence(
            Scope("IG", "demo", capture.account.account_id),
            capture,
            _execution_blockers(capture),
        )


def _validate_capture(capture: IGExecutionCapture) -> None:
    session = capture.session
    positions, orders = capture.positions, capture.working_orders
    finish = capture.finished_at
    if not (
        session.authenticated_at
        <= capture.started_at
        <= capture.account_started_at
        <= capture.account_observed_at
        <= capture.market_started_at
        <= capture.market_observed_at
        <= positions.started_at
        <= positions.observed_at
        <= orders.started_at
        <= orders.observed_at
        <= finish
    ):
        raise IGEvidenceConflict("IG capture clock order is inconsistent")
    if (
        orders.observed_at - positions.started_at > MAX_COLLECTION_SPAN
        or not 0 <= capture.exposure_span_seconds <= MAX_COLLECTION_SPAN.total_seconds()
        or not 0 <= positions.elapsed_seconds <= capture.exposure_span_seconds
        or not 0 <= orders.elapsed_seconds <= capture.exposure_span_seconds
    ):
        raise IGEvidenceConflict("IG exposure collection exceeds the time window")
    if finish - session.authenticated_at > MAX_AGE or not (
        capture.exposure_span_seconds
        <= capture.exposure_age_seconds
        <= capture.session_age_seconds
        <= MAX_AGE.total_seconds()
    ):
        raise IGEvidenceConflict("IG capture exceeded the local freshness window")
    rows: tuple[IGPosition | IGWorkingOrder, ...] = (
        *capture.position_rows,
        *capture.working_order_rows,
    )
    if len({row.deal_id for row in rows}) != len(rows):
        raise IGEvidenceConflict("IG exposure returned duplicate deal identities")
    for row in rows:
        try:
            validate_epic(row.epic)
            if row.direction not in ("BUY", "SELL") or row.size <= 0:
                raise ValueError("Invalid exposure terms")
        except ValueError:
            raise IGEvidenceConflict(
                "IG exposure contains invalid deal facts"
            ) from None


def _execution_blockers(capture: IGExecutionCapture) -> tuple[str, ...]:
    market = capture.market
    blockers = [
        "broker_session_expiry_unknown",
        "mini_size_increment_unsupported",
        "mini_rest_size_acceptance_unverified",
        "native_quote_scaling_unverified",
        "broker_quote_update_freshness_unverified",
        "rest_protective_stop_conversion_unverified",
        "sek_execution_margin_unverified",
    ]
    if capture.session.dealing_enabled is not True:
        blockers.append("session_dealing_permission_unavailable_or_disabled")
    if capture.account.account_type != "CFD":
        blockers.append("account_type_not_verified_cfd")
    if capture.account.currency != MINI.account_currency:
        blockers.append("account_currency_not_reviewed_sek")
    if capture.account.balances is None or capture.account.balances.available is None:
        blockers.append("available_funds_missing")
    if market.market_status.value != "TRADEABLE":
        blockers.append("market_not_tradeable_at_receipt")
    if (
        market.native_bid.status != "available"
        or market.native_offer.status != "available"
    ):
        blockers.append("native_bid_offer_unavailable")
    if market.native_delay.value is not None and market.native_delay.value > 0:
        blockers.append("native_quote_reported_delayed")
    if (
        market.size_unit.value != MINI.size_unit
        or market.contract_size.value != MINI.contract_size_eur
        or market.expiry.status != "available"
        or market.currencies.status != "available"
        or not any(
            currency.code.value == MINI.order_currency
            for currency in market.currencies.value or ()
        )
        or market.market_order_preference.value
        not in ("AVAILABLE_DEFAULT_OFF", "AVAILABLE_DEFAULT_ON")
        or market.force_open_allowed.value is not True
        or market.stops_limits_allowed.value is not True
    ):
        blockers.append("native_order_rules_unavailable_or_unsupported")
    for rule in (
        market.minimum_deal_size,
        market.minimum_step_distance,
        market.minimum_normal_stop_or_limit,
        market.maximum_stop_or_limit,
    ):
        if (
            rule.value is None
            or rule.value.value.status != "available"
            or rule.value.unit.status != "available"
        ):
            blockers.append("native_size_or_stop_limits_unavailable")
            break
    if (
        market.margin_bands.status != "available"
        or not market.margin_bands.value
        or any(
            band.currency.status != "available"
            or band.margin_percent.status != "available"
            or band.minimum.status != "available"
            or band.maximum.status not in ("available", "missing")
            for band in market.margin_bands.value
        )
        or market.margin_factor.status != "available"
        or market.margin_factor_unit.status != "available"
        or market.slippage_factor.value is None
        or market.slippage_factor.value.value.status != "available"
        or market.slippage_factor.value.unit.status != "available"
    ):
        blockers.append("native_margin_rules_unavailable")
    return tuple(blockers)
