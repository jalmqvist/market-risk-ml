# E2C-1 atomic admission foundation

This increment implements PostgreSQL storage and privilege isolation for the
[reviewed atomic admission contract](../architecture/MRML_ATOMIC_ADMISSION_CONTRACT.md).
The maintainer accepted the full clean PostgreSQL 16 migration chain and role
provisioning on `ryzzie` at commit `7a1f24a` with Python 3.13.13. Runtime was
LOGIN and issuer, admission service and admission owner were NOLOGIN. All
application roles lacked elevated privileges and memberships. Runtime and
issuer had database CONNECT and public schema USAGE, with private authority
and reservation access denied. Both admission roles lacked tested database,
schema and private-table access. All three private triggers were present and
enabled. Approvals, reservations, claims, acquisitions and operational
decisions were empty, and the decision constraint was `CHECK (false)`.

The maintainer subsequently accepted the established `komplett` platform
upgrade from 0010 to 0011. Private backup, network-isolated restore and migration
rehearsals, provisioning and post-deployment checks were completed. The report
returned `deployed_and_verified`. Execution and gate history were preserved,
including the original diagnostic approval. Both 0011 private tables and the
reservation and claim ledgers were empty. Both admission roles remained staged.
The historical `mrml_a3_s3` database remained at `0004_ig_gap_revisit`.

## Storage at 0011

| Object | Enforced contract |
| --- | --- |
| `mrml_authority.trusted_acquisitions` | Immutable evidence data, with unique acquisition and capture identities. The scope FK and insert trigger require the exact existing IG demo account. The profile is fixed to Mini and the active SEK CFD account. A nonsecret local session UUID and capture UUID identify the claimed acquisition. |
| Exposure manifests | Version 1 accepts allowlisted position and working-order facts as JSONB. Counts must match complete supplied arrays, side and quantity are checked, and deal IDs are unique within and across collections. Generated SHA-256 values hash the UTF-8 PostgreSQL 16 JSONB text representation of each stored array. Array order and numeric representation are preserved in that digest contract. |
| Evidence time and limitations | Ordered finite local timestamps cover authentication, collection and local freshness bound. Broker quote timestamp and broker-supplied row dates are separate and optional. Every row must be `UNTRUSTED` and explicitly record `UNATTESTED_PROVENANCE`. Counts, digests and supplied timestamps establish storage integrity only. A future trusted collector must independently establish coverage, sanitize all source fields and attest acquisition. The record format has no raw response body, credential or session-token fields. |
| `mrml_authority.operational_decisions` | Parked structure with scoped foreign keys for intent, exact approval (including operation and fingerprint), acquisition and predecessor. Unique intent, approval, acquisition and predecessor references, exclusive expiry and OPEN/CLOSE shape are declared. `operational_decisions_disabled` rejects every insert, including inserts attempted by the migration owner through ordinary DML. |
| Immutability | Both tables reuse the journal statement trigger for UPDATE, DELETE and TRUNCATE. The new schema's three helper functions use fixed `pg_catalog, pg_temp` search paths and invoker rights. No public API exists. |

The approval ledger gains one unique index to support the scoped decision
foreign key. The migration neither copies existing rows nor changes E1
consumption, its uniqueness constraints or the 0008 claim guard. Reservation
and reciprocal claim linkage are deferred together. A historical E1 row or
legacy claim has no path into operational authority.

## Provisioning

`scripts/postgres/provision_roles.sql` supports dedicated PostgreSQL databases
at revisions 0008 through 0011. At 0011 it requires the administrator-owned
`mrml_authority` schema alongside `public`. It rejects unexpected application
schemas, elevated roles, membership edges and unsafe ownership.

| Principal | Effective boundary at 0011 |
| --- | --- |
| Migration administrator | Owns the schema, tables and helpers. Only administrative DML can persist evidence, which is always untrusted. |
| `mrml_runtime` | Existing journal and ordinary runtime grants. No authority schema access and no E1 reservation access. |
| `mrml_issuer` | Existing protected approval issuance and scoped presentation/replay grants. No authority schema or E1 reservation access. |
| `mrml_admission_service` | Reserved future service identity. NOLOGIN, no membership, no database CONNECT or authority schema, table or routine grants. |
| `mrml_admission_owner` | Reserved future function owner. NOLOGIN, no membership, no object ownership or application grants in this increment. |
| PUBLIC | No authority schema, table or helper access. Existing provisioner revocations on the dedicated database and public schema still apply. |

The migration is PostgreSQL-only. SQLite advances its Alembic marker without
creating these structures. PostgreSQL integration tests use a fresh database
per fixture so each can exercise the same `public` journal and private
authority schema layout as deployment.

## Workstation deployment after review

1. Confirm the target is the dedicated platform database and the starting
   revision is 0010. Verify the backup and reproduce the upgrade on an isolated
   PostgreSQL 16 restore as the database-owning migration administrator.
2. On the reviewed target, upgrade to `0011_atomic_admission_foundation` and
   apply `scripts/postgres/provision_roles.sql` as the database-owning
   administrator. The script runs in a transaction. Keep both new roles staged
   as NOLOGIN.
3. Verify both private tables are empty, the effective grant matrix matches
   this audit, and the previous approval, reservation, claim and gate data
   remain intact. Record the Alembic revision. Preserve the existing D2B2 OS
   and PAM configuration.

Downgrade to 0010 is online only. The downgrade locks both tables and refuses
if either contains immutable history. An empty downgrade removes the private
objects and the approval binding index. Provisioned cluster-level role names
remain staged, and rerunning the 0010 provisioner retains their isolation.

## E2C-2 review boundary

E2C-2 must bind authenticated acquisition and attesting service identity,
protected operator/account mapping, reviewed policy and native terms, actual
gate checks and replay evidence. It must enforce fresh PostgreSQL-time checks
after the account lock, new E1 consumption and reciprocal operational claim
binding in one transaction. Replacing the decision insert barrier requires
that complete invariant and a narrowly scoped claim guard, with acceptance
tests for history isolation and lost acknowledgements. A full CLOSE also
requires protected reconciliation proving accepted execution of the specific
operational OPEN and exact residual exposure. A dispatch attempt and broker
mutation remain later work.
