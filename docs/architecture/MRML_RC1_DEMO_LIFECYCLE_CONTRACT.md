# MRML rc1: bounded demo lifecycle release contract

Decision: 2026-12-08; maintainer-approved development direction following
PR #60 and independent review of HEAD `a5cda6344e2e4d4771924a04de7192b0fae727d5`.
This is a design baseline, not a deployed policy, executable authorization,
or acceptance of a broker mutation. Existing operational barriers remain
effective. The [atomic admission contract](MRML_ATOMIC_ADMISSION_CONTRACT.md)
continues to govern protected identity, transactions and recovery.

**Acceptance update (2026-12-17).** The bounded release evidence below was
demonstrated at migration 0040 with separately approved v0.1.1 policy.
CLOSE is POST version 1 with `_method: DELETE`, bound into the exact approved
wire. The earlier native DELETE is retained only for historical interpretation
of the old actual-demo contract. Both attempts acknowledged and independently
reconciled as expected; native inventory was flat and terminal replay
succeeded. Actual execution was disabled; no general operational scope is
expanded. See the [final acceptance](../audit/MRML_W4D_B4_4_ACTUAL_LIFECYCLE_ACCEPTANCE_20261217.md).

## 1. Release scope (frozen)

The first pre-release demonstrates the smallest trustworthy vertical
lifecycle, independently of MSML or MPML.

| Dimension | rc1 boundary |
| --- | --- |
| Broker/environment | IG demo only, fixed demo gateway, no live fallback |
| Account | One configured and independently verified SEK CFD account |
| Instrument | EUR/USD Mini, CS.D.EURUSD.CEEM.IP |
| OPEN | One separately authorized market action, exactly 0.10 contracts, explicit operator-selected side, reviewed ordinary non-guaranteed protective stop |
| CLOSE | One separately approved full close of the exact attributed residual position, opposite side, no new exposure |
| Exposure | Flat and no contingent exposure before OPEN; exactly the attributed position and no unrelated contingent exposure before CLOSE |
| Interface | Minimal reproducible terminal lifecycle; no strategy-generated orders |
| Recovery | Durable uncertain-outcome holds, independent broker readback and reconciliation |
| Release evidence | One actual MRML OPEN and separate full CLOSE, final flat account and reconciled journal |

The existing diagnostic BUY intent and its native evidence are not operational
approvals and cannot be promoted. No general order amendment, working-order
creation, partial close, additional cycle, pair, account, provider, GUI,
automated strategy, MPML/MSML integration, live capital, or dedicated
PostgreSQL server migration is a release prerequisite. Protective stop
behavior must be established for the selected contract; an already triggered
stop or unexpected residual is a reconciliation outcome, not permission
to manufacture a successful full CLOSE or reopen.

## 2. Named release invariants

Every implementation PR before rc1 must name the invariants it closes or
materially strengthens, its acceptance evidence, and explicit non-goals.
Avoid generic service, schema, clock or framework expansion. A necessary
security fix may be justified by the invariant it preserves.

| ID | Invariant | Required evidence at release |
| --- | --- | --- |
| R1 | Exact demo account/instrument binding | Protected account mapping, authenticated active account, fixed endpoint and EPIC; wrong-scope refusal |
| R2 | Immutable explicitly approved action | Exact canonical terms, original independent approval and unexpired principal/policy binding; separate OPEN and CLOSE authorizations |
| R3 | Reviewed risk and empirical eligibility | Explicit bounded demo contract, reviewed exact wire semantics, applicable conservative limits, provenance and uncertainty disposition |
| R4 | Durable claim before mutation | Atomic decision/consumption/claim and positively acknowledged unique attempt marker before any mutation I/O |
| R5 | At most one dispatch attempt per authorized action | Original uninterrupted worker only; no retry, redirect, substitute session or recovery resend |
| R6 | Durable uncertainty and no automatic resend | Fault-injection and restart tests; unresolved outcomes fenced; protected resolution only |
| R7 | Independent attribution/reconciliation of OPEN | Exact submission/confirmation/readback provenance and replayed resolution at successor revision |
| R8 | Separately approved full CLOSE | Same-scope protected accepted OPEN predecessor, exact current residual/deal, no other exposure; separate consumed approval |
| R9 | Independently verified final flat and reconciled state | Complete fresh positions/orders, exact close attribution, replayed journal resolution, no unresolved holds |
| R10 | Minimal reproducible terminal lifecycle | Operator instructions, release artifacts, versioned configuration and sanitized acceptance evidence |

R1–R10 are release obligations, not a claim that any invariant is already
fully established. Implementation tests, maintainer deployment acceptance
and actual lifecycle acceptance are different checkpoints.

## 2A. Finite rc1 assurance boundary (maintainer decision 2026-12-10)

R1–R10, the frozen action and empirical risk limits, normal operational
barriers, explicit independent approval and no-resend rules are unchanged.
The first release is a single-operator demo lifecycle, not general production
execution or a proof of arbitrary-input decoder equivalence. The five
packages W1–W5 in the [roadmap](../ROADMAP.md) control delivery order.
Earlier implementation sequencing is retained for provenance.

For W1, replace the open-ended F34 differential expansion requirement with
the following finite acceptance obligations. F18 remains release-blocking:
a restricted finalization caller must not establish an authoritative
successor using substituted evidence, journal rows or caller-supplied facts.

| Acceptance group | Required evidence |
| --- | --- |
| Exact source and privilege binding | Actual restricted-role calls; wrong attempt/principal/account and cross-scope substitution refused; exact immutable admission/dispatch/read/hold lineage; no legacy writer, direct backing write, role escalation or generic assessment bypass, including after reprovisioning |
| Expected and abnormal evidence | Existing connected BUY/SELL matrix retained; exact factual attribution, confirmed identity, quantity, stop, no unrelated exposure, SEK scope, risk/deviation/financial boundaries, terminal confirmation, receipt coverage and chronology; supported uncertain transport without fabricated ACK; definitive rejection, abnormal and unresolved outcomes cannot clear the hold |
| Reachable malformed or contradictory inputs | Review permitted source writers and canonical producer, including digest-valid substitutions; targeted negative cases for every authority-critical invariant and any reachable malformed-input class that could produce unsafe positive authority; typed shape, required values, numeric and timing checks; no known reachable SQL expected result when protected Python replay refuses or classifies otherwise |
| Atomic finalization and recovery | One account lock and transaction for native-backed result, exact source-linked projection/assessment, successor revision and hold event; no partial authority; exact readback on commit ambiguity, interruption and competing finalizers; no renewed mutation authority |
| Regression and deployment readiness | Existing connected, role/provisioning, migration, gate and admission regressions; comprehensive exact-head acceptance including PostgreSQL, static checks and explicit skip reasons before merge; service isolation and deployment evidence in W3/W4 |

Use the accepted native-backed architecture; do not restore caller-payload
authority or introduce parallel gates. Trust the existing protected canonical
collector and explicitly scoped administrator boundary as already documented;
the database does not prove broker authorship. Determine whether any proposed
malformed representation can be introduced through a permitted source path
and whether it changes authority. In particular, duplicate JSON object keys
and exhaustive missing/null/wrong-type permutations are not independently
mandatory rc1 gates where documented producer guarantees, restricted source
paths and tested authority predicates exclude unsafe positive outcomes.
If reachability or consequence remains material and unresolved, it is a
blocker, not a deferred item. Do not waive known unsafe results or replace
source-binding checks with trust in a caller-supplied digest.

Before connecting the predicate to authoritative finalization, record a
bounded acceptance matrix mapping existing evidence, remaining targeted tests,
and justified deferrals to these groups. Complete those tests before accepting
positive authority; do not require a separate further 65D.5A checkpoint.
65D.5B implementation and 65D.5C acceptance are the next W1 milestones.
Keep historical F34 findings visible and distinguish bounded rc1 acceptance
from exhaustive equivalence, which remains deferred. No new infrastructure
without a named invariant and demonstrated necessity. An unavailable test
environment is not passing evidence.

Abnormal, rejected or unresolved outcomes may remain held for separately
authorized manual investigation; automated resolution of every abnormal
case is not required for rc1. Such intervention cannot count as B4, authorize
another OPEN or manufacture successful reconciliation. A clean successful
synthetic OPEN/CLOSE and actual separately approved B3/B4 remain required.
This decision is not authority to deploy or contact IG.

## 3. Freshness decision

Do not pursue additional local clock measurements as a prerequisite to
identifying the IG-relative UTC bound. L2A/L2B established observed local
agreement and apparent quote-age behavior only; repeated NTP reads were
not independent measurements. See the [L2C audit](../audit/MRML_E2C_2C3C3C_AUTHENTICATED_ACQUISITION_ACCEPTANCE.md#l2c--empirical-assessment-and-remaining-authority-requirements).

For normal operational admission retain the stronger source-freshness
contract, including the missing quantitative relative clock-quality input.
Never populate it with receipt age, NTP root distance, minimum apparent
age or request latency. The existing refusal and seven blockers remain
active.

For the bounded demo experiment, adopt observation freshness as a separate
measurable property, not as evidence of source freshness. The empirical
contract may proceed only after its explicit residual source-age and broker
race risks are reviewed and accepted for the exact demo action. This design
decision permits implementation of that contract, not execution today.

The protected worker must bind each observation's request and receipt
brackets, monotonic timing, session, scope and source identity; enforce
reviewed maximum request duration, collection span, per-observation receipt
age and dispatch TTL. Preserve raw broker timestamps and apparent age
separately. Missing/malformed timestamps, inconsistent provenance, observed
regression or implausible apparent age must refuse under a reviewed rule;
a negative apparent age at request start is not by itself proof of a fault.
FX receipt age is separate from quote receipt age and does not establish FX
source age. Require current market status, acceptable spread, complete
account-wide exposure, funds and all applicable conservative risk limits.
Sequential inventories are not atomic snapshots.

Use the earliest applicable exclusive deadline, including original approval,
session/continuity bound, database validity and conservative monotonic
bounds. Recheck after lock waits, at durable attempt commit and immediately
before transport. Restart, elapsed-time ambiguity, clock regression, expired
deadline, unavailable primary, session substitution or changed relevant facts
refuse. No deadline extension or backdating.

The reviewed empirical policy audit specifies the thresholds and empirical
scope. Before enabling the connected implementation, separately publish and
approve the exact reviewed policy bytes for the configured account. If the broker cannot
support a required protection, retain the refusal rather than silently weaken
the contract. A local deadline is not a bound on broker execution price,
source freshness or session lifetime.

## 4. Empirical demo evidence authority

Distinguish two contracts:

- Normal operational authority requires verified broker semantics, full
  source freshness and approved risk policy. It remains disabled.
- Empirical demo authority is a distinct, versioned, explicitly approved
  purpose for the one bounded lifecycle. It can tolerate only named,
  pre-reviewed empirical unknowns needed to investigate that lifecycle,
  never a generic override of missing evidence or a normal operational
  decision marked successful despite failed checks.

Reuse the existing protected service, exact principal and scope binding,
canonical intent and independent issuance, immutable policy provenance,
account lock, atomic claim/consumption, durable holds, exact readback and
recovery. Do not create a parallel general-purpose execution framework,
unprotected administrative submit command, or caller-selected bypass flag.
Keep authority purpose explicit in durable provenance and enforce it at
admission, dispatch and reconciliation. Existing historical/diagnostic rows
are ineligible. Any required schema delta must close a named invariant,
preserve history and use a new reviewed migration.

| Current blocker | Treatment in the proposed empirical protocol |
| --- | --- |
| broker_session_expiry_unknown | Require same uninterrupted authenticated session, conservative reviewed lifetime/elapsed bound, preflight active account and no silent reauthentication; no claim that observed survival proves expiry |
| mini_size_increment_unsupported | Fix exact 0.10 representation; check native minimum/available constraints and reviewed REST contract; no rounding or size probing by mutation |
| mini_rest_size_acceptance_unverified | Single approved OPEN tests acceptance of that exact representation, not arbitrary increments |
| native_quote_scaling_unverified | Review candidate mapping and native units against independent sources before send; compare execution confirmation afterward; refuse ambiguous serialization |
| broker_quote_update_freshness_unverified | Use separate observation freshness contract above, retain source-age uncertainty and explicit residual-risk acceptance |
| rest_protective_stop_conversion_unverified | Review exact REST field/unit, reference side, broker limits and intended protection before send; verify actual accepted protection and level afterward; no unprotected fallback |
| sek_execution_margin_unverified | Review conservative candidate calculation, conversion provenance, funds/reserve and uncertainty limits before send; compare actual broker result afterward; no unbounded margin assumption |

These are evidence dispositions to review, not blanket exceptions. Unknown
wire semantics that prevent a bounded action, unsupported protection, missing
or conflicting identity/exposure/funds, unbounded risk or unavailable recovery
remain hard refusals even under empirical authority. Actual broker acceptance
may establish only the tested terms, not general behavior or future
guarantees. A failed experiment is a finding, not grounds for retry.

Before B3, the maintainer must separately approve the exact empirical policy
and blocker dispositions, verify an eligible full CLOSE path offline, review
the operator runbook including abnormal stop/partial/rejected/uncertain
outcomes, and explicitly authorize the exact OPEN. Approval of this design
does not authorize any credentialed requests. B4 requires its own independent
approval based on reconciled OPEN and fresh exact exposure. No pre-approved
blind CLOSE, second OPEN or automatic repair order.

## 5. Remaining implementation sequence (historical milestone mapping; see W1–W5)

| Stage | Focus | Invariants / exit gate |
| --- | --- | --- |
| 2C.4 | Protected reconciliation and full CLOSE eligibility | R6–R9: exact submission/confirmation/readback attribution, replayed accepted OPEN resolution, successor revision, exact residual position and separate CLOSE approval; reject preparatory/rejected/unattributed predecessors |
| 2C.5 | Minimal IG adapter, session continuity and dispatch safeguards | R1–R6: exact reviewed serialization, fixed demo transport, same session, atomic decision/claim and unique durable pre-send marker, single attempt, durable recovery; no credentialed mutation |
| Empirical admission integration | Connect the reviewed empirical contract to the existing protected path | R1–R10: synthetic complete lifecycle on disposable PostgreSQL; negative authority/race/expiry/uncertain-outcome tests; exact reviewed policy and operator runbook |
| B3 | One separately authorized actual demo OPEN | R1–R7: durable claim/attempt, separate acknowledgement and confirmation, protected independent readback and attribution |
| B4 | One separately approved full CLOSE | R8–R9: fresh exact deal/residual, independently reconciled close and final flat state |
| rc1 | Package and document the supported lifecycle | R10 and all preceding acceptance gates; disclose unresolved general operational limitations |

Stages are dependency gates. The 2C.4 implementation uses synthetic evidence
with both operational decision barriers active.
2C.5 and integration may share focused PRs where justified by the invariant.
Do not enable broker transport merely because offline checks pass.

For 2C.4, require protected reconciliation provenance bound to the exact
attempt and broker evidence, not gate clearance or an ordinary runtime
assessment. Reuse E1 uniqueness and account serialization. A successful
OPEN resolution at a later revision may permit a new separate CLOSE
consumption; rejection, restriction changes and legacy reservations cannot
manufacture a predecessor. Require explicit close applicability of risk
and funds rules, without treating reduce-only as permission for blind close.

Revision `0020_open_reconciliation` implements this check for disposable
PostgreSQL rehearsal. It binds a native decision and its exact verified
admission commit to a synthetic attempt, then attests a replayed gate
resolution against separately supplied confirmation and complete inventory
evidence. The full CLOSE result carries the current exposure and approval
identities and an exclusive validity deadline. It leaves CLOSE policy, risk
and funds applicability, and atomic consumption as explicit prerequisites.
[Implementation audit](../audit/MRML_E2C_2C4_PROTECTED_RECONCILIATION.md)

For 2C.5, durable attempt marker commit precedes mutation I/O. Only the
original uninterrupted worker with a positively acknowledged marker commit
can send once, within all remaining deadlines. Lost acknowledgement,
uncertain marker commit, crash after marker or ambiguous broker outcome
must stop and preserve a hold, never resend (even if no broker position is
immediately visible). Distinguish acknowledgement, confirmation and
independent attribution. No automatic retries of uncertain authority writes.

Revision `0021_dispatch_attempt` rehearses the commit and original-worker
checks with an offline OPEN and mocked transport. Candidate OPEN and CLOSE
bytes carry a digest distinct from canonical intent. CLOSE dispatch and
actual submission remain gated on reviewed wire semantics and protected
empirical admission. [2C.5 audit](../audit/MRML_E2C_2C5_ONE_SHOT_DISPATCH.md)

The maintainer-reviewed empirical policy 0.1.0 is implemented in revision
0022. It freezes the timing, wire, research risk limits and named
dispositions for the bounded demo purpose. Historical diagnostic behavior
remains in force for that evidence lane. Protected empirical policy
approval, separate exact-action issuance, and connected OPEN and CLOSE
execution remain release gates. [Policy audit](../audit/MRML_RC1_EMPIRICAL_DEMO_POLICY.md)

Before any actual mutation, review the complete synthetic OPEN/CLOSE
sequence, including concurrent claims, wrong account/deal, stale or
conflicting evidence, commit ambiguity, crash before/after transport,
expired approval, partial/stop-triggered exposure, and rejection. A known
abort is not an authorization to replace the action. Any exceptional
manual broker intervention is separately authorized outside the normal
MRML lifecycle and must be reconciled; it cannot count as MRML B4 success.

## 6. Status and non-goals of this decision

The December 8 read-only acquisition and timing acceptance remains
accepted on komplett at 0019, with one diagnostic native record, no
operational authorization, both units inactive and all seven blockers active.
No actual MRML OPEN or CLOSE has occurred. The secondary workstation and
historical database remain unchanged. Preserve all prior evidence and
private deployment artifacts. Revision 0020 adds repository code and schema for offline rehearsal. The
maintainer deployment checkpoint remains at 0019.
