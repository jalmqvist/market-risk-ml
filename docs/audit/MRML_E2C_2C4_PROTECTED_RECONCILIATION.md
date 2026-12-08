# E2C-2C.4 protected OPEN reconciliation and full CLOSE eligibility

## Implemented contract

Revision `0020_open_reconciliation` adds two append-only records in
`mrml_authority`. A synthetic attempt requires the exact native OPEN decision,
first claim, original canonical intent digest and allocated reference, with
a matching verified admission commit in the 0019 recovery journal. A terminal
proof references the attempt, scoped observations and successor gate
transition. The account lock serializes all protected checks and inserts.
The existing observation journal also replays the version 2 OPEN input
projection through its existing opening correlation algorithm.

Protected attestation compares separately supplied acknowledgement,
confirmation and independently collected account-wide positions and orders
against the immutable inputs of the replayed transition. Accepted execution
requires one exact affected deal and matching market terms and protective
stop in the position. Definitive rejection requires complete flat readback.
Missing, uncertain, incomplete, conflicting, unsupported residual, contingent
and stopped or altered exposure withhold terminal proof. The attempt remains
durable. There is no resend, replacement or corrective-order path.

The rehearsal check for full CLOSE replays the protected predecessor and
requires complete fresh exposure with the same single EUR/USD Mini deal,
opposite direction and full 0.10 residual. A separately issued exact approval
must follow protected attribution, have an active scoped principal, and
remain within its original expiry with no reservation or claim consuming it.
Competing approvals or reservations refuse. The original OPEN claim and
reservation remain historical. The result carries the OPEN policy identity,
current observation IDs and exclusive validity deadline.

The disposable database owner supplies the independent synthetic observations.
Runtime, issuer and the parked admission service have zero access to the
new protected tables. The migration adds no login, endpoint or production
provenance writer. Both operational decision barriers and claim guards
continue to apply.

## Verification and release checkpoints

The focused PostgreSQL cases exercise accepted and rejected attribution,
full CLOSE and its expiry, approval and principal prerequisites, wrong
bindings, unsupported account exposure, durable holds, denied role access,
concurrent proof attempts, and transaction rollback. Existing admission
suites exercise both operational decision barriers. Synthetic tests use
disposable PostgreSQL 16 and mocked native acquisition.

The 34 focused reconciliation cases and both targeted operational decision
barrier tests passed on disposable PostgreSQL 16. The deployment tests
exercise the reviewed 0019 inventory separately from the 0020 rehearsal.
Local Ruff and mypy checks passed. The pinned real MPML runtime suite had
five passes and one expected failure, with 22 binding tests passing.
The separate frozen replay test passed using its historical MPML revision
and a Python 3.12 exporter. GitHub CI records the repository suites for the
exact pull request head.

This strengthens R6 through durable synthetic uncertainty, R7 through exact
protected attribution and R8 through separate structural CLOSE eligibility.
It establishes the OPEN predecessor needed by R9. Independent final-flat
CLOSE reconciliation remains pending.

2C.5 must supply actual wire-digest and pre-send marker provenance,
original-worker continuity, one-shot broker transport and associated recovery.
Empirical integration must provide reviewed exact CLOSE policy, explicit
risk and funds applicability and limits, an account-serialized approval
consumption and claim, and the synthetic end-to-end CLOSE resolution.
Maintainer migration and deployment acceptance and actual broker lifecycle
acceptance are separate pending checkpoints.
