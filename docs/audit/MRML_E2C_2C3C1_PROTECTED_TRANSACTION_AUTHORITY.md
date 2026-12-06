# E2C-2C.3C.1 protected transaction authority

The maintainer accepted 0017 on `komplett/mrml` on December 6, 2026.
Revision 0018 was exercised on disposable PostgreSQL.
[0017 deployment checkpoint](MRML_E2C_2C3B2_PROTECTED_ATOMIC_ADMISSION.md#maintainer-deployment-acceptance--2026-12-06)

## Protected API and principals

The database administrator retains ownership of schemas and tables.
Provisioning transfers the following three functions in
`mrml_acquisition_api` to the existing `mrml_admission_owner`.
They are SECURITY DEFINER with fixed `pg_catalog, pg_temp` search paths,
static qualified references and revoked PUBLIC execution.

| Signature | Operation |
| --- | --- |
| `native_open_inputs(uuid, uuid)` | Map the authenticated service to its one account, lock the account and return the exact eligible intent, original approval, policy and current normalized corroboration |
| `write_native_open(uuid, uuid, uuid, uuid, uuid, uuid, text, uuid, uuid, timestamptz, timestamptz, timestamptz, text)` | Independently reacquire the account lock and recheck all database facts, then write the native reservation, claim event, claim and decision in one statement |
| `read_native_open(uuid, uuid, uuid, uuid, uuid, uuid, uuid, uuid, uuid, text)` | Return the original fifteen-record snapshot only for the exact identity tuple and current service mapping on the primary |

The existing four acquisition signatures and their ownership remain.
The PostgreSQL service authenticates as `mrml_admission_service` throughout
acquisition, eligibility, writing and recovery. No database-owner connection
or role transition appears on that path. The function owner remains
`NOLOGIN` and owns only the seven named API functions. Neither admission
role can connect to the production database under the provisioned grants.
The service has API schema USAGE and exact EXECUTE only. It has no direct
table or sequence ACL, role membership, DDL or TEMP privileges.

### Added backing ACLs

Existing owner permissions for the four acquisition functions are retained.
The exact snapshot needs SELECT on complete immutable rows from accounts,
intents, approvals, claims, execution evidence, observations, reservations,
principal and policy relationships, native evidence and native decisions.
The service mapping has its existing read grant. The gate transition grant
covers only scope, revision and reason. Account locking needs EXECUTE on
`mrml_authority.lock_account(uuid)` and UPDATE on the account key column.
The immutable account trigger rejects actual account changes. INSERT for
reservations, evidence, claims and native decisions covers only the named
writer columns in the provisioner. History has no UPDATE, DELETE or
TRUNCATE grants. Foreign key and immutable triggers remain active.

Provisioning clears stale table, column, sequence, routine and schema ACLs
for the reviewed admission roles. It also clears PUBLIC column ACLs in
those schemas. Existing elevated-role, membership and unexpected ownership
checks remain. Runtime and issuer retain their prior access. The runtime
journal trigger now reserves the native operational claim reason and
`operational:` deduplication prefix for protected authority provenance.
Downgrade refuses once native decision history exists and removes the added
backing ACLs when empty, restoring the 0017 acquisition column grants.
[Exact provisioning SQL](../../scripts/postgres/provision_roles.sql)

## Admission and recovery

The worker collects authenticated native evidence before the lock and
retains its original process-monotonic origin. The scoped input function
resolves scope using `session_user` and the protected service mapping.
READ COMMITTED queries after the account lock reload the mapping, active
principal, exact original v2 approval and its currently applicable policy.
A previous claim, reservation or gate transition refuses the first OPEN.
There is no claim history to replay on an eligible path. Python reconstructs
the two current normalized observations with the existing gate decoder,
including digest, coverage, freshness and the combined collection window.

The existing native-v1 recorder writes in the same service transaction.
Its PostgreSQL-derived transaction tag cannot be supplied by the caller.
Python independently reproduces historical evidence and evaluates current
risk using the exact decoded policy. The protected writer reruns the locked
input query even when invoked directly. It requires the exact matching
native record and transaction tag, current flat normalized observations,
complete empty authenticated native inventories and enabled dealing
entitlement. It enforces approval, policy, principal, service, chronology
and fixed expiry bounds and validates reciprocal foreign keys before
returning. It exposes no independent reservation, event, claim or
decision operation. PostgreSQL independently rejects old, wrong-scope or
partial authority writes.

The native recording instant supplies the protected decision's original
database anchor. It is the database-derived time of the exact native row,
before the post-record risk evaluation. The reservation and decision use that
same anchor. The writer also checks the actual database times before and
after its writes against the fixed expiry. Existing administrator-only
rehearsals retain the reservation trigger's original timestamp behavior.
The worker still carries nested recorder samples forward, fsyncs the
original pending marker and the expected snapshot, verifies monotonic and
wall-clock progression, and submits COMMIT once. PostgreSQL commit-window
and first-OPEN checks remain active.

Version 3 markers select protected readback and retain the same fifteen
immutable records as version 2. Versions 1 and 2 retain their historical
administrator-side decoding and snapshot queries. The protected reader
requires current service mapping and agrees with all original identities.
Historical policy retirement and principal retirement do not invalidate
these records or revive their eligibility. A fresh physical connection
verifies the primary and compares exact snapshot bytes. Missing, mismatched
or unavailable reads preserve the original hold. Successful readback also
leaves it in place.

## Scope of verification

The protected process authenticates the Unix peer and the broker, retains
the original live clock and performs versioned policy decoding and current
risk checks. PostgreSQL verifies durable identities and relational and
temporal bounds. A compromised service credential can invoke the granted
APIs within its mapped account. The database cannot authenticate IG
observations or reproduce the original process clock from stored values.
The database administrator remains trusted.

BUY and SELL fixtures enable the staged service login only on disposable
PostgreSQL, remove the two synthetic structural barriers, and substitute
only the reviewed clock-quality fixture and seven already named empirical
gaps. Setup, fault injection, constraint inspection and historical-fixture
creation still use a disposable administrator. The actual admission and
readback transactions exercise the service's restricted signatures.
Production legacy and native decision barriers, both claim guards, all
seven E2B blockers and missing-clock-quality refusal remain active.

3C.2 must provide account-wide durable recovery holds, restart behavior,
scoped orchestration and controlled administrative clearance. A directory
marker alone cannot prevent a second worker rooted at a different directory
from attempting recovery-sensitive work. 3C.3 covers Linux identity and
credential isolation, authenticated read-only acceptance and quantitative
clock-quality assessment. There is no deployed service entry point, broker
mutation, maintainer 0018 migration or operational policy activation.
