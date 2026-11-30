# MRML B2-S4D2A-DB — PostgreSQL privilege separation

The workstation inventory reported by the maintainer is PostgreSQL 16 in
Compose with an existing persistent volume, one application-defined login
(`mrml`, a superuser), a password-free application URL, and port 5432
published on all interfaces. The repository changes prepare a cutover.
Workstation deployment and verification are operator-controlled.

## Roles and grants

| Identity | Access |
| --- | --- |
| Existing DB-owning bootstrap administrator, typically `mrml` | Separate maintenance connection for Alembic, ownership, backup, and role provisioning. The existing owner remains in place to preserve ownership and migration access. This is a trusted superuser. |
| `mrml_runtime` | LOGIN, database CONNECT, schema USAGE, and explicit application grants listed below. No administrative attributes, ownership, role memberships, temporary tables, schema creation, or direct claim writes. |
| `mrml_issuer` | NOLOGIN. Schema USAGE and SELECT on execution accounts and intents for future exact-action rendering. No CONNECT grant, journal mutation, claim writes, or approval authority. |
| Future guarded admission | Deferred until the atomic approval consumption and claim interface is implemented and reviewed. |

The runtime uses SELECT and INSERT for run and order journaling, market-data
storage, execution intents and evidence, broker observations and reconciliation,
and gate transitions. It needs column-level UPDATE for run status/summary,
order status/payload and ingestion state. The ingestion UPDATE grant also
permits locking ingestion attempts. Three market-data sequences need USAGE
for generated IDs. No DELETE, TRUNCATE or sequence UPDATE is required.

The execution account row lock is shared by intent creation, observations,
reconciliation and gate transitions. PostgreSQL requires UPDATE privilege
on at least one column for `SELECT FOR UPDATE`. The runtime therefore
receives UPDATE on `execution_accounts.id` alone. The immutability trigger
rejects actual updates, including a no-op. The runtime can read historical
preparatory claims. For the restricted profile, the old preparatory
`claim_dispatch` method has no INSERT permission. Existing test and
maintenance profiles can still exercise its historical behavior.

The runtime may create intents with an opaque authorization ID and write
untrusted evidence. Neither is an operational approval. The schema has no
operational approval or consumption tables. Administrative access to the
Docker daemon, the database owner credential or the issuer environment
must remain outside the runtime boundary. Loopback binding limits network
reachability and still requires local password authentication.

## Workstation runbook

Use a maintenance window. Stop ordinary MRML processes and keep them
stopped until the restricted connection is verified. Keep host administrator
and Docker access separate from the runtime OS identity.

### 1. Inventory and rehearse recovery

Confirm the Compose project, existing named volume, database and owner.
Use the existing administrator connection and keep all inventory private.
Check `\du+`, `\l+`, `\dn+`, `\dp public.*`, `\df+ public.*` and
`\ddp` in psql. Record current ownership, grants, role memberships, and
the Alembic revision. The provisioner is for a dedicated MRML database with
the public schema. Review any additional users, custom grants, default ACLs,
objects or dependencies before applying it. It resets PUBLIC and the two
restricted roles' database and public-schema access to an explicit allowlist.
It does not transfer ownership or rewrite rows.

Capture journal counts and, privately, sample persisted intent/claim
identities and fingerprints. Include runs, execution accounts, intents,
evidence, claims, observations, assessments and gate transitions. Review
the effective host authentication rules via `pg_hba_file_rules`, selecting
only `type`, `database`, `user_name`, `address`, `auth_method` and
whether `error IS NULL`. Ensure that the first matching loopback rules for
both administrator and runtime require SCRAM. Docker port forwarding may
present a bridge address to PostgreSQL. Account for the address actually seen
by the server. A password-free URL does not establish the authentication
method. Review host-network and Docker access separately.

Create a private backup using the existing administrator path. The example
assumes the workstation's database and bootstrap role are both `mrml`.
Keep files outside the repository, use a private directory, and avoid shell
tracing. If Compose now uses an admin-only environment file, pass it explicitly
to each Compose command.

```sh
umask 077
docker compose exec -T db pg_dump -U mrml -d mrml -Fc > mrml-before.dump
docker compose exec -T db pg_dump -U mrml -d mrml --schema-only > mrml-before-schema.sql
```

Check each command's exit status. Restore the custom dump to a **separate
disposable PostgreSQL 16 instance** with the same extensions and a test
database. Use an explicit test connection and `pg_restore --exit-on-error
--no-owner --no-acl`. Verify the Alembic revision, counts and selected
fingerprints against the pre-cutover inventory. Rehearse provisioning on the
restored copy and check the same records again. Keep the schema dump as an
ACL reference. Keep the original volume and backups. A restore rehearsal is
required before changing the workstation.

### 2. Upgrade and provision

Use the database-owning maintenance identity for Alembic through
`0008_successive_claims`. On a fresh installation, initialize Compose with
a private, administrator-only environment file passed via `--env-file`.
Set `POSTGRES_PASSWORD` in that file to a private, nonempty bootstrap
password before starting the database. The example leaves it blank, and
Compose rejects an empty value. Then run Alembic to this revision and follow
the same SQL provisioning steps. Alembic reads `MRML_DATABASE_URL`
from its process environment. Set the administrator target only for the
maintenance command, with a protected libpq passfile if needed. Verify
`alembic current` and `alembic check` using that identity.

From the repository root, apply the script with psql error stopping enabled.
The provisioner requires the existing database-owning superuser, verifies
the schema and revision, and rejects conflicting role attributes, ownership
or memberships. It runs in one transaction and can be reapplied at the
reviewed revision. Revisit the grants when later migrations add objects.

```sh
docker compose exec -T db psql -X -w -v ON_ERROR_STOP=1 -U mrml -d mrml \
  < scripts/postgres/provision_roles.sql
```

Set a unique runtime password with psql's interactive `\password mrml_runtime`
command in a protected administrative session. Confirm SCRAM password
encryption is enabled. Keep the issuer NOLOGIN and passwordless. Keep the
administrator credential out of the runner's user account, files and
environment. If the administrator password was available to the runner,
rotate it before cutover. Changing Compose's `POSTGRES_PASSWORD` on an
existing volume does not rotate the database password.

### 3. Bind loopback and switch runtime configuration

Record the existing mount name and Compose project. Apply the changed port
binding by recreating **only the container**, with the same project and named
volume, using `docker compose up -d --no-deps --force-recreate db`. Use
the private Compose environment file for bootstrap settings. Confirm the
mount is unchanged and `docker compose port db 5432` reports
`127.0.0.1:5432`. The helper's `start` uses `--no-recreate`, so it does
not apply the mapping to an existing container.

Update runtime configuration to the password-free URL in `.env.example`
(adjust only the database name if needed). Store the unique runtime password
in the runtime OS user's mode-0600 libpq passfile. Keep bootstrap settings and
any administrator passfile in a separate admin-only location. Remove old
administrator credentials from the runner's `.env`, shell and service
configuration. Restart processes to replace old pooled connections. The
existing `scripts/mrml_postgres.py test` uses bootstrap credentials and is
for development only. Use a disposable cluster for privileged tests.

### 4. Verify cutover

- Verify that the runner logs in as `mrml_runtime` and that `session_user`
  and `current_user` both match. Check role attributes, ownership,
  effective grants and the lack of admin/issuer membership. Confirm a
  loopback login with no credential fails (`psql -X -w` with an empty
  passfile and a clean environment).
- Use read-only application checks to compare journal counts, historical
  claim IDs and intent fingerprints against the pre-cutover inventory.
  Check active session identities in `pg_stat_activity` while the
  application runs. Only the controlled maintenance connection should be
  using the privileged login. Close any stale application connections
  authenticated with it.
- Verify Alembic revision and schema using the maintenance identity. On
  the disposable restored copy, exercise runtime writes, escalation
  denials and the issuer's read-only privileges. Do not generate a claim
  or any broker activity on the workstation as a permission probe.

### 5. Rollback

Stop the runner before rollback and keep loopback binding. If provisioning
fails inside its transaction, fix the reported precondition before retrying.
If cutover fails after provisioning, leave the data in place and disable
runtime login from the admin connection while investigating. Terminate any
remaining runtime sessions. The administrator's access and ownership are
unchanged. Before rerunning provisioning, restore the runtime role's LOGIN
attribute. If pre-existing grants must be restored, review and reapply
only those ACL changes from the inventory, with the runner stopped.
Keep normal operations paused until a restricted login passes verification.
Retain the original volume. If actual data loss is detected, use the verified
backup procedure to restore to a separate instance and compare history before
any operator-controlled recovery decision.

## Verification in development

The privilege integration tests require `MRML_TEST_ROLE_ADMIN_URL` for a
disposable PostgreSQL 16 cluster with neither restricted role present.
They create a dedicated test database, apply Alembic as its owner, then test
fresh and populated provisioning and cleanup. The suite uses a real runtime
login and assumes the NOLOGIN issuer role only for privilege tests. Its
authentication setup does not establish workstation SCRAM or PAM readiness.

[Local authentication feasibility](MRML_B2_S4D2A_LOCAL_AUTH_FEASIBILITY.md)
