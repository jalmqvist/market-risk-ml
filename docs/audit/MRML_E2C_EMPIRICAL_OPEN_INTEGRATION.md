# Protected empirical OPEN integration checkpoint

Starting from main commit `2d58ca6782ddedacb221ec45a02f506c1b7d634f`,
this checkpoint binds a separately issued empirical OPEN approval to protected
read-only acquisition. The policy remains `ig-demo-sek-eurusd-mini-rc1`
as identified by SHA-256
`e51321b71a560724414884791164b24e05f1fe95e3cdd7f3d3a8913649ef53b5`.
Existing deployment and execution entry points retain their existing barriers.

## Authority exercised

Migration `0023_empirical_open_approval` gives the existing issuer role narrowly
scoped presentation and issuance functions. It gives the protected admission
service a separate approval lookup. The private approval table binds the intent,
principal, approved empirical policy, original time window, canonical action,
and wire digest. The reviewed wire includes FILL_OR_KILL, quantity 0.10, ordinary
stop distance 100, USD, direction, and force-open. Legacy approvals and empirical
approvals for the same intent are mutually exclusive.

The protected process verifies the calling Unix peer, checks its local recovery
state, resolves the exact approval as the service role, and reacquires the
approval after bounded native reads. The authoritative execution quote and FX
observation use the same v4 response and receipt. The assessment and its
observation bindings are in memory. The test drives the normal IG native parsers
over mocked HTTP responses under distinct PostgreSQL issuer and service roles.
It observes zero calls to the order mutation endpoint and no admission decision,
claim, or attempt.

## Work required for the connected lifecycle

The empirical approval still needs to bind to one atomic protected admission
transaction with durable acquisition evidence, approval consumption, claim,
reservation, and positive acknowledgment. Dispatch still needs to couple that
commit to durable exclusive ownership, positive fence and marker acknowledgments,
and final same-session preflight. Protected confirmation, the rolling read
budget, independent attribution and successor replay, and structural full CLOSE
eligibility also remain open. No positive end-to-end execution evidence exists
in this checkpoint. The tests use synthetic observations throughout.
