# E2C-2C.3C.2 account-wide protected recovery

Revision `0019_protected_recovery` implements the recovery boundary for the
parked native Mini OPEN path. Verification uses disposable PostgreSQL 16,
a dedicated service login and synthetic broker evidence. Maintainer deployment
and operational acceptance are pending. The accepted workstation revision
remains 0018. Both decision barriers, both claim guards, all seven empirical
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
   authority path and stage the same protected writes. The native decision
   insert trigger requires the matching pending hold, full current transaction
   ID and original request identities, even for direct use of the 0018 writer.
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

The account row lock serializes establishment, protected authority writes,
recovery classification and clearance. SQL after obtaining that lock uses
READ COMMITTED snapshots. The protocol releases the lock before the
worker performs any other broker or operator interaction. While writing,
the bounded marker fsync and existing precommit checks are inside the
original transaction.

## States and clearance

| State | Evidence and consequence |
| --- | --- |
| `pending` | A durable hold exists and the outcome is unresolved. A live original transaction, including one that has not taken the account lock, cannot be classified as rolled back. Lock timeout leaves the prior state in effect. |
| `committed` | Original context matches and the fifteen-record primary snapshot exactly equals the retained bytes. The hold remains pending the 2C.4 reconciliation lifecycle. |
| `not_committed` | PostgreSQL reports the full original XID aborted. Under the account lock, there is no corresponding decision, native evidence, claim, reservation or claim event, including partial records found by original IDs and authority relationships. The hold still excludes admission. |
| `conflict` | The marker disagrees with durable request context or exact readback, or partial authority history prevents a conclusion. The state is retained for separate review. |
| `unverifiable` | The original context or expected snapshot is unavailable, or transaction evidence is insufficient. New observations can establish a verified result when original evidence becomes available. |
| `cleared` | The database owner explicitly cleared a verified abort. The hold and event history, original identities and prior authority records remain intact. |

Current state is derived from the latest event revision, or from the original
hold when it has no events. A negative decision lookup alone proves nothing.
Non-commit requires both the primary's reported abort and the exclusion of
matching and conflicting history. A transaction that ended without an
authoritative abort status remains unresolved if it produced no exact readback.
A prepared transaction is still potentially active. If PostgreSQL has discarded
transaction status for an old XID, ordinary non-commit clearance is unavailable
even when an earlier observation found an abort.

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
  Missing, inaccessible or corrupt context never permits clearance. A journal
  or primary outage stops recovery. A recovery commit error leaves the hold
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

## Effective privilege inventory

The service gains only three named EXECUTE grants in the existing acquisition
API schema, for ten protected signatures in total. The staged function owner
owns those APIs and receives SELECT plus column-limited INSERT on the new
ledgers and EXECUTE on the three internal query helpers. The administrator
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
restart, marker loss and conflict, privilege cleanup, clearance rollback,
and interrupted local archival. These tests substitute only synthetic
evidence and the reviewed test clock bounds, and bypass structural barriers
only inside the appropriate disposable fixtures.
