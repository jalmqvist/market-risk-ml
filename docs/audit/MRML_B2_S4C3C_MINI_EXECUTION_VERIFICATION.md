# C3C EUR/USD Mini execution verification

Scope is IG demo EUR/USD Mini (`CS.D.EURUSD.CEEM.IP`) on an enabled SEK CFD
account. REST observations come from two credentialed E2A read-only
investigations on 1 December 2026. Ticket observations are from a separate
non-submitting preview. [C3C capture and ticket audit](MRML_B2_S4C3B_EURUSD_MINI_TICKET_EVIDENCE.md)

| Property | Verified from credentialed REST GETs | Observed in the web ticket | General REST specification | Mini-specific verification still required |
| --- | --- | --- | --- | --- |
| Quantity | `CONTRACTS`, 10,000 EUR contract size, `lotSize = 1.0`, `minDealSize = 0.1 POINTS`. | Preview displayed 0.10 Mini contracts and 0.10 USD per displayed point. | Numeric `size` allows at most 12 decimal places. Market metadata exposes lot size and a value-plus-unit minimum rule. | Determine the meaning of lot size and the points-tagged minimum for submitted contracts. Confirm 0.10 REST acceptance, allowed increments and usable precision. Lot size does not establish the quantity increment. |
| Quote | Native bid/offer values, `decimalPlacesFactor = 1`, `scalingFactor = 1`, time-only `updateTime` and reported `delayTime = 0`. | Sell 10900.7, buy 10902.0 and 1.3 displayed points of spread in the earlier ticket. | Market v2 exposes bid, offer, decimal places, scale, update time and delay. A market order uses the price at booking. | Confirm the native level scale, displayed-point relationship, tick and executable quote reference. Obtain a dated, timezone-qualified broker update and a way to bound quote age. Zero reported delay and local receipt freshness leave broker age unresolved. |
| Protective stop | `minNormalStopOrLimitDistance = 2.0 POINTS`, `minStepDistance = 5.0 POINTS`, `maxStopOrLimitDistance = 75.0 PERCENTAGE`. | Ordinary stop 100 displayed points from the buy quote, with the corresponding displayed level and indicative loss. | `stopDistance` is relative and `stopLevel` is absolute. An attached stop uses one and requires force-open. An ordinary fixed stop uses `guaranteedStop=false` and `trailingStop=false`. | Verify the browser-to-REST unit mapping, applicable reference side and price, percentage basis, minimum, step, tick, rounding and exact serialization for the proposed protective stop. An ordinary stop is exposed to gaps and slippage. |
| Margin and funds | USD bands 0–578, 578–2890 and 2890–4624 at 3.33%, and the upper band from 4624 at 15%. Native factor near 3.33 with `PERCENTAGE` unit and slippage factor `50.0 pct`. USD order currency and SEK account currency. | Indicative USD and SEK margin with an ordinary stop and limit attached. | Market v2 defines band currencies, bounds and rates, separate factor and unit fields, and supported order currencies. The order specifies `currencyCode`. | Confirm applicable thresholds and aggregation, ordinary-stop versus no-stop treatment, slippage semantics, pricing basis, FX source, time, side, markup and rounding. Establish exact proposed-order SEK margin and compare with fresh account-specific available funds. |

[IG market details REST v2](https://labs.ig.com/reference/markets-epic.html) · [IG OTC position REST v2](https://labs.ig.com/reference/positions-otc.html)

## Verification before any broker mutation

1. Ask IG for exact demo Mini terms for the account type and EPIC. Request
   the REST quantity lattice and minimum, stop units and rounding for both
   encodings, broker timestamp provenance, and the margin tier, stop and FX
   policies. Record the source, effective date and account/product scope.
2. If a data gap remains, collect only the necessary demo readbacks. Compare
   a broker-dated update and exact native quote with a same-session ticket or
   documented feed. Verify current account and market identity, available
   funds and account-wide exposure near the comparison time. Retain sanitized
   field descriptions and outcomes in the audit.
3. For the same Mini contract count, observe non-submitting ticket previews
   with and without an ordinary stop, if available. Vary one field at a time
   to check displayed quantity steps and stop boundaries. Record quote side,
   timing, units and displayed margin currencies. UI behavior establishes
   preview behavior. If documentation or readbacks leave a gap, retain the
   corresponding blocker.

## Evidence requiring a separately approved demo execution experiment

Actual REST acceptance of a specific quantity and attached stop is an
execution outcome. If still needed after the checks above, limit the
experiment to one demo SEK CFD account and this EPIC, with a single
reviewed OPEN attempt. The question is whether IG accepts exactly 0.10
Mini contracts with the independently established ordinary-stop encoding,
books that exact quantity, attaches the expected protection and reports
consistent margin and account impact. One accepted request cannot establish
the full quantity lattice, boundary cases or the no-stop margin formula.
Unresolved units or safety-critical terms block the attempt.

Before authorization, implement and independently review demo-only
one-shot OPEN, separately authorized full CLOSE, operational admission,
exact-action approval and consumption, and confirmation/readback and
reconciliation paths. Require a fresh account and EPIC check, dealing
permission, tradeable market, verified quote and stop terms, sufficient
funds, zero account-wide exposure and an operator available throughout.
Obtain explicit approval for the exact OPEN. Ensure the operator has
broker UI access and a reviewed contingency for unexpected exposure or
missing protection before attempting it.

Capture the acknowledgement and correlated broker confirmation, including
acceptance or rejection reason, filled size, price and the affected
position. Read back the position and attached stop, check account funds
and margin/deposit evidence, and reconcile account-wide positions and
working orders. Treat a timeout or contradictory evidence as unknown
until reconciled. Use confirmation and account readbacks without
resubmitting. If protection is absent or exposure differs, stop and have
the operator invoke the reviewed containment procedure immediately.
An expected position should be fully closed under separate exact-action
authorization, followed by confirmation and final account-wide readback.
Record sanitized outcomes and keep unresolved discrepancies open for
operator reconciliation.

This PR records the plan. E2A remains read-only, the offline assessment
remains non-dispatchable, and operational admission remains disabled.
