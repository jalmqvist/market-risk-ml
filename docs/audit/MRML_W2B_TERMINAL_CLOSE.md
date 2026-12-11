# W2B terminal synthetic lifecycle

The reviewed W2A starting point is
`ecd732987dfbfd9d209d6d4319713cb8f195d65a`. W2B closes R9 for the synthetic
rc1 lifecycle and exercises R1–R8 end to end.

## Authority and reuse

CLOSE uses the original synthetic worker, confirmation lookup, scoped
account and inventory collection, durable per-GET reservations, and physical
receipts. Once the mutation continuation ends, the worker retires the capture
credit and each reconciliation GET requires its own reservation. The lookup
uses the attempt's immutable returned reference and the original session.

Migration 0036 adds an immutable CLOSE result and the terminal
`CLOSING_RESOLVED` gate reason. Its restricted finalizer takes the attempt,
principal and account. It replays the exact 0035 decision and 0034 predecessor,
requires definitive full closure of the attributed deal, and verifies complete
flat inventory and consistent SEK balances, zero deposit and zero unrealized
P&L. It projects the native confirmation and flat collections with the 0034
journal digest codec and projection lineage. It persists the result, successor
transition and committed recovery event in the same transaction. The terminal
receipt set is sealed. The ordinary OPEN assessment remains replayable
alongside the CLOSE proof. When replaying historical OPEN, the gate excludes
only the exact verified terminal CLOSE inventory projections from its
contradiction check. Other later observations still take the ordinary path.

Replay verifies the source-bound projections and both historical holds.
The exact CLOSE hold becomes resolved and the OPEN hold retains its original
committed event. Subsequent unresolved holds still restrict the account.
Commit uncertainty uses fresh readback of that exact attempt. Unusable
references, partial, rejected, conflicting or missing evidence leave the
CLOSE hold pending. The completed lifecycle retains both permanent action
slots and their ownership evidence.

## Timing

With a definitive first confirmation, each side uses 14 GETs: seven for
capture, one for immediate session preflight, one confirmation, and five for
independently authenticated final inventory and financial readback. Session
initialization is a separate POST. Since the rolling limit is 20 GETs in
60 seconds, the connected tests let the OPEN evidence age out before the
fresh CLOSE capture. Successful CLOSE then fits within 14 GETs including
reconciliation. The capture credit's use window and the post-dispatch
confirmation window are separate. A failed capture's credits remain charged
and can leave fewer reads for reconciliation. The original 20-second
confirmation window, two-second request limit and poll spacing, and five-poll
ceiling still apply.

For W3, assess rolling availability before authorizing a timetable and leave
headroom for confirmation polling and complete inventory after dispatch.
Schedule the fresh CLOSE acquisition after the OPEN read window permits the
full sequence. The 120-second holding target is for planning. It never renews
an approval or authorizes a repair.

## Finite acceptance

| Case | Expected result |
| --- | --- |
| BUY OPEN → SELL CLOSE and SELL OPEN → BUY CLOSE | Two exact separately approved fixture invocations, exact returned-reference confirmation, complete flat and consistent financial receipts, two historical committed holds and no outstanding claim |
| Native evidence substitutions | Wrong reference, wrong deal, unexpected quantity, partial execution, rejection, unrelated exposure, and unsettled balances leave the CLOSE pending |
| Unusable reference or uncertainty | No mutation retry and no inferred closure from inventory |
| Rollback, lost commit acknowledgement and competing finalizers | Whole transaction rolls back or exact terminal result replays without another result or dispatch |
| Restricted roles and restart | Only the scoped reconciliation API can finalize, direct result attribution is denied, historical OPEN replay survives, and no new mutation slot is created |

The fixture contract verifies synthetic execution only. The maintainer
deployment remains at 0019. Terminal broker semantics and operator workflow
remain for the later demo-adapter package.

## Verification commands

Both test database variables point to a disposable PostgreSQL 16 instance.
The PostgreSQL role fixtures require independent clusters for parallel
invocations.

```bash
mrml_pg_port=$(docker port "$mrml_container" 5432/tcp | cut -d: -f2)
export MRML_TEST_POSTGRES_URL="postgresql+psycopg://postgres@127.0.0.1:$mrml_pg_port/postgres"
export MRML_TEST_ROLE_ADMIN_URL="$MRML_TEST_POSTGRES_URL"
.venv/bin/pytest -xq -rs --tb=short tests/test_connected_empirical_open.py -k 'connected_terminal_close or migration_roundtrips'
.venv/bin/pytest -q -rs tests/test_account_gate.py tests/test_protected_reconciliation.py tests/test_postgres_roles.py tests/test_account_integrity.py -k 'test_account_gate or test_protected_reconciliation or test_postgres_roles or shipped_barriers_and_roles'
.venv/bin/pytest -q -rs
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/mypy src
git diff --check
gh workflow run ci.yml --ref codex/w2a-connected-protected-close -f verification=full
```

PR #67 records exact-head verification results and any runner limitations.
