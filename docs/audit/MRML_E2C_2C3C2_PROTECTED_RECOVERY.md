# E2C-2C.3C.2 account-wide protected recovery

Revision `0019_protected_recovery` implements the recovery boundary for the
parked native Mini OPEN path. Verification uses disposable PostgreSQL 16,
a dedicated service login and synthetic broker evidence. The maintainer
accepted the [0019 schema deployment](#maintainer-deployment-acceptance-2026-12-07).
Operational acceptance remains pending. Both decision barriers, both claim guards, all seven empirical
blockers and the production clock-quality refusal remain active.
[0018 deployment acceptance](MRML_E2C_2C3C1_PROTECTED_TRANSACTION_AUTHORITY.md#maintainer-deployment-acceptance-2026-12-07)

## Journal, fence and transaction ordering

The database administrator owns the append-only `native_recovery_holds` and
`native_recovery_events` tables. A hold binds the account, authenticated service,
original full transaction ID and version 4 request context. The context includes
the intent, principal, acquisition, request, session, attestation, decision
and claim UUIDs and the canonical native-evidence digest. Unique indexes
retain attempt identities across clearance, including the original intent.
A new attempt therefore needs a fresh intent and independently issued
approval. Outcome events have a per-hold revision, database timestamp,
authenticated database actor, and any observed transaction status and primary
and marker snapshot digests. Clearance also records the administrator's
attributed identity and reason.

1. Authenticate the operator and resolve scope, collect fresh native evidence
   outside the account lock, allocate IDs and start the original READ COMMITTED
   transaction. Obtain its full PostgreSQL transaction ID and fsync the
   original private marker. The original transaction holds no account lock
   while the recovery hold is established.
2. On a separate service connection, `establish_native_hold(jsonb, xid8, integer)`
   takes the existing account row lock, rechecks scope and original intent and
   principal, and verifies that the named backend is a live service backend
   with the original transaction lock. It inserts the hold only when the
   account has no unresolved hold. Commit with synchronous commit enabled.
   On a third, fresh connection, `inspect_native_hold(uuid, uuid)` verifies
   the committed context and pending state before the original transaction
   proceeds. A failed or uncertain establishment stops the original attempt.
3. On the original connection, take the account lock through the existing
   authority path. Revision 0019 replaces the guarded writer in place to
   verify the pending hold, full current transaction ID and original request
   identities before inserting a reservation, claim event or claim. The
   final native decision trigger independently checks the same bindings.
   The inserted tuple's `xmin` must match the low bits of that full ID. A
   write inside a savepoint or exception subtransaction uses a subtransaction
   ID and fails the fence. A failed top-level write aborts the transaction.
   A successful top-level write cannot be undone to a savepoint and repeated.
   The durable hold survives either outcome. Backend PID is used only to
   verify liveness during establishment. PID reuse, a reconnect, or a fresh
   transaction on the same connection confers no write authority.
4. Save the exact fifteen-record snapshot and fsync the file and directory
   before submitting COMMIT once. The existing original monotonic origin,
   wall and exposure deadlines, policy checks and approval expiry still
   apply. A delay establishing or waiting on the hold spends that same
   budget. Commit acknowledgement loss invalidates the original connection.
5. On a fresh physical connection to the writable primary,
   `recover_native_hold(uuid, uuid, jsonb, text)` serializes under the account
   lock and records the recovery observation. It uses the existing 0018
   scoped exact readback and compares it with the original marker's bytes.
   Principal or policy retirement does not change the historical projection.
   Current service scope mapping is mandatory for every protected recovery
   API call. Recovery never invokes admission, obtains new broker evidence,
   or uses primary readback to generate its expected snapshot.

`native_open_inputs()` remains a scoped eligibility read under the account
lock. It can characterize current inputs without a hold and conveys no write
authority. The original transaction must meet both the eligibility rules and
the guarded writer fence. Standalone diagnostic native evidence recording
continues to use its existing API.

The protected SQL APIs require READ COMMITTED on the current primary.
Establishment, recovery-event recording and clearance require a writable
transaction with `synchronous_commit = on`. Inspection permits READ ONLY
and has no synchronous-commit requirement. The worker preserves the
write configuration through COMMIT. The account row lock serializes establishment, protected authority writes,
recovery classification and clearance. SQL after obtaining that lock uses
READ COMMITTED snapshots. The protocol releases the lock before the
worker performs any other broker or operator interaction. While writing,
the bounded marker fsync and existing precommit checks are inside the
original transaction.

## States and clearance

| State | Evidence and consequence |
| --- | --- |
| `pending` | A durable hold exists and the outcome is unresolved. A live original transaction, including one that has not taken the account lock, cannot be classified as rolled back. Lock timeout leaves the prior state in effect. |
| `committed` | Original context matches and the fifteen-record primary snapshot exactly equals the retained bytes. The XID reports commit or its historical status is unavailable. The hold remains pending the 2C.4 reconciliation lifecycle. |
| `not_committed` | PostgreSQL reports the full original XID aborted. Under the account lock, there is no corresponding decision, native evidence, claim, reservation or claim event, including partial records found by original IDs and authority relationships. The hold still excludes admission. |
| `conflict` | Context, snapshot, transaction status, or corresponding authority history contradicts the expected or previously verified outcome. Any authority history under a reported abort is conflicting, including an exact snapshot. |
| `unverifiable` | The original context or expected snapshot is unavailable, or transaction evidence is insufficient. New observations can establish a verified result when original evidence becomes available. |
| `cleared` | The database owner explicitly cleared a verified abort. The hold and event history, original identities and prior authority records remain intact. |

The hold starts at `pending`. Recovery can append `unverifiable`,
`committed`, `not_committed` or `conflict` from `pending` or
`unverifiable`. An active original XID returns pending without appending an
event. An identical result does not append another event. Once committed or
not committed is verified, missing local context or unavailable old XID
status leaves that verified fact in effect. Contradictory evidence appends
`conflict` and preserves the earlier verified event in history. Only
`not_committed` can transition to `cleared`, through the owner API.
`conflict` and `cleared` are terminal for these APIs.

Primary visibility of the exact immutable write set proves commitment when
PostgreSQL has discarded the historical XID status. An authoritative abort
and absence of corresponding or conflicting authority history are both
required for non-commit. An absent row, unavailable XID status or prepared
transaction cannot establish non-commit. A previously verified abort cannot
be cleared once authoritative abort status is unavailable.

The database-owning administrator can execute
`mrml_authority.clear_native_hold(uuid, text, text)` on the writable primary
with synchronous commit. The function requires the exact hold, administrator
attribution and a meaningful review reason. Under the account lock it repeats
the state, original-XID and partial-history checks before appending clearance.
It does not change execution authority, approval expiry, the account gate or
dispatch permission. Revived service mappings or new connections confer no
authority to reuse the original attempt.

## Crash windows and trust boundary

- Before hold commitment, a marker may exist without a matching journal entry.
  Retain the marker for review. A failed or uncertain hold commit never reaches
  the writer, including when a later recovery read discovers a durable hold.
- After hold commitment, a crash before or during the authority write leaves
  the account held. Native evidence and the remaining authority rows roll back
  together when the original transaction aborts. An interrupted snapshot
  replacement leaves the original or replacement marker on a filesystem
  honoring the fsync and rename guarantees.
- If the admission commits before acknowledgement or outcome recording, the
  restarted worker compares the original marker to the writable primary.
  Missing, inaccessible or corrupt context cannot establish a new verified
  outcome. Clearance of a previously verified abort still requires the live
  database rechecks. A journal or primary outage stops recovery. A recovery commit error leaves the hold
  active, whether or not its observation reached disk.
- After verified administrative clearance, the private marker remains until a
  separate disposition operation independently verifies the same cleared hold
  and context. It links the file to a hold-specific archive, fsyncs the
  directory, then unlinks the pending name and fsyncs again. A crash leaves at
  least the pending marker or the durable archive. An existing archive must be
  the same inode when both names exist. The database, which still forbids
  reuse of the original intent and request identities, determines eligibility.
- Marker versions 1 to 3 retain their existing readback formats. They are
  refused by the account recovery orchestrator and require separate review.
  Before any later service activation, review any legacy state directories
  for unresolved local markers. Revision 0019 cannot discover directories used
  by older workers.

The boundary trusts the database administrator, private service process,
private filesystem and configured connection to a single authoritative
PostgreSQL primary. It assumes durable PostgreSQL WAL and filesystem fsync,
and that any failover preserves acknowledged commits and fences the old
primary. It does not resolve a split brain, stale backup restore, untrusted
service-generated expected bytes, or primary identity substitution. PostgreSQL
full transaction IDs are cluster-local. The exact snapshot survives principal
or policy retirement because the readback excludes their mutable retirement
fields. A missing scope mapping instead prevents protected readback.

## Marker locking

The original worker keeps its existing directory lock from acquisition
through snapshot persistence and recovery, and calls the recovery helper
without taking that lock again. It requires the retained snapshot even when
the journal already contains a verified result. Standalone restart recovery
and marker disposition acquire the same nonblocking exclusive directory
lock. An independent directory can observe the database hold and pending XID
but cannot read a marker it does not have.

When present, the marker is opened without following links and the file's
owner, mode and inode are checked. Recovery holds the file lock through
database readback and outcome commitment. It checks the pathname's inode
before the recovery commit and again before returning. Historical readback
also holds its file lock across the primary read and rechecks the inode.
Disposition keeps the file and directory locks through validation and
archival and verifies the archive and pending names still refer to the
validated inode before unlinking the pending name.

## Effective privilege inventory

The service gains only three named EXECUTE grants in the existing acquisition
API schema, for ten protected signatures in total. The staged function owner
owns those APIs and receives SELECT plus column-limited INSERT on the new
ledgers and EXECUTE on the internal hold queries, transaction checks and
writer fence. The administrator
owns the ledgers, immutability and writer-fence triggers and clearance function.
Runtime, issuer and service have no direct recovery ledger access, clearance
EXECUTE or authority to bypass the fence. Reprovisioning removes stale grants,
including column ACLs, before restoring the allowlist. Both admission roles
remain NOLOGIN with no production CONNECT capability.

## Disposable verification

The focused native admission suite exercises structural BUY/SELL and exact
readback, independent directories with competing account attempts, direct
writer calls with absent or copied attempt authority, failed savepoint writes,
freshness under lock contention, original-XID liveness, uncertain hold and
admission commits, snapshot fsync failure, recovery commit interruption and
restart, loss of a previously verified marker, conflicting XID status and
exact authority history, discarded status, direct SQL transaction settings,
marker replacement and lock contention, privilege cleanup, clearance rollback,
and interrupted local archival. These tests substitute only synthetic
evidence and the reviewed test clock bounds, and bypass structural barriers
only inside the appropriate disposable fixtures.

## Maintainer deployment acceptance (2026-12-07)

The maintainer accepted `0019_protected_recovery` on `komplett/mrml` from
`0018_native_authority`. PR #56 merged at
`bdae71699bc16bb817df0cef2f325bad47cd4b2f` after review at
`a65e62ae2ca965c6cfed3b79ac07b503a3ec9d88`. Report schema
`mrml-0019-deployment-v1` recorded final status `deployed_and_verified`.

- The private 264,530-byte backup had a verified table of contents. Read-only
  preflight, network-isolated restore and rehearsal, migration and
  post-deployment verification passed on their first attempts. Historical
  preservation passed across the 21-table comparison inventory.
- Verification found ten protected API functions, six recovery helpers, one
  administrative clearance function, one final recovery fencing trigger, two
  recovery immutability triggers and seven original identity uniqueness
  indexes. The early guarded-writer fence was verified. The writer source
  was preserved apart from that fence.
- There were zero table, column, public API, schema or sequence ACL
  mismatches. Admission roles remained staged as NOLOGIN, direct service
  reservation access was denied, and both operational decision barriers
  remained active.
- The original historical diagnostic approval remained the sole approval.
  Counts were zero for recovery holds, recovery events, acquisitions,
  attestations, claims, reservations, native evidence, operational
  decisions, native OPEN decisions, policy definitions, policy approvals,
  principal bindings, service mappings and version-2 intents. The deployment
  involved zero approval issuances, policy activations and broker mutations.
- `komplett/mrml_a3_s3` remains at 0004. `ryzzie/mrml` remains at its accepted
  revision 0012, with later upgrades intentionally deferred. Private
  deployment artifacts remain outside version control.

This checkpoint accepts the schema deployment. Protected service deployment
and authenticated acceptance remain separate.
[3C.3A deployment architecture](MRML_E2C_2C3C3A_PROTECTED_SERVICE_DEPLOYMENT.md)
