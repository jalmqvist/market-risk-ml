# E2C-2C.3B.2 protected atomic admission integration

The maintainer accepted 0016 on `komplett/mrml` on December 6, 2026.
Revision 0017 was exercised in disposable PostgreSQL. [0016 acceptance](MRML_E2C_2C3B1_APPROVAL_POLICY_PROVENANCE.md#maintainer-deployment-acceptance--2026-12-06)

## Worker and evidence

The parked worker accepts only the committed intent UUID and the Unix socket
peer. It derives the principal through the existing peer-credential mapping
and uses the native collector's exclusive state-directory lock. It collects
the original authenticated account-wide observations before taking any
database row lock. The collector hands the worker canonical native-v1 evidence
and the original in-memory monotonic origin. The native-v1 bytes still
describe a historical diagnostic refusal with missing clock quality.
Reproducing them independently verifies encoding, provenance bindings and the
original diagnostic result. Current assessment runs the same versioned risk
calculation with additional elapsed time from the original in-memory origin.

There is no historical-record input to the worker. A historical readback
resolves the exact recorded identities and bytes without recovering the
original monotonic origin or starting a new freshness window. The same
transaction must record the native evidence and its decision. PostgreSQL
stamps the actual top-level recording transaction unconditionally in an
administrator-owned insert trigger. A supplied tag cannot override it.
Existing native rows keep their original canonical contents and digests,
with a null transaction tag. The decision trigger refuses both untagged
history and evidence committed by a different transaction.

## Transaction

The worker durably creates the existing pending marker with the original
intent, principal, acquisition, session, request and new decision and claim
identities. It then opens one READ COMMITTED transaction with bounded lock
and statement waits and synchronous commit. Under the existing account row
lock it reloads and compares the committed v2 canonical intent, typed
terms, fingerprint, authorization, exact approval and original timing.
It requires the original scoped approval-principal relationship, active
operator principal, current protected-service scope mapping, and exact
applicable approved policy identity, digest and approval time. It
independently decodes the policy and matches it to the capture. The
protected native record path revalidates the acquisition's own identity
and scope in the same transaction.

The restricted scope is the first IG demo SEK CFD EUR/USD Mini market OPEN,
BUY or SELL, 0.10 contracts with a 100-conventional-pip ordinary distance
stop and force-open. The worker independently recalculates exact Decimal
risk, funds, reserve, margin, FX and freshness checks and enforces session
dealing entitlement. It requires two available empty authenticated native
inventories and separately checks the latest complete account-wide flat
observations through gate recovery. The legacy and native paths share the
combined chronology check from the earliest collection start to the latest
observed timestamp. Each read must be fresh and their combined span must fit
the existing `MAX_COLLECTION_SPAN` bound. The normalized gate observations
are immutable corroborating inputs and their exact identifiers, types and
digests are bound to the decision. There is no projection or creation of
synthetic broker records. Any prior account claim, reservation, unverified
exposure or gate restriction prevents the first OPEN. The row lock serializes
database facts. The sequential broker inventories do not form an atomic
broker snapshot.

## Write set and chronology

The single write set comprises one new native evidence row, a new row in
the original reservation ledger, the claim event and first claim in the
original journal, and one private `native_open_decisions` row. Existing
intent, action approval, scoped principal, policy approval and gate
observations are referenced by exact identities and digests. The native
decision is explicitly versioned and keeps legacy decision and acquisition
relationships intact. It stores the current risk calculation and clock
context separately from historical native-v1 evidence. Scoped foreign keys
bind exact authority records, and reciprocal constraints prevent a native
claim or reservation from committing without its corresponding decision.
A historical native record cannot be attached to a later decision.

The fixed deadline is bounded by the original action expiry, native
recording wall limit, original monotonic origin and recording lifetime,
normalized collection freshness and the risk assessor's minimum remaining
quote, receipt and FX budgets. The assessment also checks acquisition span
and clock consistency. Later samples can only tighten the bounds. The
process passes its latest sample into the nested recorder and carries the
recorder's final sample back into admission using the original monotonic
origin. It checks wall and full-precision monotonic progression after the
lock, after authoritative writes, and after persisting the expected write
set immediately before COMMIT. The database clock sequence covers lock,
attestation, recording, reservation and the samples on both sides of marker
persistence. A final clock below the pre-marker sample refuses COMMIT even
if it is within the original deadline. PostgreSQL still checks the recording
and decision deadlines at transaction commit. Absolute
monotonic origins are never serialized.

## Recovery and privileges

The process validates reciprocal constraints, then fsyncs the exact
precommit snapshot and directory through the existing expected write-set
protocol. It submits COMMIT once. A fresh read-only primary connection
checks the entire scoped write set after acknowledgement or uncertainty.
The snapshot excludes mutable retirement and active-principal lifecycle
flags. A missing, conflicting or unavailable readback preserves the hold,
as does successful historical readback. A failed write or expiry after
marker persistence also retains the original hold. There is no retry,
recapture or automatic hold clearance.

Migration 0017 adds the private native decision relation and narrow
relationships on the existing ledgers. Existing legacy records, legacy
readback snapshots and historical native-v1 canonical bytes are preserved.
The migration refuses downgrade with native authority history. Provisioning
recognizes 0017 and grants no new runtime, issuer or acquisition privileges.
The native decision table starts empty. Both admission roles remain staged
with `NOLOGIN` and without ordinary CONNECT.

The worker has no deployed entry point. The disposable fixture uses an
owner transaction and temporarily assumes the acquisition service identity
only for the existing protected recorder call, following the prior
rehearsal. It uses synthetic IG transport, policy, identity and clock
quality and explicitly defers only the seven named empirical blockers.
Only the fixture modifies the native decision insert barrier and native
claim trigger to exercise the complete write set. The production legacy and
native CHECK(false) barriers, version-2 preparatory claim guard and
first-OPEN guard remain active. Production retains all seven E2B blockers
and the missing quantitative relative UTC-error refusal.

3C must review the protected same-transaction write and scoped readback
privilege design, durable recovery and operator clearance, a quantitative
clock-quality source and authenticated service deployment. No operational
policy or authority was activated and no real IG traffic or broker mutation
occurred.

## Review regression coverage

The fixture rejects individually fresh normalized reads with an excessive
combined span, an existing account reservation or claim, insufficient
funds, quote expiry while waiting for the account lock and an unexpected
empirical blocker. Two workers with independent state directories and
captures contend on the same account row. At most one complete write set
commits, and both original hold identities remain available for review.
Sub-deadline wall and monotonic regression across the nested recorder and
database regression after expected-marker persistence prevent COMMIT.
Direct PostgreSQL tests verify that insert-time transaction stamping replaces
a supplied value and that historical native evidence cannot satisfy the
same-transaction decision guard.

## Maintainer deployment acceptance — 2026-12-06

The maintainer reported `deployed_and_verified` under schema
`mrml-0017-deployment-v1` for PR #53 at merge
`ce6d3688d0be4294c1869744dc4a2c1331d46f80` and independently reviewed head
`078a1686dea662acf810589ab42405e56c8194ca`. The 225,207-byte private backup
had a verified TOC. A network-isolated restore, migration, provisioning
and verification passed. `komplett/mrml` upgraded from 0016 to 0017 and
retained its original historical fields.

The initial local rehearsal encountered a script SQL interpolation defect.
A subsequent attempt stopped with an unidentified Docker exit code. The
corrected diagnostic script completed both the isolated rehearsal and the
workstation deployment. The earlier problems occurred in the local
deployment tooling. Private reports, scripts and backups remain outside
version control.

Verification covered account integrity, the authority ledgers, protected
acquisition APIs, principals, policy, native evidence and native admission.
It counted eleven account serialization triggers, eight native decision
foreign keys, three reciprocal native foreign keys, six native admission
triggers, four helper functions and three nullable provenance columns.
Both decision barriers were active, reservation privileges were denied
to the service and both admission roles remained staged with `NOLOGIN`.

One original diagnostic approval remained. Acquisitions, attestations,
native evidence, operational decisions, native OPEN decisions, reservations,
claims, operational claims, native claim and reservation bindings, native
recording tags, operator principals, approval principal bindings, service
scope mappings, version-2 intents, policy definitions and approvals, and
action-policy bindings all remained at zero. No approval or policy was added
and no broker mutation occurred. `komplett/mrml_a3_s3` remains at 0004 and
`ryzzie/mrml` at accepted revision 0012. Operational authority requires
separate acceptance.
