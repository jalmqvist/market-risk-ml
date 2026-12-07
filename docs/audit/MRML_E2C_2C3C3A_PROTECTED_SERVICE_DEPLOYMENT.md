# E2C-2C.3C.3A protected service deployment architecture

3C.3A supplies the diagnostic socket entry point, protected configuration,
systemd examples, administrative procedure and offline acceptance tooling.
Revision 0019 supplies the database contract. 3C.3B covers installation and
offline acceptance on the maintainer's Linux host. Separately authorized 3C.3C
covers authenticated read-only IG acceptance and clock-quality investigation.
The operational decision barriers, claim guards, seven empirical blockers and
production clock-quality refusal remain active.
[0019 deployment acceptance](MRML_E2C_2C3C2_PROTECTED_RECOVERY.md#maintainer-deployment-acceptance-2026-12-07)

## Service and terminal protocol

The installed module `mrml.data.protected_service` accepts one newline-terminated
UTF-8 JSON object per Unix stream connection and closes it after one response.
The maximum frame is 1,024 bytes including the newline. A request must contain
exactly one of these field sets.

| Operation | Request fields | Successful result |
| --- | --- | --- |
| `health` | `version: 1`, `operation: "health"` | Status, offline or diagnostic mode, configured revision, process instance and UID, local marker status and database check status |
| `acquire` | `version: 1`, `operation: "acquire"`, canonical nonzero `intent` UUID | Original acquisition, request, session and attestation UUIDs |

The service checks the actual connected socket's Linux `SO_PEERCRED` UID
against the protected map before reading a request. The native acquisition
service rechecks the peer when acquiring. Duplicate keys, extra fields,
caller-supplied identity and unknown operations are refused. Replies use fixed
error codes and contain no broker payloads or driver exception text. The
terminal client also validates response shape. A worker handles one request at
a time and rejects additional accepted connections as busy. The listener
backlog is small. Frame reads have an absolute three-second budget and writes
are bounded. A stalled worker causes the process to exit after the request
budget rather than dispatch overlapping work. Shutdown stops new work and
gives the in-flight worker its remaining budget. A timeout or disconnect gives
the client no basis to retry a potentially recorded acquisition.

Health never calls IG. The example unit starts offline and inspects credential
metadata only. Offline acquisition is refused before database or IG work.
In diagnostic mode the entry point calls only the existing
`ProtectedNativeAcquisitionService`, which uses the fixed IG demo gateway
and EUR/USD Mini. Production clock-quality remains unset. The server checks
database identity and observes a scoped admission hold before collecting.
The exact configured account and scope must match the committed intent
resolver before IG authentication. A null hold lookup can also indicate no
mapping, so the owner checks the mapping independently. The diagnostic
acquisition holds no account-wide admission authority.

```sh
/opt/mrml-admission/bin/python -I -B -m mrml.data.protected_service health
```

Later, during separately authorized 3C.3C only, start the unit with the
reviewed `--enable-diagnostic` override and issue exactly one explicit request
with `acquire REVIEWED_INTENT_UUID`. The client does not automatically retry.

## 3C.3B installation and credentials

These steps apply in a separate, operator-controlled maintenance window.
Root, the PostgreSQL owner/administrator, users with unrestricted sudo, and
anyone with effective root through Docker are inside the trust boundary.
The unit is intended to isolate the service from the ordinary runtime and
operator identities.

1. As root create a dedicated system user and group `mrml-admission`, with
   no interactive login and no administrative groups. Create a separate
   `mrml-admission-client` group and add only intended operator UIDs.
   Operators must not belong to the service's credential group.
2. Build a wheel from the reviewed clean commit and review the dependency
   artifacts. Install that wheel and reviewed dependency wheels into a
   root-owned virtual environment at `/opt/mrml-admission`, using
   `python3 -m venv --copies` and pip with a reviewed local wheelhouse
   (`--no-index --find-links`). Keep system site packages disabled.
   Remove a venv-generated `lib64 -> lib` compatibility link in the new
   installation if present and verify the installed interpreter and imports
   still work. The tree check expects regular files and directories with
   root ownership and no group or world write access. Write the reviewed
   40-character commit followed by a newline to root-owned, read-only
   `/opt/mrml-admission/REVISION`. This is an administrator-attested
   installation revision, backed by review of the wheel and dependency
   artifacts. A writable checkout or user venv is unsuitable.
3. Create `/etc/mrml/admission` as root with group `mrml-admission` and
   mode 0750. Populate `service.json` using the example and install it as
   root with service group and mode 0640. Set the exact reviewed demo account,
   execution account scope UUID, operator UID-to-principal map, database
   connection, reviewed install revision and canonical diagnostic policy.
   Use `encode_policy` and `policy_digest` from the native evidence contract
   on the reviewed diagnostic policy. The JSON string must contain the exact
   canonical policy bytes. A diagnostic policy file grants no publication,
   policy approval or execution authority.
4. Install `credentials.json` separately as root with service group and
   mode 0640. Supply the database password and authorized IG demo values
   directly in a trusted terminal. The child below uses hidden terminal
   prompts, writes a temporary 0600 file, then sets the reviewed group and
   mode before atomic installation. Start it from the root terminal with
   shell tracing disabled. No value is passed as an argument or printed.

```sh
umask 077
python3 -I - <<'PY'
import getpass, grp, json, os, tempfile

directory = "/etc/mrml/admission"
names = ("database_password", "ig_key", "ig_username", "ig_password")
values = {name: getpass.getpass(name + ": ") for name in names}
if any(not value or value != value.strip() for value in values.values()):
    raise SystemExit("Empty or invalid credential")
fd, temporary = tempfile.mkstemp(dir=directory)
try:
    with os.fdopen(fd, "w", encoding="utf-8") as file:
        json.dump(values, file)
        file.flush()
        os.fchown(file.fileno(), 0, grp.getgrnam("mrml-admission").gr_gid)
        os.fchmod(file.fileno(), 0o640)
        os.fsync(file.fileno())
    os.replace(temporary, directory + "/credentials.json")
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
finally:
    if os.path.exists(temporary):
        os.unlink(temporary)
PY
```

The loader walks path components without following links and requires
root-owned, non-writable ancestors, single-link regular files and the
reviewed group and mode. The service state is separate at
`/var/lib/mrml-admission`, owned by the service with mode 0700. For a new
state directory, create it before the legacy inventory with
`install -d -o mrml-admission -g mrml-admission -m 0700 /var/lib/mrml-admission`.
The socket unit
creates the root-owned listener and grants socket access only to the client
group. Copy the reviewed units in `deploy/admission` into the administrator's
systemd unit directory. The example assumes matching socket and service
basenames and descriptor name `admission`. Systemd passes the listening
descriptor and enforces the non-root identity, private state, read-only system
files, limited capabilities, resource ceilings and disabled core dumps.
Unix and IP sockets remain available for PostgreSQL, DNS and IG demo HTTPS.
The service does not inherit operator Python or PostgreSQL settings.

## PostgreSQL owner procedure

Use an administrator connection to the exact 0019 database. The commands
below invoke the installed module from a root terminal. Select the reviewed
PostgreSQL owner connection through normal libpq administrator configuration,
such as a private passfile or peer access. The admin tool checks the database,
writable primary and database-owning superuser before evaluating or changing
the role. Service transport supports literal loopback with an explicit
`sslmode=disable` or verified TLS with `sslmode=verify-full` and the system
trust store. The installed libpq must support `sslrootcert=system` for the
TLS configuration. Remote PostgreSQL transport and trust require separate review.

1. Stop the diagnostic socket and service if present. Inventory all known
   current and historical service state directories before enabling the
   service. The inventory reports each directory by argument order, does
   not open any marker, and returns failure for unresolved or inaccessible
   directories. Review those separately. A path known never to have been
   created needs separate documentation rather than treating an unavailable
   directory as clear.

```sh
/opt/mrml-admission/bin/python -I -B -m mrml.data.protected_service_admin \
  inventory /var/lib/mrml-admission /path/to/previous-service-state
```

2. Apply the existing provisioner with both admission roles staged. Do not
   reapply it during activation. It intentionally refuses a service role
   already set to LOGIN. For reprovisioning stop both units, deactivate,
   verify no service sessions remain, reapply the staged provisioner and
   repeat the explicit activation review.
3. As owner verify the existing `public.execution_accounts` row for the exact
   IG/demo identifier and its scope UUID. Explicitly insert the reviewed pair
   into `mrml_authority.acquisition_service_scope` and the reviewed scoped
   principal rows into `mrml_authority.operator_principals`. The config map
   contains the same principal UUIDs and the independently verified Linux
   UIDs. Keep other account, principal and role changes outside this
   procedure.
4. Use PostgreSQL `\password mrml_admission_service` with
   `password_encryption = 'scram-sha-256'` while the role remains NOLOGIN.
   Match the protected database password previously installed through the
   terminal. Review effective `pg_hba_file_rules` and container forwarding.
   Allow SCRAM only for the chosen database, login, and actual local source
   address. Reject this role on other databases and transports **before**
   broader rules. For example, with PostgreSQL seeing IPv4 loopback:

```text
host  mrml  mrml_admission_service  127.0.0.1/32  scram-sha-256
host  all   mrml_admission_service  0.0.0.0/0     reject
host  all   mrml_admission_service  ::/0          reject
local all   mrml_admission_service               reject
```

   Use the actual source address for Compose, review IPv6 and replication
   rules, reload and validate the HBA file. Database LOGIN is cluster-wide
   and other databases may retain PUBLIC CONNECT. The HBA ordering is part
   of this isolation. Owner inventory validates effective grants on the
   reviewed database. It cannot certify network and HBA ordering.
5. The administrator explicitly runs `activate`. It validates the 0019
   role and function allowlist, account mapping, principals, current holds
   and guard inventory, and grants only LOGIN and database CONNECT in one
   transaction. The function owner remains NOLOGIN. Check authentication
   separately from the service OS identity using a bounded terminal
   `psql -X -W` with the reviewed host/database and service user, checking
   `session_user`, `current_user` and `pg_is_in_recovery()`. Enter the
   password at the hidden prompt. Do not print it or use `PGPASSWORD`.

```sh
/opt/mrml-admission/bin/python -I -B -m mrml.data.protected_service_admin activate
```

For deactivation, run `systemctl stop mrml-admission.socket mrml-admission.service`
and allow the service to stop before running `deactivate`. It sets NOLOGIN, revokes target CONNECT and clears the
SCRAM verifier. As owner verify zero existing service sessions in
`pg_stat_activity`. Existing sessions can outlive a login change and require
separate reviewed termination if they have not exited. Preserve the private
state and journal and retain HBA denials.

### Committed diagnostic intent

The ordinary runtime journal creates the committed exact version 2 intent,
using a fresh intent and authorization reference without invoking the issuer.
The diagnostic resolver requires the configured account and an active scoped
principal. It uses the restricted EUR/USD Mini market OPEN profile with
BUY or SELL, USD currency, quantity 0.1, ordinary stop distance 100
conventional pips, force open, expiry `-`, and the unused order fields null.
The native evidence request verifies canonical bytes and fingerprint. The
authorization reference is an intent field, with no corresponding execution
approval, approved policy or approval-policy binding. No reservation, claim
or operational authority follows from recording this diagnostic.

A standalone native diagnostic record uses the existing local
`pending-acquisition.json` format and durability protocol. Its uncertain
marker remains private and blocks further diagnostic acquisition, including
after restart. Earlier diagnostic markers and admission marker versions 1–4
require their own reviewed disposition. The diagnostic endpoint does not
interpret a diagnostic marker as a 0019 account hold. Hold recovery remains
internal and proven-abort clearance remains an owner operation. The service
never clears a marker or a hold on startup.

## Offline acceptance

In 3C.3B, after installation, run `systemctl daemon-reload` and
`systemctl start mrml-admission.socket`. A health request starts the offline
service. Use an operator's own terminal to exercise `health`. As root use the
administrator command below to check the installation tree, credential
metadata, service identity, socket boundary, all mapped operator peers,
local marker status, and owner-side database and authority inventory.
Supply an unlisted non-root test identity with socket group access for the
SO_PEERCRED refusal check. A kernel-denied socket connection is a separate
negative check and cannot pass this peer check.

```sh
umask 077
/opt/mrml-admission/bin/python -I -B -m mrml.data.protected_service_admin \
  check --socket-gid REVIEWED_CLIENT_GID --unauthorized-user REVIEWED_TEST_USER \
  > /private/offline-before.json
```

Perform a controlled service restart with the socket configuration and offline
mode intact. Run the same command with `--previous /private/offline-before.json`.
The tool observes a new process instance and a clear local marker before and
after. It does not restart the unit, use the protected password or issue an
acquisition. Reports distinguish `observed`, `failed` and `unverified`.
Review unavailable peer or restart observations and separately record the
HBA and password-authentication evidence. Keep reports outside the repository.
The offline report alone is insufficient to accept 3C.3B.

## Clock-quality investigation

The owner can run `python -I -B -m mrml.data.protected_service_admin timing`
from the installed interpreter to collect bounded local wall/monotonic samples,
system synchronization status where available, and PostgreSQL clock timestamps
with local request brackets. The command performs no broker request.
Synchronization status is distinct from offset or uncertainty. Record the
actual reference implementation and only its available quantitative evidence.
For chrony, retain `chronyc -n tracking` and `chronyc -n sources`, with
system time offset, root delay/dispersion, reference time and leap state.
For another implementation use its native reported offset and uncertainty.
Record absent fields as unavailable.

In separately authorized 3C.3C collect IG v4 quote-update observations with
local wall/monotonic receipt brackets and any available HTTP Date header.
Capture selectively and sanitize before any sharing. Separate local
reference uncertainty, PostgreSQL and HTTPS request intervals,
market-data timestamp semantics, and evidence about the broker clock.
NTP synchronization, HTTP timing or quote age alone cannot establish
a relative IG/local clock-error bound. The timing report does not feed
an operational policy, and the production clock-quality refusal stays active.
