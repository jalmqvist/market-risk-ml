# E2C-2C.2B restricted Mini execution profile and diagnostic risk

`assess_restricted_mini_open` evaluates typed, caller-supplied E2C-2C.2A
observations offline. Assessment contract `mini-diagnostic-risk-v1` uses
profile `ig-demo-eurusd-mini-market-open-v1`. Its immutable result carries
the exact intent, explicit policy, evidence inputs, evaluated clock, optional
candidate quantities, refusal reasons and remaining diagnostic validity.
The diagnostic outcome is `within_policy` or `refused`.
`operational_authorization` is always `None`. A refusal for stale evidence or
insufficient funds can still carry useful arithmetic. A missing, malformed,
unsupported, ambiguous, conflicting or policy-refused input keeps its
classification. Ordinary representations omit private account identifiers.

## Profile and evidence

The caller supplies the configured IG demo account scope. The v2 and v4
markets, native currency and account-wide inventories must carry that exact
scope and SEK currency. The active account must be enabled CFD. The two
inventories must both be complete according to the native acquisition contract
and empty. An empty tuple represents a completed array in that contract.
The pure evaluator accepts freely constructed objects and cannot attest their
coverage or origin independently.

Only EUR/USD Mini `CS.D.EURUSD.CEEM.IP`, CURRENCIES, USD order currency,
market OPEN, BUY or SELL, and exactly Decimal 0.10 contracts are supported.
The proposal embeds the existing Mini terms and explicitly carries action,
order type, order currency, trailing flag and take-profit slot. It requires a
non-guaranteed, non-trailing, distance-based ordinary stop and an empty
take-profit slot. The explicitly conventional-pip distance must be positive
and the native ordinary minimum must match 2 POINTS. The only supported
candidate distance is the empirically booked 100 points. Absolute stops,
other distances and quantities, CLOSE and pending orders are outside this
profile. The candidate stop level is economic arithmetic, with no REST
payload. Actual fill-relative protection and REST serialization remain
unverified.

Both markets require contract units, the 10,000 EUR contract, lot size 1,
scaling and decimal factors 1, TRADEABLE status and reported delay zero.
The v2 projection also requires the observed undated expiry label, market
order preference and stop and force-open support. Favorable policy compliance
requires the following current v2 metadata to match the empirical Mini terms.

| Native field | Required observation |
| --- | --- |
| `minDealSize` | `0.1 POINTS` |
| `onePipMeans` | Exact text `0.0001 USD/EUR` |
| `valueOfOnePip` | Decimal `1.00` |
| `minNormalStopOrLimitDistance` | `2 POINTS` |
| `minStepDistance` | `5 POINTS` |
| `maxStopOrLimitDistance` | `75 PERCENTAGE` |

Numeric fields compare by exact Decimal equality, including equivalent
trailing-zero encodings. The pip label and units compare exactly.
These checks establish compatibility with the empirical inputs. Quantity
increments, REST acceptance, general pip economics, a stop lattice and
the percentage basis remain unverified. Incompatible metadata refuses
policy compliance and removes remaining validity while retaining candidate
arithmetic when its profile assumptions can still be applied.

Native bid/ask must be
finite, positive and non-crossed. v2 and v4 are sequential, and distinct
quotes are allowed. There is no cross-version price tolerance requirement.
The latest supplied v4 best level supplies the reference. Ladder sizes
provide no verified liquidity or fill guarantee. The observed 0.1-point
quote grid gives no REST stop or order serialization rule.

## Candidate arithmetic and policy

For the supported Mini profile, conventional USD/EUR is native price divided
by 10,000, and one native point corresponds to one conventional pip. Use ask
for BUY and bid for SELL. Spread uses both sides. Quantity times 10,000 gives
EUR exposure, quantity times native price gives USD notional, and quantity
in USD gives value per pip. Subtract the original stop distance from a BUY
reference or add it to a SELL reference for a candidate native stop level.
Actual booked entry and protection can differ.

Full candidate USD margin uses quantity times native reference times
0.0333. The v2 margin-factor token must be exactly Decimal 3.33 or equal to
the empirically observed decimal expansion
`3.3300000000000000710542735760100185871124267578125`. The PERCENTAGE
unit and complete observed USD bands are required. The observed `50 pct`
slippage metadata is retained and validated without interpreting it as an
execution or loss bound. Applying full margin fits S2 and the booked S4A
deposit. Tier dimension and aggregation remain unknown. The formula is
restricted to this scope and uses no ordinary-stop reduction.

The single native USD currency row in v4 supplies positive
`baseExchangeRate`. Divide USD by that rate for the candidate SEK amount.
Retain the native value and its own receipt provenance. v2 establishes USD
availability and supplies its own currency receipt, which can differ from
v4. No quote time is assigned to FX. `exchangeRate`, marking and realized
settlement rates are outside these formulas. See the [empirical checkpoint](MRML_E2C_2C1_MINI_EXECUTION_EMPIRICAL_VERIFICATION.md).

Nominal stop loss is distance times USD pip value. The stress scenario:

- Adds the full observed spread plus a policy price buffer to stop distance.
- Adds the same price buffer to the native reference **for margin only** in
  the direction of greater notional, for either side.
- Multiplies both SEK amounts by one plus the policy FX stress fraction and
  rounds each upward to SEK cents.
- Adds stressed margin, stressed stop loss and the required reserve for
  the funds requirement. Headroom is reported available SEK minus this sum.

The evaluator checks limits for gross exposure, spread, stressed margin and
stressed stop loss independently. It preserves reported available funds and
checks the supported balance identity against the policy cent tolerance.
Unexpected deposit or unrealized P&L on a flat profile is refused. A normal
stop can exceed both its nominal loss and any finite stress scenario through
gaps or slippage. These values give no guaranteed loss ceiling.
Economics reuse the existing Mini Decimal helpers. The assessment uses a
local 1,024-digit half-even context for candidate division and a separate
ceiling context for conservative monetary rounding. The native input
coefficient and exponent are bounded.

## Clock and validity

Evaluation takes an explicit UTC time and local monotonic tick, plus a
caller-supplied bound on relative broker/local UTC error. All ticks must
share a clock domain. The assessment checks wall and monotonic chronology
and sequential acquisition, and compares elapsed values from each request
boundary with the evaluation point. Wall/monotonic disagreement can be at
most twice the supplied error bound. Missing or unsupported clock quality
refuses a favorable result. The function cannot verify the caller's clock
assertion. Synchronization status alone provides no numerical bound.

Each read has its own local receipt age, including separate balance,
position and order reads. Currency receipt metadata must match its source
market receipt and is subject to its own age budget. For local ages the
larger wall or monotonic elapsed time is used. Broker age at evaluation
uses the original v4 apparent age at receipt plus elapsed time since
receipt and the caller's error allowance. A future timestamp at receipt
is refused regardless of uncertainty. A supplied prior v4 observation must
precede the current read and have compatible identity. A regression or
changed best prices under the same timestamp are contradictory. Repeated
timestamps retain their age. The read span must pass both wall and
monotonic bounds. Remaining validity is the smallest positive applicable
age budget among the broker quote, local receipts and currency receipts.
It applies to favorable diagnostic results only and gives no session
lifetime or protection against state changes between reads.

## Review and next milestone

All policy values are required inputs. The tests use illustrative limits of
5 s broker quote age, 8 s per-read receipt age, 6 s currency receipt age,
5 s acquisition span and 100 ms maximum clock error, with a synthetic
50 ms clock assertion. Separate budgets exercise the different evidence
clocks without treating S3B's observed ages as limits. The test economics
use 1,000 EUR gross, SEK 450 stressed margin, SEK 150 stressed stop loss,
2-point spread, a 10-point price buffer, 2% FX stress and SEK 50 reserve
to exercise realistic boundary arithmetic around the observed Mini example.
The one-cent balance tolerance is a test policy for reporting precision.
These parameters are unapproved diagnostic examples. Their selection,
clock model, stress adequacy, account arithmetic tolerance and age budgets
require maintainer review before operational policy can be proposed.

Deterministic tests cover exact terms, cross-scope and metadata conflicts,
independent timing, Decimal arithmetic, policy and funds limits, and the
absence of authority. E2A/E2B, `normalize_open()`, protected acquisition v1
and canonical digest, schema revision 0014, role grants, existing holds and
all seven execution blockers are preserved. No authenticated IG requests,
database writes in the assessment, or broker mutations occurred.

E2C-2C.3 should define the protected provenance and policy re-evaluation
boundary under account serialization, including binding the exact evidence
and policy, race handling and retention of unresolved blockers. Production
admission, hold clearance, reconciliation and dispatch remain subsequent
work with separate review.
