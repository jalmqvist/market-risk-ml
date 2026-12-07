# E2C-2C.3C.3B — Maintainer deployment and offline acceptance

**Checkpoint: 2026-12-07.** Local deployment and offline acceptance are accepted on the primary maintainer workstation. This is not authenticated protected IG acceptance, operational admission acceptance or pre-release acceptance.

## Baseline and evidence boundary

- Implementation: [PR #57](https://github.com/jalmqvist/market-risk-ml/pull/57), reviewed head `9ca9e06eb3bbdf4832a15cc8fe9dcae4150aa40f`, merged application revision `fb6386ded56d1b67357233cd3254b9929a297f04`.
- Database: `komplett/mrml`, PostgreSQL 16, `0019_protected_recovery`. Historical `komplett/mrml_a3_s3` remains `0004_ig_gap_revisit`. Notebook `ryzzie/mrml` remains at its previously accepted 0012 baseline; later upgrades deferred.
- Installation: CPython 3.12, Linux x86_64; reviewed offline wheelhouse, 24 artifacts (20 package wheels plus four deployment/revision files). Bundle identity `3031b6f3f34915b852d4c943caba5f9f86ad93419ad13e5ba24fadeba1f2dfd0`.
- Acceptance is based on maintainer-executed local harness reports reviewed during the deployment session, not a second independent execution on the host. The revision is an administrator-attested installation identity, not a signed build provenance claim.

See [3C.3A architecture and runbook](MRML_E2C_2C3C3A_PROTECTED_SERVICE_DEPLOYMENT.md) and [0019 deployment acceptance](MRML_E2C_2C3C2_PROTECTED_RECOVERY.md#maintainer-deployment-acceptance-2026-12-07). The staged-role observations in earlier dated records describe their respective checkpoints.

## Local acceptance sequence

| Stage | Local evidence (report basename) | Accepted result |
| --- | --- | --- |
| L1 inventory and host identity | `mrml_3c3b_inventory.json`, `mrml_3c3b_inventory_v2.json` | Host, primary database and published loopback endpoint reviewed; staged catalog and private legacy-state inventory checked; operator attested all known legacy directories listed. Not an exhaustive filesystem search. |
| L2A preparation | `mrml_3c3b_preparation.json` | Reviewed artifact preparation, source parity and offline dependency dry-run. |
| L2B.1 rehearsal | `mrml_3c3b_installation_rehearsal.json` (v0.4) | 24 artifacts verified; disposable installed runtime smoke passed; no persistent installation or role change. |
| L2B.2 installation | `mrml_3c3b_installation_report.json` (v0.4.1) | 9,785 tree entries checked; ownership, runtime smoke and static systemd validation passed. Units not started. |
| L2C.1 configuration | `mrml_3c3b_configuration.json` (v0.5) | Protected configuration and credential metadata/format validated; effective filesystem checks observed; staged catalog passed. No HBA or role changes. |
| L2C.2 provisioning | `mrml_3c3b_provisioning.json` (v0.5) | Private original HBA backup, restricted rules loaded, 5 staged and 8 deployed authentication checks passed, 13 deployed database checks passed; history preserved except two authorized mapping inserts. |
| L3 offline acceptance | `mrml_3c3b_offline_acceptance.json` (v0.6.1; successful report timestamp 18:12:57 UTC) | Two actual socket activations, peer authorization/refusal, offline acquisition refusal, distinct restart instance, final shutdown; before/after catalog and history verification. |

All report basenames are references to locally retained evidence, not repository files. Preserve the successful and failed reports and the exact harness versions privately.

### Installed runtime inventory

The rehearsal and protected installation reports agree on the following 20 package versions; pip 24.0 was also present as venv bootstrap tooling. This is the observed deployment inventory, not a new project lockfile or independent upstream package authenticity assessment.

| Package | Version | Package | Version |
| --- | --- | --- | --- |
| alembic | 1.20.1 | certifi | 2026.11.20 |
| charset-normalizer | 3.5.3 | idna | 3.21 |
| mako | 1.4.3 | markupsafe | 3.0.4 |
| mrml | 0.1.0 | numpy | 2.5.5 |
| pandas | 2.3.3 | psycopg | 3.3.9 |
| psycopg-binary | 3.3.9 | pyarrow | 21.0.0 |
| python-dateutil | 4.0.0 | python-dotenv | 1.2.4 |
| pytz | 2026.6 | requests | 2.34.2 |
| sqlalchemy | 2.1.10 | typing-extensions | 4.16.0 |
| tzdata | 2026.6 | urllib3 | 2.8.0 |

## Accepted deployment state

The root-owned runtime is installed under `/opt/mrml-admission`, with separate service and client identities/groups, protected configuration under `/etc/mrml/admission` and service-owned private state under `/var/lib/mrml-admission`. The reviewed service and socket units were verified as loaded with the offline launch command and no drop-in overrides. The diagnostic policy is canonical but unapproved; configuration and credentials were installed without printing their values. Credential format validation does not establish IG authentication.

The database role `mrml_admission_service` is now a restricted SCRAM-authenticated LOGIN with target database CONNECT; `mrml_admission_owner` remains NOLOGIN. A single reviewed demo scope and operator principal were registered. Seven existing HBA rules were preserved after the seven new service-specific rules proposed in configuration. Provisioning verified parsing/order, reload and authentication; original HBA remains backed up privately. Correct credentials and database identity passed; wrong password, historical and maintenance database access, Unix-socket and replication authentication were rejected. Private table access was denied. The scoped hold inspection reported no visible hold; independent owner checks verified the exact scope and absence of uncleared account holds. Null hold lookup alone does not establish readiness.

The 13 deployed checks cover database revision, exact service scope and active principals, hold clearance, function owner and service role attributes, runtime/issuer restrictions, ownership, privilege inventory, protected routines, claim/recovery guards, both operational decision barriers and absence of operational policy or approval. All passed before and after the offline cycles. History including both new mappings was unchanged during L3. No new migration was required.

## Actual offline execution

Both cycles demonstrated socket-activated execution under the dedicated service identity, observed process identity and capabilities, authorized operator health, unlisted kernel peer refusal, explicit offline acquisition refusal and empty private state. A distinct service instance was observed after restart. Offline health intentionally reported the database unverified; separate administrator and dedicated-login checks passed. Effective filesystem access checks were observed for service, operator, runtime and an unlisted peer granted client-group access only for the test process.

Final state: both units inactive, socket absent, zero remaining service database sessions. No automatic startup was enabled. No HBA, role or installation changes occurred during L3. No broker requests were reported during 3C.3B; zero orders have been opened or closed through MRML.

### Harness issues and recovery

- v0.4 installation stopped at terminal authorization with `UnsupportedOperation` before any changes. v0.4.1 completed installation.
- An outdated script copy initially exposed only v0.5 arguments; version-specific filenames and digest/help verification distinguished the artifacts before execution.
- v0.6 refused startup when systemd omitted unset execution hooks and environment-file properties. The host diagnostic confirmed those omissions and showed the expected loaded offline units. v0.6.1 accepted only the identified optional empty properties while retaining mandatory checks; actual offline acceptance subsequently passed.
- The first v0.6.1 attempt stopped during preflight with `OperationalError`, before startup. The exact cause was not established; a subsequent attempt passed. Do not attribute this definitively to an incorrect password.
- None of these failed attempts reported broker requests or database role changes. Preserve failed evidence rather than treating it as successful execution.

## Trust boundary and outstanding limitations

Root, PostgreSQL owner/administrator, unrestricted sudo and Docker-equivalent root are trusted. Effective isolation is from ordinary execution contexts, not from those administrators. Operator and ordinary runtime share a Linux UID on this workstation; kernel peer authorization cannot distinguish them. Consider separate identities before unattended or multi-operator deployment. The unlisted peer test established refusal for an actual distinct UID.

Network traffic was not independently traced; the reviewed offline command and refusal behavior were verified. Database health inside the offline daemon is intentionally unverified. The loopback IPv4 deployment and tested authentication cases do not constitute independent empirical IPv6 transport testing. The historical marker inventory is limited to known locations. Local clock synchronization observations do not prove a quantitative error bound relative to broker timestamps. Production clock quality remains unset.

Both operational decision barriers and claim guards remain active. All seven empirical blockers remain:

- `broker_session_expiry_unknown`
- `mini_size_increment_unsupported`
- `mini_rest_size_acceptance_unverified`
- `native_quote_scaling_unverified`
- `broker_quote_update_freshness_unverified`
- `rest_protective_stop_conversion_unverified`
- `sek_execution_margin_unverified`

The dedicated service login and unapproved diagnostic policy do not confer execution authority.

## Next checkpoint: E2C-2C.3C.3C

Leave both units stopped until separately authorized diagnostic-mode work. Proposed local sequence:

1. Verify diagnostic-mode startup and scoped database health without broker I/O.
2. Prepare one ordinary restricted, unapproved diagnostic intent for the reviewed IG demo EUR/USD Mini profile.
3. Separately authorize exactly one authenticated protected read-only acquisition.
4. Independently inspect committed evidence identities, canonical digest, scope, operator, native observations and diagnostic outcome before any subsequent acquisition. A missing response does not authorize retry; inspect durable evidence and preserve pending markers and holds.
5. Design bounded timing/freshness investigation only after the first end-to-end acquisition is accepted. Keep production clock quality unset until supported by separate evidence.

No operational policy approval, authority activation, broker order mutation or live account use is authorized by this checkpoint. The remaining platform-first sequence is 2C.4 protected reconciliation and full CLOSE eligibility, 2C.5 session continuity and dispatch safeguards, B3 one explicitly authorized demo OPEN, B4 one separately approved full CLOSE, then pre-release acceptance. No broader strategy integration is required for this sequence.

## Evidence retention

Keep credentials, private inventory, account identifiers, principal UUIDs, database/cluster identifiers, HBA contents and backups, raw reports, private state and local harnesses outside version control. This record includes only sanitized aggregate evidence and non-secret application/artifact identifiers. Any later deployment changes require fresh instance-bound verification; this dated acceptance is not a permanent guarantee of current host state.
