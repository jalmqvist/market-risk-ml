# MRML B2-S4D2A-DB — PostgreSQL privilege separation

The November 30 workstation inventory recorded PostgreSQL 16 in Compose
with an existing persistent volume, one application-defined login
(`mrml`, a superuser), a password-free application URL, and port 5432
published on all interfaces. This audit records the initial cutover and
later staged provisioning checks.
**A running PostgreSQL container is not proof that the target database is
migrated.** See the explicit database mapping below. Workstation deployment
and verification are operator-controlled.

## Verified workstation database inventory (2026-11-30)

Operator-performed read-only inspection (not reproduced by CI) established:

| Database in the same PostgreSQL 16 cluster | Observed state | Disposition for MRML v0.1 |
| --- | --- | --- |
| `mrml` | Connected as `mrml` in schema `public`; **0 user tables**, hence no `public.alembic_version` | **Only intended v0.1 platform target**. Requires separate admin-run Alembic initialization through `0008_successive_claims` before provisioning |
| `mrml_a3_s3` | 14 `public` tables; Alembic `0004_ig_gap_revisit`; existing historical IG ingestion and market-data entries | **Preserve unchanged**. Neither migrate to `0008` nor provision restricted roles there as part of the v0.1 cutover |
| `postgres` | Database name exists; contents not inspected | PostgreSQL maintenance database; not an MRML target |

The older database's `pg_stat_user_tables` estimates included 4 ingestion
attempts, 4 observations, 2 products and 1 retrieval; these are **estimates**,
not an independently verified exact inventory or row-by-row backup comparison.
The operator reports backups of both `mrml` and `mrml_a3_s3` complete. Their
file integrity, complete restoration into a separate disposable PostgreSQL 16
instance, and post-restore data checks **have not yet been verified**.
Preserve both archives privately. Neither target has been reported upgraded,
provisioned, or cut over after this inventory.

The maintainer launches the Compose `db` service using
`scripts/mrml_postgres.py start`. This calls `docker compose up -d
--no-recreate db` and waits for health; it **does not run Alembic** and will
**not apply** the merged localhost port mapping to an existing container.
The helper's `test` command constructs a privileged test connection from
`POSTGRES_DB`, `POSTGRES_USER`, and `POSTGRES_PASSWORD` in the repository's
`.env`; it runs selected pytest integration tests and is **not** an
operational runtime connection or a platform-schema initializer. Do not
interpret passing integration tests as evidence that `mrml` was initialized.
The first attempt to connect with `MRML_DATABASE_URL` also failed because
that URL contained no password; successful in-container administrator `psql`
access is distinct from a verified restricted host runtime login.

**Database-selection rule for every subsequent PR and deployment command:**
name the intended database explicitly. The **platform** is `mrml`, the
**historical** database is `mrml_a3_s3`, and the admin account is **also
named** `mrml`; the role name and database name are independent. Treat
`POSTGRES_DB` (Compose bootstrap default), `MRML_DATABASE_URL` (application
or Alembic target), and `MRML_TEST_POSTGRES_URL` (test-only target) as
separate settings. Never infer the runtime's actual database from the
container name, successful tests, or the `mrml` role name. Before an
Alembic or provisioning operation, inspect the sanitized target database
and active role; reject `mrml_a3_s3` as the v0.1 deployment target.

**Next controlled gates (not yet executed):** (1) verify the already-created
backups by restoring into an independent disposable PostgreSQL 16 instance;
(2) inspect baseline data/versions after restore; (3) initialize the
previously empty **`mrml`** database through `0008_successive_claims` as the
administrator; (4) verify its schema and Alembic revision; (5) provision
restricted roles against **`mrml` only**; (6) configure distinct credentials,
verify runtime denials and journal access; (7) safely recreate only the
Compose container with the original named volume to apply loopback binding.
None of these gates authorizes broker writes or operator approval issuance.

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

The inventory and 0008 initialization below describe the original cutover.
For a separately authorized deployment, inventory the actual target and
rehearse the reviewed revision on an isolated restore before migration.
Use the revision-specific provisioning checks below and the applicable
deployment audit for the expected state.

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

Inventory records appropriate to the **specific database** before changes.
For the observed empty `mrml` database, document the absence of tables rather
than attempt journal queries. For `mrml_a3_s3`, record its `0004` revision and
preserve its existing ingestion and market-data records separately. After
`mrml` is initialized to `0008`, capture execution-journal row counts and,
if any exist, selected private intent/claim identities and fingerprints.
Include runs, execution accounts, intents, evidence, claims, observations,
assessments and gate transitions only where those tables actually exist. Review
the effective host authentication rules via `pg_hba_file_rules`, selecting
only `type`, `database`, `user_name`, `address`, `auth_method` and
whether `error IS NULL`. Ensure that the first matching loopback rules for
both administrator and runtime require SCRAM. Docker port forwarding may
present a bridge address to PostgreSQL. Account for the address actually seen
by the server. A password-free URL does not establish the authentication
method. Review host-network and Docker access separately.

Maintain private, separate backups of **both** `mrml` and `mrml_a3_s3`.
The existing operator backup step was reported complete. Do **not** recreate
those backups merely to progress unless the archive checks or recovery
rehearsal show they are unusable. For reference, this command explicitly
specifies the *database name* `-d` independently of the *administrator role*
`-U`:

```sh
umask 077
for db in mrml mrml_a3_s3; do
  docker compose exec -T db pg_dump -U mrml -d "$db" -Fc > "$db-before.dump"
done
```

Keep private backup files outside the repository and avoid shell tracing.
Check command exit statuses and archive integrity. Restore each archive to a
**separate disposable PostgreSQL 16 instance** (distinct from the active
cluster, not merely a different database within it), using explicit database
targets and `pg_restore --exit-on-error --no-owner --no-acl`. Verify
`mrml_a3_s3`'s `0004` revision, table inventory and recorded historical
rows, and verify that the restored `mrml` remains initially empty.
Rehearse provisioning and migration **only on the restored `mrml`** database;
ensure that `mrml_a3_s3` in the active cluster remains untouched.
Keep schema/ACL inventory, existing volume, and both backups. A restore
rehearsal is required before changing the workstation.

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
`0008_successive_claims` **targeting the previously empty `mrml` database
only**. The first Alembic migration creates the schema; absence of
`public.alembic_version` on `mrml` before initialization is expected.
Do not run Alembic on `mrml_a3_s3` or upgrade its `0004` schema as part of
this task. Verify the maintenance URL's database and role explicitly before
running `alembic upgrade 0008_successive_claims` for that initial cutover
(and reconfirm after). On a fresh installation, initialize Compose with a
private, administrator-only environment file passed via `--env-file`.
Set `POSTGRES_PASSWORD` in that file to a private, nonempty bootstrap
password before starting the database. The example leaves it blank, and
Compose rejects an empty value. Then run Alembic to this revision and follow
the same SQL provisioning steps. Alembic reads `MRML_DATABASE_URL`
from its process environment. Set the administrator target only for the
maintenance command, with a protected libpq passfile if needed. Verify
`alembic current` and `alembic check` using that identity.

From the repository root, apply the script with psql error stopping enabled,
**specifically to `-d mrml` and never to `mrml_a3_s3`**. The provisioner
requires the existing database-owning superuser, verifies the schema and
revision, and rejects conflicting role attributes, ownership or memberships. It runs in one transaction and can be reapplied at the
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

### Revision 0015 native evidence provisioning

Rehearse the upgrade from 0014 and reapply `scripts/postgres/provision_roles.sql`
on a disposable PostgreSQL 16 restore before accepting deployment. Inventory
the original v1 attestation bytes and digests before and after the rehearsal.
Confirm that both admission roles remain NOLOGIN with CONNECT denied, the
runtime and issuer have no acquisition API access, and PUBLIC has no EXECUTE.
The staged service gets the exact native resolve and record functions. Their
NOLOGIN owner can read the referenced intent and principal fields and insert
native evidence through the checked path. The service has no direct rights to
the new ledger.

The isolated bootstrap needs the exact configured demo account, a reviewed
diagnostic policy, the existing service-to-scope mapping, an active scoped
principal and its Linux peer UID mapping, and private durable recovery state.
Service login, owner-only migration, readback and unresolved marker handling
remain separate deployment tasks. The maintainer accepted the local 0015
database deployment on December 6, 2026.
[0015 deployment acceptance](MRML_E2C_2C3A_PROTECTED_NATIVE_EVIDENCE.md#maintainer-deployment-acceptance--2026-12-06)

## Revision 0018 staged protected transaction privileges

On a disposable rehearsal or separately authorized deployment, rerun
the existing `scripts/postgres/provision_roles.sql` as the dedicated
database-owning administrator after migration. Verify both admission
roles remain `NOLOGIN`, without database CONNECT, CREATE or TEMP.
Verify the service has only the reviewed acquisition-schema USAGE and
seven named API EXECUTE grants. The function owner owns those functions
and receives the backing grants listed in the implementation audit.
The administrator retains ownership of the schemas and authority tables.
The maintainer accepted the staged PostgreSQL deployment on
`komplett/mrml` on December 7, 2026. Protected service deployment,
authenticated read-only acceptance and quantitative clock-quality
acceptance follow in 3C.3.
[0018 privilege inventory](MRML_E2C_2C3C1_PROTECTED_TRANSACTION_AUTHORITY.md#added-backing-acls) ·
[0018 deployment acceptance](MRML_E2C_2C3C1_PROTECTED_TRANSACTION_AUTHORITY.md#maintainer-deployment-acceptance-2026-12-07)
