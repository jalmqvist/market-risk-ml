# MRML B2-S4D2B1 — Protected local runtime and credential isolation

**2026-11-30. Deployment profile merged (PR #31). Maintainer verified the
restricted runner installation and selected OS/database isolation checks;
issuer sudo/PAM authentication remains unverified.**

The maintainer verified Ubuntu 24.04, Python 3.12, an active local X11
session with TTY input and output, and availability of sudo and loginctl.
PostgreSQL 16 now listens at `127.0.0.1:5432` with its original volume.
The platform database `mrml` is at `0008_successive_claims`.
The historical `mrml_a3_s3` database remains at `0004_ig_gap_revisit`.
Both backups were restored in an isolated PostgreSQL 16 container.
Historical migration revision, table count and selected exact row counts
matched. The maintainer verified `mrml_runtime` login via psql and
SQLAlchemy, journal reads and intent inserts, and denials for claim
inserts, Alembic metadata, schema/database creation and role assumption.
The read-only database role `mrml_issuer` remains `NOLOGIN`.

The original PR #31 prepared the deployment without applying workstation
changes. The following separately operator-controlled installation and checks
were subsequently reported by the maintainer; these are workstation reports,
not CI or independently witnessed authentication events.

## Identities and credential locations

| Identity | Boundary |
| --- | --- |
| Administrator | Owns the deployment, Compose settings and maintenance access, including Alembic. Keep its separate credentials in an administrator-only location such as `/etc/mrml/admin`. Docker is administrative access. |
| `mrml-runner` Unix user | Dedicated non-login account and private group. Its only credential at this stage is a separate libpq passfile for the restricted `mrml_runtime` role and the platform database. No sudo, Docker or membership in operator or issuer groups. |
| `mrml-issuer` Unix user | Dedicated non-login account and private group. Its reserved configuration location is `/etc/mrml/issuer`. It has no credentials during D2B1. A future restricted database credential and interface require separate review. |
| Human operator | Existing local interactive account. It may request the fixed issuer check after administrator approval of the sudo policy. Keep routine runtime work under `mrml-runner`. |

Use separate paths and mode restrictions. Keep the existing developer
passfile and repository `.env` out of the deployment. The runtime passfile
contains one exact entry for host `127.0.0.1`, port `5432`, database `mrml`,
and user `mrml_runtime`. Enter its credential privately using an
administrator-controlled editor or credential installation procedure.
Avoid shell arguments, shell tracing, copied passfiles and diagnostics
that print secrets. Later IG demo credentials belong in the runner's
private credential boundary only after separate workflow review. The
launcher currently accepts no IG credentials and has no broker operation.

## Operator-controlled installation

Have an administrator run these commands only after reviewing the changes.
They assume new Unix accounts and deployment directories. If a named
account, group or path already exists, inspect its ownership and access
before proceeding. Keep these accounts out of Docker and sudo groups
and inspect explicit ACLs and local sudo policy. Coordinate the setup with
the workstation operator.

```sh
sudo useradd --system --user-group --no-create-home --home-dir /nonexistent \
  --shell /usr/sbin/nologin mrml-runner
sudo useradd --system --user-group --no-create-home --home-dir /nonexistent \
  --shell /usr/sbin/nologin mrml-issuer
sudo install -d -o root -g root -m 0755 /opt/mrml /opt/mrml/bin /etc/mrml
sudo install -d -o root -g root -m 0700 /etc/mrml/admin
sudo install -d -o root -g mrml-runner -m 0710 /etc/mrml/runtime
sudo install -d -o root -g mrml-issuer -m 0710 /etc/mrml/issuer
sudo install -o root -g root -m 0755 deploy/local/mrml-local /opt/mrml/bin/mrml-local
sudo python3 -m venv --copies /opt/mrml/venv
```

Use the distribution's `python3-venv` if needed. Install the reviewed,
non-editable MRML wheel and reviewed dependency wheels into that venv
from an administrator-controlled wheelhouse. Build wheels outside the
privileged install step, review the source revision and artifacts, and
use only that wheelhouse when installing. For example, with
`/var/lib/mrml-wheelhouse` already protected and reviewed:

```sh
sudo /opt/mrml/venv/bin/python -I -m pip --disable-pip-version-check install \
  --no-index --only-binary=:all: --find-links /var/lib/mrml-wheelhouse mrml==0.1.0
```

Verify the whole venv, package dependencies, Python configuration and
launcher remain administrator-owned and unwritable by either service user.
Review symlinks and ACLs as well as Unix mode bits. The launcher checks
its fixed path, interpreter path, passfile and ancestors at startup.
Filesystem permissions also protect the interpreter's libraries and
imports, which those startup checks do not enumerate. The developer's
checkout and editable installs stay outside the protected import tree.

Install a nonempty passfile as `/etc/mrml/runtime/pgpass` owned by
`mrml-runner:mrml-runner` with mode `0400`. Use an administrator-controlled
file placement and retain root ownership of the directory. The runtime
user reads its own credential. A missing file, unexpected owner or mode,
symlink, empty file or inaccessible path stops the launcher.

Run the fixed status command from the separate administrator account:

```sh
sudo -u mrml-runner -- /usr/bin/env -i /opt/mrml/bin/mrml-local status
```

This invokes the existing database-only ingestion status entry point for
EUR/USD Mini `CS.D.EURUSD.CEEM.IP` (variant label `demo`). It fixes the
database and EPIC, runs Python in isolated mode from `/`, discards inherited
configuration and extra descriptors before exec, and supplies a minimal
environment. Its status concerns stored data and ingestion only. It
does not establish current IG state. No service, daemon, or automatic
privileged setup is required.

## Issuer launcher and authentication sequencing

`deploy/local/issuer.sudoers.example` is a template for a validation-only
command. With separate operator approval, the administrator substitutes
the one real operator login, checks the effective sudo policy, validates
the file with `visudo`, and installs it using `visudo` with root ownership
and mode `0440`. The rule is limited to
`/opt/mrml/bin/mrml-local issuer-check` as `mrml-issuer`. It requests
password authentication with zero timestamp reuse, a sudo PTY, and no
caller-controlled environment setting. Review all other applicable
policy, including PAM account checks, exempt groups, promptless paths,
command aliases, askpass and broader grants. A template cannot establish
which policy the workstation actually applies.

The check refuses unexpected arguments and configuration overrides,
requires the dedicated UID, and requires foreground controlling-terminal
input and output. It only reports the result of those boundary checks.
A UID, sudo process variables or a PTY do not prove fresh human
authentication or a trusted local session. D2B2 needs a verified local
session and actual operator authentication policy, including validation
of redirection and headless paths across sudo's PTY layer.

D2B2 can authenticate before trusted rendering, as proposed in D2A,
if each authenticated launch handles one exact request. It must latch
one committed intent UUID and canonical fingerprint before rendering,
display all action terms on the trusted terminal, and confirm that same
rendering within a short deadline. Any change, cancellation, timeout or
second request ends the invocation. Switching actions requires a fresh
launch and authentication. Bind the successful confirmation and issuance
to the exact canonical scope and terms, with a validity of at most five
minutes. An OPEN and the eventual full CLOSE require separate launches.
No authenticated session, receipt, or reusable approval is created by
the D2B1 check.

## Workstation permission and authentication checks

Run the permission checks with administrator oversight and compare both
success and denial paths. Never print secret file contents.

- Check `id mrml-runner` and `id mrml-issuer`, effective sudo policy, and
  group/ACL access to the Docker socket and other administrative sockets.
  Under each service UID, verify the Docker socket is unwritable and
  Docker cannot connect. Include rootless or alternate socket paths if
  configured. Check that the runner cannot invoke the issuer via sudo,
  and direct invocation fails the UID check.
- Use `namei -l` and ACL inspection on the launcher, venv, credential paths
  and all ancestors. From each service UID, check write denial for code
  and configuration directories. Use administrator-created synthetic
  markers inside the admin and issuer directories to demonstrate runner
  read denial. Verify issuer read denial for the runner passfile and any
  reserved broker credential location. Remove the markers afterward.
- Verify the runner status succeeds with the private passfile. Use an
  independent staging installation to exercise missing or unsafe-file
  failures. Use the existing role inventory and verify connection as
  `mrml_runtime` to `mrml` from the runner UID. Existing PostgreSQL tests
  exercise runtime role-assumption denial, protected state, and issuer
  claim-write denial on a disposable database. Approval tables and
  issuance endpoints are absent, so there is no approval state to probe.
- Only after separately approving the sudo rule, from the configured
  operator's local session run
  `sudo -u mrml-issuer -- /opt/mrml/bin/mrml-local issuer-check` twice.
  Each invocation must independently prompt. Check cancellation, wrong
  credentials, noninteractive `sudo -n`, a different operator, extra
  arguments, request environment overrides, remote/headless sessions and
  redirected descriptors. Treat any promptless or unsupported path as
  blocked. Never collect authentication secrets or treat test outputs as
  reusable evidence of identity.

For example, the following should all exit successfully after installation.
Use the actual administrator credential location and socket if different.
The first check expects the runtime passfile to exist.

```sh
sudo -u mrml-runner -- /usr/bin/test -r /etc/mrml/runtime/pgpass
sudo -u mrml-runner -- /usr/bin/test ! -x /etc/mrml/admin
sudo -u mrml-runner -- /usr/bin/test ! -x /etc/mrml/issuer
sudo -u mrml-runner -- /usr/bin/test ! -w /var/run/docker.sock
sudo -u mrml-runner -- /usr/bin/test ! -w /opt/mrml/bin
sudo -u mrml-runner -- /usr/bin/test ! -w /etc/mrml/runtime
sudo -u mrml-issuer -- /usr/bin/test ! -r /etc/mrml/runtime/pgpass
sudo -u mrml-issuer -- /usr/bin/test ! -w /var/run/docker.sock
```

The automated tests exercise argument and environment restrictions,
ownership and mode checks, missing credentials, fixed invocation and
terminal rejection with synthetic inputs. The database privilege suites
run against disposable PostgreSQL. Workstation UID isolation, effective
sudo/PAM behavior and OS credential access require the checks above.


## Workstation deployment checkpoint — 2026-11-30

**Status: runner deployed and fixed database-only command passed; issuer
reauthentication NOT verified; no operational approvals or broker writes.**

Maintainer-reported observations:

| Surface | Verified observation |
| --- | --- |
| Host | Ubuntu 24.04, local interactive X11/TTY, Python 3.12 |
| Accounts | `mrml-runner` UID 995 / private GID 981; `mrml-issuer` UID 994 / private GID 980; no secondary groups in `id` output |
| Launcher | `/opt/mrml/bin/mrml-local` root-owned mode 0755, with root-owned non-writable ancestors |
| Directories | `/etc/mrml/runtime` root:`mrml-runner` 0710; `/etc/mrml/issuer` root:`mrml-issuer` 0710 |
| Python | `mrml==0.1.0` non-editable at `/opt/mrml/venv/lib/python3.12/site-packages`; local-wheelhouse `--no-index` install succeeded; `pip check` found no broken requirements |
| Credential | `/etc/mrml/runtime/pgpass` `mrml-runner:mrml-runner` 0400; runner can read, issuer cannot |
| Runner | `sudo -u mrml-runner -- /usr/bin/env -i /opt/mrml/bin/mrml-local status` succeeded for Mini `CS.D.EURUSD.CEEM.IP`; returned no stored attempts/observations, not a live IG query |
| Negative access checks | Runner denied access to administrator and issuer directories and protected installation writes; issuer denied access to runtime credential, administrator directory and installation writes |
| Docker | Host socket `root:docker` 0660; both service UIDs failed `docker info` with sanitized environment |
| Workstation administrator | Developer/operator `almqvist` remains in `sudo` and `docker` by explicit preference; normal Docker use must remain unchanged |

PostgreSQL 16 `mrml` was initialized to revision `0008_successive_claims`
(22 public tables). Restricted `mrml_runtime` login succeeded through
psql and SQLAlchemy with SELECT on journal tables, INSERT on intents and
relevant evidence, no INSERT on execution claims and no SELECT on
`alembic_version`. `mrml_issuer` remains NOLOGIN. Backups of `mrml`
and historical `mrml_a3_s3` restored in an isolated PostgreSQL 16
container; historical comparison `0004_ig_gap_revisit|14|4|4|2|1`
matched. PostgreSQL's container was recreated with original volume
`market-risk-ml_mrml-postgres-data` and host binding `127.0.0.1:5432`;
post-recreation revisions `0008_successive_claims` and
`0004_ig_gap_revisit` were confirmed. Neither database was targeted
for changes during C3–C6 runner deployment.

**Trust model decision:** The local developer account is a *trusted
administrator and human operator*, not an unprivileged security principal.
It retains unrestricted maintenance/Docker privileges. The v0.1 boundary
is between ordinary MRML runner processes and protected issuer/administrator
resources, **not** protection against deliberate malicious host
administration. Never describe root/sudo/Docker administrator access as
cryptographically or technically constrained by this deployment. Do not
require a second interactive operator account for v0.1.

**Remaining C7 evidence:** inspect effective sudoers and PAM rules; verify
fresh authentication at every invocation, immediate repeat prompt,
noninteractive/redirected/headless rejection and exact fixed-command
policy. No sudoers policy installation, issuer invocation or fresh
reauthentication check is yet reported. Review all ancestor paths, imported
Python dependencies, explicit ACLs and alternate administrative socket
paths before declaring full isolation. No issuer approval credential exists,
no operational approval is issued, and broker dispatch remains disabled.

**Next local action (read-only):** inspect `sudo -V`,
`sudo -l -U almqvist`, `sudo -l -U mrml-runner`,
`sudo -l -U mrml-issuer`, sudoers file metadata and existing MRML
sudo policy. Review sensitive configuration locally; share only the
relevant effective policy and redacted results. Do not install
`deploy/local/issuer.sudoers.example` until that inspection has been
reviewed and explicitly approved.

## Rollback and D2B2 gate

Remove an installed validation sudo rule with `visudo`, stop any
runner processes, and withdraw the protected deployment. Remove the
runtime passfile through the local credential process. Before retiring
the new Unix accounts, verify no remaining processes and no other
uses. Keep the database, Docker volume, roles and historical database
in place. Resume only after the desired restricted configuration is
reviewed. No password, PAM, database or volume changes are part of
this deployment profile.

Before D2B2, record real workstation path and credential denials,
fresh interactive authentication and fail-closed terminal behavior.
Review how the exact intent is latched and rendered and how the future
issuer-only interface is isolated from the runner. Keep authorization,
consumption and broker writes disabled in this profile.

[D1 authorization design](MRML_B2_S4D1_OPERATOR_AUTHORIZATION_DESIGN.md) ·
[D2A feasibility](MRML_B2_S4D2A_LOCAL_AUTH_FEASIBILITY.md) ·
[PostgreSQL roles](MRML_B2_S4D2A_POSTGRES_ROLES.md)
