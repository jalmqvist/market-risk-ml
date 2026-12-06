# E2C-2C.3B.1 exact-action approval and approved-policy provenance

Revision `0016_approval_policy` adds independent policy provenance and
version-2 action issuance for the configured IG demo SEK CFD account.
The accepted workstation checkpoint remains revision 0015.
[0015 deployment acceptance](MRML_E2C_2C3A_PROTECTED_NATIVE_EVIDENCE.md#maintainer-deployment-acceptance--2026-12-06)

## Policy identity and administration

The policy definition stores the exact `mini-diagnostic-policy-v1` byte
sequence included in the existing native digest calculation. PostgreSQL
derives SHA-256 from the stored bytes. The immutable definition binds an
identifier, digest, publication time, account scope, fixed
`ig-demo-sek-eurusd-mini-open-v2` profile and `mini-diagnostic-risk-v1`
assessment contract. It captures all policy parameters, including exposure,
margin, stressed loss, spread, price and FX stress, reserve, balance
tolerance, the three data ages, acquisition span and clock-error tolerance.
A changed definition under the same label has a different identity and
digest.

Publication creates a diagnostic definition. Explicit approval by the
database owner creates a separate row bound to the exact definition,
scope, profile and digest. PostgreSQL records the authenticated database
login and database time. Approval makes the policy applicable immediately.
The partial unique index allows one applicable approval per scope and
profile. Retirement preserves the original row and records the database
login and retirement time. Retirement is permanent for that definition.
Replacing a policy requires a distinct reviewed definition and explicit
approval. The owner can retire and approve a distinct definition in one
account-serialized transaction. This lifecycle covers the one-cycle
prototype with one effective definition and durable history.

A separately reviewed administrative procedure should verify the intended
SEK account, run the shared versioned policy decoder and parameter checks,
review all limits and the digest, then publish and explicitly approve the
exact definition under the database-owner boundary. The owner should take
the account lock before changing the effective policy. The database guards
also serialize publication, approval and retirement using that lock.
The protected issuer independently runs the same decoder before presenting
a policy. SQL validates structural bindings and digest integrity. Canonical
policy reconstruction and semantic parameter validation use the shared
Python contract. The database owner remains trusted for policy review,
and the protected issuer login remains private to its existing launcher.

The operator confirms the committed action through the existing protected
interactive issuer. The same maintainer may separately act as the database
administrator through the existing administrative boundary. The issuer
and protected acquisition service have no policy administration grants.
A policy approval carries no execution authority. A digest in diagnostic
native evidence establishes the policy bytes used for that capture.

## Action confirmation and database integrity

The issuer accepts the committed version-2 restricted Mini market OPEN
for either direction, at exactly 0.10 contracts and an ordinary stop
distance of exactly 100 conventional pips. The canonical intent retains its
explicit unit, force-open, and absence of guaranteed or trailing stops and
take-profit terms. Unsupported requests refuse before presentation. The
operator sees the original canonical intent and fingerprint, conventional
pip units, policy UUID and digest, and a concise display of the risk limits.
Presentation performs no live risk assessment.

The existing authenticated challenge and timing rules apply. Issuance
re-reads the exact presentation after confirmation. The new
`mrml_issue_approval_v2` then takes the existing account row lock and
per-intent advisory lock in that order. It verifies the committed request
bytes, exact restricted terms, fingerprint, authorization UUID and scope.
It resolves the active principal and applicable approved policy again
under the account lock and compares both to the original presentation.
Missing or ambiguous results, a retirement, or a switch to another
definition causes refusal. Database time is checked after the locks.
The original 60-second confirmation window and expiry five minutes after
the original start apply.

The function writes the policy binding and original approval atomically.
The existing principal-at-issuance trigger binds the active principal.
A database trigger requires protected provenance on version-2 approval
inserts. Scoped deferred foreign keys require the exact original approval
timestamps and principal binding at commit. Unique constraints retain the
original authorization and intent identities. Replaying the same confirmation
can return the original issue time, and conflicting confirmations refuse.
Immutable history and the binding insertion guard prevent retrospective
attachment to an existing approval.

## Recovery, compatibility and privileges

Uncertain commit triggers read-only recovery with the original presentation
and timing. Readback compares the original authorization, scoped committed
intent, canonical bytes, fingerprint, operator, principal, exact approved
policy UUID and digest, confirmation start, issue time and expiry. It
requires the immutable principal and policy relationships. The historical
query deliberately resolves retired principals and policies. A recovered
approval records past issuance and future eligibility requires a separate
current applicability check. Missing or conflicting evidence stops recovery.
Recovery never renews, reissues or repairs an approval.

Version-1 requests keep their canonical bytes and existing issuance and
recovery. The historical no-stop diagnostic approval stays diagnostic and
receives no new provenance. Legacy acquisition-v1 and frozen
`ig-demo-mini-native-evidence-v1` bytes, digests and calculation semantics
remain compatible. Diagnostic captures may continue using unapproved
policies.

Migration 0016 adds three private authority tables with owner-only
administration and three narrow issuer functions with fixed search paths
and PUBLIC access revoked. Apply the reviewed PostgreSQL provisioner after
the migration on a disposable deployment rehearsal. The issuer receives
only the new presentation, issuance and historical readback functions,
without direct authority-table access. Runtime and acquisition receive
none of the new grants. Both admission roles stay staged with `NOLOGIN`
and without ordinary CONNECT. The new tables start empty and downgrade
refuses with policy or version-2 approval history.

## Verification

Disposable PostgreSQL tests exercise the 0015 upgrade with existing diagnostic
approval history, exact BUY and SELL presentation, canonical policy encoding,
scope and privilege refusals, lifecycle serialization, concurrent issuance,
deferred rollback and uncertain commit recovery. Regression tests exercise
legacy native and acquisition fixtures, account integrity, the staged roles
and the existing admission and claim barriers. Policies in these tests are
synthetic. Workstation deployment of 0016 and authenticated native service
acceptance were outside this validation.

## Operational boundary and next step

No operational policy was approved or activated. PR #50 examples remain
diagnostic test values. Revision 0016 was exercised only on disposable
databases. The issuer still grants zero dispatch authority.
`operational_decisions_disabled CHECK (false)`, the first-OPEN claim guard,
the version-2 preparatory claim guard, immutable reservations and claims,
and recovery holds remain in force. There was no authenticated IG traffic
or broker mutation.

All seven E2B blockers continue to apply.

- `broker_session_expiry_unknown`
- `mini_size_increment_unsupported`
- `mini_rest_size_acceptance_unverified`
- `native_quote_scaling_unverified`
- `broker_quote_update_freshness_unverified`
- `rest_protective_stop_conversion_unverified`
- `sek_execution_margin_unverified`

3B.2 must independently verify the committed action, authenticated approval,
active principal, still-applicable approved policy and authenticated native
evidence under the account lock. It must compare the exact evidence intent,
principal and policy digest, re-evaluate timing, risk and funds, and fail
closed on blockers or recovery holds before any future atomic write set.
Authenticated protected acquisition, clock quality, protected recovery,
full CLOSE eligibility and dispatch safeguards remain later acceptance work.
