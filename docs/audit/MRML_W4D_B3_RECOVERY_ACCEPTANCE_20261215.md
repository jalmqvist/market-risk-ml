# W4D-B3 · Maintainer recovery acceptance — 2026-12-15

## Disposition

**Accepted: migration 0039 held-state deployment and independent terminal
pre-transport non-execution recovery on komplett.** This closes the original
B3 incident, not the rc1 actual OPEN/CLOSE acceptance gate.

- Reviewed implementation: [PR #73](https://github.com/jalmqvist/market-risk-ml/pull/73),
  head `47038ab4feda3f6cb8bc207cb77bd48318e1d094`.
- Deployed merge: `634253826c2f44dc422a12eacfc7305aada5511b`.
- Primary database: `komplett/mrml`, PostgreSQL, revision
  `0039_empirical_pretransport`. Other databases and ryzzie are outside
  this acceptance.
- All three installed applications match the deployed revision.
- Actual execution remains disabled; the original OPEN slot remains spent.

## Incident and correction

On 2026-12-14 the actual-demo OPEN admitted native evidence, committed
protected admission, fenced the attempt and committed a pre-send marker.
The mandatory preflight never committed. The reviewed worker and SQL
send gate both require that predecessor before mutation. The absence of
the predecessor, with the original worker excluded, establishes that
the deployed mutation path was not invoked. The operator's subsequent
IG web inspection corroborated this; it is not fresh native reconciliation
evidence.

The historical exception was not recovered. Offline reproduction established
a deterministic external-interface discrepancy compatible with the failure:
GET /session v1 need not provide the login-only `dealingEnabled` field.
PR #73 corrected entitlement provenance (strict positive v2 login in the
original generation, enabled CFD account evidence, immediate v1 GET identity
and currency continuity), with refusal of conflicting echoes. It added
sanitized phase diagnostics and independent terminal non-execution recovery.
The frozen policy bytes, risk limits, timing windows and read budgets are
unchanged. See [corrective design](MRML_W4D_B3_PRETRANSPORT.md).

The final [CI run 49391223046](https://github.com/jalmqvist/market-risk-ml/actions/runs/49391223046)
passed test, postgres, mpml-runtime and acceptance on the exact candidate.
PostgreSQL: 1,715 passed, 7 skipped, 806 warnings, 1,196.07 seconds.
The two earlier stale exact-inventory assertions were corrected with
additional restricted-function privilege assertions; no production change
was made in that final commit.

## Held-state deployment acceptance

The maintainer verified the primary cluster/database identity against the
previous deployment, with both services and sockets inactive, NTP
synchronized, and zero remaining protected database sessions.

A root-private custom-format database backup and protected-state archive
were made before migration. Archive inventory, complete database archive
decode and checksums passed. This was an integrity check, not a restore
rehearsal. Both original marker files were retained byte-for-byte.

The deployment used password-preserving NOLOGIN staging, rather than
password revocation and restaging; both SCRAM verifiers were retained.
Migration and provisioning were completed while the services were stopped
and both restricted logins disabled. No recovery result was created by
migration. Admission, fence and marker XIDs 1606, 1608 and 1609 remained
committed, with the original hold pending and preflight/outcome absent.

The wheel SHA-256 was
`9570212b979669f11b95e0d8c408feef670eb23ab89f37040dcd7997c85a138d`.
Each of the three environments passed dependency checks and 87/87
installed-package byte comparisons. Only the revision value was changed
in the protected service configurations; credentials and HBA/systemd
definitions were not changed.

An initial administrator login-status command returned a sanitized
failure. Supplying the administrator's private temporary passfile resolved
it; the authenticated configuration, installation, primary identity,
scope and all seven catalog checks passed without application or database
changes. Both restricted service logins were restored through the installed
administrator, and all four protected units became active.

The new non-execution finalizer's ACL granted non-delegable EXECUTE to
`mrml_reconciliation_service` only; effective EXECUTE was denied to runtime,
issuer and admission service. The held-state consolidated check returned
32/33 observed, with exactly the expected `account_hold_clear` failure.
Independent inspection confirmed the exact pending attempt, no committed
preflight, unrecorded outcome and disabled actual execution.

## Independent terminal recovery

On 2026-12-15 the mapped operator invoked the independent reconciliation
operation once. The result was recorded at 10:07:16.0873 UTC
(11:07:16.0873 CET) by the restricted reconciliation service.
Fresh independent inspection and protected status confirmed the result.

| Field | Before | After |
| --- | --- | --- |
| Hold | pending | committed |
| Final | null | pre_transport_non_execution |
| Unresolved hold | true | false |
| Committed preflight | false | false |
| Transport outcome | unrecorded | unrecorded |
| Attributed deal | null | null |
| OPEN slot | spent | spent |
| CLOSE slot | absent | absent |
| Actual execution enabled | false | false |
| Remaining GETs | 20 | 20 |

The original admission remains historically committed. The independent
terminal result resolves its hold without fabricating a transport outcome,
broker rejection, deal, opening result or gate transition. The finalizer
does not perform broker HTTP requests. It uses the original committed
database bindings, account serialization, expired deadline, disabled
switch and absence of downstream evidence to exclude subsequent send.
The paired recovery-event digests match the canonical acquisition source,
not newly observed filesystem snapshots.

Final consolidated verification returned exit code 0 and **33/33 observed**,
including `account_hold_clear`. Independent read-only PostgreSQL inspection
confirmed the terminal result, exact hold and principal bindings, marker
XID 1609, source digest equality, committed original transaction status
and both recovery-event digest comparisons.

| Durable evidence | Count |
| --- | ---: |
| Historical approvals | 2 |
| Decisions | 1 |
| Claims | 1 |
| Reservations | 1 |
| Attempts | 1 |
| Markers | 1 |
| Committed preflights | 0 |
| Transport outcomes | 0 |
| Reconciliation reads | 0 |
| Opening results | 0 |
| Broker transitions | 0 |
| Terminal non-execution results | 1 |
| Enabled execution rows | 0 |

Both historical filesystem marker checksums matched after terminal recovery,
after consolidated acceptance and after independent database inspection.
They remain in place. Ordinary clear-marker inventory/restart acceptance
is not claimed for this spent scope.

## Evidence custody and limitations

Maintainer local evidence: `~/mrml-deployment/recovery-0039/`.
The checkout, pre-migration evidence, shutdown, backup, provisioning,
installation and authenticated administrative verification are recorded in
logs 01–17 (including 14b). Terminal acceptance is recorded in
`18_terminal_recovery.log`, `19_final_acceptance.log` and
`20_terminal_database.log`. Original marker checksums and the backup
location are recorded locally. Raw protected evidence, account identifiers,
credentials, private marker contents and database dumps are not included
in this repository record.

This is actual deployed recovery acceptance, not evidence of an actual
successful OPEN, CLOSE, current flat broker inventory, or renewed authority.
The original attempt cannot be resent. No replacement experiment or
same-account lifecycle multiplicity was implemented.

## Remaining rc1 work

W4D remains outstanding: a separately authorized successful actual OPEN,
independent attribution, separately approved exact full CLOSE, independent
flat verification and terminal replay. W5 packaging follows.

Preferred next feasibility investigation: a genuinely separate IG demo
account and isolated deployment, preserving the original recovery database
and protected state. Verify account availability, identity, SEK CFD terms,
policy and deployment bindings before choosing this route. This is a
preference, not authorization or evidence that another account is available.
If infeasible, separately review the minimum same-account continuation
mechanism; do not reset slots, delete markers, alias the old account, or
introduce arbitrary replacement limits merely to complete rc1.

The release contract and general architecture remain unchanged. No general
hardening or repeated-trading programme is required by this checkpoint.
