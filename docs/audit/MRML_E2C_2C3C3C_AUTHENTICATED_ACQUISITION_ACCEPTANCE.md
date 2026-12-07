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

Deployment and authenticated acceptance remain pending.
Build and rehearse a reviewed bundle update, preserve local records and
authority boundaries, deploy and repeat offline and health-only acceptance,
and verify journal delivery with a pre-broker refusal. Independently reverify
the accepted intent and clean acquisition state. L1C.3 requires explicit
authorization for one additional demo acquisition under a distinct attempt
identity, preserving the original one-shot checkpoint. L1D.2 independently
checks durable evidence and sanitized diagnostic events.

L2A local and PostgreSQL clock investigation, L2B broker timestamp and quote
freshness investigation, L2C empirical assessment, 2C.4 reconciliation and
CLOSE eligibility, 2C.5 session continuity and dispatch, B3 controlled demo
OPEN and B4 separately approved full CLOSE are pending.

Production clock quality remains unset. The seven empirical blockers remain
active.

- `broker_session_expiry_unknown`
- `mini_size_increment_unsupported`
- `mini_rest_size_acceptance_unverified`
- `native_quote_scaling_unverified`
- `broker_quote_update_freshness_unverified`
- `rest_protective_stop_conversion_unverified`
- `sek_execution_margin_unverified`
