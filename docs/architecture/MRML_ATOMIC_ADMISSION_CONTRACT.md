# MRML atomic admission contract and privilege boundary

Version 1.0 of the contract was proposed against `bb1194c` (PR #41) at
PostgreSQL revision `0010_execution_reservations`. On December 7, 2026 the
maintainer accepted deployment of `0019_protected_recovery` on `komplett/mrml`.
The function-owner role remains `NOLOGIN`; 3C.3B accepted the restricted
service LOGIN on komplett. Both operational decision
barriers, all seven empirical blockers and the production clock-quality refusal
remain active. [0019 deployment acceptance](../audit/MRML_E2C_2C3C2_PROTECTED_RECOVERY.md#maintainer-deployment-acceptance-2026-12-07)

Scope remains `IG/demo`, the configured SEK CFD account, and EUR/USD Mini
`CS.D.EURUSD.CEEM.IP`. The planned lifecycle is one controlled OPEN and one
independently approved full CLOSE. Trading remains disabled.

## rc1 design boundary (2026-12-08)

The [rc1 lifecycle contract](MRML_RC1_DEMO_LIFECYCLE_CONTRACT.md) freezes
scope and defines a separate empirical demo authority purpose with an
observation-freshness contract. The normal operational requirements below
remain unchanged. The empirical design must reuse protected transaction,
principal, provenance, claim, dispatch and recovery safeguards; any narrowly
reviewed difference in empirical eligibility must be explicit, versioned
and purpose-bound. No generic override, policy approval or operational
enablement follows from this design. Revision 0020 implements the offline
2C.4 rehearsal contract.

## Implementation increments

- **E2C-1** provides private immutable storage and staged roles in revision
  0011. PostgreSQL rejects every operational decision insert.
  [Foundation audit](../audit/MRML_E2C1_ATOMIC_ADMISSION_FOUNDATION.md).
- **E2C-2A** adds acquisition provenance in revision 0012. A restricted function
  inserts a new 0011 acquisition and its immutable attestation in one transaction
  under a protected service identity. The acquisition retains its original
  `UNTRUSTED` marker. The attestation establishes provenance under the isolated
  service trust model and the decision insert barrier continues to apply.
  [Protected acquisition audit](../audit/MRML_E2C2A_PROTECTED_ACQUISITION.md).
- **E2C-2B.1** implements the relational constraints, nullable claim provenance
  and account serialization in revision 0013. The decision insertion barrier
  and 0008 first-OPEN claim guard remain in force.
  [Account integrity audit](../audit/MRML_E2C2B1_ACCOUNT_INTEGRITY.md).
- **E2C-2B.2** adds scoped principal-at-issuance provenance, a typed decision
  manifest and transaction-composable acquisition persistence. A disposable
  PostgreSQL fixture rehearses the initial OPEN write set and exact recovery.
  Production has no admission or recovery endpoint. The unconditional
  `operational_decisions_disabled CHECK (false)` and the 0008 first-OPEN
  guard remain active. [Atomic transaction audit](../audit/MRML_E2C2B2_ATOMIC_TRANSACTION.md).
- **E2C-2C.3A** establishes immutable and reproducible protected native
  evidence in revision 0015. The evidence carries the exact diagnostic
  policy digest.
  [Native evidence audit](../audit/MRML_E2C_2C3A_PROTECTED_NATIVE_EVIDENCE.md).
- **E2C-2C.3B.1** binds version-2 action approvals to an active scoped
  operator principal and the exact independently approved immutable policy
  under the account lock. The binding is historical issuance evidence.
  [Approval and policy audit](../audit/MRML_E2C_2C3B1_APPROVAL_POLICY_PROVENANCE.md).
- **E2C-2C.3B.2** integrates the committed intent, original approval,
  scoped principal, applicable policy, authenticated capture and gate
  state under the account lock. Revision 0017 parks a native OPEN decision
  with native-v1 references and reciprocal claim/reservation relationships.
  The legacy and native decision barriers remain active in production.
  [Native integration audit](../audit/MRML_E2C_2C3B2_PROTECTED_ATOMIC_ADMISSION.md).
- **E2C-2C.3C.1** delegates locked inputs, atomic native OPEN writes and
  exact primary readback to scoped functions owned by the staged admission
  function owner. PostgreSQL authenticates the service throughout the DB
  transaction. Revision 0018 stages these functions. The operational
  barriers remain active.
  [Protected authority audit](../audit/MRML_E2C_2C3C1_PROTECTED_TRANSACTION_AUTHORITY.md).
- **E2C-2C.3C.2** implements account-wide durable holds, restart recovery
  and controlled clearance for verified aborts in revision 0019, accepted
  on the maintainer workstation.
  [0019 deployment acceptance](../audit/MRML_E2C_2C3C2_PROTECTED_RECOVERY.md#maintainer-deployment-acceptance-2026-12-07).
- **E2C-2C.3C.3A** supplies an offline-by-default Unix socket service around
  diagnostic native evidence. It does not expose admission or clearance.
  **3C.3B** covers local deployment and offline acceptance. **3C.3C**
  covers separately authorized authenticated read-only evaluation and
  quantitative clock investigation.
  [Protected service audit](../audit/MRML_E2C_2C3C3A_PROTECTED_SERVICE_DEPLOYMENT.md).
- **E2C-2C** requires verified Mini execution semantics, risk and funds, and
  protected reconciliation before operational readiness.
- **B3/B4** are separately authorized stages for the controlled OPEN and full
  CLOSE demo lifecycle, including session continuity and dispatch barriers.

D2B2 stores an issuer-configured operator string under its protected issuance
boundary. E2C-2A derives an operator UUID from the authenticated Linux peer UID
mapping. Revision 0014 stores an administrator-provisioned binding keyed by
scope and exact issuer label. The issuer captures the principal only when a
new protected approval commits. Permanent retirement serializes on the same
account lock. Missing, retired or mismatched bindings prevent admission.
Historical approvals retain their original operator string
and diagnostic approvals retain their original status.

## Existing contracts

- [Offline admission](../../src/mrml/broker/admission.py) evaluates supplied
  facts. [E2A](../../src/mrml/data/ig_demo_execution_evidence.py) owns the read-only
  transport and fresh demo login; it checks identity and timing and discards login
  state on exit. Its sequential capture has local timing provenance and explicit
  native-data gaps. The current [E2B evaluator](../../src/mrml/broker/operational_admission.py)
  takes the account row lock at READ COMMITTED and returns a diagnostic
  `REFUSED` or `INCOMPLETE`. The current evaluator reads the owner-only reservation
  ledger and consequently needs privileged database access.
- [D2B2](../../src/mrml/broker/approval.py) issues immutable exact-action approvals
  under a separately authenticated issuer. An approval proves confirmation of
  the canonical intent during its original window. The no-stop diagnostic
  approval from December 1, 2026 fails the OPEN checks permanently because
  changing stop terms changes the approved request.
- [E1](../../src/mrml/broker/reservation.py) and
  [0010](../../migrations/versions/0010_execution_reservations.py) serialize
  reservations on the account row and enforce unique authorization and
  `(scope_id, gate_revision)`. The trigger checks exact binding, current revision
  and approval validity with PostgreSQL time. A reservation alone confers zero
  authority, including every reservation already present at rollout.
- The [journal](../../src/mrml/broker/journal.py) orders claims per account.
  PostgreSQL 0008 currently permits only claim number 1 for an OPEN. The
  [gate](../../src/mrml/broker/gate.py) recovers claim history, operational
  restrictions, exposure and replayed resolutions. Preparatory claims remain
  part of recovery. Even a seemingly successful resolution of a historical
  claim cannot supply an operational predecessor. Unresolved claims and
  restrictions hold the account.

## Immutable decision and provenance

All required fields are non-null unless explicitly conditional. Record versioned
canonical bytes and their digests, with stable decimal, timestamp and enum
encoding. Retain the immutable evidence behind a digest so an independent
readback can reproduce the binding. Keep session secrets out of storage.

| Binding | Authority and contents |
| --- | --- |
| Identity and target | Decision and claim UUIDs generated by the protected admission service before the write. Existing account-row UUID and exact provider, environment, broker account ID and Mini EPIC. Resolve account from the protected service login allowlist and verify it against the authenticated active broker account. |
| Intent | Committed intent UUID, operation, exact canonical request bytes and SHA-256 fingerprint. Recompute from the committed version and verify the original approval byte-for-byte, including dealing parameters. |
| Approval and operator | Original D2B2 authorization UUID, confirmed operator, issue time and original expiry from immutable issuance. Also bind the separately authenticated admission operator and request identity from the protected service. Version 1 requires the same stable operator principal for issuance and admission. Caller-supplied operator labels carry no identity. |
| Acquisition | Service-minted acquisition UUID and nonsecret authenticated session identity, bound to verified demo endpoint, account and dealing entitlement. Record acquisition code/profile version, per-read identity and digest, time bounds, broker timestamps where verified, and monotonic elapsed observations from the trusted process. |
| Account exposure | Complete account-wide positions and working orders, including explicit empty results, counts, pagination/coverage proof, collection interval and digests. Preserve durable sanitized facts, including deal IDs and terms. A partial response, duplicate identity, ambiguity or contradictory snapshot fails admission. |
| Journal and gate | Locked gate revision and transition identity (absent at revision zero), effective policy/version digest, actual blockers and each check with its supporting reference. Bind both stored collection observation UUIDs/digests and relevant claim, confirmation, assessment, replay-input and resolution IDs/digests. Compare full normalized stored exposure with authenticated capture. Journal inputs writable by ordinary runtime are corroboration only. |
| Execution terms | Versioned reviewed Mini profile and evidence references for size/unit/step, expiry, order type and currency, side, quote scale/tick/timestamp, protective-stop conversion, exact serialized parameters and relevant native limits and market status. For CLOSE bind predecessor, attributed deal ID, opposite direction, and full residual quantity. |
| Risk and funds | Reviewed policy/version and calculation version, exact decimal inputs with source identities, currency conversion and rates, rounding, side-aware price/stop and loss budget, SEK margin inputs and available SEK funds with receipt identity/time, plus results and limits. For CLOSE evaluate reviewed reduce-only risk/funds rules and record their applicability explicitly. |
| Time and one-time use | Database decision instant from the reservation insert, exclusive deadline, unique original authorization consumption and exactly one corresponding operational journal claim. Capture the effective deadline inputs used in the minimum. |

An E2B result, E1 row, D2B2 approval or generic journal claim is individually
insufficient. The future durable authorization is the exact joined and
validated decision, consumption and operational claim, subject to freshness,
recovery and the dispatch barrier below.

## Proposed schema delta

The schema below specifies the completed future contract. The existing journal,
approvals and reservation ledger
remain the shared sources of truth.

- **Trusted acquisition** is immutable, with UUID PK, scope FK, unique scoped
  acquisition identity, session binding, typed versioned evidence, timestamps
  and digest. A decision references it on the same scope. The service submits
  its own privately acquired capture through the restricted API. A digest
  proves integrity of the stored bytes; the service identity establishes origin.
  The reviewed profile, operator/account mapping and risk policy are maintained
  by the migration/administrative identity. Keep published versions immutable,
  and serialize changes to the account's active policy and authorization mapping
  on the account row.
- **Operational decision** has UUID PK; unique `intent_id`, `authorization_id`,
  reservation UUID and claim UUID; and a unique scoped acquisition use. Use
  scoped composite FKs or equality-enforcing constraint triggers for all
  referenced identities. Bind to the original intent and approval, and to E1
  on reservation UUID, authorization UUID, scope, revision and decided time.
  Enforce `issued_at <= decided_at < expires_at <= approval_expires_at` and
  `expires_at` at or before every applicable evidence deadline. Typed columns
  carry structural bindings; versioned evidence manifests carry referenced
  facts and exact values. Admission recomputes all mirrored fields.
- **Consumption** uses one new row in the existing E1 ledger. Preserve both
  unique constraints and its lock/time trigger. Insert the reservation inside
  the same transaction, after checking that neither the authorization nor
  current scope/revision has any prior reservation. A pre-existing E1 row,
  even an exact match, cannot be joined into a new decision. Enforce creation
  in the same protected write path by construction: the private insertion
  routine always inserts E1 first with the new decision UUID as reservation
  UUID and aborts on conflict, with zero attach/update path. Return its
  database timestamp for decision construction. Legacy E1 writes, if retained
  for administration, still share the same uniqueness and lock.
- **Operational claim** uses the existing journal claim plus its claim event.
  Keep positive, unique scoped claim numbers. Add nullable decision provenance
  to the claim. NULL marks every existing and future preparatory claim.
  A scoped deferred reciprocal FK/constraint requires every operational claim
  and decision to reference each other with the same intent/scope/claim UUID,
  checked at commit. A future amendment to the 0008 guard permits successive
  claims only through this protected path. Leave preparatory creation limited
  to the first OPEN and close any ordinary runtime write path for operational
  claim events. Allocate the next number while locked. Prevent update, delete
  and truncate of authority and its evidence through grants and immutable
  history guards.
- **CLOSE predecessor** is a same-scope FK to an operational OPEN decision,
  with a unique predecessor reference (one admitted CLOSE per OPEN). Only
  CLOSE has a predecessor. Require verified accepted execution, exact
  attributed deal, and a replayable OPEN resolution transition at a revision
  greater than the OPEN admission revision. The transition and its assessment,
  confirmation and independent readback must have protected reconciliation
  provenance bound to the actual submission, as specified for B3. Existing
  runtime-authored assessments and transition labels alone are insufficient.
  A missing outstanding claim can also follow rejection, so gate clearance
  alone never establishes this predecessor.
- **Future dispatch attempt** is separate from the decision and outside
  admission. It is an append-only, unique marker by decision and claim,
  committed before transport I/O. It binds a generated attempt UUID, exact
  request digest, worker identity, and time. Only the future single-use
  dispatch boundary may create it. Broker acknowledgement, confirmation
  and protected independent readback/resolution are separate immutable events.

For the initial cycle OPEN requires no prior claim history (including
preparatory claims), flat account and zero contingent exposure. CLOSE requires
the resolved operational OPEN, current exposure consisting of its one exact
position, zero contingent exposure, and its own unconsumed exact approval.
Unsupported histories, partial closes, second cycles and replacement claims
hold for reconciliation. E1 uniqueness can coexist with this lifecycle because
an accepted, replay-verified OPEN resolution advances the gate revision and
CLOSE can consume at the successor revision. The constraint alone cannot
differentiate resolution from restriction, ensure claim order, exclude
unresolved claims across revisions or verify full close. Keep the constraint
and apply the lifecycle checks under the account lock. A legacy reservation
at a required revision blocks consumption; no synthetic gate transition
is permitted to clear the collision.

### Revision 0020 offline predecessor and CLOSE check

The existing account lock serializes two append-only private records: one
synthetic OPEN attempt per scope and one attested terminal resolution per
attempt. The attempt references the native decision and exact claim, pins
the canonical intent digest as the synthetic request digest, and requires
the matching committed 0019 admission recovery. That recovery establishes
database commit only. The unresolved broker outcome remains held until the
independently witnessed response and full inventory agree with the exact
journal inputs and the successor transition replays. A confirmed rejection
can establish a terminal rehearsal result and cannot support CLOSE.

The database owner is the trust boundary for this offline code. The module
requires the configured IG demo scope and reuses the journal normalizers,
replay and account-lock transaction. Runtime, issuer and the parked service
receive zero grants on the new ledgers. Later empirical integration must
provide protected collection, actual wire-digest and transport provenance
through the reviewed service path. The current service deployment verifier
continues to target 0019.

The structural check requires fresh independent positions and working orders,
the same full Mini position, a later replayed accepted resolution, and a
separate exact-action approval from the issuer with active scoped principal
binding. It verifies the E1 reservation and claim consumption preconditions.
The immutable OPEN policy identity remains historical context. A reviewed
CLOSE policy must explicitly address both risk and funds, and a future atomic
transaction must recheck the inputs and consume the approval at the successor
revision. The rehearsal result carries an exclusive deadline with zero
mutation authority.

### Revision 0021 offline dispatch marker

A private attempt fence pins the exact wire digest, scoped approval,
reservation and claim, policy and principal identities, worker/session
generation and fixed deadline. The separately committed marker is required
before the original worker can call the mock. Before the first fence insert, the worker fsyncs a nonreplaceable ownership
file in the independently pinned private rehearsal directory. It stays in
place even if an uncertain fence commit later proves aborted. Readback
supplies recovery facts only. Both operational decision barriers are active, and
the database restricts the new tables to offline rehearsal provenance.
Actual OPEN and CLOSE integration requires reviewed policy and service-owned
transport and reconciliation. [2C.5 audit](../audit/MRML_E2C_2C5_ONE_SHOT_DISPATCH.md)

### Revision 0022 empirical policy provenance

The existing private Mini catalog carries a distinct bounded demo profile,
canonical digest and evaluator version. Scope-bound publication, exact-digest
approval and retirement reuse the historical account lock and immutable
history. The offline result identifies separate wall/elapsed deadlines and
candidate wire approval inputs. A future empirical issuer and admission
transaction must bind the action fingerprint, full wire digest, scope,
principal, exact active policy, purpose and original deadline to the
separately approved action and consume that approval atomically. The
existing diagnostic issuer has no empirical issuance path.
[Policy audit](../audit/MRML_RC1_EMPIRICAL_DEMO_POLICY.md)

## Transaction protocol

The future service acquires fresh authenticated evidence before opening the
write transaction. It retains the private capture, compares elapsed process
monotonic age with database wall-clock bounds, and invalidates it on restart.
Hold the PostgreSQL transaction only for database work. The service owns the
connection, transaction and commit. The entry function is VOLATILE with
separate SQL statements for the lock and subsequent reads so the reads see a
new READ COMMITTED snapshot after any lock wait, including when the account
tuple itself was unchanged.

```text
authenticate operator; resolve service/account allowlist
acquire fresh, complete IG demo evidence through the protected service
allocate decision and claim UUIDs
BEGIN ISOLATION LEVEL READ COMMITTED (bounded lock and statement timeouts)
  lock existing execution_accounts row for exact IG/demo account FOR UPDATE
  after lock, reload active operator/account mapping and policy/profile
  reread committed intent and original exact approval; verify every binding
  recover actual gate and replay under the lock; hold on restrictions,
    conflicts, missing evidence or unresolved claims, including historical ones
  require trusted identity/entitlement, complete capture and matching stored
    exposure; require supported OPEN or CLOSE history and exposure
  verify native terms, protective stop for OPEN, risk, SEK margin and funds
  check for any prior reservation, consumption or claim for this authorization;
    check reservation collision for this account/revision
  sample PostgreSQL clock after validation; check original approval window,
    ordered timestamps, monotonic/wall-clock freshness and all evidence deadlines
  insert trusted acquisition, consumption, immutable decision and operational
    claim + claim event; use 0010 RETURNING decided_at and recheck all windows
    at that instant; expires_at = earliest applicable deadline, including the
    reviewed short dispatch TTL measured from decided_at
  validate deferred constraints; abort on any failed check or write
  persist and synchronize the expected immutable write-set
  verify wall time and process-monotonic freshness against the fixed expiry
COMMIT
return durable decision ID only after acknowledged COMMIT or verified readback
```

Gate-relevant writes serialize on the same account row at READ COMMITTED.
Revision 0013 covers direct SQL, including new observations, assessments and
inputs to an existing assessment. An intent or legacy evidence event referenced
by exact immutable identity cannot change the contents of an existing
snapshot. PostgreSQL serializes approval issuance before checking the
confirmation window. Protected capture verifies its mapping and time bounds
after obtaining the account lock. The future transaction must perform a new
read after getting the lock and evaluate current policy, mapping and time.
Acquire the account lock before dependent rows or unique-key inserts. An
admission transaction takes only one account lock. Lock timeouts, deadlocks
and unexpected rows fail closed.
A second OPEN will see the winner's claim after the lock wait. Even across a
revision change the lifecycle check holds. Unique constraints are a separate
backstop.

The disposable initial OPEN rehearsal rechecks wall time and successive
process-monotonic samples after recovery-context synchronization and immediately
before COMMIT. It rolls back if the fixed expiry is exhausted or time regresses.
The rehearsal does not define a dispatch TTL or prove broker session continuity.

The legacy decision instant is the database time at which the reservation
write passed the temporal checks. Native protected writes separate this
from the conservative `decided_at` anchor, which is the database time of
the original same-transaction native recording. `risk_evaluated_at` records
the protected process's post-record evaluation. The database supplies
`guarded_write_at` after validation just before the native decision insert.
The deferred commit-window check uses that actual write time and the fixed
expiry. An unbounded commit delay could outlast a deadline, so even a fully
committed decision may arrive expired with its approval spent. Successful
readback of a committed decision never extends that deadline. B3 must use a
fresh database clock at the dispatch barrier and the worker's conservative
monotonic elapsed bound before sending, treating clock regression,
unverifiable elapsed time and exhaustion of any margin as refusal.

### Broker-state race

The account row lock serializes MRML database state. IG account, session,
positions, orders, quote, market status and funds can change during acquisition,
commit or after any preflight read. Sequential reads also allow changes between
positions and orders snapshots. Require a reviewed bound on collection span,
quote age, exposure and session validity, and a short exclusive deadline that
takes the minimum of those bounds, journal freshness, approval expiry and
dispatch TTL. B3 must verify the live session, configured active account and
unchanged relevant broker facts through fresh authenticated read-only preflight
within that window, and verify gate/restriction state under the database lock
while writing its attempt marker. At that barrier require the admitted gate revision and expected journal
state, permitting only the hold attributable to this exact operational claim.
A new session cannot silently substitute for
the decision-bound session. E2A currently closes its session; B3 needs a
reviewed session-continuity design. Even preflight cannot eliminate changes
after the last read. A reviewed race bound and broker-side protections for the
exact order semantics are prerequisites; if these cannot be established, leave
execution disabled.

## Recovery and failure states

Revision 0019 commits a recovery hold under the account lock before the
original admission transaction can write. The database fences that write
to the original full transaction ID and rejects subtransaction writes.
A restarted worker can record exact committed readback or a conclusively
verified abort. Only the database owner can clear a verified abort, after
rechecking it under the account lock and recording the reason. A committed
hold remains for protected reconciliation. See the
[protected recovery audit](../audit/MRML_E2C_2C3C2_PROTECTED_RECOVERY.md).

Keep the original IDs and expected immutable write-set (including database
assigned timestamps returned inside the transaction) in protected request
context before COMMIT. Persist it outside the pending database transaction
so a process restart can recover even when that transaction rolled back.
If persisting this context fails, abort before COMMIT.
Use a fresh connection to the writable primary for readback after invalidating
the original connection. Use one coherent scoped read of decision, claim/event,
authorization, reservation, evidence and attempt status. Compare every
immutable binding, including all IDs, canonical bytes, manifests, policy,
blockers, evidence, timestamps and predecessor. Hold on any missing expected
binding or disagreement. No automatic replacement, second consumption or
broker retry. Reconciliation may establish durable state; it cannot extend an
expiry or manufacture resolution. The disposable rehearsal verifies the original
identity and deadline with exact readback. A successful match leaves the
persistent recovery hold in place across restart. Diagnostic service deployment is accepted; operational admission remains
deferred.

| Condition | Required result |
| --- | --- |
| Competing intents, same account | Wait within bound. The durable recovery hold excludes other attempts, including after an admission rollback. |
| Duplicate, reused authorization, existing E1 reservation or occupied revision | Read-only original-ID recovery for an exact prior operational decision. Otherwise refuse, including a matching E1-only row. |
| Expired approval or stale capture before write | Roll back. Use PostgreSQL clock after lock wait; no approval renewal or backdating. |
| Native evidence missing; broker account, exposure, quote, session or funds change | Refuse, or let a committed decision expire unused if already committed. Keep consumption and history; hold for reconciliation. |
| Unexpected DB error, constraint failure, cancelled statement or confirmed rollback | Roll back the entire write and return refusal. Do not retry admission automatically. |
| COMMIT acknowledgement lost, exact durable match | Invalidate connection and return original decision identity as committed. Expiry and attempt status still control dispatch. |
| COMMIT acknowledgement lost, no row, incomplete comparison, conflicting IDs or unavailable primary | Stop for operator reconciliation; absence on initial read is insufficient proof of rollback while the original outcome is uncertain. |
| Committed decision, no attempt marker | Committed but never attempted, assuming transport is confined to the protected path. An eligible B3 worker must durably commit the unique marker before any I/O. |
| Attempt marker committed or uncertain, no authoritative broker result | Treat as potentially sent, including a crash before actual transport or ambiguous attempt-marker commit. Only the original uninterrupted worker with a positively acknowledged marker commit could perform the one send. On recovery reconcile using independent broker readback; never resend. |
| Acknowledged request with incomplete or conflicting independent readback | Keep the hold. Only protected, exact accepted-and-attributed resolution permits the full CLOSE. Acknowledgement alone is insufficient. |

## PostgreSQL and OS privilege boundary

[Current provisioning](../../scripts/postgres/provision_roles.sql) gives
`mrml_runtime` scoped journal functionality including claim reads and grants
`mrml_issuer` read access needed for presentation and execution of only the
protected issuance function. Both are denied direct reservation access. Keep
the issuer's existing workstation authentication and its separation from
admission. Future provisioning must explicitly inventory the proposed private
schema and roles. No installed sudo/PAM changes are needed for this proposal.

| Design dimension | Dedicated login with direct grants | Restricted SECURITY DEFINER API | Isolated service with dedicated login and restricted API |
| --- | --- | --- | --- |
| Credential and OS custody | Distinct login under protected OS identity; stolen credential exposes every directly granted operation. | Function has no credential. Its caller still needs a protected login and OS identity to attest broker data and operator. Sharing runtime credentials undermines evidence provenance. | Dedicated noninteractive OS service account owns only admission secrets and read-only acquisition path. Use local peer mapping to a dedicated DB login on a same-host installation. Separate protected operator authentication and account mapping from DB service identity. |
| Account ownership and authorization | App must constrain configured values; direct grants need row constraints or RLS to bound other scopes. | Resolve scope by `session_user` and protected account mapping, check immutable approval and operator. | One service login pinned to one account with the same DB checks. Service independently authenticates the operator and enforces the same-principal rule. |
| Schema, search path, ownership | Dedicated schema with explicit grants, no DDL ownership for login. | NOLOGIN function owner, separate migration owner, fixed `pg_catalog, pg_temp` path and qualified application objects, trusted schemas with no untrusted CREATE. | Same DB controls, with OS isolation of the code that vouches for evidence. |
| SQL injection and object resolution | Parameterized app SQL, but credential permits direct statements and manual transaction sequences. | Typed parameters, static qualified SQL, validation of manifest shape and content, zero dynamic SQL or caller-named objects, revoke default PUBLIC EXECUTE. | Same static database API plus authenticated, narrowly typed service requests carrying an intent ID. The service owns acquisition, facts, IDs and transaction. |
| Table and function grants | Needs raw reads, inserts and lock rights. Harden every invariant before granting access. | Caller has CONNECT, USAGE and specific EXECUTE only; function owner has exact backing privileges. | Same narrow grants. Service has no generic SQL gateway, issuance, DDL or direct ledger DML. |
| Atomicity and locking | One explicit transaction and account lock; application can omit sequencing unless database enforces it. | One guarded transaction write call and bounded read-only recovery, with account lock and residual constraints. Caller controls commit; function cannot commit. | Same guarded call, with the service controlling the transaction and acknowledgement recovery. |
| Revocation and audit | Revoke grants and terminate sessions; correlate app logs and DB history. | Revoke EXECUTE and terminate sessions; audit caller, typed outcome and evidence identities. | Disable service/peer mapping, revoke CONNECT and EXECUTE, terminate sessions; correlate authenticated operator, request, acquisition and DB IDs. Keep records immutable and enforce active authorization on future dispatch. |
| D2B2 and ordinary runtime | Separate login, though broad reads/writes enlarge the impact of its compromise. | Runtime and issuer cannot execute admission. Owner has no issuer privileges. | Same database separation plus separate OS principals, credential custody and entry points. |

Select the isolated service with the restricted function API. The service is
trusted to acquire and interpret broker evidence and authenticate operators.
PostgreSQL enforces the transaction and relational bindings and
records the decision. SQL cannot independently authenticate the service's
capture against IG. A service compromise therefore invalidates its evidence
attestation. Keep its credentials and writable code out of both ordinary
runtime and issuer contexts. Place the callable functions in an API schema
and authority tables in a separate private schema. Resolve the legacy public
schema objects by qualified name under the same ownership controls.

| Principal | Proposed database grants and ownership |
| --- | --- |
| Migration/administrative identity | Own tables, schemas and privileged provisioning; deploy reviewed functions, immutable policies and account mappings. Offline administrative custody. No runtime use. |
| PUBLIC | No CONNECT, schema CREATE, temporary objects or routine EXECUTE in the dedicated database. |
| `mrml_runtime` | Existing ordinary runtime capabilities subject to locking on gate-relevant writes; read claims as today. No access to protected acquisition, decision, reservation, private API or operational write provenance. No owner, elevated role or issuer membership. |
| `mrml_issuer` | Existing protected issuance function and read-only presentation/replay grants. No admission functions, acquisition or reservation access, and no new membership. |
| Admission service login | CONNECT, USAGE on API schema, EXECUTE on exact admission and read-only recovery signatures. No direct table, sequence or temporary-object grants, schema CREATE or role membership. Restrict ingress to the service OS principal. |
| Admission function owner (NOLOGIN) | Own API functions only. USAGE on backing schemas; SELECT on required scoped inputs, approvals and gate/replay data; SELECT on the ledger and INSERT on reservation binding columns; SELECT and INSERT on acquisition and decision; column-limited INSERT on operational claim and event; SELECT needed for recovery; UPDATE on account ID only for row locking, with immutable trigger rejecting writes. No approval write/issue, deletion, truncation, membership or broad owner grants. |

The future definer role receives a narrow delegation from the current
reservation owner. The ledger stays inaccessible to service logins, ordinary
runtime and issuer. Set default privileges to revoke PUBLIC EXECUTE for
future functions; grant exact signatures in the same DDL transaction.
Audit effective grants including inherited privileges and account scope.
Review all referenced triggers for invoker/definer behavior, safe object
resolution and minimal rights. Audit refusals outside the rolled-back write
transaction with IDs and reason codes, excluding credentials and broker tokens.

## Mini readiness and test boundary

Every item below requires reviewed source evidence and an explicit versioned
policy or verification rule. Missing, stale, unsupported or contradictory
values block operational admission.

| Blocker | Required evidence |
| --- | --- |
| REST quantity acceptance | Accepted quantity representation, minimum and increments for the selected Mini REST contract. |
| Native quote | Scale, tick, bid/offer reference, verified source update time and maximum age. Local receipt alone cannot establish quote age. |
| Ordinary protective stop | Native units, distance or level, reference side, broker limits/tick, guaranteed-stop flag and exact REST serialization. |
| SEK margin and funds | Applicable margin method and bands, verified conversion and rounding, available funds semantics, reserve/buffer and coverage, including effects on full CLOSE. |
| Operational risk | Reviewed limits and loss calculation, conservative price and slippage assumptions, stop behavior and applicability to full CLOSE. |
| Live boundary | Verified dealing identity/entitlement, session continuity/lifetime, complete account-wide exposure, short reviewed deadline and bounded remaining broker race. |

Existing disposable PostgreSQL checks exercise E1 uniqueness and original
expiry, read-only lost-commit recovery, runtime/issuer denial and the
non-dispatchable successor reservation after a revision advance. Contract
tests also exercise rollback and the current claim guard. E2C-1 adds an inert schema and no operational write API. E2C-2 review must execute
cross-table rollback at each write, deferred reciprocity, explicit lock-wait
snapshot and second-OPEN rejection, allowed CLOSE only after protected OPEN
resolution, account/role escalation denials, evidence expiry under contention,
and lost-ack/attempt-marker fault injection on disposable PostgreSQL.
Mocked evidence can test negative boundaries; it cannot establish the Mini
execution terms. Keep CI on synthetic data and mocked transport.
