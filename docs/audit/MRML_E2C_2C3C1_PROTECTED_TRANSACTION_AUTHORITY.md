# E2C-2C.3C.1 protected transaction authority

The maintainer accepted 0017 on `komplett/mrml` on December 6, 2026.
Revision 0018 was exercised on disposable PostgreSQL before the
[December 7 workstation deployment acceptance](#maintainer-deployment-acceptance-2026-12-07).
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

Provisioning clears stale table, sequence, routine and schema ACLs for the
reviewed roles. It removes independent PUBLIC, runtime, issuer and both
admission-role column grants in the public and two protected schemas,
including grant options and delegations from those column grants. It then
restores the explicit allowlist, including the ordinary runtime column
grants on accounts, runs, orders and ingestion attempts. Existing
elevated-role, membership and unexpected ownership checks remain. The runtime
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

### Timestamp semantics

| Fact | Source and use |
| --- | --- |
| Native recording time | PostgreSQL supplies `native_evidence.recorded_at` during the protected recorder call |
| Current risk evaluation time | The protected process supplies `risk_evaluated_at` and the matching risk context after recording, using its original monotonic origin |
| Deadline anchor | The same-transaction native recording time anchors the reservation and decision's `decided_at`. An early anchor preserves the original chronology and never renews approval or capture freshness |
| Guarded write time | PostgreSQL stamps `guarded_write_at` after the temporal checks and immediately before the final native decision insert. The writer checks for regression and expiry across the remaining writes |
| Commit-window verification | PostgreSQL checks the immutable expiry and requires the deferred check to run at or after the guarded write time. The worker checks both clocks around marker fsync and before COMMIT |

The guarded write timestamp is the audit time of the protected write. A
future dispatch TTL still requires separate design and acceptance.
Administrator-only historical rehearsals retain the reservation trigger's
insertion timestamp and the original commit-window lower bound. Historical
decisions have a null guarded-write timestamp.

Version 3 markers select scoped readback and retain the same fifteen
immutable records, including the guarded-write timestamp for new native
decisions. Version 2 readback omits the added column to preserve existing
snapshot bytes. Versions 1 and 2 retain their historical administrative
queries. The protected reader requires current service mapping and agrees
with all original identities. Policy and principal retirement preserve
historical truth. A fresh physical connection verifies the primary and
compares exact snapshot bytes. All readback outcomes retain the existing
hold.

### Normalized exposure checks

The database selects the exact latest positions and working orders per
mapped account, using the gate's observation, recording and UUID order.
The writer reselects under lock and refuses different IDs, including
earlier valid reads. Existing observation CHECK constraints require the
correct kind and collection shape, start ≤ end ≤ observed for a recorded
interval, and payload membership consistent with the member count.
The writer independently requires complete account-wide collections with
present starts, no targeted deal, empty payloads and zero members. It
rejects an observation in the future, an exhausted individual 30-second
freshness budget and a combined interval outside the reviewed 10-second
bound. The fixed deadline remains bounded by the earlier collection start.
The worker still reconstructs canonical evidence and verifies both
observation digests, then independently evaluates current risk and
freshness using its original monotonic context.

Direct tests use the dedicated service login to record native evidence
and invoke the guarded write without the eligibility wrapper. They cover
scope, principal, policy and native digests, missing approval and retired
policy, stale normalized observation IDs, non-flat native exposure, missing
dealing entitlement, invalid deadlines and future, stale or incompatible
normalized windows. A positive case uses Python's trusted risk evaluation.
Refusal cases roll back the protected statement and can commit only the
original standalone diagnostic capture.

### Recording-window regression

The prior CI failure reproduced with the real production window check.
For monotonic origin `2.001`, `(origin + 30.0) - origin` evaluates to
`29.999999999999996`. The old injection could therefore fall inside
the exclusive 30-second window. A fixed ten-nanosecond regression could
also round away at a sufficiently large origin. The integration fixture
now advances beyond the actual capture budget and constructs a
representable regression based on the float spacing. A separate
controlled test verifies acceptance immediately below and rejection
exactly at a representable 30-second boundary. Production recording
limits and freshness comparisons are unchanged.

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
clock-quality assessment. The implementation verification covered disposable
PostgreSQL. Service deployment and operational policy activation remain pending.

## Maintainer deployment acceptance (2026-12-07)

On December 7, 2026 the maintainer accepted the local deployment of
`0018_native_authority` on `komplett/mrml` from `0017_native_admission`.
The report schema was `mrml-0018-deployment-v1` and the final status was
`deployed_and_verified`. PR #54 merged at
`859875a995b98b5c72729dc53fba2d080d484807` after review at implementation head
`21a1f298eca14ad2f344821f45bc4881f26a4efb`.

- The private 246,259-byte backup had a verified table of contents. Read-only
  preflight, network-isolated restore and rehearsal, workstation migration,
  and post-deployment verification passed on their first attempt. Historical
  preservation passed across the 21-table comparison inventory.
- Verification found seven protected API functions and zero effective table,
  column, public API, schema or sequence ACL mismatches. Admission roles
  remained staged as `NOLOGIN`, direct service reservation access was denied,
  and both operational decision barriers remained active.
- The protected claim-event trigger was active. The nullable
  `guarded_write_at` column and its chronology constraint were verified,
  with zero populated timestamps. The inventory included eight native
  decision foreign keys, three reciprocal native foreign keys, six native
  admission-related triggers, four native admission helpers and eleven
  account serialization triggers.
- The original historical diagnostic approval remained the sole approval.
  Counts were zero for acquisitions, attestations, claims, reservations,
  native evidence, operational decisions, native OPEN decisions, policy
  definitions, policy approvals, approval-policy bindings, principal
  bindings, operator principals, service mappings and version-2 intents.
- The deployment involved zero approval issuances, policy activations and
  broker mutations. `komplett/mrml_a3_s3` remains at 0004 and `ryzzie/mrml`
  remains at its accepted revision 0012, with later upgrades intentionally
  deferred. Private deployment artifacts remain outside version control.

This checkpoint accepts the database deployment. Operational admission and
broker dispatch remain disabled. All seven empirical blockers and the
production clock-quality refusal remain active. Zero broker orders have
been opened or closed through MRML. The next increment is E2C-2C.3C.2,
covering account-wide protected recovery, restart orchestration and
controlled administrative clearance.
