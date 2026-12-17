# W3B protected demo operator runbook

W3B prepares R10 while preserving the R1–R9 boundaries. Use this runbook in
W4 on the single reviewed IG demo account and EUR/USD Mini. B3 and B4 each
need separate authority.

**Maintainer checkpoint (2026-12-12):** W4A/W4B are accepted on komplett
at migration 0037 and application revision
`6c673a14233d9924947c74c60300819b3648e7d2`. Both sockets and services
are stopped, both restricted database logins remain enabled and actual
execution is disabled. See the [deployment acceptance record](MRML_W4B_DEPLOYMENT_ACCEPTANCE_20261212.md).
The staging instructions below are retained for reproducibility, not a
request to repeat migration or provisioning on the accepted deployment.
W4C read-only broker acceptance was subsequently completed on 2026-12-14.
See the [W4C record](MRML_W4C_BROKER_ACCEPTANCE_20261214.md). Resume with
W4D operational preparation and separate authorization before arming.
No B3/B4 authority follows from W4B or W4C acceptance.

**RC1 acceptance update (2026-12-17).** The 0040 deployment and actual
protected demo lifecycle passed at PR #76's merged implementation. See the
[final acceptance](MRML_W4D_B4_4_ACTUAL_LIFECYCLE_ACCEPTANCE_20261217.md). The following instructions cover
the successor release. An accepted historical scope remains spent; never
reuse it or clear holds/slots to stage another experiment. A separately
reviewed fresh scope/installation is required, and general repeated
same-account execution is not supported. The earlier 0037 checkpoint above
is historical.

## Stage the consolidated deployment

1. Verify the reviewed application SHA, exact PostgreSQL cluster identifier,
   database OID and owner against the private deployment record. Back up
   the 0019 database and protected state, and inventory all markers and
   unresolved holds. Stop the admission socket and service after any
   in-flight operation and recovery work have been accounted for. Use the
   0019 administrator tooling to revoke the existing admission login before
   migrating. Preserve the marker and evidence directories.
2. On the dedicated database, run the reviewed release's
   `alembic upgrade 0040_empirical_close_override` as the migration owner and
   `psql -v ON_ERROR_STOP=1 -f scripts/postgres/provision_roles.sql` as the
   database-owning administrator. Both restricted services must be NOLOGIN
   before provisioning or reprovisioning. Run the exact catalog comparison
   on the staged database. Keep the 0019 inventory available for historical
   verification.
3. Install root-owned virtual environments from the same reviewed build,
   using `pip install '.[protected-demo]'` for admission. Confirm libcurl
   has the asynchronous-DNS feature via
   `python -c 'import pycurl; assert pycurl.version_info()[4] & pycurl.VERSION_ASYNCHDNS'`.
   Use the reviewed revision file, ownership checks and the service JSON
   templates. The service configs must agree on account identifier, scope
   UUID and the verified UID-to-principal mapping. Validate the single
   service-scope row and active principal bindings in the database.
4. Use the existing owner functions `publish_empirical_policy` and
   `approve_empirical_policy` in `mrml.broker.mini_policy_admin` with that
   account and `SUCCESSOR_CANONICAL` and `SUCCESSOR_SHA256` from
   `mrml.data.ig_empirical_policy`. Record the resulting policy ID privately.
   Require the exact applicable v0.1.1 approval (SHA-256
   `22f5e2ccd65f11b352e0691c225afe5cd9ae630337abe8e86fc47b5472ca502c`).
   Recognition of policy bytes is not operational approval. Ordinary and native operational
   decision barriers must both remain installed.
5. Give each service a nologin OS identity, its own exclusive credential
   group and a mode-0700 state directory. Keep both socket files root-owned,
   mode 0660, and accessible only to the reviewed client group. Each daemon
   independently checks the connected Linux peer UID. Install root-owned,
   mode-0640 configuration and credential files with the matching private
   service group. Admission credentials contain `database_password`,
   `ig_key`, `ig_username` and `ig_password`. Reconciliation credentials
   contain only `database_password`. Keep the separate launcher, issuer
   passfile and fixed fresh-password sudo rule. Use the template at
   `deploy/local/issuer.sudoers.example` for `issue-empirical`.
6. Use ordered PostgreSQL HBA rules. For each service role allow SCRAM only
   on the exact database and actual client source address, then reject
   all other addresses, Unix-socket connections and replication for that
   role before broader rules. Review that effective rules are loaded and
   verify denial with an incorrect password. Use the configured
   `verify-full` endpoint when the service is beyond loopback. Keep the
   HBA review and private connection evidence outside Git.
7. For each role invoke the root administrator module
   `python -I -m mrml.data.protected_service_admin` from the reviewed
   installation with the installed admission configuration. Run
   `stage-login ROLE` with the matching private database password and
   `login-status ROLE`. Review staged scope, identity and catalog, then run
   `enable-login ROLE` separately. Confirm the login state and use the
   OS and database checks above. Login activation grants access to the
   restricted database API while the actual-demo switch stays disabled.
8. Install the existing admission unit and its actual-demo drop-in and the
   reconciliation socket and service. Verify both units with systemd before
   start. Start their sockets. From the approved UID run `status` and
   confirm `active=false`, 20 available GETs for a fresh scope and both action
   slots unused. Verify an unmapped peer is refused, no broker session is
   opened, and reconciliation refuses an unknown attempt. Document exact
   HBA and cross-identity file denials. As root run
   `check-consolidated --socket-gid GID --runtime-user mrml-runner
   --unauthorized-user OUTSIDER` with the administrator module. Require
   the 0040 successor policy, scope, catalog, barrier, hold and disabled-state checks
   and both sets of installation, socket and effective access checks.
   Verify PycURL's one-second mutation
   and 1.5-second read caps in W4. If they cannot support safe operation,
   stop and obtain separate review.

## Arm and run one lifecycle

Use `python -I -m mrml.data.protected_service` for the socket commands below.
Before B3 review synchronized clocks, exact account and profile, flat
inventory, no unresolved hold, unused slots and the read-budget snapshot.
Any broker read checks need separate authorization. Establish a quiet
account-wide window before B3 after any such reads. Status and preparation
commands perform no broker HTTP.

Only after separate W4 authorization, the database-owning administrator
sets `approved_scope` to the verified scope UUID in the private owner psql
session. Match it against the service-scope row, account and active policy.
Run the following and require exactly one inserted row. The table trigger
takes the account lock. Recheck `status` for `active=true`.

```sql
BEGIN;
INSERT INTO mrml_authority.empirical_actual_demo_enabled(scope_id)
SELECT scope_id FROM mrml_authority.acquisition_service_scope
WHERE service_name = 'mrml_admission_service'
  AND scope_id = :'approved_scope'::uuid;
COMMIT;
```

1. As the restricted runtime identity, using its fixed private passfile,
   run `python -I -m mrml.broker.actual_demo_operator propose ACCOUNT OPEN SELL`
   or explicitly choose BUY. Record the intent UUID. This creates a draft
   intent. It grants no dispatch authority.
2. From the reviewed operator terminal, run
   `sudo -u mrml-issuer /opt/mrml/bin/mrml-local issue-empirical`.
   Enter `present`, `OPEN` and the intent UUID. Independently review
   account, side, quantity 0.10, conventional 100-pip stop, exact POST v2
   payload, wire digest, protected identity and prospective expiry. Reopen
   the issuer using `approve` only after that review and when ready to
   execute. Confirm the repeated exact terms and enter the challenge.
3. Run `terms INTENT` and `execute INTENT AUTHORIZATION` from the mapped
   operator UID. Record the returned attempt UUID. If the socket is lost
   or the result is ambiguous, query `status` for the attempt and hold.
   Preserve the state and do not resend.
4. Run `inspect ATTEMPT` and then `reconcile ATTEMPT` through the separate
   reconciliation socket. Admission collects protected native receipts
   using the original authenticated session. Reconciliation independently
   finalizes those receipts using its restricted PostgreSQL identity.
   Continue to CLOSE only for an expected, exactly attributed OPEN with
   the original full quantity and protection.
5. Wait for fresh read capacity before requesting CLOSE approval. Each
   complete leg needs 14 GETs including eight advance capture/preflight
   credits and six independent readback credits. The frozen cap is 20 GETs
   per 60 seconds. Failed credits can count through 20 seconds of usability
   and then another 60 seconds. The offline case waited 81 seconds after
   OPEN finalization before fresh CLOSE approval. Check `remaining_gets`
   again. The 120-second holding target is planning guidance only.
6. Obtain the exact attributed deal from `inspect OPEN_ATTEMPT` or
   `status`. Propose a full dependent CLOSE with
   `propose ACCOUNT CLOSE BUY --deal DEAL` after SELL OPEN, or SELL after
   BUY OPEN. Repeat independent `present` and `approve` for CLOSE and
   inspect the exact POST v1 payload with `_method: DELETE`, predecessor and
   expiry; stop if the physical method is native DELETE or the header is absent.
   Execute the
   new intent and reconcile the exact CLOSE attempt. Require terminal
   replay plus independently collected complete flat positions and orders.

A rejected OPEN, partial exposure, stop-triggered outcome, uncertain send,
or unattributed exposure requires operator stop and evidence review.
Retain the hold and original attempt. The protected finalizer may reconcile
if exact native evidence is already available. If evidence is insufficient,
escalate to the maintainer under the existing recovery procedure. Never
repair, resend, renew an expired approval, or close an unidentified deal.

## Deactivate and retain evidence

Using the same verified owner session and scope variable, remove the
reviewed switch row. Require exactly one deleted row for an enabled scope,
commit and confirm `active=false`. The trigger takes the same account lock
as dispatch.

```sql
BEGIN;
DELETE FROM mrml_authority.empirical_actual_demo_enabled
WHERE scope_id = :'approved_scope'::uuid;
COMMIT;
```
Treat any in-flight call of uncertain
disposition as held. Deactivation leaves historical reconciliation available.

To decommission a service, finish or explicitly account for outstanding
recovery first. Stop its socket to prevent new requests, then stop the
service and confirm both are inactive. Run `revoke-login ROLE`, followed by
`login-status ROLE`. NOLOGIN, password removal and CONNECT revocation deny
new connections. Existing sessions survive role revocation. A nonzero
session count requires investigating the remaining backend before declaring
shutdown complete. If an identified backend must be terminated, separately
authorize that action after recording its recovery disposition. Confirm
zero remaining sessions and retain all markers, records and approval
evidence. Revoke the reconciliation login only when authorized recovery is
complete or another reviewed recovery window is scheduled.
