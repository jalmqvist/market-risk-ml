# E2C-2C.3C.3C diagnostic acquisition checkpoint

## Deployment baseline and provenance

The maintainer accepted 3C.3B offline deployment on `komplett/mrml` at
`0019_protected_recovery`. PR #57 supplied the reviewed implementation
`fb6386ded56d1b67357233cd3254b9929a297f04`. The installed bundle identifier was
`3031b6f3f34915b852d4c943caba5f9f86ad93419ad13e5ba24fadeba1f2dfd0`.
PR #58 records the root-owned installation, protected configuration, restricted
database login and systemd service/socket acceptance. The secondary workstation
`ryzzie` is deferred at 0012 and historical database `mrml_a3_s3` remains at 0004.
The subsequent local checks used the installed baseline without migration, HBA,
role or permanent installation changes.
[3C.3B deployment acceptance](MRML_E2C_2C3C3B_DEPLOYMENT_ACCEPTANCE.md)

The observations below come from the maintainer's December 7, 2026 local
investigations. The maintainer supplied sanitized findings and report identifiers.
The external combined harnesses and raw reports were unavailable for inspection.
Repository implementation tests use synthetic fixtures, mocked IG transport
and disposable PostgreSQL. Local deployment and empirical acceptance are
separate checkpoints.

| External harness | Purpose |
| --- | --- |
| 0.6.1 | Accepted offline deployment and service acceptance |
| 0.7 | Diagnostic-mode health acceptance |
| 0.8 | Restricted diagnostic intent creation and inspection |
| 0.8.1 | Sanitized runtime failure classification and read-only probe |
| 0.9 | First acquisition and independent native evidence inspection |
| 0.9.1 | Corrected inspection handling for potential pending protected state |

## L1A diagnostic-mode health accepted

Harness 0.7 reported `mrml_3c3c_l1a_diagnostic_health.json` at
`2026-12-07T20:04:37.480345+00:00`. All 13 deployed database checks
passed before and after, and all eight deployed authentication checks passed.
The harness verified the installed tree before application import, the exact
temporary systemd override, the service process identity and capabilities,
authorized health and unauthorized kernel peer refusal. Database health
returned `no_visible_hold`, the owner independently verified the exact service
scope mapping, and local protected state was clear.

There were zero version-2 intents before, during and after testing. The
maintainer held an execution-intent table fence during diagnostic startup and
released it after verified shutdown. The health-only run sent no acquisition
requests and preserved historical records and mappings. The maintainer
verified both units stopped, the socket absent, the temporary override removed,
original offline configuration restored, zero remaining protected database
sessions and disabled operational authority. Network traffic was untraced.
This establishes authenticated, scoped PostgreSQL health using the deployed
configuration and credentials. IG authentication remained unverified.

## L1B restricted diagnostic intent accepted

The v0.8 creation attempt produced no successful write acknowledgment.
Independent owner inspection found the intended row absent. The v0.8.1 read-only
probe localized the failure to `runtime_connect` with `OperationalError` and
no available SQLSTATE. The probe attempted no intent write. The maintainer
identified and corrected a local password issue without privilege or
architectural changes.

The retry probe report `mrml_3c3c_l1b_runtime_probe_retry.json`
(`2026-12-07T21:01:32.508180+00:00`) recorded a passing restricted runtime
probe, all 26 before/after checks passed and history preserved. The creation
retry report `mrml_3c3c_l1b_diagnostic_intent_retry.json`
(`2026-12-07T21:02:24.115204+00:00`) recorded exit code zero from the ordinary
restricted `mrml_runtime` journal subprocess. The owner independently
verified the commit and exactly one version-2 intent. All 26 before/after
checks passed and historical records were preserved aside from the authorized
insert. Operational authority stayed disabled, both units stayed inactive,
and zero protected sessions remained. There were no broker requests or HBA,
role or installation changes.

| Accepted immutable request | Value |
| --- | --- |
| Version and scope | 2, IG demo |
| Instrument and EPIC | EUR/USD Mini, `CS.D.EURUSD.CEEM.IP` |
| Operation, side and order type | OPEN, BUY, MARKET |
| Quantity and currency | 0.10 contracts, USD |
| Stop | 100 `CONVENTIONAL_PIPS`, guaranteed stop false |
| Force open and expiry | True, `-` |
| Request reference | `MRML3C3CL1B` |
| Idempotency key | `3c3c-l1b-first-diagnostic-v1` |
| Diagnostic-only authorization identifier | `diagnostic-only-no-approval-3c3c-l1b` |
| Canonical fingerprint | `c5eec65cdc2808e01144943cb2835f6cde48c886c727f5f7a096f17489c079d9` |
| Operational approval | None |

BUY was a fixed diagnostic choice. The diagnostic identifier carries no
operational approval and version-2 dispatch restrictions apply.

## L1C.1 acquisition refused, cause unknown

Harness 0.9.1 reported `mrml_3c3c_l1c_acquisition.json` at
`2026-12-07T21:16:12.452419+00:00`. All 13 pre-acquisition database checks
and eight deployed authentication checks passed. The maintainer verified the
accepted intent fingerprint, protected filesystem access and diagnostic
health, then created a persistent administrator-owned one-shot checkpoint.
Exactly one acquisition request was attempted through the authorized socket
client. It exited 1 with `refused`, at harness stage
`single_authenticated_acquisition`. The report classified interaction as
`authorized_single_acquisition_attempt_outcome_unverified`. IG
authentication, broker request outcomes, collection and native recording all
remained unverified. The earlier runtime password issue provides no diagnosis
for this refusal.

Both units stopped, the socket was absent, the temporary override was removed
and the original offline configuration was restored. There were no HBA, role
or installation changes.

## L1D.1 clean durable state verified

Harness 0.9.1 reported `mrml_3c3c_l1d_evidence_inspection.json` at
`2026-12-07T21:17:11.146711+00:00`. All 13 before-inspection and 13
after-inspection deployed database checks passed. The fingerprint matched.
The owner read back zero native evidence rows (`absent_at_readback`), empty
private state and a clear account recovery hold. History and mappings were
preserved, operational authority remained disabled, and zero protected
service sessions remained. Both units were inactive and the socket was absent.
The inspection made no broker requests or HBA, role or installation changes.
The readback leaves broker activity during L1C.1 unverified. The observed state
provides no basis for recovery, rollback or marker clearance. The inspection
explicitly withheld retry authorization.

## L1C.2 protected acquisition diagnostics

The L1B read-only probe demonstrated the value of bounded failure
classification. At L1C.1, the protected service's generic refusal left the
failure location unknown despite independent clean-state verification.
L1C.2 adds a terminal event to the local systemd journal for authorized
diagnostic acquisition failures while preserving the version-1 socket
contract. Access, schema, stage and recording classifications and sink
limitations are documented in the runbook.
[Protected service diagnostic runbook](MRML_E2C_2C3C3A_PROTECTED_SERVICE_DEPLOYMENT.md#protected-acquisition-diagnostics)

At the December 7 checkpoint deployment and authenticated acceptance were
pending. The following dated continuation records the December 8 results;
the first-attempt record above remains historical.

## Maintainer acceptance continuation (2026-12-08)

### Provenance and deployment upgrade (L1C.2A–F)

PR #59 reviewed merge: `dbaa4efa0015c6c5a73d553a22ad18cf38df52d1`.
Accepted upgrade bundle:
`50758281d32d1bb4c5ccaa12c28d5d403d2681e75f3da355332a8d38f5643af4`.
The original PR #57 installation and its historical acceptance remain distinct.
The December 8 maintainer reports and external combined harnesses were supplied
for review; they are not repository fixtures or independently repeated broker
experiments. Report names identify external retained artifacts, not tracked
files. Times below are report timestamps in UTC, not necessarily completion
times. Private inventories, credentials, receipts, markers, canonical account
evidence and raw broker payloads must remain outside Git.

| Stage | Harness | Acceptance finding |
| --- | --- | --- |
| L1C.2A | 0.10.0 | Reviewed bundle preparation; 24 artifacts, 22 retained from baseline |
| L1C.2B | 0.10.1 | Disposable installation rehearsal, 70 application files verified; temporary tree removed |
| L1C.2C | 0.10.2 | Protected upgrade; 70 application files, revision-only configuration update, rollback tree and original configuration retained |
| L1C.2D | 0.10.3 | Two offline service cycles, distinct instances, effective filesystem and authentication checks |
| L1C.2E/F | 0.10.4 | Actual diagnostic health, peer refusal, effective loopback fence and attributed journal delivery |

L1C.2E/F report `mrml_3c3c_l1c2ef_health_journal.json` (09:52:02.975492)
verified 26 before/after database checks and eight authentication checks.
Health produced no acquisition events. A single nonexistent-intent request
under an owner-held intent fence produced one attributed event:
`stage=intent_resolution failure=database_error recording=not_started retry_authorized=false`
(version 1). Same-UID local UDP probes outside the service cgroup reached
IPv4 loopback, local nonloopback IPv4 and IPv6 loopback; inside the service
cgroup only IPv4 loopback was permitted. No broker requests were requested.
This is effective local packet enforcement evidence, not a full network trace.
The temporary diagnostic override was removed and both units stopped. History,
intent, credentials and prior attempt were preserved; no native evidence existed.

### Authentication diagnosis and credential maintenance (L1C.3–4)

Harness 0.10.5 reported `mrml_3c3c_l1c3_acquisition.json` (10:04:55.072218):
one separately authorized request, exit 1, generic refusal, one attributed
version-1 event `stage=broker_authentication failure=authentication recording=not_started retry_authorized=false`.
Independent `mrml_3c3c_l1d2_evidence_inspection.json` (10:06:03.945309)
retrieved the same event and verified zero native evidence, empty private
state, clear account hold, unchanged history, zero protected sessions and
both units stopped. The precise HTTP rejection or response-validation cause
was not exposed.

Harness 0.10.6 manual comparison
(`mrml_3c3c_l1c4a_credential_comparison.json`, 10:24:52.997583)
found username mismatch but matching password and API key. Manual input
could itself be erroneous. Harness 0.10.8 instead used the explicit operator
dotenv reference. `MRML_IG_USERNAME` is the login identifier;
`MRML_IG_EXECUTION_ACCOUNT_ID` is the separate execution-account identity.
The correction report `mrml_3c3c_l1c4b_username_correction.json`
(10:36:22.374646) verifies username-only replacement, matching execution
account, unchanged other credentials and protected files, root/service-group
0640 metadata, root-private original backup and preserved attempt checkpoints.
Independent `mrml_3c3c_l1c4c_credential_verification.json`
(10:37:28.740769) verifies all four reference values match. Neither operation
accessed the database, started the service or contacted IG. Prefer explicit
operator-owned dotenv parsing without shell execution or credential export,
and retain explicit authorization for consequential operations.

### First successful protected native acquisition (L1C.5/L1D.3)

Harness 0.10.9 `mrml_3c3c_l1c5_acquisition.json` (10:42:59.770923)
records one authorized request, exit 0 and private acknowledgment receipt.
`mrml_3c3c_l1d3_evidence_inspection.json` (10:43:37.506821) independently
verifies exactly one committed native evidence record, canonical digest,
identity/scope, policy binding, recording transaction tag, recording window
and exact receipt binding. The accepted version-2 diagnostic intent is unchanged.
Both reports verify 26 database checks each; the acquisition verifies eight
authentication checks. The username-only correction followed by successful
authentication strongly supports the username discrepancy as the second
failure's cause; it does not retrospectively diagnose the first failure.

| Observation | Result |
| --- | --- |
| Authentication to recording | 1.072507 s |
| Capture span | 1.013433 s |
| Coverage | ACCOUNT_WIDE_SEQUENTIAL (not atomic) |
| Dealing enabled field, market v2/v4, positions, working orders | All available |
| Diagnostic outcome | Refused |
| Diagnostic refusal | clock_quality / missing |
| Operational authorization | None |
| Empirical blockers | 7 |
| Failure journal event | None observed |

Availability does not imply a particular field value or flat exposure.
No-event observation is not proof of success; durable evidence and receipt
binding establish acceptance. Broker traffic was not independently traced.
History was preserved except the one authorized native evidence insert.
Both earlier attempt checkpoints and credential backup remain preserved,
private state empty, account hold clear, zero protected sessions, both units
inactive/socket absent and offline configuration restored. No further
acquisition is authorized.

## L2A — Local and PostgreSQL clock observations

Harness 0.11.0 `mrml_3c3c_l2a_clock_quality.json` (12:34:43.298824)
obtained 61/61 valid read-only brackets over 119.901084 s, nominal 2 s
interval. PostgreSQL clock_timestamp() was bracketed by host wall-clock
readings; the interval is server timestamp minus local after/before times,
widened for microsecond resolution. All intervals include zero.

| Quantity (ms) | Min | Median | P95 (nearest rank) | Max |
| --- | ---: | ---: | ---: | ---: |
| Query outer elapsed | 0.317110 | 1.047456 | 1.186258 | 2.882591 |
| PG-minus-host midpoint | -0.208283 | 0.044439 | 0.076812 | 0.953831 |

Observed interval envelope [-0.878582, +2.394936] ms; not a confidence
interval or future bound. Maximum absolute wall/monotonic elapsed difference
was 0.003390 ms within queries and 0.000488 ms between samples; no wall
regressions observed. Reported clock resolution 1 ns is not accuracy.
PostgreSQL in local Docker shares the host clock; this measures agreement and
query overhead, not independent UTC accuracy. Linux monotonic time can also
be frequency-adjusted. Nine NTP status reads were synchronized but all reused
packet count 12 (one underlying status measurement).

## L2B — Broker timestamp, latency and conversion observations

Harness 0.11.1 `mrml_3c3c_l2b_broker_freshness.json` (13:26:43.783909)
completed 20 sequential v2/v4 observation pairs at nominal 15 s cadence,
one login and 40 market requests (41 observed HTTP attempts, all 200),
login account matched, no retries. This external research mode was separate
from protected acquisition; no protected service startup or evidence insert.
The request budget is harness-observed, not packet-traced. Local session
cleanup does not establish server-side session expiry or logout.

| Quantity (ms) | Min | Median | P95 (nearest rank) | Max |
| --- | ---: | ---: | ---: | ---: |
| v2 request duration | 57.685603 | 62.724084 | 90.988417 | 123.761092 |
| v4 request duration | 58.608956 | 62.729885 | 92.735223 | 95.848260 |
| Apparent v4 age at start | -17.856118 | 44.705839 | 601.211662 | 1342.527542 |
| Apparent v4 age at receipt | 42.711027 | 119.254108 | 664.493842 | 1404.709299 |

All 20 v4 timestamps distinct, no regression or future-at-receipt observation.
Three timestamps later than request start are consistent with an update
during flight given aligned clocks, but alignment is unproven. One timestamp
advance with unchanged best bid/ask does not prove a price change or define
the update semantics. Same-timestamp change counts of zero are uninformative
in this sample because no timestamps repeat. Sequential v2/v4 quote matches
19/20, FX matches 18/20. Pair 3 had equal best bid/ask but different USD base
exchange rates; the conversion timestamp cannot inherit the quote timestamp.
FX source timestamp is not established. Receipt brackets establish receipt
timing, not age of underlying source data.

Earlier C1-S3B observations (11/20 before refusal) included apparent ages
approximately 52–6488 ms, median 506 ms. Retain the earlier tail and quota
interruption; the newer maximum below 1.5 s does not establish a bound or
invalidate the earlier observation above the candidate 5 s threshold.
See [Mini execution empirical verification](MRML_E2C_2C1_MINI_EXECUTION_EMPIRICAL_VERIFICATION.md).

| NTP status metric | L2A | L2B |
| --- | ---: | ---: |
| Status reads | 9 | 22 |
| Packet count | 12 | 14 |
| Offset estimate (ms) | -2.715 | +1.543 |
| Network delay (ms) | 29.134 | 29.312 |
| Jitter (ms) | 5.301 | 5.133 |
| Root distance (ms) | 4.463 | 4.462 |
| Frequency (ppm) | -14.228 | -13.942 |
| Stratum | 2 | 2 |

All sampled statuses synchronized. Packet count advanced between studies,
not within either: repeated status reads are not independent NTP exchanges.
Both L2A and L2B reverified the single committed evidence, exact receipt
binding, 26 database checks each, preserved history, empty private state,
zero protected sessions and inactive units. Operational authority disabled.

## L2C — Empirical assessment and remaining authority requirements

The read-only authenticated deployment and timing investigations are accepted
on komplett only. Operational acceptance is not established. The observed
local timing environment is encouraging but the sample is short, on one
instrument/account and one session per broker experiment. No future upper
latency bound, continuous synchronization or broker-relative clock accuracy
follows. With host-minus-broker clock offset delta, apparent age at receipt
equals source age at delivery plus delivery latency plus delta (under the
assumed timestamp semantics). Neither local NTP status nor minimum apparent
age identifies a two-sided bound on delta. Production clock quality remains
unset; broker_relative_utc_error_bound_ms remains null.

| Active blocker | Evidence and remaining requirement |
| --- | --- |
| broker_session_expiry_unknown | One session lasted the approximately 285 s observation sequence; expiry and continuity through dispatch remain unverified. Require explicit session contract and conservative continuity/expiry handling. |
| mini_size_increment_unsupported | Manual web previews support candidate sizes including 0.10/0.11; REST increment semantics need broker contract or separately authorized bounded validation. |
| mini_rest_size_acceptance_unverified | No MRML REST order submission. Require controlled demo acceptance and exact reconciliation. |
| native_quote_scaling_unverified | Cross-source candidate scaling supported; verify native quote units against execution and confirmation. |
| broker_quote_update_freshness_unverified | Apparent-age and timestamp observations improved; source timestamp semantics and quantitative clock bound remain unresolved. |
| rest_protective_stop_conversion_unverified | Manual web stop evidence does not establish REST stop units/level; require separately authorized verification and reconciliation. |
| sek_execution_margin_unverified | Manual preview supports candidate margin scaling; REST execution-specific margin and conversion provenance unverified. |

All seven remain active. Missing clock quality independently refuses the
diagnostic assessment. Do not treat these empirical results as an approved
policy, authority record or broker mutation authorization.

### Proposed design decision before operational enablement

Distinguish source freshness (age of underlying broker value) from observation
freshness (local monotonic age since verified receipt). Investigate whether a
documented broker contract can establish the former and its relative clock
bound. If not, review whether a distinct, explicitly limited demo research
contract can safely bound observation freshness and exposure without claiming
source freshness. Such a contract requires separate architectural review,
policy/authority changes as appropriate, fail-closed tests, explicit residual
risk assessment and maintainer acceptance. It is not adopted here; never
silently substitute receipt time or invent clock quality.

Execution-specific blockers create a bootstrapping issue: they cannot all
be resolved by read-only tests. A separately reviewed, narrow empirical
demo protocol must resolve this without simply bypassing operational
barriers. No order is authorized by this document.

Next review the freshness contract and remaining blocker-resolution plan
before operational enablement. Protected reconciliation and full CLOSE
eligibility (2C.4), session continuity and dispatch safeguards (2C.5),
separately approved controlled demo OPEN (B3) and full CLOSE (B4) remain
pending. Reconciliation and continuity work may proceed offline without
changing the existing authority contract. Retain the three acquisition
attempt records, research checkpoint, immutable evidence and rollback
installation. Secondary workstation ryzzie remains deferred at 0012;
historical database remains at 0004. No new broker requests, deployment
changes or operational authority are authorized by L2C documentation.
