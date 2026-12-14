# W4D-B3 · Preflight and terminal non-execution

## Scope and evidence

This correction strengthens R1, R3–R7 and R10. R2 and R8–R9 remain
regression obligations. It adds no execution eligibility, broker request,
retry, marker archival or replacement experiment.

At 0038 the maintainer verified a committed actual OPEN decision, fence
and pre-send marker, with no committed preflight, outcome, read reservations
or final result. Both Python and the database require committed preflight
before mutation. The exact historical exception is unavailable. The leading
candidate reproduces offline with the six documented GET fields. The old
worker raised IGSessionError because an omitted login-only flag failed
the immediate GET check.

[Session v2 login and v1 session GET](https://labs.ig.com/reference/session.html)
and [account discovery](https://labs.ig.com/reference/accounts.html) provide
different evidence. Positive, well-typed login entitlement belongs to the
original generation. Native acquisition requires the enabled CFD account.
The immediate GET confirms the same client, account and SEK currency.
A conflicting or malformed optional entitlement echo fails closed. The
preflight summary labels both sources and SQL verifies the original capture.
There is no claim of an independently refreshed GET entitlement. The frozen
policy requires continuity, entitlement and current preflight without
specifying that GET must repeat the login field. Its bytes, digest, time
limits, read charges and risk checks are unchanged.

The protected worker reports failed phases to service stderr with the
worker-generated attempt UUID and remaining monotonic milliseconds. It
keeps dependency logging disabled. Phase codes distinguish marker commit,
continuity, transport, session validation, timing, SQL and preflight commit.
No exception text, broker fields or credentials are emitted.

## Independent recovery

The existing independent reconcile operation may finalize a disabled,
expired actual OPEN with the exact committed predecessor chain above.
A fresh READ COMMITTED snapshot after the account lock excludes in-flight
preflight commits. A late worker must reacquire that lock and pass the
pending hold, activation and deadline checks. The non-execution record and
admission recovery event commit together. Fresh primary readback is required
even after acknowledgement loss. The write is never automatically retried.

The result is `pre_transport_non_execution`. The admission committed, the
transport outcome remains `unrecorded`, the OPEN slot stays spent and the
private files stay in place. The independent service verifies the database
copy of the original admission manifest and dispatch bindings. It has no
access to the admission directory and makes no claim of a fresh filesystem
inspection. No broker observation, transition, rejection, deal or flat
inventory is inferred. A committed preflight permanently excludes this
classification. Missing transaction history or conflicting evidence blocks
new finalization.

The event's two snapshot columns are overloaded by the empirical terminal
paths: 0034 OPEN and 0036 CLOSE write the same canonical acquisition evidence
digest to both and their replay predicates require both to match that source.
0039 follows that convention, with the immutable non-execution row binding the
same digest to the dispatch attempt. This differs from 0019 ordinary recovery,
which hashes the primary snapshot and the supplied filesystem marker separately.
For this event, `marker_snapshot_sha256` is **not** a fresh marker observation.
The tests cover the paired source digest and preserved files.

Worker exclusion does not depend on inspecting those files. The finalizer takes
the dispatch account lock and checks a fresh READ COMMITTED snapshot, committed
admission, dispatch and marker transactions, an expired deadline, the disabled
actual switch and absence of preflight and downstream evidence. Dispatch phases
take the same lock and require the pending hold and valid deadline and switch;
send additionally requires committed preflight. A worker already in the
critical section finishes before the recovery snapshot; a late worker cannot
pass those predicates after finalization.

0039 adds one immutable relation and one restricted finalizer. Reprovision
and verify the 0039 inventory as part of a separately reviewed deployment.
Downgrade refuses to discard any non-execution result. Implementation
acceptance requires offline adapter and session checks, isolated PostgreSQL
race and refusal tests, migration round trips, 0038 issuance regressions and
full simulated OPEN/CLOSE independent replay. Deployment and operational
recovery are separate, outstanding maintainer decisions.

## Held-state deployment for the komplett incident

This is a proposed maintainer sequence, not authorization or evidence of
deployment or recovery. It applies only to the 0038 / `905fd00fd457f3a0700f5482b1d4b82879a2d5b2`
incident with attempt `212aca55-3193-4f5c-9149-db8e14a07f32`. Obtain separate
deployment and recovery authorization; stop on any unexpected state. Never
delete, move or recreate either ownership file, resend, enable execution,
or infer current broker inventory. Use private recorded connection settings,
paths, identities and backups, not credentials in commands or Git.

1. Verify installed SHA, 0038, cluster identifier, database OID and owner,
   account, scope, operator mapping, policy, disabled switch and the exact
   attempt, pending version-5 hold and spent OPEN slot. Inventory and back up
   the database and protected directories. The inventory's `unresolved`
   result is expected, not a clean inventory. Account for in-flight work;
   stop both sockets and services:
   `systemctl stop mrml-admission.socket mrml-admission.service
   mrml-reconciliation.socket mrml-reconciliation.service`.
2. With the **installed 0038** admission administrator and its private
   configuration, as root run
   `/opt/mrml-admission/bin/python -I -m mrml.data.protected_service_admin revoke-login ROLE`
   for each of `mrml_admission_service` and `mrml_reconciliation_service`,
   then `login-status ROLE` for each. Require NOLOGIN, zero remaining sessions
   and passing role/catalog checks. Revocation clears each password; it does
   not terminate an existing session. Do not proceed while sessions remain.
3. Install the reviewed candidate into both root-owned environments and update
   their revision files and private service configurations consistently.
   As the verified migration owner on the verified database, with the private
   `MRML_DATABASE_URL` and from the reviewed checkout, run
   `alembic upgrade 0039_empirical_pretransport`; as the database-owning
   administrator run `psql -v ON_ERROR_STOP=1 -f scripts/postgres/provision_roles.sql`
   on that same database. Both logins must remain disabled for provisioning.
   Verify the 0039 catalog, role attributes, exact scope and principals, policy,
   decision barriers, disabled switch, installation and filesystem isolation.
4. With the **new** installed administrator, run `stage-login ROLE` and then
   `enable-login ROLE` for each role; enter the corresponding private service
   credential interactively. Confirm `login-status ROLE`, SCRAM/HBA and access
   boundaries. These commands check scope and the exact catalog, not hold
   clearance; do not use the legacy `activate` command. Run
   `systemctl daemon-reload` and start `mrml-admission.socket` and
   `mrml-reconciliation.socket`; request status as the mapped operator.
   Run `check-consolidated --socket-gid GID --runtime-user mrml-runner
   --unauthorized-user OUTSIDER` with the new administrator. Require every
   check except `account_hold_clear` to be observed; that check must fail
   for the pending hold, so the command exits nonzero. No startup or
   provisioning predicate requires deleting markers or clearing that hold.
5. Before recovery require `active=false`, `slots.OPEN=true`, the exact
   attempt, `hold=pending`, `preflight_committed=false`, `outcome=unrecorded`
   and `unresolved_hold=true`; confirm expiry and absence of downstream
   evidence. Separately authorized, from the mapped operator UID run
   `python -I -m mrml.data.protected_service inspect 212aca55-3193-4f5c-9149-db8e14a07f32`
   and then **once**
   `python -I -m mrml.data.protected_service reconcile 212aca55-3193-4f5c-9149-db8e14a07f32`.
   Inspect uses the reconciliation socket by default. On refusal or uncertain
   response, stop and review fresh status and evidence; do not retry a write.
6. Require fresh status/readback of that attempt: `hold=committed`,
   `preflight_committed=false`, `outcome=unrecorded`,
   `final=pre_transport_non_execution`, `open_deal=null`; global status has
   `active=false`, `unresolved_hold=false`, and `slots.OPEN=true`. There is
   no CLOSE slot for this incident. The committed hold is retained, not
   cleared; the non-execution result permits `account_hold_clear` to pass.
   Re-run `check-consolidated` and require all checks observed. Preserve both
   files: the pending-file inventory still says `unresolved`, and the ordinary
   `check`'s `pending_marker_clear` (and its clear-marker restart check) cannot
   pass. They are retained historical custody, not fresh evidence of execution
   or a reason to waive normal fresh-scope acceptance. Record deployment and
   operational acceptance separately; neither follows from this proposal.

The disposable PostgreSQL regression constructs the hold at 0038 using
synthetic transport and the candidate worker, then upgrades, reprovisions,
restores restricted logins and reconciles through the service socket. It does
not reproduce the historical exception or test komplett's installed systemd
units, HBA, filesystem ownership or private credentials.

## Completing rc1 after independent resolution

* **Separate genuine demo account.** This avoids changing spent-slot
  invariants. It requires separate scope approval and independent verification
  of the actual broker identity, entitlement, SEK CFD terms, inventory, funds
  and policy. The database binds a unique provider/environment/account tuple
  (0005) and one admission service mapping (0012). A separate isolated
  installation or a reviewed cutover must preserve historical custody and
  access. Reverify both protected configurations, service credentials,
  operator and issuer bindings, policy approval, primary identity, state
  directories and deployment acceptance. Never alias the existing account.
* **Same account.** Terminal recovery leaves the 0038 issuance barrier,
  one-shot decision and hold, claim numbering, reservation revision,
  pending file and status semantics intact. A new experiment would require
  separate explicit authority and coordinated changes to those constraints,
  admission, predecessor selection and terminal replay. This needs a separate
  architecture decision. Neither option is authorized by this change.
