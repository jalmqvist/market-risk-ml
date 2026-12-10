# 65D.4C: native-evidence-backed empirical OPEN reconciliation

Status: design proposal only; no authority-changing migration is approved by
this document. Independent design review is required before implementation.
Accepted 65D.3 baseline: `ed66988ff0f1c8ecd046907b3fcf8bb5a9efb791`.
Current PR #65 design head: `4a6ebe164ffde3100c37293c43391f3c1ea9f576`.

This proposal adopts alternative 3 from the 65D.4B audit. It strengthens R6
(durable uncertainty and no resend) and R7 (independent OPEN attribution and
reconciliation), while defining a structural input for R8. It does not enable
operational authority or implement CLOSE acquisition, admission, or dispatch.
The one-shot OPEN rule, frozen empirical policy, original deadlines and read
budget, operational barriers, and permanent no-second-OPEN rule remain
unchanged.

## 1. Decision and invariant

Separate the authority to resolve an empirical OPEN hold from the generic
broker journal's analytical and historical representation:

1. A private, append-only reconciliation result is authoritative only when it
   is created by a protected database operation that reads the exact immutable
   admission, dispatch, recovery-hold, and retained native reconciliation
   evidence for one attempt.
2. PostgreSQL independently checks the small, versioned set of facts required
   to establish an expected empirical OPEN. Caller-provided journal IDs,
   assessment status, attribution, blockers, timestamps, digests, or transition
   identities are not accepted as authority inputs.
3. If the existing gate requires provider-neutral observation and assessment
   rows, the protected operation creates those rows itself as projections of
   the checked native source. Private lineage binds each projection to its
   exact source read and canonical digest. The projection is not a second
   authority path.
4. The empirical gate recovery path accepts a resolved empirical claim only
   when the immutable native-backed result, its exact successor transition,
   and the original hold-resolution event agree. Normal and historical
   non-empirical gate replay remain unchanged.

The database establishes lineage and the named reconciliation predicates; it
does not prove that a broker authored the retained bytes. Broker authenticity
and correct native response collection remain within the existing protected
native acquisition trust model.

## 2. Current contracts and required extensions

| Contract | Disposition |
| --- | --- |
| Immutable empirical approval, exact admission decision, claim, dispatch marker, transport outcome and original hold | Unchanged. The source must retain their exact scope, principal, intent, decision, claim, attempt, hold, original transaction and evidence digest bindings. |
| Native reconciliation read reservation, rolling budget, canonical observations, receipt chronology and original exclusive deadline | Preserve their current bounds and append-only history. Extend the writer identity boundary so `mrml_admission_service` cannot add/substitute retained reconciliation reads by direct SQL after collection. |
| `broker_gate_transitions` as the single account gate and monotonically increasing revision | Unchanged. The protected operation takes the existing account lock, derives the next revision from protected state and writes the one transition. No parallel gate or recovery ledger is introduced. |
| Gate transition assessment and positions/orders foreign keys | Preserve. Create a database-owned bridge assessment and source-bound projection rows to satisfy the existing FKs. Those IDs and markers identify replay material only; the private native result supplies empirical authority. |
| Provider-neutral assessment evaluation and historical replay | Preserve for diagnostics and deterministic restart checks. For an empirical claim, gate recovery must select the projection linked by private lineage and verify the corresponding native result; an unrelated or later generic assessment cannot replace it. A Python replay remains a software consistency check, not a database-enforced evaluator. |
| Private reconciliation result and hold resolution | Extend with exact native source-read references, source digests, projection codec version, verified outcome, and transition identity. Result, projection, transition, and committed hold event are one database transaction. |
| Structural CLOSE predecessor | Consume only a successfully native-backed `expected` OPEN result plus its exact gate transition. PR #66 must independently acquire fresh current exposure and consume separate CLOSE approval; it must not treat a synthetic acknowledgement or stale OPEN inventory as CLOSE evidence. |

The existing gate recovery currently chooses the latest generic assessment for
a claim and requires every transaction observation for that intent to appear
in the assessment input set. An unrelated later assessment or observation can
therefore affect replay. The empirical extension must enforce source lineage
for all transaction observations and assessments attached to an empirical
intent, and gate recovery must fail closed if the exact source-linked projection
is missing, altered, ambiguous, or inconsistent. Ordinary runtime and issuer
journal behavior for non-empirical intents is unchanged.

## 3. Trusted boundary and caller-supplied values

### Reconciliation API

The proposed final API accepts only:

| Input | Independent database verification |
| --- | --- |
| Attempt UUID | Join to exactly one immutable empirical decision, dispatch attempt, marker, original committed transaction, recovery hold, evidence record and scope. Require the exact attempt to remain unresolved, its original hold to be pending, and no existing conflicting successor/result. |
| Principal UUID | Match the immutable principal and authorization captured for this exact admission/dispatch. Do not treat caller identity or a current operator label as a replacement for issuance provenance. |
| Account identifier | Resolve to the existing protected IG demo scope and account row; require the service-to-scope binding and the scope to equal every joined source record. No account creation is part of reconciliation. |
| Database session role | Require the designated restricted reconciliation service identity; check the account lock and primary-database/recovery transaction requirements. The function owner is the existing no-login admission owner. |

The API does **not** accept source SHA, source documents, physical receipt IDs,
attribution JSON, assessment IDs or results, generic observation IDs,
transition ID/revision, blocker arrays, client timestamps, hold IDs, or a
transport outcome. It derives these from protected rows and the database clock.
The SQL operation uses a fixed supported projection version and obtains any
new surrogate row identities internally. The immutable transport outcome
remains separate from the factual reconciliation outcome.

### Native evidence collector boundary

The existing native acquisition protocol retains canonical evidence, digests,
physical request/receipt IDs, scope/session/reference identity, chronology,
read credits and deadlines. These guarantees are preserved; their checksums
prove consistency of stored bytes, not broker authorship.

The current reconciliation observation APIs accept caller-supplied canonical
documents under `mrml_admission_service`. PostgreSQL cannot distinguish the
trusted acquisition process from a direct SQL client using the same login.
Consequently, a service-role adversary could try to create new native
reconciliation observations before calling the result API. To make the stated
direct-SQL threat meaningful without a cryptographic attestor, implementation
must split the existing boundary: a narrowly scoped native reconciliation
collector identity may reserve and persist native read evidence under the
existing collector protocol, but cannot create results, transitions, or clear
holds; `mrml_admission_service` may invoke reconciliation but cannot reserve
or persist new native read evidence. The collector identity is trusted exactly
as the existing native acquisition process is trusted; a holder of that
collector credential remains inside the trusted computing boundary. Do not
claim the database proves broker authenticity or protects against compromise
of the collector itself.

Before any migration is proposed, verify that the deployment architecture can
hold these credentials separately and that the collector credential cannot be
used by the reconciliation service. If it cannot, the proposal does not yet
meet the literal direct-SQL adversary and must return to design review rather
than weakening the threat statement.

### Admission and dispatch source predicates

The protected operation re-joins, rather than trusts a caller summary of:

- immutable approved account, instrument, side, quantity, policy digest,
  purpose, authorization, intent fingerprint and original validity window;
- one original admission decision and claim, one dispatch attempt and marker,
  the original committed transaction ID, and the same exact recovery hold;
- stored dispatch outcome and its recorded time, without converting an
  uncertain transport into an acknowledgement;
- retained read reservations and immutable canonical observation rows,
  including exact IDs, per-read kind, session/reference/attempt, chronology,
  original reconciliation deadline and read-budget accounting.

All joins are scope-qualified. The API derives the source digests by reading
the stored canonical rows and recomputing the established digest function over
those bytes. The caller cannot select a different observation by supplying a
generic journal identity.

## 4. Minimal independently enforced predicates

The database predicate version is intentionally narrower than a duplicate of
the quantitative Python eligibility evaluator. It answers only whether the
retained evidence supports this exact expected OPEN successor:

- The original evidence is the frozen connected-synthetic empirical purpose,
  the exact approved demo account and EUR/USD Mini instrument, with exact
  0.10 quantity and the original authorized side. The admission decision,
  dispatch attempt, claim, hold, session/reference and evidence digest all
  agree.
- Transport outcome is either acknowledged or one of the explicitly approved
  uncertain outcomes. An acknowledgement projection is derived only from a
  retained positive acknowledgement. No acknowledgement is synthesized.
- There is exactly one retained, complete confirmation observation and one
  retained, complete account-wide inventory observation with the required
  physical receipts and chronology. They fall within the original exclusive
  reconciliation deadline and existing read budget. Reconciliation does not
  add read credits, extend deadlines, renew dispatch authority or repeat the
  mutation.
- For `expected`, the confirmation is accepted, names the exact original
  reference and one opened deal, and agrees on deal ID, instrument, direction
  and 0.10 quantity. Complete positions contain exactly that one deal and
  agree on those terms and the reviewed ordinary non-guaranteed protection.
  Complete working orders are empty. Receipt order, source scope, session and
  broker reference are consistent. Missing, duplicate, malformed, stale,
  partial, unrelated or conflicting facts fail closed.
- The protected gate state has exactly the original outstanding empirical
  claim, the original revision, no additional unresolved hold or operational
  restriction, and no existing incompatible transition/result. The source
  observations do not clear unrelated account restrictions.
- The database derives the transition revision, predecessor revision,
  transition identity, assessment/projection identities and recorded time.
  It does not use caller-supplied before/after blockers or assessment markers
  as proof.

For `abnormal`, preserve the facts actually supported by confirmation and
inventory, including unexpected quantity, partial exposure or incorrect
protection. Record the private outcome and source lineage, but do not create an
`OPENING_RESOLVED` accepted predecessor, clear the hold, or make it CLOSE
eligible. For definitive `rejected`, require the exact supported rejection
classification and complete, flat positions/orders with no contradictory
activity; retain the durable hold until a separately reviewed safe resolution
exists. Uncertain or insufficient evidence remains unresolved and held.

The gate assessment bridge for an expected result is written only after these
database predicates pass. It carries the current required FKs and a deterministic
input manifest derived by the function. Python gate replay checks that bridge
against the existing evaluator on restart and fails closed on disagreement.
That replay is not represented as SQL-enforced factual authority: the private
result and its native lineage are the authorization predicate.

## 5. Journal lineage, generic writes, and gate replay

Use a private append-only projection-lineage relation keyed by attempt and
projection role. It binds the exact native read ID and digest to each generated
provider-neutral observation ID, canonical payload digest, schema/projection
version and generated assessment/input manifest. Only the no-login owner
function can insert lineage. A trigger on empirical transaction observations,
assessment rows and assessment-input rows requires matching unused lineage
created in the same transaction. The function inserts lineage and projection
rows atomically; the service cannot fabricate or replay the lineage token.

Revoke direct `INSERT` on `execution_accounts`, `broker_observations`,
`broker_assessments` and `broker_assessment_inputs` from
`mrml_admission_service`. Existing runtime and issuer writer grants remain
unchanged for ordinary journal operation, but a database guard rejects their
attempt to add transaction or assessment evidence for an empirical intent
unless it is the exact protected source projection. Generic non-empirical
observations and assessments remain historical records and cannot be adopted
as an empirical predecessor.

Account-wide position/order collections from normal journal writers remain
useful as current exposure observations and may add blockers. They cannot
establish or alter the private result. The expected empirical result uses only
the source-linked inventory from its immutable native reconciliation snapshot.
PR #66 must obtain a distinct fresh acquisition for CLOSE and bind that
readback to the exact native-backed OPEN predecessor.

Gate recovery keeps one account gate and the existing transition/assessment
foreign keys. For an empirical claim it must:

1. locate the unique private result and native source lineage for the claim;
2. require the transition to match that result's exact scope, claim, intent,
   successor revision, reason, and source-linked bridge assessment;
3. replay only the source-linked projection, reject any unbound extra empirical
   transaction/assessment that could supersede it, and verify that the stored
   assessment replays without conflict;
4. require the matching committed hold event before treating the claim as
   resolved.

For a normal claim, existing generic journal recovery and gate semantics remain
unchanged. Historical empirical evidence without the new exact lineage is not
retroactively promoted; it remains governed by its recorded history and
existing fail-closed behavior.

## 6. Atomicity, restart and commit uncertainty

The final protected operation is one READ COMMITTED transaction under the
existing scoped account lock. It re-reads the exact source after acquiring the
lock, checks that the gate revision and hold are still eligible, then writes
the private result, source lineage, compatibility projections and bridge
assessment, gate transition, and original hold-resolution event atomically.
Any exception aborts the whole write set. No source facts or dispatch state
are modified.

Competing reconcilers serialize on the same account lock. The winner commits
one result and one successor. A later worker re-reads the immutable result,
transition, source links and hold event and returns the same outcome only if
every identity and digest matches; it cannot replace or append another
successor.

After an uncertain commit acknowledgement, the process opens a fresh
transaction and performs exact protected readback by attempt, principal and
account. It returns success only if the single private result, transition,
source digests and committed hold event all match the intended source and
outcome. If no complete matching write set exists, it refuses and leaves the
hold pending. It never retries a broker mutation or extends source deadlines.

For interruption recovery, committed source reads remain immutable. The
single result transaction either commits all derived state or none. If a
future implementation must split this transaction for size or operational
reasons, it must first design an explicit durable intermediate state that
cannot clear the hold or authorize a successor; it is not part of this proposal.

## 7. Structural CLOSE predecessor for PR #66

The private expected OPEN result plus its exact `OPENING_RESOLVED` gate
transition is the only empirical structural predecessor. Abnormal, rejected,
unresolved, or legacy journal-only records cannot qualify. The predecessor
exposes the exact deal, 0.10 residual, direction, expected protection,
admission/claim/attempt identities, gate revision and separately captured
source evidence references.

PR #66 remains responsible for a separate, current CLOSE acquisition and
approval. It must recheck the full unchanged residual and opposite direction,
ordinary protection, no unrelated positions/orders, current scope/session,
freshness, existing risk/funds applicability, and separate approval under the
existing account lock. A lost OPEN acknowledgement is not converted into a
fabricated ACK for CLOSE correlation. No CLOSE evidence is manufactured here.

## 8. Migration, privileges, and acceptance tests

Do not edit migrations `0029`–`0032` or deploy anything for this design
checkpoint. After review, implementation requires a new migration (proposed
revision `0033_empirical_native_successor`) that:

- adds immutable source references and projection lineage without rewriting
  historical records;
- creates one narrow no-payload finalization function and the exact trigger
  guards for empirical rows;
- removes direct service INSERT privileges on the four listed public
  relations, removes now-unneeded account creation from reconciliation, and
  provisions the separate native collector identity with only reservation and
  source-recording APIs;
- extends exact ownership inventories, nested SECURITY DEFINER/trigger
  dependencies, RLS policy verification, and idempotent provisioning;
- updates empirical gate recovery to require the private result while leaving
  normal/historical journal behavior intact.

Required PostgreSQL adversarial regressions, executed as the actual
`mrml_admission_service`, must cover:

| Attack or outcome | Required database assertion |
| --- | --- |
| Direct INSERT into account and all three broker journal relations | Permission denied; existing valid IDs do not change the result. |
| Caller attempts to pass a fabricated observation, assessment, manifest, attribution, blocker set, timestamp, revision or transition ID to finalization | No such parameters exist; call is rejected or cannot influence derived fields. |
| Existing valid journal IDs with altered payload, digest, confirmation or positions/orders facts | No empirical lineage; no result, transition or hold resolution. |
| Missing, substituted, duplicated, extra, or cross-account native source read | Exact source join/predicate refuses; hold and successor history unchanged. |
| Existing valid assessment ID with substituted inputs/result or a later ordinary assessment | Cannot supersede source-linked bridge; gate remains fail-closed. |
| Runtime/issuer journal write against the empirical intent | Guard denies unbound transaction/assessment evidence; normal non-empirical journal writes still succeed. |
| A genuine pending expected attempt with genuine retained source | Exactly one expected result, one successor, one committed original hold event; no second OPEN mutation. |
| Genuine uncertain transport with accepted confirmation/inventory | Same expected result without an acknowledgement row; transport and reconciliation outcomes remain distinct. |
| Partial/wrong-size/wrong-protection/unrelated exposure | Factual abnormal result only, hold pending, no expected CLOSE predecessor. |
| Definitive rejection plus complete flat inventory | Rejection recorded, hold pending, no successor/CLOSE predecessor unless a future reviewed policy explicitly adds one. |
| Interruption before and after the atomic result commit; competing workers | Zero partial result on rollback; one result/transition on commit; deterministic exact readback on restart. |
| Commit acknowledgement lost after database commit | Fresh protected readback verifies all exact rows and returns once; no write retry. |
| Historical migration/provisioning at 0030, 0031, 0032 and head | F29 revision-specific function owners, trigger dependencies, direct-write denials and repeated provisioning verified. |
| Downgrade after protected history exists | Refused without deleting source, result, transition, hold, or lineage evidence. |

Also run the full privilege-dependency matrix, including function owners,
nested SECURITY DEFINER calls, trigger execution, column/table ACLs, RLS
cross-account isolation, no broad service UPDATE, and exact owner inventories.
The existing PR #65 F29 regression is implemented but has not been executed in
this environment; see the [integration audit](../audit/MRML_E2C_EMPIRICAL_OPEN_INTEGRATION.md).

## 9. Implementation sequence after independent review

1. Review and approve the trust split between native collector and
   reconciliation service, including credential custody and exact source
   writer capabilities. If that split cannot be provided, stop: the database
   cannot distinguish a direct SQL client from the application using the same
   `session_user`.
2. Specify JSON paths, canonical source versions, exact predicate truth table,
   source projection map, private lineage schema, gate-recovery behavior and
   compatibility semantics with independent reviewers.
3. Add the new migration and least-privilege provisioning; preserve all
   historical migration behavior and F29 checks.
4. Implement the native-backed finalizer, one-transaction projection/result/
   transition/hold write, and exact readback. Do not change the evaluator's
   authority semantics or add CLOSE execution.
5. Add the negative matrix before connecting the positive acknowledged and
   uncertain cases. Verify runtime/issuer paths cannot supply empirical
   predecessors.
6. Run disposable PostgreSQL 16 upgrade/provision/reprovision/downgrade,
   connected synthetic lifecycle, existing gate regressions, privilege matrix,
   and full suite. Record implementation verification, maintainer deployment
   acceptance and operational acceptance as separate checkpoints.

## 10. Comparison with alternative 1

Alternative 1 would let a protected database function write source-bound
provider-neutral observations and an assessment, then keep the generic
assessment as the transition's effective authority. It is less disruptive to
the current gate reader, but requires the database to own every accepted
projection and to enforce assessment/result predicates sufficiently to prevent
caller-supplied fields from authorizing it. Otherwise it only relocates the
F18 bypass inside a `SECURITY DEFINER` wrapper. It also leaves the generic
journal conceptually coupled to empirical authority.

Alternative 3 requires the same source-bound projection for existing
assessment FKs and adds empirical-specific authority checks in gate recovery.
That is a bounded extension to the existing single gate and recovery model,
not a second execution framework. It is preferred because the private result
is explicitly authoritative and normal generic journal semantics remain
intact. The collector/reconciliation identity split and empirical recovery
branch are the material costs. If reviewers find those costs disproportionate,
alternative 1 is acceptable only if it includes the same no-payload,
source-derived database writer, privilege removal, and direct-SQL adversarial
proof; a generic assessment marker alone is not an acceptable fallback.
