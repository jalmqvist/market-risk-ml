# RC1 bounded empirical demo policy

## Design approval and identity

The maintainer approved the values and residual-risk treatments in the PR #64
implementation brief. Its implementation strengthens R1–R3 through exact
scope, immutable policy and candidate wire binding, and deterministic timing
and risk eligibility. It sets prerequisites for R4–R9. The publication,
approval and adoption of the policy in any deployed database remain separate
checkpoints. This implementation supplies offline evidence only.

| Identity | Value |
| --- | --- |
| Encoding | `mini-empirical-demo-policy-v1` |
| Version | `0.1.0` |
| Purpose | `BOUNDED_DEMO_LIFECYCLE` |
| Profile | `ig-demo-sek-eurusd-mini-rc1` |
| Evaluator | `mini-empirical-eligibility-v1` |
| Canonical SHA-256 | `e51321b71a560724414884791164b24e05f1fe95e3cdd7f3d3a8913649ef53b5` |

Canonical ASCII JSON follows the historical deterministic encoding conventions.
Decimals are exact decimal strings and durations are integer microseconds.
Version 0.1.0 accepts the exact reviewed bytes and digest. Changes to values
or transformations require a new review and immutable version. Migration
`0022_empirical_demo_policy` admits only those empirical bytes with their
reviewed profile and evaluator in the existing private catalog. Owner-side
publication and exact-digest approval are distinct operations under the
existing account lock. The existing immutable history and permanent
retirement rules apply per scope and profile. Diagnostic publication, issuer
functions, evidence replay and the reviewed 0019 service inventory retain
their historical behavior. No roles or service APIs receive new grants.

## Scope, wire and approval

One configured active SEK CFD account on the fixed IG demo gateway, one
EUR/USD Mini lifecycle, EPIC `CS.D.EURUSD.CEEM.IP`, and exactly 0.10 contracts
(EUR 1,000 gross). OPEN permits only the explicitly selected BUY or SELL.
CLOSE covers the exact accepted deal and full unchanged 0.10 residual in
the opposite direction. Both use MARKET and FILL_OR_KILL. The evaluator
checks the existing frozen serializer byte-for-byte against the reviewed
policy transformation and separately checks the canonical intent and wire
digests.

| Action | Exact candidate |
| --- | --- |
| OPEN | POST `/positions/otc` v2, explicit EPIC/direction, numeric `0.10`, USD, expiry `-`, allocated reference, force-open, ordinary non-guaranteed and non-trailing stop, numeric `stopDistance: 100`, zero level or limit fields |
| CLOSE | Direct DELETE `/positions/otc` v1, exact attributed deal ID, opposite direction, numeric `0.10`, zero bulk/partial/override paths |

The reviewed mapping is 100 conventional pips to 100 candidate REST units.
Future exact-action presentation and protected issuance must show the
effective FILL_OR_KILL, quantity, stop mapping and wire terms, even though
the historical canonical intent field for time in force is null. Bind the
scope, action UUID, active principal, immutable policy ID/digest/purpose,
canonical intent fingerprint, exact frozen wire digest, original approval
window, and independent issuer approval before the atomic consumption.
The current projection evaluates those wire facts offline. Actual issuance
and consumption remain integration work. The exact DELETE body must be
verified in the selected transport. FILL_OR_KILL supplies neither an
execution-price guarantee nor evidence of absence of partial execution.
[IG positions REST reference](https://labs.ig.com/reference/positions-otc.html)

## Timing

All upper bounds are exclusive. Apparent ages allow zero.

| Limit | Approved value |
| --- | --- |
| Individual read / complete acquisition | 2 s / 5 s |
| Quote / FX / oldest account or inventory receipt age | 5 s / 6 s / 8 s |
| Apparent v4 age at receipt / dispatch | 5 s / 8 s |
| Dispatch TTL from capture completion | 3 s |
| Local wall/monotonic disagreement | 100 ms |
| Continuous session elapsed / original approval lifetime | 60 s / 120 s |

The supported capture reads account, v2 market, v4 market, positions and
orders in that order. Physical requests may be adjacent. Overlap or a change
of order on either clock refuses. The protected native capture projects quote
and USD base rate from the same v4 response. Those projections use one receipt
ID and identical response evidence, with separate quote and FX age limits.
If the market phase contains two distinct v4 responses, their IDs and
non-overlapping brackets must identify separate requests. The older v4 must
finish before the newer v4 starts on both clocks.

Every relevant v4 timestamp is checked with the existing strict
epoch-millisecond decoder. An optional previous quote must match the source,
scope and session, start at or after authentication, and finish before the
first current v4 starts. It must fit the sequential chronology and its
bracket participates in the duration and wall/monotonic agreement checks.
Timestamp regression, changed quote prices at the same timestamp and
timestamps later than receipt refuse. A broker timestamp between request
start and receipt is permitted.

The last current v4 response in the verified sequence supplies the execution
quote, including the BUY ask or SELL bid and the applicable spread test.
A legitimate newer timestamp may carry different prices. A repeated
unchanged timestamp cannot extend the apparent dispatch deadline on either
clock. The designated FX response supplies the rate and FX receipt deadline
even when another response supplies the selected quote. The quote timestamp
never describes FX source age. The evaluator exposes independent exclusive
wall and elapsed deadlines, including original approval and database
validity. PR #65 must enforce this request identity, ordering, response
projection and reference selection through the protected service and recheck
the deadlines after lock waits, durable commits and before I/O, with no
session substitution, account switching or reauthentication.

These review corrections bring the offline evaluator into conformity with
the approved observation contract. The canonical policy bytes, numerical
limits, digest and `mini-empirical-eligibility-v1` identity remain unchanged.

Receipt timing and apparent broker age remain distinct from true source
age. Broker-relative UTC accuracy and source freshness remain unknown.
The diagnostic and normal operational paths retain their original
clock-quality refusal. The empirical timing inputs are synthetic projections.
Protected custody, uninterrupted process/session identity and current
preflight are requirements for the connected service.
[IG v4 reference](https://labs.ig.com/reference/markets-epic.html)

## Risk and applicability

| Exact OPEN limit | Approved value |
| --- | --- |
| Gross exposure | EUR 1,000 |
| Stressed margin | SEK 500 |
| Nominal loss / stressed loss | SEK 125 / SEK 200 |
| Maximum spread | 2 native points |
| Additional price stress / FX stress | 50 native points / 0.05 |
| Remaining funds reserve / balance arithmetic tolerance | SEK 1,000 / SEK 0.01 |

Ceilings are inclusive. With Q = 0.10, D = 100, P as BUY ask or SELL bid,
S as spread, and F as the reciprocal USD baseExchangeRate, the existing
candidate economics give gross EUR = 10000Q, USD notional = PQ, USD pip
value = Q, candidate margin SEK = PQ × 0.0333 × F, and nominal loss SEK
= QDF. Stressed margin is Q(P+50) × 0.0333 × F × 1.05. Stressed loss is
Q(D+S+50) × F × 1.05. Both stresses round upward to SEK 0.01. Nominal
comparison uses exact multiplication against the base rate. Funds must
cover both rounded stresses plus the reserve. At native BUY reference
10814.4, spread 1.3 and USD base rate 0.09651783, stressed margin and
loss are SEK 393.58 and 164.60, with SEK 1558.18 required. Manual WEB
observations support the candidate model. Actual REST size, protection and
execution acceptance remain empirical. An ordinary stop can exceed either
loss scenario. [Mini empirical audit](MRML_E2C_2C1_MINI_EXECUTION_EMPIRICAL_VERIFICATION.md)

OPEN needs financial flatness, zero positions/orders, current and internally
consistent account finances, reviewed native dealing and margin metadata,
zero reported market delay and a tradeable market. CLOSE needs exact current
attribution, protection unchanged, no unrelated exposure, a separate
unconsumed approval, and the same scope, session, freshness, financial
evidence and tradeable-market requirements. Its spread ceiling is 5 points.
OPEN margin, loss, reserve and new-protection rules are inapplicable to CLOSE.
The pure CLOSE evaluator compares the standalone synthetic OPEN confirmation
to complete current exposure. Actual CLOSE must consume 2C.4's protected
replayed accepted predecessor and a separately issued protected approval.

## Named dispositions

| Normal blocker preserved | Bounded empirical treatment |
| --- | --- |
| `broker_session_expiry_unknown` | Conditional uninterrupted identity, current entitlement, 60 s ceiling and no substitution |
| `mini_size_increment_unsupported` | Exact 0.10 only within native constraints |
| `mini_rest_size_acceptance_unverified` | B3 fixed-size experiment with no retry or alternate size |
| `native_quote_scaling_unverified` | Reviewed metadata and corroborated narrow candidate with independent executed economics |
| `broker_quote_update_freshness_unverified` | Separate apparent-age and observation bounds with residual source-age uncertainty |
| `rest_protective_stop_conversion_unverified` | B3 fixed mapping with independently verified exact ordinary booked protection |
| `sek_execution_margin_unverified` | Conservative candidate preflight and comparison to independently observed booked margin |

An unknown blocker or failed mandatory check refuses. Neither policy approval
nor synthetic eligibility grants operational authority. Both database
decision barriers and the seven normal operational blockers remain active.

## Reconciliation, abnormal outcomes and integration

For each original attempt, observe confirmation within an exclusive 20 s
window, at most five GETs, at least 2 s apart, each strictly below 2 s.
Budget at most 20 read-only requests in any rolling 60 s across the lifecycle,
including market, identity, exposure, confirmation and any additional GETs.
Session initialization is separate from the GET count and still consumes
broker capacity. Integration must account for it and preserve the budget
across restart. Stop on authentication failure, throttling or contradiction,
or after definitive consistent evidence. The 120 s holding target is for
planning and review. It neither expires CLOSE nor launches an order.
[IG confirmation reference](https://labs.ig.com/reference/confirms-deal-reference.html)

After exact OPEN attribution and protected successor replay, confirm the
full booked 0.10, ordinary non-guaranteed stop exactly 100 signed native
points from the booked level, no trailing stop or limit, and complete matching
inventory. Deviation above 50 points or booked margin above SEK 500 requires
review. Retain the actual booking and indicative-versus-booked discrepancy
without inventing a tolerance. For CLOSE require linked definitive
confirmation, independent complete final-flat positions/orders, protected
resolution, no unresolved hold, and consistent funds and settlement.
The policy encodes these rules. Polling, authenticated provenance and
reconciliation execution remain subsequent implementation steps.

Pre-admission refusal has no submission. Uncertain admission, first fence
or marker retains the durable hold or ownership and supplies no replacement
authority. Uncertain transport or CLOSE requires independent readback and
zero resend. Definitive rejection records rejection with zero retry. Preserve
attribution for partial, incorrectly protected or economically unexpected
OPEN and investigate unexpected exposure. A triggered stop before B4 is
reconciled as actual closure and cannot count as B4. A non-flat final state
withholds acceptance. Exceptional manual intervention requires separate
authorization and independent reconciliation.

PR #65 must connect protected OPEN policy and approval, actual same-session
preflight, atomic admission, wire-bound dispatch and protected reconciliation.
PR #66 must connect atomic full CLOSE and final-flat reconciliation. Review
holding the account lock across actual external transport and enforce bounded
I/O. The 0021 offline dispatch rehearsal is implemented. Both it and this
policy implementation await consolidated deployment acceptance. The accepted
maintainer revision remains 0019, with historical workstation installations
and acceptance harness preserved. No credentialed broker access, policy
deployment, or actual empirical execution formed part of verification.

## Verification

Run `ruff check .`, `ruff format --check .`, `mypy src` and `git diff --check`.
The focused `pytest tests/test_ig_empirical_policy.py` run covers 71 cases, including sequential and shared-response provenance, prior-quote chronology, and later v4 reference selection.
The disposable PostgreSQL catalog test upgrades from 0021, preserves a
diagnostic definition and approval, checks active empirical publication and
exact approval, rejects altered bytes, verifies permanent retirement and
checks runtime, issuer, service and PUBLIC access. The standard GitHub
workflows record full-suite results for the exact review head.
