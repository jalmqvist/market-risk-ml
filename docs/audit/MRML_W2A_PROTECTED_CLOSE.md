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

## Stopping point for maintainer review

The accepted database contract gives the empirical lane one lifetime admission
slot per account. Migration 0024 enforces a unique version-5 hold per scope,
a unique empirical decision per scope and a decision revision fixed at zero.
Its protected writer also requires empty inventory and no previous claims,
reservations or transitions. Migration 0025 hard-codes OPEN for connected
attempts and rejects any gate transition or other hold whose state differs from
`cleared`. Migration 0034 records the requisite OPEN successor transition and
leaves the resolved OPEN hold in the durable `committed` state. The local
pending marker blocks acquisition, and the existing archive helper requires a
durably `cleared` hold. Changing the OPEN hold to `cleared` would invalidate
migration 0034's gate replay, which requires the exact `committed` state and
event. The handoff needs to retire the local OPEN marker against that specific
replayed result while retaining the OPEN hold history. The accepted OPEN
currently prevents every later dispatch through the existing protected interface.

The handoff crosses two further protected boundaries. Migration 0034's
`read_empirical_open_finalization` limits validated readback to the
reconciliation service. The gate replay helper exposes an assessment, attempt,
transition and source digest. Admission needs a
server-derived binding for the exact result, attempt, decision, claim, native
lineage, successor, resolved hold, account, instrument and deal. Migration 0026
uses the OPEN request reference for historical dispatch lookup. The CLOSE wire
has no allocated request reference and needs a separately persisted broker
acknowledgement for future confirmation. The existing dispatch acknowledgement
parser and outcome writer only accept an echo of the preallocated OPEN reference.

A second worker or a caller-provided predecessor would leave these authority
constraints unresolved. The focused change needs a coordinated migration of
the existing protected interfaces: operation-scoped uniqueness, an authoritative
OPEN-to-CLOSE gate and marker handoff, and operation-aware dispatch readback.
Preserve the lifetime OPEN slot and fence, bind exactly one CLOSE slot to the
validated successor, and keep every other non-cleared hold blocking. Review is
needed on that authority change before implementation under the W2A stopping
rule. No schema, role or runtime changes are included in this assessment.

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

## Verification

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
