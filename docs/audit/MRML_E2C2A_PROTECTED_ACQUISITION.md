# E2C-2A protected acquisition provenance

PostgreSQL revision `0012_protected_acquisition` adds provenance for new IG demo
EUR/USD Mini acquisitions. Storage integrity comes from immutable evidence and
digests. Protected origin comes from the acquisition service and its database
identity. Evaluating whether an exact proposed trade is operationally supported
remains a separate step. E2B outcomes remain `REFUSED` and `INCOMPLETE`.

## Maintainer deployment acceptance

The maintainer accepted the 0011 to 0012 upgrade on `ryzzie` with PostgreSQL 16
and Python 3.13.13 and the established `komplett` platform database. The
`komplett` upgrade used private backup and network-isolated restore and migration
rehearsals. Its report returned `deployed_and_verified`. The original diagnostic
approval and execution and gate history were preserved. Reservations, claims,
acquisitions, attestations, service/account mappings and operational decisions
were empty. Both admission roles remained NOLOGIN and staged. Role privileges,
protected API ownership and execution grants, and the decision insertion
barrier passed verification. No approval issuance or broker mutation occurred.

## Service boundary

The internal acquisition service accepts a committed intent UUID from a trusted
dispatcher. The dispatcher must read that UUID from the same connected Linux
Unix-domain socket it hands to the service. Kernel `SO_PEERCRED` identifies the
peer UID, which the service resolves through a protected UID-to-operator-UUID
allowlist. The deployment must use a private listener under a dedicated service
UID and trusted parent directory, with no inherited listener or accepted-socket
descriptors exposed to callers. OS UID authority and host administration are
part of the trusted computing base. Missing or unsupported peer credentials
and unmapped UIDs cause refusal before network activity. This increment
provides the internal service boundary and installs no dispatcher or OS
identity mapping.

The trusted bootstrap supplies the protected database DSN, exact IG demo account,
credentials, operator mapping and local state directory. Use a single isolated
service process, and arrange a PostgreSQL authentication method that binds its
OS/service identity to `mrml_admission_service`. The database mapping is empty
after migration and is administered separately from the service. Both protected
configurations must agree before the collector contacts IG. E2A owns the fresh
demo login, transport and capture validation. The separate D2B2 issuer keeps
its existing authentication and issuance interface.

The application releases the local IG client, credentials held by that client
and session tokens at collection completion. The native broker session expiry
and broker-side termination are unverified. No session token is retained
for continuity. B3 session continuity and dispatch require separate authorization.

## Storage and canonical encoding

- `mrml_authority.acquisition_service_scope` is an administrator-managed map
  from the dedicated database login to one execution account row. The API
  resolves the committed Mini intent and exact IG demo scope from the map,
  including a fresh scope check on the write.
- `mrml_authority.acquisition_attestations` binds a service-generated attestation,
  acquisition, request and local session UUID to the intent, exact scope,
  authenticated operator UUID and PostgreSQL `session_user`. The request UUID
  also occupies the 0011 `capture_id` slot. The API inserts the acquisition first
  and derives both manifest hashes from that exact insert. It then inserts the
  attestation. PostgreSQL checks clock ordering and the exclusive deadline
  before insertion and after each insert. Conflicts and write
  failures roll back both inserts. History rejects UPDATE, DELETE and TRUNCATE.
  Administrative fixtures retain their 0011 `UNTRUSTED` provenance and the API
  has no operation to attach an attestation to a pre-existing acquisition.
- The version 1 extension hashes the exact UTF-8 bytes of sorted-key,
  whitespace-free JSON from the protected collector. Timestamps for local
  observations are UTC with six fractional digits and a trailing `Z`. Broker
  row date labels keep their timezone-unknown status when no zone was supplied,
  and their values remain independently unverified. The broker quote timestamp
  stays null. The native market update time stays a time label. Wall-clock
  bounds and monotonic elapsed observations have distinct fields. The local
  deadline uses the earlier of the E2A authentication wall-clock bound and the
  conservative remaining monotonic allowance at capture completion. The
  service carries the original authenticated monotonic reference to the write.
  After serialization, marker synchronization and database connection setup,
  it checks elapsed age and wall-clock order immediately before submitting the
  insert. This check can only refuse; it never moves the stored deadline.
  Readback and restart give that bound no new validity.
- Finite decimals use fixed-point JSON numbers without binary float conversion
  for broker amounts. Native values retain their fractional precision. Local
  monotonic observations use decimal encoding of the measured elapsed values.
  Collection arrays preserve source order and the original 0011 PostgreSQL
  JSONB-text SHA-256 contract. The extension adds identity, per-read timing,
  account facts, explicit dealing entitlement, account-wide sequential coverage,
  typed native market values, explicit availability and limitations, and fixed
  collector/profile versions. Unsupported optional exposure fields use null.
  Native status tokens retain their reviewed E2A spellings, including `pct`.
  Canonical projection checks the reviewed field inventory of the native
  market, its nested types and account balances. Upstream field additions
  require a persistence review. Only allowlisted typed facts enter canonical
  evidence. Raw responses, transport credentials and tokens are excluded.
  The service sanitizes expected transport errors and exposes generic
  refusals or nonsecret write identities.
- PostgreSQL requires the exact version-1 envelope keys and rejects duplicate
  JSON keys. It checks identity and account bindings, entitlement, collection
  shape, timestamp ordering, numeric monotonic durations and their ordering,
  typed native field and balance shapes, and required findings for unknown
  broker session expiry, sequential exposure, unverified native terms and
  non-dispatchable status. The collector supplies interpreted native evidence
  and PostgreSQL continues to validate the 0011 exposure manifests.

## Privileges and trust model

| Principal | Provisioned boundary at 0012 |
| --- | --- |
| Migration administrator | Owns private storage and schemas, controls the scope map and can inspect history. |
| Admission owner | NOLOGIN, with no membership or CONNECT grant. Owns only the two API functions. Has schema USAGE, the intent and account columns used to resolve scope, read access to the private scope map, INSERT on acquisition and attestation, read access to returned manifest digest columns and execution of the four immutable validation/digest helpers. The 0011 insert trigger runs with this identity and reads the granted account columns. Foreign keys and statement triggers continue to enforce integrity. |
| Admission service | NOLOGIN with no membership or CONNECT grant. Has API schema USAGE and EXECUTE on its two functions. Has no private or public application table/routine access. |
| Runtime and issuer | Existing journal and issuance grants. No callable acquisition API or private authority access. |
| PUBLIC | No access to either the acquisition API or private authority objects. |

Both API functions use fixed `pg_catalog, pg_temp` search paths, qualified
application objects, typed parameters and static SQL. Operators supply only an
intent UUID to the service. The SQL write interface accepts the
service-produced canonical envelope and a principal derived by the service.
PostgreSQL authenticates the service login and verifies the stored scope and
envelope bindings. It cannot independently verify an IG response or the
operator's OS credentials. Compromise of the service, its credentials or
trusted administration invalidates the provenance assumption. Production
configuration must keep statement parameter logging, SQL tracing and exception
local-variable logging disabled for this data.

Provisioning is staged. It leaves the account map empty on a clean migration,
and neither admission role can log in. Tests use disposable databases and
explicitly enable the service login and grant CONNECT there. Downgrade is
online only and requires an empty attestation ledger and no configured mapping.
Existing 0011 evidence remains intact on an otherwise empty downgrade.

## Recovery and review boundary

Before sending a write, the service persists and synchronizes a pending marker
with the original intent and nonsecret write identities in its protected local
state directory. The directory must be pre-existing, service-owned, private and
on persistent storage supporting file and directory synchronization. It must
stay with the service through restart. The marker clears after an acknowledged
commit or after a local freshness refusal before the acquisition statement
was submitted. A failed or uncertain write leaves the original identities
available and stops further acquisition even after restart. An inaccessible or
unreadable marker path fails closed. A protected reconciliation workflow to
resolve and clear uncertain attempts is deferred.

The migration retains `operational_decisions_disabled CHECK (false)`. It
creates no approval consumption, reservations, claims or dispatch authority.
Reciprocal admission linkage, reviewed execution semantics and funds/risk
calculation, protected reconciliation and the controlled demo OPEN/CLOSE
lifecycle remain later increments. The 0011 clean-install acceptance on
`ryzzie` and the pending 0010 historical upgrade on `komplett` remain distinct.
A dedicated continuously available PostgreSQL server remains
post-pre-release infrastructure work.
