# E2C-2B.1 account serialization and relational integrity

PostgreSQL revision `0013_account_integrity` builds on `0012_protected_acquisition`.
The execution scope remains IG demo, the configured SEK CFD account and EUR/USD
Mini `CS.D.EURUSD.CEEM.IP`. The PostgreSQL decision check still rejects every
insert. The 0008 first-OPEN claim guard remains active. E2B outcomes remain
`REFUSED` or `INCOMPLETE`.

## Account-affecting writers

The roles below refer to the normal provisioner. The migration/database owner
can perform maintenance subject to the same triggers and constraints during
ordinary DML. Existing immutable tables reject UPDATE, DELETE and TRUNCATE at
the database boundary.

| Table | Writer and permitted DML | Existing account lock | Snapshot effect and 0013 enforcement |
| --- | --- | --- | --- |
| `execution_accounts` | `ExecutionJournal._ensure_account`, runtime INSERT | New account creation by unique scope tuple, no existing row to lock for INSERT | Existing account identity cannot change. Verified provider/environment/account tuple resolves the immutable UUID. Runtime keeps its existing column-level UPDATE on `id` for row-lock syntax. The immutable trigger rejects actual UPDATE. |
| `execution_intents` | `ExecutionJournal.create_intent`, runtime INSERT | Journal locks existing account, account FK also takes a key-share lock | Creates a new exact immutable intent. Prior selected intent and its operation, fingerprint and scope cannot change. Missing required intent fails closed. No added lock trigger. |
| `execution_evidence` | Journal append, conflict recording and preparatory claim event, runtime INSERT | Journal locks account, direct SQL relies on scoped intent FK | Standalone event cannot add a claim or change the event or baseline already linked by identity. Gate recovery reads broker observations and assessments. Existing event binding and immutability remain. |
| `execution_claims` | `ExecutionJournal.claim_dispatch` / `GateJournal`, owner INSERT, runtime SELECT | 0007 gate trigger and journal lock | Claim alters hold and outstanding-claim state. Keep 0007 lock and 0008 READ COMMITTED/first-OPEN guard. New nullable provenance and deferred FKs preserve existing rows. |
| `execution_approvals` | `ApprovalJournal.issue`, issuer invokes protected 0009 function as owner, owner INSERT | Intent-specific advisory lock, no account lock | Changes approval availability. Account lock in direct insert trigger. Protected issuance takes the account lock first and samples the original confirmation window after both locks. Original expiry still derives from confirmation start. |
| `execution_reservations` | `ReservationJournal.reserve`, owner INSERT | 0010 trigger uses READ COMMITTED and row lock before revision and time checks | Changes authorization availability and scope/revision occupancy. Keep 0010 insert trigger, unique keys, and clock-assigned decision time. |
| `broker_observations` | `ObservationJournal`, runtime INSERT | Python locks scoped account | New reads can supersede exposure or supply newer reconciliation evidence. Insert trigger locks exact scope for direct SQL and application writes. |
| `broker_assessments` | `ObservationJournal` reconciliation, runtime INSERT | Python locks scoped account | New assessment can change recovery and supersede a prior assessment. Insert trigger locks scope. Existing manifest constraints still apply. |
| `broker_assessment_inputs` | `ObservationJournal` reconciliation, runtime INSERT | Python locks account while writing the assessment and inputs | Replay uses the whole manifest, including inputs written to an existing assessment. Independent insert trigger locks scope and existing composite FKs verify both parents. |
| `broker_gate_transitions` | `GateJournal` restrictions and resolution, runtime INSERT | 0007 trigger and Python lock | Advances gate revision and changes recovery. 0013 enforces READ COMMITTED and exact scope before the existing revision validator. |
| `acquisition_service_scope` | Database administrator INSERT, UPDATE, DELETE | None | Changes protected eligibility. Row trigger locks the bound scope for INSERT, same-scope UPDATE and DELETE. In-place reassignment and TRUNCATE are rejected. |
| `trusted_acquisitions` | `record_capture` as admission function owner, or database owner, INSERT | Existing scope binding and FK | Raw acquisitions carry `UNTRUSTED`; the protected pair supplies eligible evidence. Insert locks scope and protected capture rechecks the service mapping after the wait. Existing exact IG/demo broker account binding stays in force. |
| `acquisition_attestations` | `record_capture` as admission function owner, or database owner, INSERT | Existing scoped FKs | Completes protected provenance. Insert locks scope. The protected routine checks capture freshness after acquisition insertion and again after attestation insertion. |
| `operational_decisions` | Decision insert rejected for every role | No successful writer | Shipped barrier is retained. The scoped insert trigger also covers test-only structural write sets. |

Legacy runs can be referenced by an intent's optional run FK. Run state and
market-data tables supply no gate or admission authority. Existing foreign
keys restrict removal of referenced rows and have no cascading journal write
paths. Account, intent and event identities remain immutable. The new
locking does not extend to legacy strategy or market-data writers.

## Lock order and privileges

Use `public.execution_accounts.id` and `FOR UPDATE` at READ COMMITTED. Take
the lock before gate or policy checks and read a fresh snapshot in a
subsequent command. The new trigger functions have a fixed
`pg_catalog, pg_temp` search path and qualify the application objects. Their
administrator owner can take the row lock without widening account table DML
grants. PUBLIC has no EXECUTE on them. Runtime, issuer and both admission
roles receive no added authority or lock-helper grants. The issuer function
retains its existing owner and grants. The acquisition API retains the
existing staged function owner and service EXECUTE grants. Both admission
roles remain NOLOGIN without CONNECT.

Take the account lock before dependent writes and, for protected issuance,
before the existing intent advisory lock. An admission transaction uses one
account. An administrator replacing a mapping across scopes must prelock
both account UUIDs in ascending order in a separate command before deleting
and inserting the mapping in one transaction. Other multi-account maintenance
transactions must prelock distinct account UUIDs in the same order. Trigger
row order in bulk SQL is unspecified. A row UPDATE or DELETE may already
hold a mapping tuple lock when its trigger waits on the account. Follow the
prelock order for administrative mapping transactions, keep lock waits
bounded, and roll back failed transactions. PostgreSQL can abort a deadlock
in unordered maintenance SQL. A trusted administrator can deliberately
disable enforcement and remains part of the trusted computing base.

## Relational bindings

A claim with NULL `operational_decision_id` is historical or preparatory. The
column is migration-owned and omitted from `ClaimRow` so supported older
journal revisions use the same ORM. Existing claim identity, scoped intent,
dispatch event, baseline evidence and positive unique per-account claim number
remain intact. Downgrade takes exclusive table locks and refuses if any
decision or non-NULL operational provenance exists. Representable 0012
history is preserved.

The two deferred composite foreign keys bind scope, intent, claim UUID and
decision UUID in both directions. The decision's own UUID is non-NULL, so a
historical claim cannot satisfy the reverse relationship. Other keys bind
the exact same-scope, same-intent acquisition attestation, reservation UUID
and authorization, gate revision and `decided_at`, and approval issue and
expiry timestamps. The previous approval operation and fingerprint and
same-scope predecessor bindings remain active. Scoped composite foreign keys
bind the acquisition's original capture completion and validity deadline, and
the attestation's original timestamp. Both supporting timestamps must be
finite. The decision must satisfy
`captured_at <= attested_at <= decided_at < expires_at` and stay within the
original approval and acquisition deadlines. The ordering applies when a
decision references the pair. Historical administrative acquisitions and
attestations retain their timestamps and remain representable at 0012 and
0013, including pairs that fail the decision ordering. Unique identities
enforce one use of each original authorization, acquisition, attestation,
reservation and operational claim.

These foreign keys establish consistency at constraint check and commit.
E2C-2B.2 must create a new reservation in the protected admission transaction
and must never attach an existing E1 reservation, even when every field
matches. Approval consumption, stable operator principal binding,
same-principal evaluation, protected admission, lost-commit recovery,
dispatch markers and Mini execution verification remain deferred.

D2B2 persists an issuer-configured operator string. E2C-2A records the UUID
resolved from the authenticated Linux peer UID. The future stable principal
binding must be controlled by an administrator and scoped changes must use the
same account lock as admission. Caller labels cannot supply this binding.
Existing diagnostic approvals retain their historical meaning.

## Verification boundary

PostgreSQL fixture-owner DDL removes the decision barrier only in disposable
structural tests. The production-shaped test runs the normal migration and
provisioner and separately checks the original decision and claim barriers.
Synthetic acquisition tests use mocked IG transport. The maintainer's
`ryzzie` and `komplett` installations are outside these tests. The dedicated
PostgreSQL server remains post-pre-release infrastructure work.
