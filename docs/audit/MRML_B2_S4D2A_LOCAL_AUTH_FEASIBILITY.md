# MRML B2-S4D2A — Local operator authentication feasibility

**2026-11-30. Historical feasibility assessment; subsequent workstation runner deployment verified, issuer reauthentication pending.**

> **Status update (after PR #31):** The maintainer deployed distinct service
> identities, verified a protected database-only Mini runner and selected
> filesystem/Docker denials. The existing developer/operator remains a trusted
> administrator with Docker group access unchanged. This supersedes historical
> statements below that *all* workstation properties were unverified. Fresh
> sudo/PAM reauthentication, effective policy and issuer invocation remain
> untested. See [D2B1 deployment checkpoint](MRML_B2_S4D2B1_LOCAL_RUNTIME_ISOLATION.md#workstation-deployment-checkpoint--2026-11-30).

Reviewed main at `862dcb8` (merged PR #27). Scope is one configured operator,
one IG demo account, and EUR/USD Mini `CS.D.EURUSD.CEEM.IP`. The OPEN and
the full CLOSE require separate exact-action approvals.

## Environment and provenance

| Evidence | Observation |
| --- | --- |
| Managed Codex shell in `/workspace` | Debian 13. Shell Python 3.12.14. Repository virtual environment Python 3.11.18. Shell stdin had no TTY and `loginctl show-session self` returned no session properties. |
| PAM inventory in that shell | `libpam.so.0`, `pam_unix`, `pam_systemd` and `unix_chkpwd` were present. Service filenames included `login`, `su`, `sshd` and `common-auth`. `runuser` and `loginctl` were available. `sudo`, `pamtester`, `pkexec` and `fprintd-verify` were absent from PATH. Presence establishes availability on disk only. |
| Operator workstation | Codex accessed a managed cloud workspace. The workstation distribution, terminal/session, PAM policy, account separation, executable ownership and PostgreSQL roles are unverified. |

The inventory used OS metadata, executable and module names, and session
properties. No PAM service contents or credentials were inspected. No PAM
authentication or workstation database connection was attempted.

## PAM and the issuer boundary

D1's dedicated PAM service is feasible only if its authentication and account
checks work for the configured human principal when the issuer runs under a
different UID. PAM service files and module names cannot establish this.
For example, a typical `pam_unix` deployment relies on a protected helper
for shadow access and limits who can verify another username. The installed
helper's policy and account stack must be established on the workstation.
An existing `login`, `su` or `sudo` stack may include cached or promptless
paths and may impose different account checks.

Use three distinct responsibilities on the host. A restricted runner UID
prepares intents. The human operator authenticates in a protected local
session under the configured operator UID. A dedicated unprivileged issuer UID
has the single-purpose database credential. If runner and operator share a UID
or the runner can control the operator terminal, a local process can interfere
with the prompt or input. Local TTY presence alone proves little because a
process can allocate a pseudo-terminal. Gate on a verified local interactive
session and its operator-owned controlling terminal, reject redirected
channels and remote or headless sessions, and keep the runner outside that
session. Validate the session check on the actual terminal type used.

If present, a narrowly scoped `sudo` rule can delegate authentication and the
UID transition to an OS-maintained executable. Require fresh authentication
for every fixed single-action invocation, including an enabled-account check.
Verify actual password or explicitly approved equivalent prompting. A
command-scoped `timestamp_timeout=0` is a candidate cache policy. Verify
that cache reuse, `NOPASSWD`, exempt groups, permissive modules, askpass and
noninteractive input are excluded. Verify no alternate launcher or broader sudo
rule gives the runner issuer access. A sudo exit status or an effective UID
alone carries no authentication evidence. The issuer should run as its own
unprivileged UID with an administrator-owned entry point, interpreter,
dependencies and configuration. Every parent directory must be protected from
runner writes. Use a fixed invocation and sanitized environment, close
unexpected inherited descriptors, and prevent caller-selected code, PAM
services or credential paths. No broad privileged Python process is required
by this approach.

The trusted issuer can treat a fresh authenticated launch as the start of
one short interaction. It then independently reads the committed intent,
renders its exact terms on the protected terminal, and requires explicit
confirmation within that interaction. Review this sequencing with the
maintainer before D2B because D1 describes rendering before the fresh
authentication prompt. If that order must be retained, a reviewed
cross-UID PAM service must authenticate after rendering inside the trusted
issuer. Any authentication error, disabled or wrong principal, timeout,
EOF, signal before commit, or cancellation must fail closed. An ambiguous
issuance commit requires readback of the original immutable record without
issuing an updated approval or extending its expiry.

The model trusts the operating system, PAM policy, protected terminal,
issuer deployment, time sources and database owner. Runner access to the
issuer credential, administrative privileges, or control of the relevant
Docker daemon defeats the boundary. A database owner can change schema or
policy. Host administration and migration access must be unavailable to the
routine runner.

## PostgreSQL assessment

- `docker-compose.yml` uses PostgreSQL 16 with `POSTGRES_USER` defaulting
  to `mrml`. On first initialization the official image uses that role
  as the bootstrap superuser. `.env.example` selects the same database
  user for `MRML_DATABASE_URL`. A deployment that uses both defaults for
  application access is overprivileged. An existing volume or a deployment
  override can differ. Compose also publishes port 5432 without a host IP,
  which needs review for a workstation-only deployment.
- The runtime uses the configured SQLAlchemy connection. Alembic also
  accepts `MRML_DATABASE_URL` and creates objects under its effective
  migration role. The repository supplies no dedicated issuer role or
  grants that enforce a runtime/owner split. Verify the effective role,
  object ownership, memberships and grants on the workstation.
- Journal v1 fingerprints canonical request bytes and stores a caller-supplied
  `authorization_id`. The offline evaluator checks fixture consistency and
  yields REFUSED or INCOMPLETE. Revisions 0005–0008 add immutability and
  scope checks, hold and gate history, and first-preparatory-OPEN-only claim
  enforcement. These controls store evidence. Issuance and consumption are
  absent. Existing PostgreSQL tests use generated schemas and a test
  connection that can create and drop schemas and apply migrations.
  They exercise journal behavior, with production role isolation outside
  their coverage.

| Database identity | Proposed access |
| --- | --- |
| Runner | Required application DML and scoped intent/evidence access. No owner or administrative membership, direct approval or consumption writes, issuer credential, or authority to mint operational claims. Account for row-lock privileges when designing journal grants. |
| Issuer | Read committed intent and presentation context. Issue through a narrow database interface that binds exact scope, intent and reservation, sets expiry using the database clock, and persists immutable issuance. No claim or consumption access. Keep issuer credentials outside ordinary application config and runner access. |
| Future guarded admission | Restricted entry point for validating, locking, and atomically consuming with a matching operational claim. No broad direct DML or legacy preparatory bypass. The caller cannot construct either half. |
| Migration and database administrator | Separate admin-only connection. Prefer a non-login object owner assumed only by the migration identity. Limit function execution grants explicitly, and use a fixed safe search path and qualified objects for any security-definer routine. |

## Practical options and recommendation

| Option | Decision for D2B |
| --- | --- |
| Existing OS login or terminal confirmation alone | Insufficient. A runner that can act inside the session can fabricate consent. |
| Dedicated PAM service in an isolated issuer | Preserves D1 sequencing. Select only if cross-UID verification and account checks work under a narrowly privileged supported service. A setuid Python helper or shadow access for the issuer would be disproportionate. |
| Existing OS command authorization plus isolated issuer | First candidate to verify. Reuses the OS authentication stack and a fixed transition to a non-root UID. Requires a proven per-invocation policy, protected local session, and agreement on the order of authentication and rendering. |
| Hardware-backed challenge or external provider | Consider only if local OS facilities cannot satisfy the boundary. Any alternative needs independent verification of user presence and identity, an exact-action challenge, protected issuance credentials, and a reviewed recovery path. |

Prefer the narrow OS-launcher path if the host already supports it and the
operator checks below confirm the separation. Keep D2B blocked if the host
cannot demonstrate fresh human verification and isolate issuer credentials
from the runner. A username, environment setting, typed confirmation and
fixture verifier supply no operational authority.

## Maintainer checks on the workstation

Run the inventory in the proposed interactive operator session with the MRML
virtual environment active. Share the distribution/version, Python version
and virtualenv boolean, session properties, relevant module and service
names, and whether each candidate launcher is available. Keep user and
machine identifiers, configuration contents and connection details local.

```sh
sed -n '/^ID=/p; /^VERSION_ID=/p' /etc/os-release
python -c 'import sys; print(sys.version.split()[0], "venv:", sys.prefix != sys.base_prefix)'
for fd in 0 1 2; do
  if test -t "$fd"; then printf 'fd %s tty\n' "$fd"; else printf 'fd %s redirected\n' "$fd"; fi
done
loginctl show-session self -p Type -p Remote -p Active -p Class -p Seat
command -v sudo loginctl pamtester psql
ldconfig -p | awk '/libpam\.so/{print $1}'
find /etc/pam.d -maxdepth 1 -type f -printf '%f\n' | sort
find /lib /usr/lib -path '*/security/pam_*.so' -printf '%f\n' 2>/dev/null | sort -u
```

For the database, run this using the **actual runner's** existing approved
libpq connection configuration. If only a SQLAlchemy connection is
configured, execute the SQL through that existing connection and share only
the results. `-X` disables psql startup scripts and `-w` prevents a
password prompt. No credentials belong on the command line or in the report.

```sh
psql -X -w -v ON_ERROR_STOP=1 <<'SQL'
BEGIN READ ONLY;
SELECT current_user = session_user AS login_matches_active_role,
       rolsuper, rolcreaterole, rolcreatedb, rolreplication, rolbypassrls,
       pg_has_role(datdba, 'MEMBER') AS member_of_db_owner
FROM pg_roles CROSS JOIN pg_database
WHERE rolname = current_user AND datname = current_database();

SELECT rolname
FROM pg_roles
WHERE rolname <> current_user AND pg_has_role(oid, 'MEMBER')
ORDER BY rolname;

SELECT nspname, pg_has_role(nspowner, 'MEMBER') AS member_of_schema_owner,
       has_schema_privilege(oid, 'CREATE') AS can_create
FROM pg_namespace WHERE nspname = ANY(current_schemas(false));

SELECT nspname, relname, pg_has_role(relowner, 'MEMBER') AS member_of_owner,
       has_any_column_privilege(c.oid, 'INSERT') AS can_insert,
       has_any_column_privilege(c.oid, 'UPDATE') AS can_update,
       has_table_privilege(c.oid, 'DELETE') AS can_delete
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE relname IN ('execution_accounts', 'execution_intents', 'execution_claims',
                  'execution_evidence', 'broker_gate_transitions')
ORDER BY nspname, relname;
ROLLBACK;
SQL
```

Summarize membership in owner, administrative or server-file access roles
and record effective privileges. Review both login and effective identity if
they differ. Check actual schema names and grants independently if migration
objects are missing from the output. These queries screen for excessive
privileges. They do not prove the future role split.

After inventory, the operator and host administrator must review the effective
PAM policy locally, report the supported methods and account-check behavior,
and confirm that separate runner/operator/issuer UIDs and protected code and
credentials are practical. Verify ownership of the proposed launcher,
interpreter, configuration and parent directories locally with `namei -l`.
Any protected launcher configuration, test reauthentication or database
privilege changes require separately approved operator-controlled work.
The next workstation verification should exercise controlled positive and
negative authentication with no broker access and no issuance.

## D2B implementation acceptance

1. Record workstation evidence for the selected mechanism and separate UIDs.
   Demonstrate fresh authentication for the configured principal on each
   invocation, including immediately repeated invocations. Demonstrate that
   other principals, disabled accounts, wrong credentials, cancellation,
   timeout, EOF, headless or redirected input, and promptless paths fail.
   Demonstrate runner inability to invoke or impersonate the issuer, acquire
   its credentials, replace its code or configuration, or manipulate its
   terminal or session decision.
2. Render the committed exact action using verified Mini execution units and
   context. Bind demo account, EPIC, all canonical terms, intent UUID,
   canonical version and fingerprint, authenticated principal and evidence,
   presented context and action-specific confirmation. Recheck before writing.
   Reject unverified terms, changed rendering or request, and wrong scope.
3. Store immutable issuance with database-clock expiry of at most five minutes
   and a unique authorization reference. Reject conflicting reuse, expired
   approval at the exact cutoff, and replay attempts that would extend life.
   Demonstrate that an OPEN approval cannot authorize CLOSE and that CLOSE
   requires its own exact deal and full residual quantity.
4. Test using real distinct database roles in an isolated integration
   environment. Prove the runner cannot insert, modify or delete approvals,
   assume issuer or owner roles, or execute the issuance interface. Prove the
   issuer cannot consume, claim or dispatch. Fixture verifiers cannot create
   operational approvals.
5. Keep consumption, guarded admission and broker writes disabled in D2B.
   Verify atomic single-use claim/consumption, expiry and revocation races,
   and uncertain commit recovery in the subsequent admission milestone,
   before any broker transport can use an approval.

[D1 design](MRML_B2_S4D1_OPERATOR_AUTHORIZATION_DESIGN.md) ·
[Demo readiness](MRML_IG_DEMO_PRERELEASE_READINESS_20261128.md)
