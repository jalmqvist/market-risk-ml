# MRML IG demo prototype v0.1 pre-release readiness
Baseline review: 2026-11-28, supplemented 2026-11-30 by operator-supplied
Mini demo API and non-submitting ticket observations. Implementation status through merged PR #33, with maintainer-reported
local D2B2 deployment/negative-path checks recorded separately. This is a **manual demo-trade platform** milestone,
not a portfolio risk or MPML strategy release.

## Selected initial execution product (2026-11-30)

For the first prototype use **EUR/USD Mini** `CS.D.EURUSD.CEEM.IP`,
not standard `CS.D.EURUSD.CEE.IP`. The Mini API returned 10,000 EUR per
contract and USD 1/pip/contract. The non-submitting ticket accepted 0.10,
showed 100 displayed points of ordinary stop and limit, USD 10 nominal
stop/limit outcomes, and USD 36.31 / SEK 372.68 displayed margin.
These are time-specific observations; API quantity increment/precision,
stop-distance normalization, account-currency margin conversion and
trusted admission remain unverified. Preserve earlier standard-contract
arithmetic independently.
[Mini C3B evidence audit](MRML_B2_S4C3B_EURUSD_MINI_TICKET_EVIDENCE.md).

## Acceptance boundary

**Working prototype v0.1** means an operator can use a small CLI to select
one exact IG **demo** account and the reviewed EUR/USD EPIC, verify current
dealing and exposure, authenticate and explicitly approve one **OPEN**, commit
its one-time authorization and durable claim **before** an at-most-once broker
mutation, independently confirm/read back the resulting position, then
authenticate and approve a distinct exact **full CLOSE**, independently confirm
no residual position or working order, and reconcile both actions with durable
journal evidence. A simulated test, a successful login, or an opening alone
does **not** meet acceptance. A crash, stale evidence, conflict, failed read,
unknown result or lost commit receipt must stop without an automatic broker
write retry. Live endpoints remain unsupported.

Minimum per-trade guardrails remain mandatory: exact demo scope/session,
complete fresh account exposure, valid EUR/USD order quantity, protective stop
and currency/quote mapping, funds and margin in account currency, limited
exposure and an authenticated one-time approval. Broader portfolio controls,
daily strategy automation, MPML recommendations, MSML/DL integration, GUI,
multiple instruments/accounts and production operations are **not prerequisites**.

## Evidence-backed implementation inventory

| Layer | Current state | Pre-release implication |
| --- | --- | --- |
| IG connectivity and H1 ingestion | Credentialed bounded demo reads and PostgreSQL source-only ingestion/readback verified | Reuse existing code; historical H1 parity/DST work is not a trade-lifecycle gate |
| Account and exposure | Credentialed account/session checks and empty positions/working-orders read; 2026-11-27 TRADEABLE, 2026-11-28 EDITS_ONLY | Need fresh trade-time data and tests against nonempty confirmed exposure |
| EUR/USD economics | C1/C2/C3A established standard-CFD economics; C3B Mini capture and ticket show 10,000 EUR/contract, USD 1/pip/contract and an accepted 0.10 quantity in the web ticket | Mini executable API quantity lattice, bid/offer/stop normalization and applicable SEK initial-margin conversion remain unverified |
| Account-specific margin | Operator web and API both show USD bands 3.33/3.33/3.33/15%, account currency SEK; web provides no-stop and ordinary-stop margin formulas | No validated operational account-currency margin estimator; public 6% top tier must not replace demo 15% |
| Execution journal | B2-S1/S2 PostgreSQL immutable intent, preparatory claim, observations and replay; platform database now at `0009_exact_action_approvals` (maintainer-reported) | Historical claims are **not** approval or permission to send; current database still rejects CLOSE/successor operational claims |
| Recovery/gate | B2-S3/S4A offline gate and closing preparation; B2-S4B offline evaluator always REFUSED or INCOMPLETE | Need authenticated input provenance and transactionally guarded real admission; no trusted ADMISSIBLE path |
| Operator approval | D2B2 issuer-only exact-action approval issuance merged in PR #33; platform schema 0009 and protected issuance command deployed; negative-path workstation checks reported | Positive authenticated issuance through the deployed command is unverified; E1 adds owner-only reservation consumption under schema 0010; authenticated operational admission remains unavailable |
| IG broker mutation | Existing IG adapter read-only; nonempty confirmation and position response shapes unverified against the broker | Both OPEN and CLOSE transport, bounded one-shot send, confirmation/readback and uncertainties are unimplemented |
| End-to-end operator CLI | Existing read-only diagnostics and individual persistence commands | Manual OPEN/CLOSE/status/reconcile CLI with sanitized audit acceptance remains unimplemented |
| MPML and broad risk | Existing independent research adapters and risk scaffold | Reusable later, not blockers except the minimum executable safety checks above |

Evidence: [roadmap](../ROADMAP.md),
[C1](MRML_B2_S4C1_IG_EVIDENCE_DISCOVERY.md),
[C2](MRML_B2_S4C2_EXECUTION_UNIT_SEMANTICS.md),
[C3A](MRML_B2_S4C3A_CONTRACT_RECONCILIATION.md),
[D1](MRML_B2_S4D1_OPERATOR_AUTHORIZATION_DESIGN.md),
[offline admission](MRML_B2_S4B_PRE_EXECUTION_ADMISSION.md),
[D2B2 acceptance](MRML_B2_S4D2B2_EXACT_ACTION_APPROVAL.md).

## Proposed remaining integration checkpoints

These checkpoints are a planning estimate, not evidence that a broker write
has succeeded. C3B and D2A may run in parallel; the remainder is largely
serial because execution and close depend on trusted upstream contracts.

1. **C3B observed and C3C partially implemented.** The offline Mini
   assessment checks IG REST v2 size precision and tracks native bid/offer
   and local observation age. Executable size increments, native quote and
   stop conversions, and account-specific SEK margin remain unresolved.
   These gaps block B3. [C3C evidence matrix](MRML_B2_S4C3B_EURUSD_MINI_TICKET_EVIDENCE.md#c3c-offline-request-assessment)
2. **D2A/D2B1 — protected identity separation and local authentication.**
   Implemented and maintainer-tested for the restricted runner and issuer-check
   command; extended negative-path validation remains applicable to the issue
   command and alternate-session/socket risks.
3. **D2B2 — independently authenticated approval issuance.** Implemented and
   deployed locally with effective grants and negative-path evidence. Confirm
   positive, exact-action issuance before accepting the installed command.
   Disposable PostgreSQL tests do not replace workstation acceptance.
4. **E1 reservation foundation implemented.** The PostgreSQL ledger enforces
   owner-only single-use approval consumption, gate revision locking and
   read-only commit recovery. Operational admission still requires a durable
   binding to authenticated IG demo session evidence, complete fresh account
   exposure, native rules and reviewed risk and margin. E1 rows carry no
   dispatch authority. [Reservation audit](MRML_B2_S4B_PRE_EXECUTION_ADMISSION.md#b2-s4e1-reservation-foundation)
5. **B3 — one-shot controlled demo OPEN.** Implement the demo-only mutation
   with fixed endpoint, no automatic retry, stored acknowledgement,
   independent confirmation/readback and reconciliation. Investigate
   missing/nonempty broker schemas offline first. No automatic order.
6. **B4 — independently authorized full CLOSE and restart tests.** Before
   allowing an OPEN in the prototype acceptance environment, verify a
   safely admitted CLOSE can follow a resolved OPEN in the same journal.
   Close only the exact affected deal and full remaining size; independently
   verify final flat state and handle ambiguous responses without replay.
7. **Minimal terminal UX and release gate.** Provide documented
   connect/status, deliberate open, position/reconcile and deliberate close
   actions; sanitized journal report, operator instructions, test evidence,
   and regression/PG/negative-path coverage.

## How to measure distance

At this review **0 of 2 broker mutation types (OPEN, CLOSE) have been
implemented or demonstrated**, and **0 of 1 full broker lifecycle has been
completed**. Most supporting foundation is in place, but the missing pieces
are safety-sensitive integration rather than small cosmetic tasks.

The remaining work is roughly **5–7 focused implementation/verification
increments from the D2B2 deployment checkpoint**, depending on how much the trusted acquisition,
claim admission, write transport and close lifecycle need to be separated.
This is **not a calendar estimate**. Count successful evidence-based acceptance
gates, not file count, tests alone, or percent complete. Complexity may rise
if the actual workstation cannot enforce the PAM issuer boundary, if quote/
margin semantics conflict, or if IG confirms unexpectedly shaped nonempty
responses. Do not equate feature counts with time remaining.

For a **functional proof of broker connectivity only**, the first successfully
verified OPEN is an intermediate milestone; it does not meet the safe,
recoverable v0.1 platform definition. Optional research and strategy work
can begin after the full manual OPEN/CLOSE path is shown, without requiring
a broad institutional trading platform.
