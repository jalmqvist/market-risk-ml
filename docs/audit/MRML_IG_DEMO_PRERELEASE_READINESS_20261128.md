# MRML IG demo prototype v0.1 pre-release readiness
The baseline review dates to November 28, 2026. The current status is in the
[December 7 deployment checkpoint](#evidence-and-deployment-checkpoint-2026-12-07).
Mini demo evidence, offline contract assessment, protected issuance, and
owner-only approval consumption/reservation are
separately tracked. This is a **manual demo-trade platform** milestone,
not a portfolio risk or MPML strategy release. No MRML broker order has
been opened or closed.

## Selected initial execution product (2026-11-30)

For the first prototype use **EUR/USD Mini** `CS.D.EURUSD.CEEM.IP`,
not standard `CS.D.EURUSD.CEE.IP`. The Mini API returned 10,000 EUR per
contract and USD 1/pip/contract. The non-submitting ticket accepted 0.10,
showed 100 displayed points of ordinary stop and limit, USD 10 nominal
stop/limit outcomes, and USD 36.31 / SEK 372.68 displayed margin.
These are time-specific observations; the general REST v2 size field's
12-decimal limit is documented and checked offline, but **Mini-specific**
accepted size increment/precision, native quote scaling and stop serialization,
account-currency margin verification and trusted admission remain unresolved.
The PR #35/#36 diagnostic and offline assessment preserve native broker
values without producing an executable order request. Preserve earlier
standard-contract arithmetic independently.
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
| Execution journal | B2-S1/S2 immutable intent, preparatory claim, observations and replay; E1 migration `0010` verified on disposable PostgreSQL and the platform | E1 owner-only immutable single-use reservation is **not** dispatch authority; historical preparatory claims still do not admit an operational CLOSE/successor |
| Recovery/gate | B2-S3/S4A offline gate and closing preparation; B2-S4B offline evaluator still returns only REFUSED/INCOMPLETE; E1 checks the current gate revision | E2B verifies the actual gate, authenticated exposure and approval under the account lock. Atomic admission is pending. |
| Operator approval | D2B2 protected issuer passed negative checks and positive authenticated issuance on the workstation | One immutable no-stop diagnostic approval was verified by database readback. The test created zero claims or reservations. |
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

## Proposed remaining integration checkpoints (historical baseline)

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
   deployed locally. Workstation checks verified protected positive issuance,
   exact approval binding and refusal cases.
4. **E1 reservation foundation implemented.** The PostgreSQL ledger enforces
   owner-only single-use approval consumption, gate revision locking and
   read-only commit recovery. Operational admission still requires a durable
   binding to authenticated IG demo session evidence, complete fresh account
   exposure, native rules and reviewed risk and margin. E1 rows carry no
   dispatch authority. [Reservation audit](MRML_B2_S4B_PRE_EXECUTION_ADMISSION.md#b2-s4e1-reservation-foundation)
5. **E2A acquisition implemented.** The in-memory Mini acquisition verifies
   IG demo session and account identity, bounds the complete exposure reads
   and preserves native rules and local receipt times. E2B uses that boundary
   to check the actual gate, compare stored and fresh broker exposure, and
   verify the exact approval against the committed intent. Executable Mini
   size, quote, stop, SEK margin and atomic admission still block B3. [E2A acquisition audit](MRML_B2_S4E2A_IG_DEMO_EVIDENCE.md)
6. **Atomic admission contract proposed for review.** Preserve E1 one-use and
   gate revision constraints. Future admission must atomically record trusted
   evidence, original approval consumption and one operational claim under the
   account lock. A full CLOSE also needs verified successful resolution of the
   operational OPEN and separate exact approval. The proposal grants no authority.
   [Atomic admission contract](../architecture/MRML_ATOMIC_ADMISSION_CONTRACT.md)
   E2C-1 adds the PostgreSQL 0011 storage foundation and staged roles. All
   stored acquisitions are untrusted and all decision inserts are rejected.
   Platform deployment remains at 0010. E2C-2 must establish the protected
   attestation and reciprocal atomic writes.
   [Migration and provisioning audit](MRML_E2C1_ATOMIC_ADMISSION_FOUNDATION.md)
7. **B3 — one-shot controlled demo OPEN.** Implement the demo-only mutation
   with fixed endpoint, no automatic retry, stored acknowledgement,
   independent confirmation/readback and reconciliation. Investigate
   missing/nonempty broker schemas offline first. No automatic order.
8. **B4 — independently authorized full CLOSE and restart tests.** Before
   allowing an OPEN in the prototype acceptance environment, verify a
   safely admitted CLOSE can follow a resolved OPEN in the same journal.
   Close only the exact affected deal and full remaining size; independently
   verify final flat state and handle ambiguous responses without replay.
9. **Minimal terminal UX and release gate.** Provide documented
   connect/status, deliberate open, position/reconcile and deliberate close
   actions; sanitized journal report, operator instructions, test evidence,
   and regression/PG/negative-path coverage.

## How to measure distance

At this review **0 of 2 broker mutation types (OPEN, CLOSE) have been
implemented or demonstrated**, and **0 of 1 full broker lifecycle has been
completed**. Most supporting foundation is in place, but the missing pieces
are safety-sensitive integration rather than small cosmetic tasks.

The earlier **5–7 focused increments from the D2B2 deployment checkpoint**
was a planning estimate, not a count of remaining PRs after E1. Remaining
work starts with Mini contract verification and atomic admission, then B3/B4 transport
and lifecycle verification and the v0.1 operator acceptance workflow.
This is **not a calendar estimate**. Count successful evidence-based
acceptance gates, not file count, tests alone, or percent complete. Complexity may rise
if the actual workstation cannot enforce the PAM issuer boundary, if quote/
margin semantics conflict, or if IG confirms unexpectedly shaped nonempty
responses. Do not equate feature counts with time remaining.

For a **functional proof of broker connectivity only**, the first successfully
verified OPEN is an intermediate milestone; it does not meet the safe,
recoverable v0.1 platform definition. Optional research and strategy work
can begin after the full manual OPEN/CLOSE path is shown, without requiring
a broad institutional trading platform.


## Evidence and deployment checkpoint (2026-12-01)

- The maintainer verified platform revision `0010_execution_reservations`,
  the backup and its restore into isolated PostgreSQL 16, an initially empty
  reservation table, and service-role denials. The historical
  `mrml_a3_s3` database remained at `0004_ig_gap_revisit`.
- The protected issuer passed positive authenticated issuance. Database
  readback verified one immutable, non-dispatchable diagnostic OPEN approval
  without a protective stop. Acceptance recorded zero claims, reservations
  and broker submissions. The historical approval supplies no runtime proof.
- Credentialed E2A acquisition passed against IG demo. Merged PR #40
  preserves the native slippage unit and verifies Decimal margin-factor
  fidelity. [Mini verification matrix](MRML_B2_S4C3C_MINI_EXECUTION_VERIFICATION.md)
- E2B now evaluates a committed intent against fresh authenticated
  acquisition, the recovered gate and the unused exact approval. Its
  results are refused or incomplete. Mini execution parameters, SEK risk
  and funds coverage, durable admission and the full OPEN/CLOSE lifecycle
  remain unverified. [E2B evaluation audit](MRML_B2_S4B_PRE_EXECUTION_ADMISSION.md#b2-s4e2b-trusted-operational-evaluation)

## Evidence and deployment checkpoint (2026-12-02)

The preceding assessment and December 1 checkpoint record their respective
historical baselines. This checkpoint supersedes their remaining-work and
deployment status.

- PRs #43–46 merged revisions 0011–0014. They establish immutable authority
  storage, protected acquisition provenance, database-enforced account
  serialization, and stable principal binding at approval issuance. Atomic
  initial OPEN and exact recovery were demonstrated in disposable PostgreSQL
  tests. Verified readback preserves the original deadline and persistent hold.
  Production admission and broker dispatch remain disabled.
- The [atomic transaction audit](MRML_E2C2B2_ATOMIC_TRANSACTION.md#final-review-and-verification-2026-12-02)
  records the independently accepted corrections, reported local test results
  and passing GitHub CI. The separate
  [maintainer deployment record](MRML_E2C2B2_ATOMIC_TRANSACTION.md#maintainer-deployment-acceptance-2026-12-02)
  confirms `komplett` at `0014_admission_principals` with preserved history,
  staged admission roles, one original diagnostic approval and empty execution
  authority and mapping tables. `mrml_a3_s3` remains at `0004_ig_gap_revisit`.
  `ryzzie` remains at its accepted 0012 baseline. Its later upgrades are
  intentionally deferred and do not gate E2C-2C.
- Zero IG orders have been opened or closed through MRML.

### Remaining readiness inventory

E2C-2C is the next milestone. The remaining dependencies cover:

- Native Mini quantity, REST size acceptance, increments and precision.
- Quote scaling, tick and broker timestamp semantics.
- Protective-stop conversion, limits and rounding, and exact execution
  parameter serialization.
- SEK margin, available funds and independent risk calculations.
- The production protected atomic admission boundary, scoped protected exact
  recovery and reviewed persistent hold clearance.
- Protected broker reconciliation and accepted-and-attributed predecessor
  evidence.
- Session continuity, a conservative dispatch deadline and broker-state race
  bounds.
- Final protected service privileges and operational deployment acceptance.

These remain prerequisites or sequenced dependencies for B3's one controlled
operator-authorized demo OPEN and B4's separately approved full CLOSE.
Pre-release v0.1 remains a minimal independent IG demo platform. The dedicated
PostgreSQL server is post-pre-release infrastructure. MPML/MSML integration
and automated recommendation-driven operation remain later work. Live capital
is outside scope.

## Evidence and deployment checkpoint (2026-12-04)

- PR #48 recorded the December 3 empirical investigations. They included
  manually driven WEB opening and closing and working-order creation and deletion,
  read-only investigation of quote, currency, dealing and settlement observations,
  and comparison of observed native Mini scaling and stop arithmetic. REST
  submission and independent execution attribution remain open. [Empirical verification](MRML_E2C_2C1_MINI_EXECUTION_EMPIRICAL_VERIFICATION.md)
- PR #49 implemented native v2/v4 market, exposure and history parsing. The
  maintainer completed L1 authenticated read-only acceptance on December 3, with
  both inventories empty and with distinct broker quote and currency receipt
  provenance. Nonempty inventories have synthetic coverage. L1 involved zero
  broker mutations and database writes. [Native broker evidence and L1 acceptance](MRML_E2C_2C2A_NATIVE_BROKER_EVIDENCE.md#maintainer-run-l1-authenticated-read-only-acceptance)
- PR #50 implemented independent candidate margin, stress, funds and freshness
  checks for the restricted EUR/USD Mini market OPEN profile. Its example
  policy is diagnostic. Session expiry, Mini size increment and REST size
  acceptance, native quote scaling and freshness, REST stop conversion and SEK
  execution margin remain formally blocked. [Restricted execution risk](MRML_E2C_2C2B_RESTRICTED_EXECUTION_RISK.md)
- E2C-2C.3A adds the protected, immutable native evidence contract and
  diagnostic replay. It binds a committed conventional-pip intent to a scoped
  operator, service, session and exact diagnostic policy.
  [Protected native evidence audit](MRML_E2C_2C3A_PROTECTED_NATIVE_EVIDENCE.md)
- On December 6, 2026 the maintainer accepted deployment of 0015 to
  \`komplett/mrml\` after read-only preflight, a private backup, a network-isolated
  restore and rehearsal, and operator-confirmed workstation migration. The
  original diagnostic approval was retained and all operational authority
  records remained empty. \`komplett/mrml_a3_s3\` remains at 0004 and
  \`ryzzie/mrml\` at accepted revision 0012. Authenticated operation of the
  protected native acquisition service still requires acceptance.
  [Deployment checkpoint](MRML_E2C_2C3A_PROTECTED_NATIVE_EVIDENCE.md#maintainer-deployment-acceptance--2026-12-06)
- E2C-2C.3B.1 establishes exact version-2 action approval and separately
  approved policy provenance. Revision 0016 starts with empty policy tables.
  E2C-2C.3B.2 integrates the approval, principal, currently applicable policy
  and protected native evidence in the account-serialized admission transaction.
  E2C-2C.3C covers protected recovery and deployment acceptance.
  Reconciliation, hold clearance and full CLOSE eligibility follow in 2C.4,
  then session continuity and dispatch safeguards in 2C.5.
  [Approval and policy provenance](MRML_E2C_2C3B1_APPROVAL_POLICY_PROVENANCE.md)

- The maintainer accepted the 0016 deployment to komplett/mrml on December 6,
  2026. The original diagnostic approval remained the sole approval. The
  policy and operational authority tables stayed empty.
  [0016 deployment acceptance](MRML_E2C_2C3B1_APPROVAL_POLICY_PROVENANCE.md#maintainer-deployment-acceptance--2026-12-06)
- Revision 0017 integrates the parked native OPEN write set in disposable
  PostgreSQL. Production authority remains disabled. The native clock-quality
  refusal, empirical blockers, protected recovery and service deployment
  acceptance remain open.
  [Native integration audit](MRML_E2C_2C3B2_PROTECTED_ATOMIC_ADMISSION.md)

- The maintainer accepted workstation deployment of 0017 on December 6,
  2026 after isolated rehearsal. Both decision barriers were active and
  all operational authority records remained empty.
  [0017 deployment checkpoint](MRML_E2C_2C3B2_PROTECTED_ATOMIC_ADMISSION.md#maintainer-deployment-acceptance--2026-12-06)
- E2C-2C.3C.1 establishes the protected transaction identity and scoped
  readback in disposable PostgreSQL. 3C.2 covers account-wide hold and
  recovery orchestration. 3C.3 covers service deployment and quantitative
  clock-quality acceptance.
  [Protected authority](MRML_E2C_2C3C1_PROTECTED_TRANSACTION_AUTHORITY.md)

Zero IG orders have been opened or closed through MRML. The pre-release
target is one separately authorized controlled demo OPEN, one separately
approved full CLOSE, durable reconciliation and safe restart through a
minimal terminal workflow. Dedicated PostgreSQL infrastructure, broader
portfolio risk, multiple instruments and cycles, and MPML/MSML integration
are outside the initial critical path.

## Evidence and deployment checkpoint (2026-12-07)

The maintainer accepted local deployment of `0018_native_authority` on
`komplett/mrml`. The admission roles remain staged as `NOLOGIN`.
Both operational decision barriers, all seven empirical blockers and the
production clock-quality refusal remain active. Operational admission and
broker dispatch remain disabled. Zero IG orders have been opened or closed
through MRML.
[0018 deployment acceptance](MRML_E2C_2C3C1_PROTECTED_TRANSACTION_AUTHORITY.md#maintainer-deployment-acceptance-2026-12-07)

The remaining pre-release checkpoints are sequenced as follows.

1. **E2C-2C.3C.2 (next)** covers account-wide protected recovery, restart
   orchestration and controlled administrative clearance.
2. **E2C-2C.3C.3** covers protected service deployment and quantitative
   production clock-quality acceptance.
3. **E2C-2C.4** covers protected reconciliation and full CLOSE eligibility.
4. **E2C-2C.5** covers session continuity and dispatch safeguards.
5. **B3** requires one explicitly authorized controlled demo OPEN.
6. **B4** requires a separately approved full CLOSE.
7. **Minimal terminal workflow and v0.1 acceptance** require durable
   reconciliation and safe restart across the demo lifecycle.

## E2C-2C.3C.2 implementation checkpoint

Revision `0019_protected_recovery` adds the database-enforced account hold
and transaction fence, restart recovery using the retained snapshot, and
controlled clearance of verified aborts. The maintainer accepted the schema
deployment on December 7, 2026. Committed and unresolved attempts remain held.
[0019 deployment acceptance](MRML_E2C_2C3C2_PROTECTED_RECOVERY.md#maintainer-deployment-acceptance-2026-12-07)

## E2C-2C.3C.3A implementation checkpoint

3C.3A adds the diagnostic service entry point, protected configuration and
offline acceptance tooling. Next is 3C.3B, the operator-controlled Linux
and PostgreSQL deployment and offline acceptance. 3C.3C covers separately
authorized authenticated read-only IG acceptance and clock-quality
investigation. Subsequent pre-release checkpoints retain the 2C.4, 2C.5,
B3 and B4 sequence above. The admission roles remain staged, operational
admission and broker dispatch remain disabled, and zero IG orders have
been opened or closed through MRML.
[Protected service audit](MRML_E2C_2C3C3A_PROTECTED_SERVICE_DEPLOYMENT.md)

## E2C-2C.3C.3B maintainer deployment acceptance (2026-12-07)

Local deployment and offline acceptance are complete on `komplett/mrml` at
revision 0019, using the reviewed PR #57 application revision. The dedicated
service role is now a restricted SCRAM-authenticated LOGIN; the function-owner
role remains NOLOGIN. Two actual offline socket activation cycles, peer refusal,
restart and final shutdown passed. All 13 deployed database checks passed before
and after L3, eight authentication checks passed, and history including the two
new mappings was preserved. Both units are stopped, with zero service sessions.
Earlier staged-role observations remain historical. Operational authority and
broker dispatch remain disabled; zero IG orders have been opened or closed
through MRML. Authenticated protected acquisition, quantitative clock quality,
2C.4, 2C.5, B3 and B4 remain pending.
[Detailed deployment acceptance](MRML_E2C_2C3C3B_DEPLOYMENT_ACCEPTANCE.md)

## E2C-2C.3C.3C maintainer checkpoint (2026-12-07)

The maintainer accepted diagnostic health and restricted runtime preparation
of one immutable version-2 diagnostic intent after resolving a local runtime
password issue. The first authorized acquisition returned a generic refusal
at an unknown internal stage. Independent owner inspection found no native
evidence, no unresolved local marker and no account hold. IG authentication
and request outcomes remain unverified. Both units were stopped and the
offline configuration restored. Protected failure observability is implemented
and requires local deployment and acceptance before any separately authorized
acquisition. Authenticated acquisition remains unaccepted. Production clock
quality remains unset, all seven empirical blockers remain active, and
operational authority remains disabled.
[Detailed 3C.3C checkpoint](MRML_E2C_2C3C3C_AUTHENTICATED_ACQUISITION_ACCEPTANCE.md)

## E2C-2C.3C.3C maintainer checkpoint (2026-12-08)

Supersedes the outstanding authenticated acceptance status in the December 7
checkpoint without changing its historical findings. PR #59 installation
upgrade, offline/diagnostic acceptance and actual journal observability
passed on komplett at 0019. The second acquisition refused during broker
authentication; independent readback verified absence of evidence and clear
state. Automated comparison/correction against the operator dotenv reference
changed only the username and independently verified all four reference
values. The third separately authorized acquisition succeeded; independent
readback verified one canonical native evidence record and exact receipt
binding. The diagnostic result correctly refused on missing clock quality;
no operational approval was created.

L2A obtained 61 valid PostgreSQL/host brackets in approximately 120 s.
L2B obtained 20 sequential v2/v4 pairs in one demo session, with all 41
observed HTTP attempts successful. Apparent v4 quote age at receipt ranged
42.711–1404.709 ms (median 119.254 ms). FX source timestamp remains
unestablished. NTP status reads within each study repeated one underlying
measurement. Neither study establishes a quantitative broker-relative UTC
error bound. L2C documents the remaining freshness-contract design decision
and all seven active empirical blockers.

The read-only authenticated checkpoint is accepted, not operational
execution. Both units remain inactive, protected sessions zero, private
state empty and history preserved including the single committed evidence.
No additional acquisition or broker mutation is authorized. Production
clock quality remains unset. 2C.4, 2C.5, B3 and B4 remain pending;
no MRML REST order has been opened or closed. The secondary workstation
and historical database remain at their previously accepted revisions.
[Detailed 3C.3C and L2C findings](MRML_E2C_2C3C3C_AUTHENTICATED_ACQUISITION_ACCEPTANCE.md#l2c--empirical-assessment-and-remaining-authority-requirements)
