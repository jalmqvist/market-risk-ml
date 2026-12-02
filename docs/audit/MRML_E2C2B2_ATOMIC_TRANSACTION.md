# E2C-2B.2 parked atomic admission foundation

The maintainer accepted 0013 on `komplett` at merge commit
`63fb126fde55382d5480b64434c7767716125fa7` with result
`deployed_and_verified`. The 143861-byte private backup passed its TOC check
and a network-isolated restore and migration rehearsal. Execution and gate
history and the original diagnostic approval were retained. Reservations,
claims, acquisitions, attestations, operational decisions and scope mappings
were empty. Eight account serialization triggers and both reciprocal
constraints passed checks. Both admission roles remained staged.
`mrml_a3_s3` remains at 0004 and `ryzzie` remains at its accepted 0012 baseline.

## Principal binding and privileges

`mrml_authority.operator_principals` binds a scope UUID and exact protected
issuer label to a nonzero authenticated Linux-peer principal UUID. Each label
and principal has one binding per scope. The database administrator
provisions it. The label, principal and scope are immutable. Retirement may
only change an active row to inactive. Administrators prelock the account
before making this change, and the update trigger independently enforces the
same lock for direct SQL. A retired label cannot be reassigned or reactivated.

An administrator-owned, fixed-search-path AFTER INSERT trigger snapshots an
active binding to `mrml_authority.approval_principals` only for a newly inserted
approval with authenticated database session user `mrml_issuer`. Revision
0013 takes the account lock before protected issuance reaches the trigger.
The snapshot binds the original scope, authorization and exact issue and
expiry timestamps. A replay or a later configuration change cannot bind a
previously unbound approval. Historical approvals and authorized diagnostic
issuance without an active binding remain available to their existing
workflows. The old no-stop diagnostic approval remains ineligible.

The decision references the same principal through the issuance snapshot and
the protected acquisition attestation. Principal retirement must also be
checked under the account lock at evaluation. No application role receives
principal table privileges or new function execution grants. The trigger
functions are inaccessible to PUBLIC. The existing acquisition API retains
its ownership and execution grants. Neither admission role can log in or
CONNECT under normal provisioning. Downgrade refuses to discard any binding,
issuance snapshot or decision history.

## Transaction and evidence

The protected acquisition service uses a persistence helper that requires a
caller-owned transaction and never commits. Its existing acquisition-only
workflow still owns its transaction and pending marker. No production service
or database function exposes the atomic write or readback transaction.
The test-only kernel switches to the protected login for the real capture
function and uses disposable fixture-owner capabilities for its other SQL.
That fixture removes the 0011 decision check only in its test database.

The fixture derives the operator from Linux peer credentials, owns all UUIDs,
uses the reviewed canonical evidence projection, and acquires mocked broker
evidence before locking. It uses bounded lock and statement waits at READ
COMMITTED. After taking the account lock it reloads the committed intent,
mapping, principal and unused approval, recovers the gate, and compares
normalized stored and authenticated exposure. The initial OPEN requires flat
exposure and an empty claim history, including preparatory claims. The
existing diagnostic OPEN checks are shared with E2B, whose public result
remains REFUSED or INCOMPLETE. The fixture policy and profile identifiers
are constants only in the test module. The fixture explicitly substitutes
only these E2A blockers:

- `broker_session_expiry_unknown`
- `mini_size_increment_unsupported`
- `mini_rest_size_acceptance_unverified`
- `native_quote_scaling_unverified`
- `broker_quote_update_freshness_unverified`
- `rest_protective_stop_conversion_unverified`
- `sek_execution_margin_unverified`

The conditional E2A blockers still cause refusal. These cover disabled or
missing dealing permission, unverified CFD or SEK account facts, missing
available funds, a non-tradeable market, unavailable or reported-delayed
prices, unsupported native order rules, and missing native size, stop or
margin rules. Unknown future blockers also cause refusal. The substitutions
exercise transaction structure with mock data and do not establish eligibility.

The fixture inserts a new acquisition and attestation, a new E1 reservation
using the decision UUID, then the claim event, claim, and reciprocal decision.
It validates deferred constraints before commit. An already committed
acquisition or reservation cannot be attached. Version 1 of the decision
manifest uses typed position and working-order observation identities and
digests bound by scoped foreign keys, existing policy and profile identifiers,
and separate exposure and monotonic deadline bounds. Existing acquisition
manifests and digests, exact approval, and 0013 temporal and reciprocal
constraints remain in force. The supporting observations corroborate the
protected acquisition. They convey no independent broker provenance.

The reservation trigger assigns the decision time. The fixture checks
freshness after account contention and before capture persistence. It compares
successive process-monotonic samples at full clock precision. The decision
uses the minimum of the original approval expiry, stored exposure expiry,
acquisition wall deadline and remaining monotonic age anchored to the assigned
decision time. After claim and decision insertion, constraint validation,
exact snapshot construction and durable marker synchronization, it checks
database wall time and process-monotonic age again immediately before COMMIT.
Time regression or expiration before submission rolls back the complete
write set. Expiration during or after a valid COMMIT preserves the decision
and the original consumed approval and expiry. There is no dispatch TTL.

Operational claim events are inserted while the account lock is held as part
of the fixture write. Ordinary historical evidence insert privileges are
unchanged. An unlinked legacy event supplies no new operational claim. The
first-OPEN guard remains active throughout the rehearsal.

## Recovery rehearsal and deferred work

The fixture reserves the E2C-2A pending marker exclusively in a private
directory before writing. It atomically replaces the marker with a versioned
expected snapshot, syncing the file and directory before commit. An unwired internal
readback helper implements the marker sync and exact primary comparison. The
snapshot retains database-assigned timestamps and exact immutable JSONB text
without parsing financial numbers into floating point values. Failure to
persist the expected context aborts the transaction. An uncertain commit
invalidates the original connection and reads through a separate physical,
read-only connection on the writable primary. The scoped comparison covers
the decision and linked authority rows, intent, observations and principal
issuance snapshot. Positively verified exact state returns the original identity with its
original expiry. Readback leaves the existing pending marker intact, including
after a successful match. It performs no unlink, marker replacement or
directory sync. A crash or restart before a future protected clearance
protocol leaves subsequent writes held, and exact readback can be repeated.
Missing or conflicting state, an unavailable primary, and marker I/O errors
also hold for reconciliation. No recovery path retries a write. Marker
clearance remains deferred to a separately reviewed protected service
lifecycle.

Operational eligibility and a production protected database readback endpoint
remain deferred.
E2C-2C must verify Mini quantity and precision, quote scaling and timestamps,
stop conversion and rounding, serialized terms, SEK margin and funds, risk,
protected reconciliation, session continuity, and broker-state race bounds.
A protected accepted-and-attributed predecessor is required before designing
operational CLOSE. Successive claims and dispatch remain disabled. The
dedicated PostgreSQL server remains post-pre-release infrastructure work.

## Final review and verification (2026-12-02)

[PR #46](https://github.com/jalmqvist/market-risk-ml/pull/46) was independently
accepted at reviewed head `190e3a6afbe12217fd3233fdcca1d4a6a4c06dd5` and
merged as `f8e3ef99d21c1eeaa6659e3a3a98e38ef0c4088c`. Review accepted the
final check of PostgreSQL wall time and process-monotonic freshness after
recovery-context synchronization and immediately before COMMIT, non-destructive
exact readback that retains the persistent hold, and the explicit seven-blocker
test-only substitution policy. Adverse and unknown E2A blockers refuse the
write set.

Reported local verification at the reviewed head:

| Check | Result |
| --- | --- |
| Full disposable PostgreSQL 16 suite | 1,021 passed, 7 skipped |
| Focused integrity, contention and recovery | 80 passed |
| Default suite | 747 passed, 281 skipped |
| Pinned MPML checks | 30 passed, 1 expected failure |
| Ruff lint and formatting, mypy and Git diff | Passed |

The separate [GitHub CI run](https://github.com/jalmqvist/market-risk-ml/actions/runs/46961017866)
passed the test, PostgreSQL and MPML runtime jobs.

## Maintainer deployment acceptance (2026-12-02)

The maintainer's `mrml_0014_deployment_report.json` records schema
`mrml-0014-deployment-v1` and status `deployed_and_verified` for the
`komplett` platform database. The accepted chain through 0011, 0012 and
0013 concluded with the upgrade from `0013_account_integrity` to
`0014_admission_principals`. The 160516-byte private backup passed its TOC
check. The network-isolated restore and migration rehearsal returned
`restored_upgraded_provisioned_and_verified`. The rehearsal used Alembic
offline SQL executed on the isolated restore.

- Historical execution and gate history were preserved. The historical database
  `mrml_a3_s3` remains at `0004_ig_gap_revisit`.
- Account integrity, authority, protected API and principal checks passed.
  The report counted 10 serialization triggers, two reciprocal constraints
  and four new principal/context decision foreign keys.
- Both admission roles remained staged and NOLOGIN. Reservation service
  grants were denied.
- One original diagnostic approval was retained. Reservations, claims,
  operational claims, acquisitions, attestations, operator principals,
  approval principal bindings, service/account mappings and operational
  decisions were all zero.
- The deployment issued no approvals, created no reservations or claims,
  and made no broker mutations.

`ryzzie` remains at the accepted `0012_protected_acquisition` baseline with
empty authority tables and staged roles. Its later upgrades are intentionally
deferred and are outside the E2C-2C critical path. Deployment acceptance
verifies the parked database foundation. Operational eligibility and the
protected service still require separate acceptance.
