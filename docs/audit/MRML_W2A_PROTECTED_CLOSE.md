# W2A protected full CLOSE assessment

Baseline: `3db5d5ccc5229bfc60d2e3559f60cfafa165ff36` (merged PR #65).
W2A targets R2–R6 and R8, while preserving R1, R3 and R7. Its exit requires
one synthetic full CLOSE invocation following an independently authorized
decision. The resulting attempt must remain available for W2B under R9.

## Reuse inventory

| Existing component | W2A disposition |
| --- | --- |
| Frozen empirical evaluator and reviewed IG serializer | Reuse unchanged. The evaluator accepts the attributed opening and fresh native exposure, enforces unchanged protection and a 5-point maximum spread, and omits OPEN-only risk requirements for CLOSE. The serializer takes the exact current position and produces direct DELETE version 1 with an opposite-side MARKET FILL_OR_KILL body. |
| Native account, market and inventory acquisition | Reuse the ordered synthetic capture, receipt projection, session identity recheck and dual-clock continuity. Supply protected predecessor evidence to evaluation and replay. |
| Independent empirical issuer and consumption | Reuse the principal, account, policy and validity model and the immutable decision as the consumption record. A CLOSE approval needs its own exact canonical bytes and protected predecessor binding. |
| Migration 0034 finalization readback | Reuse the expected OPEN result, native lineage, successor transition and resolved hold as historical authority. Expose a narrow protected binding to admission and check it under the account lock. Require fresh position and order evidence from the CLOSE session. |
| Existing structural CLOSE evaluation | Reuse its exact-residual and separate-approval acceptance expectations. Its public method expressly refuses an empirical OPEN predecessor and cannot serve as authority for this path. |
| Shared claims, reservations and account lock | Reuse the existing ledgers and account serialization. Extend the empirical decision binding to distinguish the two operations and carry the successor gate revision. |
| Dispatch ownership, fence and pre-send marker | Reuse the uninterrupted worker, positive commit acknowledgements, write-once markers, exact wire digest and final preflight. The dispatch database phase needs operation-aware authority and acknowledgement handling. |
| Post-dispatch read reservations and native receipts | Reuse the attempt-keyed persistence and read-budget machinery. The protected lookup requires a CLOSE branch keyed to the returned CLOSE acknowledgement, with attempt and native lineage intact for W2B. |

## Accepted baseline obstruction

Migrations 0024 and 0025 gave the empirical lane one lifetime hold and
decision per scope, fixed revision zero, and allowed only OPEN claims and
attempts. An expected OPEN under 0034 establishes a successor transition and
preserves the historical hold as `committed`. The general marker archive
requires a `cleared` hold. The maintainer accepted this obstruction and
authorized the bounded handoff after reviewing `11027a89bb72843c5ab615c18cb80b2571ec52ab`.

## Implementation

Migration 0035 extends the original tables with operation-scoped approval,
hold and decision uniqueness. The CLOSE approval references the exact
same-scope OPEN result and successor revision. The consumed decision and
dispatch attempt carry that binding through the existing claim and
reservation foreign keys. The claim ledger accepts claim two only from the
exact CLOSE decision created in the protected admission transaction. OPEN
retains claim one, revision zero, and lifetime uniqueness.

The protected issuer matches the reviewed wire and exact action to the
native-backed expected OPEN. The admission service derives the predecessor
from the immutable result, native and projection lineage, successor and
committed hold. It replays that binding under the account lock with the
fresh acquisition. Dispatch verifies the captured immutable result and the
current revision and holds under the same lock. Historical OPEN replay
continues to require its original committed event.

The worker verifies the local pending marker and OPEN ownership file against
the authoritative result, source digest, original directory and attempt
before hard-linking and syncing the archive. A restarted worker verifies the
archive before proceeding. The original OPEN fence remains in place. The
same acquisition, eligibility replay, wire serializer, claim transaction,
continuity checks, fence, marker and synthetic transport handle CLOSE.

The frozen rolling limit spans both actions. CLOSE capture happens before
its dispatch attempt exists, so migration 0035 adds an immutable credit
table scoped to the exact CLOSE approval. The existing read ledger requires
an attempt ID and is part of the OPEN proof. The worker reserves eight GETs
for acquisition and preflight before using them. The budget counts OPEN
capture and persisted reconciliation reads and charges unused CLOSE credits
conservatively through the end of their bounded use window.

OPEN still uses the preallocated reference. CLOSE takes its distinct
reference from the fixture acknowledgement. The outcome and attempt-keyed
readback retain it with the original CLOSE session and evidence. A missing,
malformed or reused reference preserves a pending hold, with no confirmation
poll for an unknown reference. W2B can use the same read reservation and
receipt storage for a usable reference.

## Finite acceptance matrix

| Case | Required result |
| --- | --- |
| Complete W1 lifecycle with BUY and SELL as separate fixtures | Native-backed expected OPEN establishes the exact predecessor. Independent CLOSE approval authorizes the opposite side and the complete 0.10 deal. The exact reviewed bytes reach the fixture once. |
| Missing, abnormal, rejected, historical or substituted predecessor | Refuse before consumption. Bind the exact OPEN attempt, decision, claim, result, lineage, transition and resolved hold with the reviewed scope and attributed deal. |
| Wrong account, instrument, deal, side, quantity or wire | Refuse before mutation. The exact request, approval, decision, evidence and attempt bindings agree. |
| Absent or changed residual, changed protection, unrelated positions or orders, stale or incomplete capture | Refuse before mutation. Fresh authenticated native account and exposure agree with the historical attribution. |
| OPEN approval, changed CLOSE approval, reused approval, competing CLOSE approvals or concurrent workers | No substitute authority, at most one CLOSE decision, claim, reservation and attempt, and no second OPEN. |
| Deadline crossed during lock wait or before send, changed identity or interrupted worker | No invocation. Any existing hold and ownership remain durable. The 120-second holding target grants no authority. |
| Ambiguous admission, fence or marker acknowledgement | No invocation without each positive commit acknowledgement. Restart cannot resume mutation authority. |
| Lost or ambiguous mutation outcome, acknowledgement or outcome commit | At most one invocation, no retry after restart, durable recovery restriction. A received acknowledgement carries its own CLOSE reference and leaves the hold pending. |

Use the existing W1 fault tests for common infrastructure and add focused
CLOSE-specific cases for the successor binding, policy inputs, competing
consumption and post-send hold. W2B must use the exact CLOSE attempt and
returned reference for independent attribution, prove fresh complete flat
positions and orders, replay the journal resolution, and resolve the hold.

Scope excludes actual broker I/O, deployment beyond 0019, partial CLOSE,
amendment, replacement authorization, automated strategies and W3.

## Baseline verification at the review checkpoint

The runtime and migrations tested were the merged baseline. Both database
variables pointed to the same loopback-only disposable PostgreSQL 16.16
instance. The 305 tests all passed, with zero skips. Alembic emitted 239
instances of its configuration deprecation warning about the missing
`path_separator` setting.

```bash
mrml_pg_port=$(docker --host=unix:///var/run/docker.sock port mrml-w2a-pg16 5432/tcp | cut -d: -f2)
export MRML_TEST_POSTGRES_URL="postgresql+psycopg://postgres@127.0.0.1:$mrml_pg_port/postgres"
export MRML_TEST_ROLE_ADMIN_URL="$MRML_TEST_POSTGRES_URL"
.venv/bin/pytest -q -rs tests/test_ig_empirical_policy.py tests/test_protected_reconciliation.py tests/test_connected_empirical_open.py tests/test_postgres_roles.py
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/mypy src
git diff --check
```

The pytest run collected 71 policy, 37 protected reconciliation, 193 connected
OPEN and 4 role cases. The connected OPEN selection includes an empirical
migration round trip. Ruff checked formatting for 226 files and mypy checked
79 source files. These results establish the starting regression baseline.
Connected protected CLOSE, its new acceptance cases and comprehensive CI are
pending.

## Implementation verification

The connected regressions ran with both database URLs configured on disposable
PostgreSQL 16.16. Use a fresh loopback-only PostgreSQL 16 container for each
parallel test invocation because the restricted-role fixtures create and drop
cluster-wide roles. Set `mrml_container` to that container name.

```bash
mrml_pg_port=$(docker port "$mrml_container" 5432/tcp | cut -d: -f2)
export MRML_TEST_POSTGRES_URL="postgresql+psycopg://postgres@127.0.0.1:$mrml_pg_port/postgres"
export MRML_TEST_ROLE_ADMIN_URL="$MRML_TEST_POSTGRES_URL"
.venv/bin/pytest -q -rs tests/test_ig_empirical_policy.py tests/test_protected_reconciliation.py tests/test_connected_empirical_open.py tests/test_postgres_roles.py -k 'not connected_protected_close'
.venv/bin/pytest -xq -rs --tb=short tests/test_connected_empirical_open.py -k 'connected_protected_close or close_presentation or migration_roundtrips'
.venv/bin/pytest -q -rs tests/test_postgres_roles.py tests/test_connected_empirical_open.py -k 'test_postgres_roles or migration_roundtrips or connected_open_dispatch or acknowledgement_loss or worker_interruption or waiting_for_empirical_account_lock'
.venv/bin/pytest -xq --tb=short tests/test_connected_empirical_open.py -k close_upgrade_preserves_finalized_open
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/mypy src
git diff --check
```

| Selection | Passed | Deselected | Skipped | Alembic warnings |
| --- | ---: | ---: | ---: | ---: |
| Policy, protected reconciliation, connected OPEN and roles | 305 | 2 | 0 | 239 |
| Final connected CLOSE, predecessor refusals and migration round trip | 5 | 192 | 0 | 8 |
| Final restricted roles, migration and shared dispatch faults | 16 | 185 | 0 | 24 |
| Populated 0034-to-0035 upgrade with finalized OPEN | 1 | 197 | 0 | 2 |

Selections overlap. The warning in each selection is the existing Alembic
`path_separator` deprecation. Ruff lint and format, mypy and the diff check
passed. The new CLOSE acceptance tests cover
independent issuer and service roles, missing native proof, the exact BUY and
SELL predecessor handoff, wrong action or account, wrong marker, interruption
during archive, an unrelated hold, absent residual, competing approval and
workers, durable rejection of an OPEN reference as a CLOSE acknowledgement,
credit exhaustion, and the original OPEN readback before and after the
dependent CLOSE. The frozen policy and shared worker regressions cover
changed protection, spread, deadlines, lost commit acknowledgements and worker
interruption. The populated upgrade regression starts with the 0034 finalizer
and compares its exact readback after 0035.

The candidate uses synthetic transport throughout. W2B still needs to perform
the confirmation and final-flat receipt sequence for the exact CLOSE attempt,
correlate its returned reference, replay terminal resolution and resolve the
CLOSE hold. A CLOSE without a usable reference remains held for independent
disposition. Comprehensive ready-PR CI and maintainer deployment acceptance
are separate checkpoints. The maintainer deployment remains at 0019.
