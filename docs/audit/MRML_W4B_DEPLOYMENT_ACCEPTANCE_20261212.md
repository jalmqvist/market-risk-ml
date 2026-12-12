# W4A/W4B maintainer deployment acceptance — 2026-12-12

**Disposition:** W4A and W4B accepted on `komplett`. W4C (read-only
actual broker acceptance) is next and requires separate maintainer
authorization. Actual-demo execution remains disabled. No broker requests
or orders were made during this deployment.

This is a sanitized retrospective of maintainer terminal evidence and
reported operator checks, not a new test execution. Private account IDs,
scope/principal UUIDs, cluster identifiers, credentials and raw evidence
remain outside Git.

## Accepted baseline

| Item | Accepted state |
| --- | --- |
| Application | `6c673a14233d9924947c74c60300819b3648e7d2` (PR #69 squash merge) |
| PostgreSQL | 16.16, dedicated `mrml` database on komplett |
| Migration | `0037_empirical_actual_demo` |
| Operator / issuer | `/opt/mrml` |
| Admission | `/opt/mrml-admission` |
| Reconciliation | `/opt/mrml-reconciliation` |
| Policy | `mini-empirical-demo-policy-v1`, v0.1.0, BOUNDED_DEMO_LIFECYCLE |
| Policy SHA256 | `e51321b71a560724414884791164b24e05f1fe95e3cdd7f3d3a8913649ef53b5` |
| Service roles | Both LOGIN and restricted CONNECT enabled, independent SCRAM credentials |
| Actual-demo switch | Disabled |
| End-of-session units | Both sockets and both services stopped (maintainer confirmation) |

The deployment is restricted to the reviewed SEK CFD IG demo account and
EUR/USD Mini scope. Ordinary operational execution remains barred; no
ordinary operational policy or approval was introduced. The historical
`mrml_a3_s3` database remains at revision 0004 and ryzzie was not upgraded
in this session.

## W4A — Consolidated database deployment

- Confirmed the primary cluster/database identity against private deployment
  records, stopped admission, revoked its prior 0019 login and verified the
  staged catalog (13/13 checks).
- Retained private database dumps, cluster globals, HBA, installation,
  configuration, state and systemd backups. Recorded hashes and validated
  archive readability. This was not a full restore rehearsal.
- Upgraded 0019 to 0037 (18 migrations) and ran the reviewed role provisioner.
  Both protected service roles were initially NOLOGIN with no CONNECT.
- Verified both ordinary decision barriers, empty actual-demo switch and
  absence of protected action approvals, dispatch attempts and unresolved
  holds. Published and separately approved the exact frozen empirical
  policy; verified canonical bytes/digest against the reviewed source.
- All 17 staged consolidated database checks passed. Historical database
  normalized data-only dump hashes matched before/after; revision 0004
  was unchanged. No complete primary database record-by-record comparison
  or full restore rehearsal was performed.

## W4B — Installed runtimes and authentication

- Built the W3 application at PR #68 merge
  `58e3d9abae4f446d17f2dd38fb86b74f8cb195f8`. All 85 packaged
  application files matched source bytes, including both catalog inventories.
  Verified 21 wheel hashes, rehearsed independent offline installations,
  and installed root-owned environments with no symbolic links.
- Admission uses PycURL 7.49.1 / libcurl 8.24.0 with asynchronous DNS;
  reconciliation does not install PycURL. Both dependency checks passed.
  Actual network deadline behavior remains untested.
- Configured independent nologin Linux identities and private groups;
  preserved the verified scope, account, operator mapping and diagnostic
  policy/digest. Configuration/credential files are root-owned 0640,
  private state directories 0700. Reconciliation has only its independent
  database password. Own access and cross-service denials passed.
- Preserved the original seven admission HBA rules and seven general rules;
  added seven equivalent reconciliation rules before the general rules.
  All 21 rules parsed without errors; reload succeeded. The exact allowed
  database/client source is retained in the private deployment evidence.
- Independently staged SCRAM verifiers while NOLOGIN, then activated each
  role separately with the reviewed administrator command. Both roles
  authenticated through the intended host endpoint and observed the
  expected Docker client source. Incorrect password, historical database,
  maintenance database, replication, container Unix socket and container
  loopback were refused for both roles. All 18 effective checks passed.
  IPv6 and other source-address denials were inspected, not independently
  exercised. Final readback at this stage: both roles LOGIN/SCRAM/CONNECT,
  zero protected sessions, zero enabled scopes, zero empirical approvals,
  zero dispatch attempts.
- Installed the actual-demo admission drop-in and separate reconciliation
  service/socket definitions. Static systemd verification passed. Socket
  activation used the intended independent service UIDs. Both sockets
  root-owned, client-group mode 0660. No automatic startup was enabled.

## F-W4-01 — Consolidated verifier correction

The first installed `check-consolidated` returned 32/33 observed checks.
Only `reconciliation_installation` failed. Both runtimes had independently
passed installation checks. The verifier compared the admission process's
`sys.prefix` and module origin against both installation paths, so the
independent reconciliation check could never succeed.

[PR #69](https://github.com/jalmqvist/market-risk-ml/pull/69) separates
filesystem verification from current-process provenance and performs the
reconciliation provenance probe with its own isolated interpreter and
service identity. Ownership, permissions, ancestor, symlink and revision
requirements and administrator provenance remain enforced. No migrations,
policy or execution authority changed.

Reviewed head `f478e66685cc836a5d778cae2d3304f25ffe0db6`; all four
[CI jobs](https://github.com/jalmqvist/market-risk-ml/actions/runs/48998076880)
succeeded at that head. Codex reported 34 focused tests, 243 local UTC
PostgreSQL tests, 1,025 default tests passed (679 skipped), and 1,697
PostgreSQL tests passed (7 skipped). Initial non-UTC test failures remain
an unclassified test-environment observation, not an accepted timezone
capability. The regression uses fixture modules and simulated identities;
real deployment subsequently exercised both real identities and modules.

The corrected wheel was built from the squash merge. Exactly one of 85
application files changed; all 20 dependency wheels were byte-identical.
Both installed application trees matched all 85 wheel files, and both
configuration revisions were updated without changing other values.
The actual independent reconciliation probe passed. Prior artifacts and
private configuration backups were retained. No database or credential
changes were needed.

## Final W4B acceptance

At the corrected application revision:

- Authorized admission status returned OK, execution inactive, 20/20 GETs
  available, empty action slots and attempts, no unresolved hold, and 14
  GETs required for a full action.
- Reconciliation refused an unknown attempt without broker access.
- `check-consolidated` returned all **33/33 observed** checks, including
  independent reconciliation installation, both effective access
  boundaries, exact catalog, policy, scope, barriers and disabled execution.
- Both unmapped kernel peer UID tests returned `unauthorized` despite
  temporary effective socket-client group access. No persistent group
  membership or socket permission was changed.
- Maintainer reported the operator application upgrade, application byte
  parity, revision record, reviewed launcher installation, fixed
  `issue-empirical` sudo rule and offline CLI/issuer launch checks passed.
  Runtime and issuer passfiles and private identities were retained.
  No intent or approval creation was part of these checks. Full issuer
  database-backed presentation and issuance remain untested on this
  deployment. Existing administrator sudo authority is outside the
  restricted service trust boundary.
- Maintainer confirmed both sockets and services stopped at session end.
  Service database logins remain enabled; actual execution remains disabled.

No new broker contact, mutation, or empirical action approval was authorized
during W4A/W4B. The last explicit database action-count readback was zero
before final socket/launcher checks; no post-shutdown database query is
claimed here.

## Remaining release gates

W4C: separately authorize read-only IG contact. Reuse existing timing and
observation methodology; verify exact demo account/currency/instrument,
complete flat exposure and orders, quote/FX provenance and actual
observation timing under the frozen policy and reviewed transport. Check
clock synchronization, request/collection/receipt bounds and read budget.
The one-second mutation cap is not demonstrated by read-only testing;
retain that limitation until authorized lifecycle evidence. Do not arm
execution or create a substitute action to test a deadline. Record refusals
and discrepancies; stop for concrete blocking findings.

W4D: only after W4C acceptance and separate authorization, follow the
[operator runbook](MRML_W3B_OPERATOR_RUNBOOK.md) for one exact bounded
B3 OPEN and independently authorized B4 full CLOSE, with native attribution,
durable replay and independent final-flat evidence. Preserve holds and
never resend, renew or blindly close on uncertainty. The seven named
empirical blockers are not waived for ordinary operation. W4B does not
establish actual broker acceptance or production readiness.

W5: package rc1, retain sanitized evidence and limitations, and finalize
release instructions. No new architecture or general assurance work is
required absent a demonstrated release-blocking defect.

See [roadmap](../ROADMAP.md), [rc1 contract](../architecture/MRML_RC1_DEMO_LIFECYCLE_CONTRACT.md),
and [frozen empirical policy](MRML_RC1_EMPIRICAL_DEMO_POLICY.md).
