"""Replay observed empirical OPEN exposure without granting a gate transition."""

from dataclasses import dataclass
from decimal import Decimal

from mrml.broker.evidence import Provenance
from mrml.data.ig import IGNativeExposure
from mrml.data.ig_broker_state import IGConfirmation, confirmation_evidence
from mrml.data.ig_empirical_eligibility import Eligibility
from mrml.data.ig_empirical_policy import APPROVED


@dataclass(frozen=True)
class EmpiricalOpenAttribution:
    outcome: str
    deal_id: str | None = None
    quantity: Decimal | None = None
    execution_level: Decimal | None = None
    reference_level: Decimal | None = None
    adverse_deviation: Decimal | None = None
    account_margin_sek: Decimal | None = None
    candidate_margin_sek: Decimal | None = None
    stressed_margin_sek: Decimal | None = None
    margin_difference_sek: Decimal | None = None
    stressed_margin_difference_sek: Decimal | None = None
    findings: tuple[str, ...] = ()


def attribute_open(
    confirmation: IGConfirmation,
    exposure: IGNativeExposure,
    opening: Eligibility,
    reference: str,
    side: str,
) -> EmpiricalOpenAttribution:
    if confirmation.deal_reference != reference:
        return EmpiricalOpenAttribution("unresolved")
    if confirmation.deal_status == "REJECTED":
        facts = confirmation_evidence(
            confirmation,
            Provenance(
                reference,
                exposure.account_scope.scope,
                exposure.account_timing.started_at,
                "synthetic",
            ),
        )
        return EmpiricalOpenAttribution(
            "rejected"
            if facts.definitive_rejection
            and not exposure.positions
            and not exposure.working_orders
            and not confirmation.affected_deals
            else "unresolved"
        )
    deal = confirmation.deal_id
    affected = confirmation.affected_deals
    if (
        confirmation.deal_status != "ACCEPTED"
        or confirmation.status != "OPEN"
        or not deal
        or affected is None
        or len(affected) != 1
        or (affected[0].deal_id, affected[0].status) != (deal, "OPENED")
        or confirmation.epic != APPROVED.epic
        or confirmation.direction != side
    ):
        return EmpiricalOpenAttribution("unresolved")
    matches = [position for position in exposure.positions if position.deal_id == deal]
    if len(matches) != 1:
        return EmpiricalOpenAttribution("unresolved")
    position = matches[0]
    level, quantity = position.open_level, position.size
    if (
        position.deal_reference != reference
        or position.epic != APPROVED.epic
        or position.direction != side
        or position.status not in (None, "OPEN")
        or level is None
        or level <= 0
        or quantity <= 0
    ):
        return EmpiricalOpenAttribution("unresolved")

    sign = Decimal(1 if side == "BUY" else -1)
    terms = position.booked_terms
    findings = []
    if quantity != APPROVED.quantity:
        findings.append("unexpected_quantity")
    if confirmation.size != quantity:
        findings.append("confirmation_quantity_mismatch")
    if confirmation.level != level:
        findings.append("confirmation_execution_mismatch")
    if terms is None or (
        terms.stop_level.status != "available"
        or terms.stop_level.value is None
        or terms.stop_level.value != confirmation.stop_level
        or sign * (level - terms.stop_level.value) != APPROVED.conventional_stop_pips
        or terms.controlled_risk.status != "available"
        or terms.controlled_risk.value is not False
        or terms.limit_level.status != "missing"
        or confirmation.limit_level is not None
        or terms.trailing_step.status != "missing"
        or terms.trailing_stop_distance.status != "missing"
    ):
        findings.append("unexpected_protection")
    isolated = len(exposure.positions) == 1 and not exposure.working_orders
    if not isolated:
        findings.append("unrelated_exposure")
    economics, conversion = opening.economics, opening.conversion
    original = economics.native_reference if economics else None
    deviation = sign * (level - original) if original is not None else None
    if deviation is None or abs(deviation) > APPROVED.reconciliation.deviation_points:
        findings.append("execution_deviation")
    balance = exposure.account.balances
    margin = balance.deposit if isolated and balance else None
    candidate = conversion.margin_sek if conversion else None
    stressed = conversion.stressed_margin_sek if conversion else None
    financial_inconsistent = True
    if (
        balance is not None
        and balance.balance is not None
        and balance.profit_loss is not None
        and balance.deposit is not None
        and balance.available is not None
        and all(
            value.is_finite()
            for value in (
                balance.balance,
                balance.profit_loss,
                balance.deposit,
                balance.available,
            )
        )
    ):
        financial_inconsistent = (
            exposure.account.currency != "SEK"
            or balance.deposit < 0
            or abs(
                balance.available
                - (balance.balance + balance.profit_loss - balance.deposit)
            )
            > APPROVED.risk.balance_tolerance_sek
        )
    if financial_inconsistent:
        findings.append("account_financial_consistency")
    if (
        margin is None
        or margin < 0
        or exposure.account.currency != "SEK"
        or margin > APPROVED.risk.stressed_margin_sek
    ):
        findings.append("account_margin")
    return EmpiricalOpenAttribution(
        "abnormal" if findings else "expected",
        deal,
        quantity,
        level,
        original,
        deviation,
        margin,
        candidate,
        stressed,
        margin - candidate if margin is not None and candidate is not None else None,
        margin - stressed if margin is not None and stressed is not None else None,
        tuple(findings),
    )
