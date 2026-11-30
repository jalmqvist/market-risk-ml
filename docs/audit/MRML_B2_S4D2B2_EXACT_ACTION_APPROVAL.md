# MRML B2-S4D2B2 — Authenticated exact-action approval issuance

## Implemented boundary

The protected launcher accepts only the fixed `issue` command for issuance.
The administrator-installed sudo policy authenticates the configured operator
afresh each time, before transitioning to the protected issuer Unix identity.
The launcher checks the issuer UID, foreground controlling terminal, and
protected configuration, code and credential paths. The sudo invocation
metadata must match the configured principal and fixed command. The
authentication boundary is the reviewed sudo/PAM policy and exclusive access
to the issuer identity and credential. UID, TTY and environment metadata
alone provide no authentication. The workstation administrator remains
trusted.

The authenticated invocation reads one committed intent UUID from the
terminal. It reconstructs the existing canonical v1 request, verifies the
fingerprint and stored columns, and checks the configured IG demo account and
EUR/USD Mini EPIC. It renders the full canonical request and asks the operator
to type a fresh action-specific challenge within the same invocation. Cancel,
interrupt, timeout or mismatch stops issuance. After confirmation it rereads
the intent and compares the presentation and close evidence. The invocation
has a single intent and exits after success or failure.

The rendering is of journal terms. Native dealing units, live quotes, stop
conversion and margin are outside this evaluation. For a CLOSE, the issuer
reuses the gate's full-close checks on a coherent read-only snapshot. A
separate committed CLOSE must match the attributed deal, instrument, opposite
side and full residual quantity in the existing journal evidence. It requires
its own reservation and fresh authenticated confirmation. Journal evidence
still needs independent operational verification before future admission.

## PostgreSQL persistence and recovery

Revision `0009_exact_action_approvals` adds immutable approval rows bound to
the intent and scope by composite foreign key. It records the reserved
authorization UUID, account, operation, canonical request and fingerprint,
authenticated operator, confirmation outcome and database timestamps.
Reserve a new UUID and use its canonical string as the committed intent's
`authorization_id`. A reservation provides no authority.

The issuer login has read-only journal access, approval readback and EXECUTE
on a parameterized, schema-qualified issuance routine. It has no approval
table DML, account UPDATE or execution-claim grants. The runtime receives no
new grants. The routine verifies scope, canonical request and fingerprint
against the stored intent, serializes issuance per intent and samples the
database clock after that lock. The database enforces the 60-second
presentation deadline, and sets expiry at five minutes from the start of
presentation. The terminal interaction also has its own 60-second monotonic
deadline, starting before intent selection.

Unique intent and authorization IDs preserve the original validity interval.
An identical duplicate reads back the original approval. Conflicting bindings
and expired originals fail. After an ambiguous commit the issuer discards the
connection and reads the exact reservation on a fresh connection. If the
original cannot be verified, the command stops for review without retrying the
write. No successor, replacement approval or extension is created by recovery.

## Operator-controlled rollout

1. Confirm the target is the platform database `mrml`. Back it up according
   to the PostgreSQL runbook. Use the maintenance identity to apply revision
   `0009_exact_action_approvals` and rerun
   `scripts/postgres/provision_roles.sql` on `mrml` only. Preserve the
   historical `mrml_a3_s3` database.
2. Install the reviewed launcher and non-editable application wheel in the
   protected deployment. Privately place `/etc/mrml/issuer/config.json` as
   root-owned, issuer-group-readable mode `0440`. Its only keys are
   `operator` (the configured local login) and `account` (the exact IG demo
   account). Use a separate issuer-owned mode-`0400` libpq passfile at
   `/etc/mrml/issuer/pgpass` for `mrml_issuer` and the loopback platform DB.
   Require SCRAM and verify that this login can reach only its intended
   database under the effective host policy. Separately authorize login
   activation and set a unique issuer credential using the maintenance
   procedure. Role provisioning by itself leaves a newly created issuer
   `NOLOGIN`.
3. Review and validate `deploy/local/approval.sudoers.example` with
   `visudo`. Verify that the new fixed command uses fresh operator-password
   authentication on each invocation and refuses noninteractive,
   redirected, remote or alternate-principal routes. Inspect applicable
   overrides, askpass, ACLs and alternate sockets. Only then install the
   rule through the workstation administrator. The existing issuer-check
   rule grants no issuance command.
4. Invoke `sudo -u mrml-issuer -- /opt/mrml/bin/mrml-local issue` only
   after the above checks and review. Keep intent, principal and account
   details private. To disable issuance, remove the new sudo rule, disable
   issuer login and terminate its remaining sessions. Retain immutable
   records. The migration refuses downgrade with approval history.

## Evidence and remaining limits

The maintainer reported the D2B1 dedicated identities, protected installation,
private runtime credential, database-only Mini status, tested path and Docker
denials, fresh prompts on consecutive issuer-check calls and refusals for
noninteractive operation, unexpected arguments and redirection. ACL coverage,
alternate sockets and broader session-boundary properties remain unverified.
The maintainer subsequently reported a successful platform database backup,
migration to revision 0009, role provisioning, updated root-owned application
installation, dedicated issuer database login and credential, and protected
issuer configuration sourced from the existing local demo account setting.
The effective issuer role can execute the issuance routine and SELECT approvals,
but cannot INSERT approval rows or execution claims. The fixed issue-specific
sudo policy parsed successfully. A fresh password prompt, an invalid-intent
refusal, noninteractive refusal, extra-argument refusal, redirected input/output
refusals, and zero recorded approvals were observed. These results have not
been independently inspected on the workstation. Consecutive valid issue
invocations, remote/alternate-principal denial, ACL/socket coverage, and a
positive authenticated issuance through the deployed command remain unverified.

Tests in this follow-up connect the real confirmation function to the real
issuer journal and an isolated PostgreSQL cluster, asserting immutable
scope/fingerprint/expiry and zero execution claims. The tests do **not** prove
workstation PAM authentication or successful deployed positive issuance.

Approvals have no consumer. Guarded admission, single-use consumption, broker
transport and live trading remain outside this change.
