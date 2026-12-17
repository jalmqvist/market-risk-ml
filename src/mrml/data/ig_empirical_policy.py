"""Maintainer-reviewed immutable policy for the bounded rc1 demo experiment."""

import json
from dataclasses import asdict, dataclass, replace
from datetime import timedelta
from decimal import Decimal
from typing import Final

from mrml.data.ig import DEMO_GATEWAY
from mrml.data.ig_eurusd_mini import MINI
from mrml.data.protected_native_evidence import BLOCKERS, _decimal, digest

ENCODING = "mini-empirical-demo-policy-v1"
PROFILE = "ig-demo-sek-eurusd-mini-rc1"
PURPOSE = "BOUNDED_DEMO_LIFECYCLE"
EVALUATOR = "mini-empirical-eligibility-v1"

D = Decimal
SECOND = timedelta(seconds=1)


@dataclass(frozen=True)
class TimingLimits:
    request: timedelta = 2 * SECOND
    acquisition: timedelta = 5 * SECOND
    quote_receipt: timedelta = 5 * SECOND
    fx_receipt: timedelta = 6 * SECOND
    account_exposure_receipt: timedelta = 8 * SECOND
    apparent_receipt: timedelta = 5 * SECOND
    apparent_dispatch: timedelta = 8 * SECOND
    dispatch_ttl: timedelta = 3 * SECOND
    elapsed_disagreement: timedelta = timedelta(milliseconds=100)
    session: timedelta = 60 * SECOND
    approval: timedelta = 120 * SECOND


@dataclass(frozen=True)
class RiskLimits:
    gross_eur: Decimal = D("1000")
    stressed_margin_sek: Decimal = D("500")
    nominal_loss_sek: Decimal = D("125")
    stressed_loss_sek: Decimal = D("200")
    opening_spread: Decimal = D("2")
    closing_spread: Decimal = D("5")
    price_stress: Decimal = D("50")
    fx_stress: Decimal = D("0.05")
    reserve_sek: Decimal = D("1000")
    balance_tolerance_sek: Decimal = D("0.01")


@dataclass(frozen=True)
class WireTerms:
    method: str
    version: str
    static_body: tuple[tuple[str, str | int | bool], ...]
    action_fields: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class MethodOverrideWireTerms(WireTerms):
    headers: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class ReconciliationRules:
    confirmation_window: timedelta = 20 * SECOND
    confirmation_gets: int = 5
    confirmation_spacing: timedelta = 2 * SECOND
    confirmation_request: timedelta = 2 * SECOND
    rolling_reads: int = 20
    rolling_window: timedelta = 60 * SECOND
    holding_target: timedelta = 120 * SECOND
    deviation_points: Decimal = D("50")
    mutation_retries: int = 0
    mutation_attempts_per_action: int = 1
    open_budget: int = 1
    close_budget: int = 1
    opening: tuple[str, ...] = (
        "exact_protected_submission",
        "definitive_accepted_confirmation",
        "independent_exact_deal_and_ordinary_signed_stop",
        "complete_account_inventory",
        "protected_successor_resolution",
        "record_deviation_and_booked_margin",
    )
    closing: tuple[str, ...] = (
        "separate_exact_full_close_submission",
        "definitive_confirmation_linked_to_original_deal",
        "independent_complete_flat_inventory",
        "protected_resolution_and_no_hold",
        "consistent_final_funds_and_settlement",
    )


@dataclass(frozen=True)
class EmpiricalPolicy:
    version: str = "0.1.0"
    purpose: str = PURPOSE
    profile: str = PROFILE
    evaluator: str = EVALUATOR
    provider: str = "IG"
    environment: str = "demo"
    account_currency: str = "SEK"
    account_type: str = "CFD"
    epic: str = MINI.epic
    quantity: Decimal = D("0.10")
    conventional_stop_pips: Decimal = D("100")
    margin_fraction: Decimal = D("0.0333")
    fx_candidate: str = "reciprocal_usd_base_exchange_rate"
    gateway: str = DEMO_GATEWAY
    path: str = "/positions/otc"
    headers: tuple[tuple[str, str], ...] = (
        ("Accept", "application/json"),
        ("Content-Type", "application/json"),
    )
    quantity_token: str = "0.10"
    opening_wire: WireTerms = WireTerms(
        "POST",
        "2",
        (
            ("currencyCode", "USD"),
            ("epic", MINI.epic),
            ("expiry", "-"),
            ("forceOpen", True),
            ("guaranteedStop", False),
            ("orderType", "MARKET"),
            ("stopDistance", 100),
            ("timeInForce", "FILL_OR_KILL"),
            ("trailingStop", False),
        ),
        (("direction", "approved_side"), ("dealReference", "allocated_reference")),
    )
    closing_wire: WireTerms = WireTerms(
        "DELETE",
        "1",
        (("orderType", "MARKET"), ("timeInForce", "FILL_OR_KILL")),
        (("direction", "opposite_side"), ("dealId", "protected_open_deal")),
    )
    timing: TimingLimits = TimingLimits()
    risk: RiskLimits = RiskLimits()
    reconciliation: ReconciliationRules = ReconciliationRules()
    opening: tuple[str, ...] = (
        "financially_flat",
        "ordinary_protection",
        "new_margin",
        "nominal_and_stressed_loss",
        "funds_reserve",
    )
    closing: tuple[str, ...] = (
        "exact_protected_residual",
        "unchanged_ordinary_protection",
        "current_financial_evidence",
        "no_new_exposure",
    )
    dispositions: tuple[tuple[str, str], ...] = (
        ("broker_session_expiry_unknown", "conditional_same_session_and_elapsed_limit"),
        ("mini_size_increment_unsupported", "exact_0.10_only"),
        ("mini_rest_size_acceptance_unverified", "b3_fixed_size_experiment"),
        (
            "native_quote_scaling_unverified",
            "narrow_metadata_candidate_verify_economics",
        ),
        ("broker_quote_update_freshness_unverified", "conditional_unknown_source_age"),
        ("rest_protective_stop_conversion_unverified", "b3_verify_exact_booked_stop"),
        (
            "sek_execution_margin_unverified",
            "conservative_candidate_compare_booked_margin",
        ),
    )
    residuals: tuple[str, ...] = (
        "broker_relative_utc_accuracy_unknown",
        "true_source_age_unknown",
        "broker_session_lifetime_unknown",
        "delete_body_transport_unverified",
        "fill_or_kill_not_price_or_partial_execution_guarantee",
        "ordinary_stop_not_loss_guarantee",
        "general_margin_tiers_unverified",
    )


APPROVED: Final = EmpiricalPolicy()
assert tuple(name for name, _ in APPROVED.dispositions) == BLOCKERS


def encode_empirical_policy(policy: EmpiricalPolicy = APPROVED) -> str:
    return json.dumps(
        (ENCODING, asdict(policy)),
        default=_number,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    )


def _number(value: object) -> str | int:
    if isinstance(value, Decimal):
        return _decimal(value)
    if isinstance(value, timedelta):
        return value // timedelta(microseconds=1)
    raise TypeError("Unsupported policy value")


CANONICAL: Final = encode_empirical_policy()
SHA256: Final = digest(CANONICAL)

# A recognized definition only: publication, approval and selection remain
# separate protected operations. The active evaluator still accepts v0.1.0.
SUCCESSOR: Final = replace(
    APPROVED,
    version="0.1.1",
    closing_wire=MethodOverrideWireTerms(
        method="POST",
        version=APPROVED.closing_wire.version,
        static_body=APPROVED.closing_wire.static_body,
        action_fields=APPROVED.closing_wire.action_fields,
        headers=(("_method", "DELETE"),),
    ),
)
SUCCESSOR_CANONICAL: Final = encode_empirical_policy(SUCCESSOR)
SUCCESSOR_SHA256: Final = digest(SUCCESSOR_CANONICAL)


def decode_empirical_policy(canonical: str, expected_digest: str) -> EmpiricalPolicy:
    """Recognize exact reviewed policy bytes without granting authority."""
    if canonical == CANONICAL and expected_digest == SHA256:
        return APPROVED
    if canonical == SUCCESSOR_CANONICAL and expected_digest == SUCCESSOR_SHA256:
        return SUCCESSOR
    raise ValueError("Exact reviewed empirical policy bytes and digest required")


def empirical_policy_for_digest(expected_digest: str) -> EmpiricalPolicy:
    """Resolve a trusted protected policy digest to its reviewed definition."""
    if expected_digest == SHA256:
        return APPROVED
    if expected_digest == SUCCESSOR_SHA256:
        return SUCCESSOR
    raise ValueError("Exact reviewed empirical policy digest required")
