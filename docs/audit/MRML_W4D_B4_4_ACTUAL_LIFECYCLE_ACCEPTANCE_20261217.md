# W4D-B4.4 — actual protected demo lifecycle acceptance

Date: 2026-12-17. **W4 empirical acceptance passed.** This is a sanitized
record of maintainer-reported observations, not a new independent test run
by the document author. No credentials, account identifiers, cluster IDs,
scope/principal/intent/approval/deal IDs, or raw broker payloads are included.

## Reviewed implementation and deployment

- PR #76 merged implementation: `c979425a3f489419d2bcdf9d44b14f2a4f044429`.
- Final development head tested: `cfbcbb5bc56d45961ebe47eb5f27e2508fdeb3aa`.
- Full local disposable PostgreSQL suite: **1,776 passed, 7 skipped,
  853 warnings** in 33m 30s. The skips concern external MPML parity/integration.
  The focused final correction passed 122 tests. It updates test revision
  detection and the newer downgrade guard expectation, not production
  authority; the older 0039 guard is unchanged and that updated test no
  longer independently exercises it.
- PostgreSQL 16, fresh isolated cluster at
  `0040_empirical_close_override`; all three installed applications at the
  reviewed merged implementation. Exact catalog and packaging verification
  were completed during B4.3. Consolidated actual installation: **33/33**
  checks observed.
- Separate staged restricted SCRAM logins, effective host source/account
  restriction, incorrect password, maintenance DB, replication, container
  Unix socket and loopback denials observed. Both unmapped kernel peer
  requests refused. Wrong state-directory override precedence was corrected
  before starting the services. Prior experimental volumes and state were
  retained, stopped and backed up; archive readability was checked, not a
  full restore rehearsal.
- Reviewed successor policy v0.1.1 explicitly published and separately
  approved with SHA-256
  `22f5e2ccd65f11b352e0691c225afe5cd9ae630337abe8e86fc47b5472ca502c`.
  Recognition/publication/approval do not constitute action authority.
  Ordinary operational decision barriers remain in place.

## Actual bounded demo lifecycle

The maintainer explicitly accepted a fresh isolated experiment on the same
sole available IG **demo** account, with historical spent scopes preserved.
Initial web inventory showed zero positions and zero working orders. A
protected 0.10-contract EUR/USD Mini SELL OPEN with an ordinary
100-conventional-pip stop and an independently presented full BUY CLOSE
were each explicitly approved using the protected interactive issuer.
The approved successor CLOSE physically used POST on the fixed demo
positions endpoint, VERSION 1 and `_method: DELETE`; the body targeted the
exact attributed OPEN deal, opposite direction, MARKET, FILL_OR_KILL and
numeric 0.10 quantity. No retry, fallback or external manual closure was
reported for this successful experiment.

| Observation | OPEN | CLOSE |
| --- | --- | --- |
| Independent exact-action approval | Yes | Yes |
| Policy | v0.1.1 | v0.1.1 |
| Physical method/version | POST v2 | POST v1, _method: DELETE |
| Preflight committed | Yes | Yes |
| Durable dispatch outcome | acknowledged | acknowledged |
| Independent reconciliation reads | 6 | 6 |
| Native final attribution | expected | expected |
| Durable hold | committed | committed |
| Action slot consumed | Yes | Yes |

The read-only final database evidence returned exactly two dispatch
attempts, both under the successor digest. The CLOSE result referenced the
original reconciled OPEN and native confirmation reported ACCEPTED, CLOSED,
SUCCESS and FULLY_CLOSED for the exact deal and quantity 0.10. Complete
native inventory contained **zero positions and zero working orders**.
Gate transition: CLOSING_RESOLVED. Independent read-only terminal replay
returned expected, identical persisted source digest and
`recovery_pending=false`. Both slots remain consumed. Final protected
status was inactive with no unresolved hold in the new scope, and
enabled-execution row count was zero. The maintainer subsequently
corroborated the flat demo account in the web interface (no open positions).
Final archive and service shutdown instructions were supplied; their
completion is not attested by this record.

## Release boundary

This completes the actual-demo empirical gate for W5 packaging of rc1.
The successful experiment does not establish a general live platform,
arbitrary-input decoder equivalence, general multi-account/asset execution,
automatic retry, repeated use of a spent scope, stop amendment, partial
close, strategy-driven execution or research performance. New actual
actions require separate authorization; no authorization follows from
publication. Historical unknown outcomes and pending holds are not
reclassified; same-account fresh-installation experiments are not
successor admission in previous journals. The two original native DELETE
HTTP 400 causes remain unidentified; the demonstrated POST override is
not an explanation of the original rejection. Do not waive unresolved
holds, reset slots or replay a mutation. Retain private historical and
current experiment evidence outside Git.

See the [lifecycle contract](../architecture/MRML_RC1_DEMO_LIFECYCLE_CONTRACT.md),
[operator runbook](MRML_W3B_OPERATOR_RUNBOOK.md) and
[B4.3 investigation](MRML_W4D_B4_3_IG_CLOSE_METHOD_OVERRIDE_20261215.md).
