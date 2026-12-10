# 65D.4C: native-evidence-backed empirical OPEN reconciliation

Status: architecture accepted; 65D.5A implementation is authorized for the
bounded native-source foundation and non-authorizing predicate. The atomic
result, gate projection, successor replay and hold-resolution boundary remain
unimplemented and unauthorized. Deployment and operational authority remain
separately reviewed.
**2026-12-10 maintainer scope decision:** The five-package rc1 roadmap and
[finite assurance boundary](MRML_RC1_DEMO_LIFECYCLE_CONTRACT.md#2a-finite-rc1-assurance-boundary-maintainer-decision-2026-12-10)
now govern W1. Proceed to 65D.5B implementation with a bounded F34 acceptance
matrix and 65D.5C verification, rather than another standalone predicate
expansion. Existing source/authority separation, F18 closure, atomic
lineage/gate/hold requirements, and no-resend constraints are unchanged.
Exhaustive representation equivalence is deferred where justified by the
documented threat model; no known reachable unsafe positive result is
acceptable. The predicate remains non-authorizing until the bounded tests
and independent integration acceptance establish the replacement finalizer.
No deployment or broker authority is granted by this decision.

Accepted 65D.3 baseline: `ed66988ff0f1c8ecd046907b3fcf8bb5a9efb791`.
65D.4C refinement starts from `7729b2490603a758c3401baaf17803ff591053d2`.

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
| Native reconciliation read reservation, rolling budget, canonical observations, receipt chronology and original exclusive deadline | Preserve their current bounds and append-only history. Keep collection and source persistence with the trusted `mrml_admission_service`; the separate `mrml_reconciliation_service` cannot reserve, write, update or delete source reads. |
| `broker_gate_transitions` as the single account gate and monotonically increasing revision | Unchanged. The protected operation takes the existing account lock, derives the next revision from protected state and writes the one transition. No parallel gate or recovery ledger is introduced. |
| Gate transition assessment and positions/orders foreign keys | Preserve. Create a database-owned bridge assessment and source-bound projection rows to satisfy the existing FKs. Those IDs and markers identify replay material only; the private native result supplies empirical authority. |
| Provider-neutral assessment evaluation and historical replay | Preserve for diagnostics and deterministic restart checks. For an empirical claim, gate recovery must select the projection linked by private lineage and verify the corresponding native result; an unrelated or later generic assessment cannot replace it. A Python replay remains a software consistency check, not a database-enforced evaluator. |
| Private reconciliation result and hold resolution | Extend with exact native source-read references, source digests, projection codec version, verified outcome, and transition identity. Result, projection, transition, and committed hold event are one database transaction. |
| Structural CLOSE predecessor | Consume only a successfully native-backed `expected` OPEN result plus its exact gate transition. A separately authorized CLOSE workstream must independently acquire fresh current exposure and consume separate CLOSE approval; it must not treat a synthetic acknowledgement or stale OPEN inventory as CLOSE evidence. |

The existing gate recovery currently chooses the latest generic assessment for
a claim and requires every transaction observation for that intent to appear
in the assessment input set. An unrelated later assessment or observation can
therefore affect replay. The empirical extension must enforce source lineage
for all transaction observations and assessments attached to an empirical
intent, and gate recovery must fail closed if the exact source-linked projection
is missing, altered, ambiguous, or inconsistent. Ordinary runtime and issuer
journal behavior for non-empirical intents is unchanged.

## 3. Trusted boundary, deployment and caller-supplied values

### Credential and process arrangement (F30)

The existing deployment is a useful isolation pattern, but not yet a
reconciliation deployment. `mrml-admission.service` runs as the dedicated
`mrml-admission` OS user and the root-owned `mrml-admission.socket` exposes
only `health` and diagnostic `acquire` operations. Its root-owned
`/etc/mrml/admission/credentials.json` currently contains both the
`mrml_admission_service` database password and IG key/username/password. The
service uses Linux `SO_PEERCRED` to map an allowlisted client UID to a
configured principal. The empirical OPEN capture/dispatch classes are
available in the package but are not exposed by that diagnostic socket.
Therefore this proposal requires a separately reviewed reconciliation unit
and does not imply any current deployed listener or deployment change.

Use the following minimal split after implementation and separate deployment
acceptance:

| Component | OS identity and credential custody | Database identity / capability |
| --- | --- | --- |
| Protected acquisition/admission/one-shot dispatch process | Keep dedicated `mrml-admission` OS user and reviewed service installation. Its root-owned mode-0640 credential file retains the existing IG demo credentials and `mrml_admission_service` DB password. The codebase has protected acquisition, empirical admission and dispatch interfaces, but the current systemd socket exposes only diagnostic `health`/`acquire`; production empirical wiring is future implementation/deployment work. | `mrml_admission_service` is the only login identity for this process. It may use only existing admission/dispatch APIs plus narrowly scoped native reconciliation reservation and source-write APIs. It cannot call the reconciliation finalizer. |
| New reconciliation finalizer process | Dedicated non-login-shell OS user `mrml-reconciliation`, own root-owned installation and config, `/var/lib/mrml-reconciliation` mode 0700, and `/etc/mrml/reconciliation/credentials.json` mode 0640 containing only the `mrml_reconciliation_service` DB password. No IG key, username, password, broker client, dispatch continuation, or mutation library is loaded. It connects only to the reviewed PostgreSQL endpoint and a local Unix socket. | Separate `LOGIN` role `mrml_reconciliation_service`, without membership in or grant options over any other role. It can execute only the no-payload finalizer and exact protected readback APIs. |
| Local operator/client | Existing individually allowlisted operator UID mapped by trusted service configuration to an immutable principal UUID. The reconciliation socket authenticates with `SO_PEERCRED`; its request contains only protocol version and attempt UUID. The service derives principal from peer UID and account from its fixed scope configuration, never from caller JSON. | No database credential. It cannot choose a principal, account, evidence source, classification, or gate fields. |

Install a separate root-owned unit/socket (for example
`mrml-reconciliation.service` and
`/run/mrml-reconciliation/reconciliation.sock`) with a dedicated
`mrml-reconciliation` OS user/group and `mrml-reconciliation-client` group.
The socket should be root-owned, mode 0660, and accessible only to approved
operator UIDs; the service checks socket activation metadata and peer
credentials as the existing service does. The admission service user and its
group must not be members of the reconciliation-client group; the
reconciliation user must not be an allowlisted operator. The installer must
refuse a deployment where operator and service identities are not distinct
enough to uphold those checks. `SO_PEERCRED` proves the local connecting UID,
not the human at a shared UID; operators must not share UIDs. The finalizer
database role independently binds attempt, principal and configured account
to the immutable admission and dispatch records, so socket identity is not a
replacement for database source checks.

The database role itself is activated as `LOGIN` only during reviewed
deployment, using a distinct restricted HBA entry for
`mrml_admission_service` and `mrml_reconciliation_service`, each scoped to the
exact database and actual local source address. Provisioning must reject superuser,
createdb, createrole, replication, bypassrls, unexpected object ownership,
role memberships, grant options and connections from unapproved HBA paths.
Do not grant either service `SET ROLE` to the other service, `mrml_admission_owner`,
`mrml_issuer`, or `mrml_runtime`. The no-login `mrml_admission_owner` owns the
fixed SECURITY DEFINER APIs; the reconciliation login is a caller, not an
owner. Exact nested function and trigger privileges are part of the migration
inventory and tests.

This separation distinguishes credential theft from process compromise:

- Theft of only the reconciliation DB password allows calling the narrow
  source-derived finalizer/readback API, but does not permit forging or
  changing its source, admission, decision, dispatch, marker or transport
  outcome, and cannot access broker credentials or send broker mutations.
  The intended finalization authority still means a holder may finalize an
  already-valid retained attempt; the database predicates and one-shot gate
  remain the safety boundary.
- Theft of only the admission DB password does not grant the finalizer API.
  It does grant the admission identity's explicitly inventoried native
  collection/source-write capabilities; therefore this credential is inside
  the trusted collector boundary and its source-write paths must be tested
  and constrained to the existing collector protocol. No claim is made that
  PostgreSQL proves broker authorship or protects against a compromised
  collector credential.
- Compromise of the admission process is broader than theft of its DB
  password: that process holds both the DB and IG credentials and includes
  acquisition and one-shot dispatch code. A compromised process can misuse
  the trust vested in the collector and existing dispatch boundary. Separate
  files do not protect secrets from a process that can read both.
- Compromise of the reconciliation process exposes its DB credential and
  finalization capability, but still supplies no broker credential or
  mutation capability and cannot change source facts. Root, the PostgreSQL
  owner/administrator, and compromise of the trusted collector remain
  explicitly inside the trusted computing boundary.

The OS/service/socket/credential/HBA arrangement is feasible using the
repository's existing deployment pattern, but separate packaging and import
isolation must be demonstrated. The reconciler must use a minimal entry point
and dependency set that does not import `IGClient`, empirical dispatch or
mutation modules; it performs only local socket I/O and PostgreSQL calls.
Deployment acceptance must include an import-surface test and verify the
reconciler's configured database endpoint is the only network destination.
This split is not implemented or deployment-verified. A process holding both
service credentials would defeat the credential-only separation; the units,
OS users, file groups, Unix socket groups, database logins and operator UIDs
must therefore be independently verified at deployment acceptance.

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
transport outcome. The socket request accepts only the attempt UUID. The
service derives principal from authenticated peer UID and account from its
fixed installation scope; it passes only those three values to the restricted
database function. The function independently joins them to immutable stored
rows and derives all evidence references and digests, outcome, projections,
transition revision/identity and database times. The immutable transport
outcome remains separate from the factual reconciliation outcome.

### Native evidence collector boundary

The existing native acquisition protocol retains canonical evidence, digests,
physical request/receipt IDs, scope/session/reference identity, chronology,
read credits and deadlines. These guarantees are preserved; their checksums
prove consistency of stored bytes, not broker authorship.

The existing acquisition/admission service remains the native collector and
continues to reserve/persist its reads under `mrml_admission_service`. The new
`mrml_reconciliation_service` is a distinct, finalizer-only login and cannot
reserve or persist native reads. PostgreSQL therefore refuses a fabricated
read submitted by a direct client using the reconciliation credential. The
admission login remains within the trusted native collector boundary; an
attacker holding that credential or controlling that process may forge what
the collector is authorized to persist. This is a stated residual, not a
property that deterministic IDs, digests, Python replay, or SECURITY DEFINER
wrappers remove.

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

## 4. Exact source fields and minimal enforced predicates (F31)

The finalizer's versioned SQL predicate must not create an expected successor
for evidence that the frozen `attribute_open()` classifier calls abnormal or
unresolved. It must not rely on a post-commit Python replay to discover a
failure. Its inputs are the exact immutable admission/dispatch rows plus the retained
confirmation and account-wide inventory documents, not caller summaries.
Require their original evidence digests, exact observation/reservation IDs,
source and response versions, request/receipt IDs, scope, session, chronological
brackets, and complete coverage. Preserve the existing exclusive 20-second
confirmation window, at most five GETs spaced at least two seconds apart,
strictly under two seconds per request, and rolling 20-read/60-second budget.
Do not grant extra reads or extend any deadline.
Zero or more retained not-found confirmation polls may precede exactly one
terminal accepted/rejected confirmation; no confirmation poll may follow that
terminal response, and inventory is not read before it.

### Predicate/source mapping

| Predicate | Exact immutable source fields and required condition |
| --- | --- |
| Admission binding | Original protected empirical decision/evidence/action: purpose/profile/policy digest, scope and IG demo account, authorization, intent/fingerprint, wire digest, original validity interval, approved side, fixed `CS.D.EURUSD.CEEM.IP` EPIC, quantity `0.10`, USD order currency, MARKET/FILL_OR_KILL, ordinary non-guaranteed stop request, allocated broker reference, exact decision/claim/attempt/marker/hold and original committed transaction. No later authority or account substitution. |
| Original execution reference | Derive the admitted `MiniCandidateEconomics.native_reference` from the exact retained pre-dispatch native quote used by the frozen evaluator (BUY ask, SELL bid) and bind it to the original action/evidence digest. It is an input to deviation only; do not ask the caller for it or recompute unrelated admission risk. If the original source cannot be decoded/replayed, classify as unresolved and retain the hold. If a valid replay yields no `opening.economics.native_reference`, the current `attribute_open()` semantics make deviation unavailable and classify the attributable booking as abnormal. |
| Transport | Read the immutable `empirical_dispatch_outcomes` row for this attempt. `acknowledged` requires its exact positive acknowledgement and matching reference projection. The existing uncertain outcomes `timeout`, `lost_response`, `malformed`, `reference_mismatch`, and `unknown` can proceed to independent confirmation without synthesizing an acknowledgement. `refused`, missing/duplicate outcome or inconsistent stored acknowledgement does not authorize an expected successor. Transport state never substitutes for the factual confirmation/inventory predicates. |
| Confirmation identity | Native confirmation: `deal_reference == allocated reference`; `deal_status == ACCEPTED`; `status == OPEN`; nonempty `deal_id`; exactly one `affected_deals` entry `(deal_id, OPENED)`; `epic == approved EPIC`; `direction == approved side`. A missing, duplicate, malformed, mismatched, or structurally incomplete confirmation is unresolved. |
| Confirmation/booked execution agreement | Confirmation `size` equals the exact position `size`, and confirmation `level` equals the position `open_level`; both levels are finite and positive. Confirmation `stop_level` equals the position's available booked `stop_level`. Confirmation has no `limit_level`. Quantity/execution-level disagreement is factual abnormal attribution under `attribute_open()`, not expected. |
| Exact affected deal and independent inventory | Exactly one account-wide position has `deal_id == confirmation.deal_id`; its `deal_reference` equals the original allocated reference, EPIC and direction match the approval, status is absent or `OPEN`, `open_level` is finite/positive and size positive. The accepted expected case requires this sole position's size exactly `0.10` and the complete working-order list empty. Missing/duplicate deal identity, wrong scope/reference/instrument/direction or incomplete inventory is unresolved; extra positions/orders or non-0.10 size is abnormal when identity is otherwise attributable. |
| Ordinary exact protection | Position `booked_terms.stop_level` is `available` and equals confirmation stop. For BUY require `open_level - stop_level == 100`; for SELL require `stop_level - open_level == 100` (equivalently `sign * (open_level - stop_level) == 100`, BUY sign +1, SELL sign −1). `controlled_risk` must be available and exactly `false` (ordinary, non-guaranteed). Booked `limit_level` must be `missing`, confirmation limit absent, and both `trailing_step` and `trailing_stop_distance` must be `missing`. Once target deal structure is attributable, absent booked terms or any missing/unexpected/mismatched protection field is the classifier's `unexpected_protection` abnormal finding. Malformed source documents that cannot be decoded remain unresolved before classification. |
| Execution deviation | Compare booked `open_level` to the original native reference above using `sign * (open_level - native_reference)`. Expected requires the absolute value at or below the reviewed `50` native-point threshold; exactly 50 passes, greater than 50 is abnormal. Missing original reference is not expected (the current Python classifier reports `execution_deviation`/abnormal once the deal itself is attributable); malformed source identity remains unresolved. Preserve actual signed deviation in the result. |
| Account identity and currency | Before `attribute_open()`, the protected `_replay_attribution()` pipeline requires account scope and account ID to match the immutable action, `account.active is true`, `account.account_type == CFD`, `account.status == ENABLED`, and both `account_scope.currency` and `account.currency` to equal `SEK`. Failure of either currency or any of these source/scope checks is unresolved/refused and held, with no terminal attribution or successor. This upstream guard is stricter than standalone `attribute_open()` and is authoritative for protected reconciliation. |
| SEK financial consistency | Read `balance`, `profit_loss`, `deposit`, and `available` from the retained native account balance. Each must be present and finite; `deposit >= 0`; `abs(available - (balance + profit_loss - deposit)) <= SEK 0.01`. Missing/nonfinite values or a failed arithmetic/currency check follow `attribute_open()` as abnormal account-financial evidence after source/account identity is otherwise established. |
| Actual margin | Reported account margin is `deposit` only for isolated inventory (exactly one position and no working orders). It must exist, be nonnegative, account currency SEK, and be `<= SEK 500` (inclusive). Failure is abnormal. Preserve candidate/stressed-margin and their differences as audit fields when available, but they are not substitutes for actual reported margin. Do not recalculate admission stressed margin, nominal/stressed loss, opening spread, or reserve as reconciliation predicates. |
| Final attribution | For a structurally attributable accepted booking, no findings from quantity, confirmation-size/execution agreement, protection, isolation, deviation, account consistency, or actual-margin checks means `expected`; one or more means `abnormal`. Preserve every actual finding and measured value. |
| Definitive rejection | A matching original reference and supported `REJECTED` confirmation with reason exactly one of `MARKET_CLOSED`, `MARKET_OFFLINE`, or `INSTRUMENT_NOT_FOUND`, with complete account-wide zero positions, zero working orders and no affected deals, is `rejected`. Otherwise rejection is unresolved or conflicting, with the original hold pending. A rejected outcome never clears the hold or creates a CLOSE predecessor. |

The SQL implementation must reproduce the complete protected pipeline, not
only the standalone classifier. Its structural-versus-factual distinction
within `attribute_open()` is: missing/mismatched reference, confirmation identity,
affected-deal identity, or target-position identity is unresolved; an
attributable accepted deal with quantity, protection, isolation, deviation,
account-currency/financial-consistency or margin findings is abnormal.
Pre-classifier scope-integrity guards in `_replay_attribution()` (including
account scope/currency, active, account type and status) are separately
versioned unresolved guards. Transport admissibility is also a separate
authority precondition, not an `attribute_open()` classification rule:
uncertain non-refused transport can be reconciled only from independent
confirmation and inventory, while `refused` cannot yield an expected result.
Exact session/receipt, chronology, completeness, digest, source-version and
gate-history checks are additional database prerequisites; their failure is
unresolved and held. Explicit F34 differential cases distinguish (a) a
non-SEK `account_scope.currency` or `account.currency`, which the protected
pipeline refuses as unresolved before classification, from (b) a valid SEK
scope/account identity with financial balance arithmetic inconsistent or
reported margin above the limit, which is an attributable abnormal classifier
result. Do not change `attribute_open()` to collapse these outcomes. On any non-expected outcome, no accepted
`OPENING_RESOLVED` transition or hold-resolution event may be created.

For `expected`, the gate precondition is exactly the original outstanding
empirical claim and pending hold, with no incompatible transition/result or
unrelated unresolved restriction. Derive the next revision, assessment and
projection identities, blocker sets and timestamps from locked protected
state. The bridge assessment must satisfy the current required assessment and
positions/orders foreign keys, but neither an assessment marker nor a Python
replay is authority. The private source-backed result and exact lineage are.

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
Any future CLOSE authority must obtain a distinct, fresh, protected acquisition
and bind that readback to the exact native-backed OPEN predecessor.

### Authority/privilege matrix (F32)

The migration must inventory effective table, column, sequence, routine,
trigger, schema, ownership, RLS and role-membership privileges, not merely
direct SQL grants. A SECURITY DEFINER call graph is a capability: every nested
function, trigger function, dynamic-SQL target, owner and required table grant
must be enumerated. Public execution and unintended function-owner or
`SET ROLE` paths are denied.

| Principal/path | Permitted source or authority operations | Explicitly forbidden |
| --- | --- | --- |
| `mrml_admission_service` login, used only by the admission/collector process | Existing scoped acquisition, admission, decision, claim, one-shot dispatch, immutable marker/transport-outcome APIs; native reconciliation read reservation and canonical source-write APIs under existing limits. These APIs verify the exact attempt and append immutable facts. | Finalizer/readback function; direct INSERT/UPDATE/DELETE on authority/result tables or the four public bridge relations; role assumption; update/delete/truncate of source, decision, dispatch or hold history. It cannot create a second OPEN attempt for the same immutable one-shot authorization or renew that authorization. |
| `mrml_reconciliation_service` login, used only by the separate reconciliation process | `USAGE` on only required API schemas and EXECUTE on the fixed no-payload finalizer and exact attempt/principal/account readback. The function itself derives all result/projection/transition/hold fields. | Any direct table/sequence privileges; any admission, issuer, runtime, dispatch, marker, transport-outcome, native reservation/source-write, generic journal-write or account-creation API; any UPDATE/DELETE; membership/grant option/`SET ROLE` to any other role. |
| `mrml_admission_owner` | `NOLOGIN` owner of reviewed SECURITY DEFINER acquisition/admission/dispatch/finalization APIs and exact trigger dependencies, with only the table/column rights those reviewed functions require. | Network login and membership/grantable assumption by service roles. Ownership inventory rejects unrelated owned objects. |
| `mrml_runtime` | Existing direct `SELECT, INSERT` on ordinary journal tables, including `execution_accounts`, `execution_evidence`, `broker_observations`, `broker_assessments`, `broker_assessment_inputs`, and `broker_gate_transitions`, plus narrowly scoped existing updates. Non-empirical journal behavior remains unchanged. | Admission/decision/dispatch/native-read/result/finalizer/hold authority; using a generic row or assessment as empirical predecessor. A runtime direct `INSERT` into an empirical `broker_gate_transitions` row is currently rejected by `mrml_authority.refuse_empirical_legacy_resolution` (migration 0024); migration 0033 must preserve that denial and permit only the matching result/lineage-backed finalizer transaction. Add equivalent guards for empirical observations and assessments. |
| `mrml_issuer` | Existing `SELECT` on approvals/claims/evidence/journal/transitions and `EXECUTE` on the narrowly scoped `mrml_issue_approval` API. It has no direct journal-table `INSERT` grant in the provisioner. | Native source-write, admission/dispatch/finalizer/result/hold APIs or empirical bridge lineage; issuer approval or read access cannot become an empirical predecessor. |
| `PUBLIC`, schema defaults and untrusted roles | No protected grants. | Execute on protected SECURITY DEFINER functions, protected schema usage, direct table/sequence access, trigger bypass or role membership. |
| DBA, PostgreSQL owner and host root | Explicitly trusted infrastructure boundary for installation, migration and administration. | Not claimed to be constrained by this application privilege design. |

`mrml_reconciliation_service` must be a dedicated `LOGIN` with no memberships
or grant options; `mrml_admission_service`, `mrml_runtime`, and
`mrml_issuer` must not be able to assume it. Existing provisioner staging may
keep service roles `NOLOGIN` until reviewed activation, but final deployment
must use separate SCRAM credentials and exact HBA restrictions. The finalizer
checks `session_user`, not only `current_user` (which changes inside
SECURITY DEFINER), and validates the mapped principal and fixed account against
immutable admission sources. A login holder may call the API directly; safety
therefore comes from the complete source-derived predicates, not from socket
secrecy.

The database privileges alone cannot prove that the admission collector got
its input from an authentic broker. Reconciliation source-write APIs stay
available to the collector because it must persist native reads; they do not
become available to the finalizer identity. This is the chosen trust boundary,
not a claim that one database login per task cryptographically attests facts.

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
existing fail-closed behavior. Runtime/issuer rows cannot retroactively gain
private lineage merely because their IDs or assessment inputs look consistent.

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
account. For `expected`, it returns success only if the single private result,
source digests and lineage, bridge projections/assessment, exact successor
transition and committed original hold-resolution event all match the
independently derived source and outcome. For `abnormal` or `rejected`, it
returns the factual terminal result only if its source links match and the
original hold remains pending with no resolving successor/event. For
`unresolved`, no terminal result may be inferred: the exact original hold
must remain pending. Any partial, duplicate, contradictory or inaccessible
write set is refusal, not success. It never retries a broker mutation or
extends source deadlines.

For interruption recovery, committed source reads remain immutable. The
single result transaction either commits all derived state or none. If a
future implementation must split this transaction for size or operational
reasons, it must first design an explicit durable intermediate state that
cannot clear the hold or authorize a successor; it is not part of this proposal.

## 7. Historical attribution and current exposure (F33)

The private attribution result records what the exact retained reconciliation
snapshot proved at that time. It is immutable historical evidence; it does not
state that the deal remains open or unchanged. The account gate remains a
single recovered state whose current exposure and restrictions are evaluated
separately from that historical result.

- `expected`: gate recovery requires the one source-linked expected result,
  exact bridge/assessment, matching `OPENING_RESOLVED` transition and
  committed original hold-resolution event. The finalizer resolves the
  original hold from the time-bounded native reconciliation snapshot; it does
  not need to hold that result open until a later inventory refresh. Gate
  recovery separately evaluates the latest account-wide positions/orders.
  Missing, incomplete or stale current collections retain the existing
  `EXPOSURE_UNVERIFIED`/`EXPOSURE_STALE` blockers and block further admission;
  the ordinary gate's current `MAX_AGE` is 30 seconds. Historical OPEN
  inventory is not treated as fresh after that bound and is never substituted
  for a future CLOSE read.
- `abnormal` or `rejected`: immutable outcome and source lineage are
  read-backed for audit, but no accepted successor or hold-resolution event
  exists; the original recovery hold remains pending. They cannot establish
  a structural CLOSE predecessor. A real abnormal position or definitive
  rejection therefore remains held until separately authorized manual
  intervention and independent reconciliation under the existing exceptional
  recovery process (see the [RC1 empirical demo policy](../audit/MRML_RC1_EMPIRICAL_DEMO_POLICY.md));
  this finalizer does not resolve it or synthesize a safe outcome.
- `unresolved`: missing, stale, malformed, contradictory or insufficient
  evidence produces no expected result; the hold remains pending and replay
  cannot convert absence into acceptance.
- Later contradictory current observations do not rewrite or downgrade the
  historical result. They must add durable gate blockers/restrictions or make
  replay fail closed. A later generic runtime/issuer collection may restrict
  eligibility, but cannot positively prove that the expected deal is still
  present or unchanged. Only a separate, fresh, protected native account-wide
  read can satisfy the positive current-exposure prerequisite for future CLOSE
  authority. Its producer is the protected native acquisition/collector
  process, not the DB-only finalizer or a generic runtime/issuer writer. Require
  both independently acquired positions and working orders to be account-wide,
  complete, same-scope/session, chronologically consistent and no older than
  the frozen 8-second `account_exposure_receipt` bound at the close decision;
  if a future reviewed CLOSE policy is stricter, use the stricter bound. No
  current read outside the original reconciliation budget is added here; the
  separately approved CLOSE workstream must obtain its own authorized read
  budget. Missing, partial, stale, conflicting or unrelated evidence blocks
  CLOSE and retains the relevant gate blocker/restriction. It does not rewrite
  a historical result or silently reopen a hold that was already resolved.

## 8. Structural CLOSE predecessor for a separately authorized workstream

The private expected OPEN result plus its exact `OPENING_RESOLVED` gate
transition is the only empirical structural predecessor. Abnormal, rejected,
unresolved, or legacy journal-only records cannot qualify. The predecessor
exposes the exact deal, 0.10 residual, direction, expected protection,
admission/claim/attempt identities, gate revision and separately captured
source evidence references.

Any future CLOSE workstream must recheck the full unchanged 0.10 residual,
opposite direction, exact deal ID, ordinary non-guaranteed protection, no
unrelated positions/orders, current scope/session, policy-defined freshness,
applicable risk/funds evidence and a separately issued/consumed CLOSE
approval under the existing account lock. It must independently acquire
current protected exposure from the existing trusted native collector. Both
positions and orders must be complete, account-wide, consistent in scope and
session, and received within 8 seconds of the CLOSE decision (or a stricter
reviewed CLOSE policy limit). The generic gate's 30-second `MAX_AGE` remains a
restrictive ordinary gate bound, not sufficient CLOSE freshness.
A lost OPEN acknowledgement is not converted into a fabricated ACK for CLOSE
correlation. No CLOSE evidence, admission or dispatch is implemented here.

## 9. Migration, privileges, and acceptance tests

Do not edit migrations `0029`–`0032` or deploy anything for this design
checkpoint. After implementation authorization, create a new migration
(proposed revision `0033_empirical_native_successor`) that:

- adds immutable source references and projection lineage without rewriting
  historical records;
- creates one narrow no-payload finalization and exact readback API; adds the
  reconciliation login role and least-privilege EXECUTE grants, with the
  existing no-login admission owner retaining SECURITY DEFINER ownership;
- revokes the existing direct `mrml_admission_service` INSERT privileges on
  the four listed public relations (the reconciliation role must never receive
  them); retains narrowly scoped native source reservation/recording APIs
  only for the existing admission collector; and gives the reconciliation
  role no source-write privilege;
- extends exact ownership inventories, nested SECURITY DEFINER/trigger
  dependencies, function EXECUTE ACLs, RLS checks, role-membership/assumption
  checks, credential activation documentation and idempotent provisioning;
- updates empirical gate recovery to require the private result while leaving
  normal/historical journal behavior intact.

Required PostgreSQL adversarial regressions must execute with the actual
restricted `mrml_reconciliation_service`, `mrml_admission_service`,
`mrml_runtime`, and `mrml_issuer` roles (not a table owner or superuser).
They must cover:

| Attack or outcome | Required database assertion |
| --- | --- |
| Reconciliation role direct SQL/API boundary, using a genuine pending attempt and existing valid identities | Direct INSERT/UPDATE/DELETE/sequence use and calls to admission, decision, dispatch, marker, transport, native-read reservation/recording, and journal-write APIs are denied; no role membership or `SET ROLE` path exists; source, hold and successor history are unchanged. |
| Reconciliation caller submits fabricated/substituted confirmation, inventory, assessment input/result, attribution, blockers, timestamp, revision, IDs or predecessor binding | No such payload parameters exist; direct table writes and source-writer APIs are denied; no result, transition or hold event is created. |
| Existing valid journal IDs with substituted observation contents, confirmation/inventory facts, assessment inputs/results, attribution or predecessor binding | Cannot acquire private lineage or supersede the genuine bridge; original hold and successor history remain unchanged. |
| Cross-account source or projection IDs, duplicate/extra/missing read, wrong attempt/session/reference, receipt/digest/chronology substitution | Exact database joins/predicates refuse; no cross-account read or mutation; original hold and successor history remain unchanged. |
| Nested SECURITY DEFINER functions, triggers, dynamic-SQL paths, owner changes, PUBLIC EXECUTE, role membership, grant options or RLS bypass | Actual catalog privilege-dependency matrix proves no unintended path from reconciliation/runtime/issuer to source writes or protected authority; trigger execution remains limited to intended owner functions. |
| Admission collector role and ordinary runtime/issuer paths | Admission source-write APIs remain limited to the trusted collector and immutable existing protocol; runtime/issuer can write ordinary non-empirical journal rows but cannot attach them to an empirical predecessor or create private source lineage. |
| A genuine pending expected attempt with genuine retained source | Exactly one expected result, one source-linked successor, one committed original hold event; no second OPEN mutation. |
| Each supported uncertain transport outcome with accepted confirmation/inventory | Same expected result only when all independent predicates pass, without an acknowledgement row; transport and reconciliation outcomes remain distinct. |
| Confirmation/booked-size, execution-level, stop-distance, controlled-risk, limit/trailing, isolation, deviation (50 inclusive / >50), SEK identity/arithmetic, and actual-margin ($0–500 inclusive / >500) boundary cases | Match the specified `attribute_open()` expected/abnormal/unresolved truth table; no Python post-commit replay is needed to prevent clearing an invalid hold. |
| Partial/wrong-size/wrong-protection/unrelated exposure or inconsistent/missing financial facts | Record factual abnormal result only where the deal is attributable; hold remains pending and no expected CLOSE predecessor exists. Identity/source incompleteness is unresolved and held. |
| Definitive rejection with exact supported reason and complete flat inventory | Record rejected readback, keep hold pending, create no resolving successor or CLOSE predecessor. |
| Later contradictory, stale, partial or generic current exposure after an expected historical result | Historical result remains immutable; gate adds blockers/fails closed; generic journal evidence cannot satisfy a future positive CLOSE-current-exposure prerequisite. |
| Interruption before and after atomic result commit; competing workers | Zero partial write set on rollback; one result/transition/hold event on commit; deterministic exact outcome-specific readback on restart. |
| Commit acknowledgement lost after commit | Fresh readback verifies the entire expected write set, or abnormal/rejected result plus pending hold and no successor; unresolved remains held. No write retry. |
| Historical migration/provisioning at 0030, 0031, 0032, new 0033 and head | F29 revision-specific function owners, trigger dependencies, direct-write denials and repeated provisioning verified. |
| Downgrade after protected history exists | Refused without deleting source, result, transition, hold, or lineage evidence. |
| Separate systemd units, credential files, Unix socket groups, peer UID mapping and database/HBA identities | Deployment acceptance confirms no process/OS group has both credentials, reconciler has no IG settings or mutation code, operators do not share UIDs, and DB logins/role memberships match the approved matrix. This is a deployment test, not executed in this design checkpoint. |

Also run the full privilege-dependency matrix, including function owners,
nested SECURITY DEFINER calls, trigger execution, column/table ACLs, RLS
cross-account isolation, no broad service UPDATE, and exact owner inventories.
The existing PR #65 F29 regression is implemented but has not been executed in
this environment; see the [integration audit](../audit/MRML_E2C_EMPIRICAL_OPEN_INTEGRATION.md).

## 10. Bounded implementation sequence after authorization

1. Implement only after the maintainer authorizes this design. Preserve the
   explicit boundary: admission/collector remains trusted for native reads;
   reconciliation is a separate DB-only process that cannot create those
   reads or change admission/dispatch.
2. Freeze canonical JSON field paths, supported versions, exact predicate
   truth table, source projection map, private lineage schema, gate-recovery
   rules, and outcome-specific readback contract in review.
3. Add the new migration and least-privilege provisioning; preserve historical
   migration behavior and F29 checks. Revoke the admission service's current
   direct writes to public bridge tables, grant none to the reconciliation
   service, and inventory every nested definer/trigger dependency.
4. Implement the DB-side source-derived predicate and atomic result,
   projection, transition and hold-resolution transaction for expected only;
   abnormal/rejected remain held and unresolved creates no terminal result.
   Do not change admission risk calculations, frozen policy, or add CLOSE.
5. Add the restricted-role adversarial and predicate-boundary tests before
   enabling the positive connected synthetic lifecycle. Prove runtime/issuer
   cannot supply empirical predecessors and newer generic observations cannot
   satisfy positive current CLOSE evidence.
6. Run disposable PostgreSQL upgrade/provision/reprovision/downgrade,
   connected synthetic lifecycle, gate regressions, full privilege matrix and
   full suite. Separately record implementation verification, maintainer
   deployment acceptance and operational acceptance. No broker access or
   deployment change is implied by implementation or design approval.

## 11. Comparison with alternative 1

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
