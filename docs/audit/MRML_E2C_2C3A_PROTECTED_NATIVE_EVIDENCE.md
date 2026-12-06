# E2C-2C.3A protected native evidence

## Version and authority boundary

`ig-demo-mini-native-evidence-v1` is a separate acquisition and attestation
contract collected by `e2c-2c3a-v1`. PostgreSQL revision
`0015_native_evidence` stores both in one immutable record. An in-place v2
of the legacy acquisition would require changing the v1 acquisition bundle
and its consumers or branching inside its authority tables. A separate
record keeps the existing v1 parser, bytes, digest, coverage and relation to
parked admission intact. Native evidence originates in a new protected
capture with its own identities. It has no reference to a historical v1
acquisition or attestation.

The public service method takes an existing intent UUID and the connected
Linux Unix-domain peer. It uses `SO_PEERCRED`, a protected UID mapping, and an
active database principal on the configured service scope. The service
resolves the committed request through the restricted API, rebuilds its
canonical bytes with the journal's encoder, checks the stored decimal
columns, operation, reference and fingerprint, and refuses configuration or
account mismatches before broker I/O. It generates acquisition, request and
attestation UUIDs, and uses the IG client's local nonsecret session
generation UUID.

The historical intent encoding has an unqualified stop distance. A newly
committed version-2 request explicitly specifies
`stop_distance_unit="CONVENTIONAL_PIPS"` inside the hashed canonical request.
It uses the exact Mini EPIC, 0.10 contracts, 100 conventional pips,
USD, market OPEN, BUY or SELL, no expiry date, force-open, ordinary distance
protection, no trailing support, and no price, take-profit or time-in-force
override. Version 1 remains byte-compatible and is refused for this profile.
Version 2 is diagnostic. The existing approval/operational evaluation paths
accept version 1, and direct and journal claim paths reject version 2. The
existing first-OPEN guard and `operational_decisions_disabled CHECK (false)`
remain active.

## Inventory and reproducibility

One explicitly authenticated demo session confirms the configured account and
login client before and after capture. A bounded account read confirms the
enabled active SEK CFD account. The process owns the transport and rejects
ambiguous identity, redirects, authorization failure and quota refusal with
sanitized errors. It uses no retry or reauthentication. The reviewed SQL API
trusts the isolated OS process for the broker facts. It receives canonical
observations through a version-specific signature and uses no broker
credentials or tokens. The capture includes these fields:

| Group | Protected fields |
| --- | --- |
| Identity | Contract and collector, scope UUID and exact provider/environment/account, intent UUID, canonical request and fingerprint, operator and service, capture/request/session/attestation UUIDs. |
| Market v2 and v4 | Endpoint versions, EPIC, instrument name/type, native unit, contract/lot size, status, delay, scaling and decimal-place factors. V2 details include expiry, bid/offer, native update label, size availability, pip metadata, dealing preference and flags, native size and stop rules, margin factor/unit/bands and native slippage. V4 includes bid/ask and currency size ladders, original integer epoch milliseconds, decoded UTC and apparent age at receipt. Ladder data is indicative. |
| Currency | Scope and currency, each response's receipt, and the native code, baseExchangeRate, exchangeRate, default and symbol fields. Quote-update time carries no FX publication provenance. The v4 reciprocal is a scoped candidate rate. |
| Account and inventories | Account ID, active/type/status/currency and balance, available funds, deposit and profit/loss. Positions v2 and working orders v2 are independent, sequential account-wide reads. Available arrays preserve deal IDs, EPIC, side, quantity, normalized terms, sanitized times/references and endpoint-specific booked or attached terms. A present empty array carries complete coverage. Missing, malformed, ambiguous duplicates and unsupported coverage are explicit and carry no complete rows. A malformed whole v4 quote projection carries a status and its request/receipt timing. |
| Timing and entitlement | Authentication, capture start/completion, account, v2, v4, positions and orders starts and receipts, quote update, assessment, permitted recording bound, and monotonic offsets. Session dealing entitlement has explicit field availability. |
| Diagnostic policy and result | Full `MiniRiskPolicy`, policy encoding version and SHA-256, profile and assessment versions, exact restricted input, evaluated clock and absent prior v4, candidate economics, conversion, funds, headroom, diagnostic validity, outcome, refusals, limitations and the seven E2B blockers. |

`decode_native_evidence()` verifies bytes and reconstructs the typed inputs,
uses the same `assess_restricted_mini_open()` implementation and compares the
exact derived projection. For incomplete inventories the historical assessor
receives unavailable exposure, while the stored evidence retains independent
statuses and the other inventory. All effective limits are required at
protected bootstrap. Policy bytes are the canonical array
`["mini-diagnostic-policy-v1", <policy object>]`. A change in limits under the
same identifier produces a different digest. This contract provides
diagnostic policy identity only. 3B needs a separately reviewed operational
policy approval bound to an exact policy digest and provenance.

The field lists in `protected_native_evidence.py` enumerate the reviewed
shape. Canonical encoding uses sorted compact ASCII JSON and rejects unknown
fields, duplicate keys, JSON Boolean/numeric substitution and non-finite
values. Decimal strings use Python Decimal's canonical text with exact
sign, coefficient and exponent, including trailing zeros. The codec bounds
exponent, adjusted exponent and coefficient length to 1200, while native
parsers impose tighter endpoint bounds. Decimal units follow the native
endpoint, explicit intent unit or names in the policy and result. Timestamps
are aware UTC with six fractional digits and a `Z` suffix. Durations use
integer microseconds. The v4 quote stamp remains an integer in milliseconds.
Arrays are bounded to 100 items and the canonical record to 4,000,000 bytes.

## Native-v1 maintenance and review corrections

Native-v1 owns its field inventory, including the shared market subtree. The
codec checks the ordered field names and a fingerprint of their resolved types
at load time. The frozen synthetic native-v1 fixture pins the exact canonical
bytes and digest, fixed identities and timestamps, policy, refusals and
candidate calculations. Replay explicitly invokes
`assess_restricted_mini_open_v1()`. Keep its calculation helpers and constants
stable for historical replay. Incompatible field, type, encoding or
calculation changes require a new version while retaining native-v1 decoding
and reproduction. Legacy acquisition-v1 has its own unchanged contract.

The diagnostic appends a dealing-permission refusal after the risk assessor's
findings when authenticated session entitlement is disabled, missing, malformed
or unsupported. Missing means the login omitted the field. A present null or
non-Boolean value is malformed in the native capture. The candidate economics
remain available where the underlying evidence supports them. Market dealing
status and authenticated session entitlement are independent observations.

Python verifies the exact committed intent by canonical reconstruction and
checks the fingerprint, operation, reference and exact stored numeric columns.
Missing, unknown or duplicate keys, type substitutions, malformed amounts,
and incompatible terms refuse at the protected boundary. The separate SQL
scope and intent restrictions remain in force. Version 2 stays diagnostic-only.

## Timing, persistence and recovery

Chronology starts with authentication, then the capture start, individual
sequential reads, final session check, completion, assessment, attestation
and database recording. The local binary64 monotonic readings are subtracted
from the authentication tick once using binary64 subtraction. The resulting
offsets are encoded losslessly as hexadecimal floating-point strings. Replay
uses the recorded offsets in the original diagnostic coordinate system.
They carry no absolute tick across restart. The collector has no defensible
relative UTC error bound and records its absence. The assessment therefore
records a clock-quality refusal and no remaining diagnostic validity.
The risk windows and account recording limit have separate meanings.

The 30-second authentication-to-recording limit is an upper bound on
recording an authenticated historical observation. The protected process
checks wall and process-monotonic bounds before and after the SQL write,
then explicitly samples both clocks immediately before calling COMMIT. It
compares successive samples with their full available precision and keeps the
original deadline. Regression or expiry at the final check rolls back without
submitting COMMIT and retains the original durable marker. A valid precommit
sample governs submission timing. PostgreSQL independently runs the deferred
wall check during commit, and eventual commit acknowledgement can arrive later.
PostgreSQL serializes on the existing account row, then rechecks the mapped
scope, active principal and intent and validates the recording time. A
deferred check also enforces the database wall deadline at transaction end
in the service's normal deferred-constraint mode. The service uses bounded
database connect, statement and lock waits and requests synchronous commit.
An expired write or binding change rolls back the transaction. A timely
record can still describe stale or adverse broker observations. The
recording limit establishes neither dispatch TTL nor broker session lifetime.

The protected functions have fixed search paths with PUBLIC access revoked.
SQL verifies the evidence digest, exact policy bytes/digest, committed
request bytes/fingerprint, top-level tags, scoped identities, operator
activity, account assertions and wall chronology. Scoped foreign keys
bind the intent and historical principal. The database enforces immutable
history and refuses downgrade with native evidence or v2 intent history.
Field-level parsing, monotonic chronology, broker truth, Linux peer identity
and assessment reproduction depend on the isolated process. A SHA-256 digest
binds bytes. Broker authenticity depends on the protected acquisition.

The native write helper uses a caller-owned transaction and never commits.
The staged service holds an exclusive native request lock on its private
state directory and shares the existing durable pending marker with v1. The
marker is created exclusively,
fsynced and includes exact intent and receipt identities, contract and
evidence digest before a write. An acknowledged synchronous commit clears
the marker. A failed or unconfirmed write preserves the original marker
and blocks subsequent acquisitions, including after restart. There is no
automatic retry, replacement, recovery readback or hold clearance in this
increment.

## Verification and next boundary

Synthetic transport and disposable PostgreSQL tests cover exact binding,
codec replay and tampering, malformed and incomplete evidence, policy
content identity, staged privileges, immutability, account-lock contention,
mapping and principal changes, expiry and uncertain commit/rollback. The
legacy acquisition and parked transaction suites remain regression checks.
At implementation review, revision 0015 deployment acceptance was pending.
No credentialed IG traffic, broker mutation or maintainer database changes
were used.

3B must review approval compatibility for the explicitly unit-bearing
intent, establish approved policy provenance, re-evaluate current timing,
freshness, funds and risk under the account lock, and check existing
authority blockers and holds independently. 3C must establish scoped
readback, uncertain commit recovery and deployment acceptance. Reconciliation
and hold clearance, session continuity, broker-side risk and dispatch
behavior remain later milestones.

## Maintainer deployment acceptance — 2026-12-06

The maintainer reported `deployed_and_verified` under report schema
`mrml-0015-deployment-v1` for PR #51 at merge
`2870dab1e93d3c94035ad1c04565af289da85d8c` and independently reviewed head
`06d686e2b95ba2e34ee744033534085021bec7ed`. The consolidated read-only
preflight, private 174,584-byte backup with verified TOC, network-isolated
restore, migration rehearsal, provisioning and verification passed. The
operator then confirmed the workstation migration of `komplett/mrml` from
0014 to 0015. Existing history was preserved.

Account integrity, authority, principals, the protected API and native
evidence passed verification. The deployed database had eleven account
serialization triggers, two new protected native API functions, two
reciprocal decision/claim constraints and four principal/context decision
foreign keys. Both admission roles remained staged with `NOLOGIN`.

The original diagnostic approval was retained. Counts were zero for
reservations, claims, operational claims, acquisitions, attestations,
native evidence, operational decisions, operator principals, approval
principal bindings, service scope mappings and version-2 intents. No new
approvals, reservations, claims or broker mutations occurred.
`komplett/mrml_a3_s3` remains at 0004 and `ryzzie/mrml` at the accepted
0012 baseline. The report and backup remain private and outside version
control. Authenticated operation of the protected native acquisition
service still requires separate acceptance.

[3B.1](MRML_E2C_2C3B1_APPROVAL_POLICY_PROVENANCE.md) establishes the approval
and policy relationships. 3B.2 integrates them in protected atomic admission.
