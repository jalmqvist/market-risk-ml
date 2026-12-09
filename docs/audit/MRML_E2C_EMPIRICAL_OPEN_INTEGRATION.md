# Protected empirical OPEN integration

PR #65A established independent empirical OPEN approval and protected read-only
acquisition. PR #65B starts from
`e39c2344583cef2a51a397edfdbc5eec1eaa1833` and extends that path through durable
synthetic admission. The frozen policy uses encoding
`mini-empirical-demo-policy-v1`, version `0.1.0`, purpose
`BOUNDED_DEMO_LIFECYCLE`, profile `ig-demo-sek-eurusd-mini-rc1`, and evaluator
`mini-empirical-eligibility-v1`. Its canonical SHA-256 is
`e51321b71a560724414884791164b24e05f1fe95e3cdd7f3d3a8913649ef53b5`.

## Independent authority and protected evidence

Migration `0023_empirical_open_approval` binds the immutable approval to the
intent, account, issuer operator, principal, policy, original time window,
canonical action and wire digest. The reviewed wire includes FILL_OR_KILL,
quantity 0.10, ordinary stop distance 100, USD, direction and force-open. Legacy
and empirical approvals for the same intent are mutually exclusive. In 65B the
draft migration's service-only projection also returns immutable policy
identity and approval time.

The worker identifies the Unix peer and keeps the original IG client context
open across authentication, native reads, eligibility evaluation and admission
commit. The admission worker has an explicitly injected synthetic response
source, placeholder credentials and a fixed sequence of eight authentication,
session and read requests. The read-only 65A assessment remains separate.
Neither API accepts a caller's assessment as input to admission.

The new evidence row preserves versioned canonical JSON with digest, scoped
approval and policy provenance, acquisition and attestation UUIDs, session
chronology and independent physical request and receipt UUIDs. The eight
transport brackets complement the native parser brackets. The quote and FX
projections share one v4 receipt and the same underlying market evidence. The
single v4 read is the authoritative execution reference. The strict sequence
admits no previous v4 request on this new synthetic session. The document stores
native market metadata, funds, complete positions and orders, quote timestamps,
risk and FX results, evaluator inputs, residual uncertainties, and original
wall and monotonic deadline evidence. True source age and broker-relative UTC
accuracy remain unverified. Receipt age and apparent quote age are derived from
the preserved timestamps under the frozen evaluator.

## Atomic admission and recovery

Migration `0024_empirical_open_admission` extends the shared claim and
reservation tables via reciprocal scoped foreign keys to the empirical
decision. The decision's unique exact authorization identifier is its
immutable consumption record. Evidence and its attestation, consumption,
decision, claim, claim event and reservation share the original transaction.
The admission owner owns the narrowly scoped database functions. The
authenticated service can execute only those functions and has no direct
authority-table writes. The issuer retains only independently scoped issuance
privileges. The normal operational and historical diagnostic decision
barriers remain active. Historical native recovery snapshots retain their
existing representation, and legacy resolution cannot resolve an empirical
claim.

The worker persists an exact version-5 marker in the private recovery directory.
A separate synchronously committed database hold in the existing account
recovery journal binds the live original transaction, evidence digest and
all shared identities. Under the READ COMMITTED account lock the writer
rechecks the active independent authority, policy, exact evidence, unconsumed
OPEN budget, empty claim and reservation history, gate revision zero and
exclusive deadline. The PostgreSQL deferred trigger checks the deadline at
commit. The worker checks its original wall and monotonic deadlines around
commit without extending either bound. The internal continuation receives exact
admission identities only on a positive COMMIT acknowledgement and while the
original client context is live. It ends inside that context in this checkpoint.

A lost acknowledgement leaves the local marker and account hold in place
whether the original transaction committed or rolled back. The scoped inspection
reports historical committed or aborted state using the exact marker, primary
transaction status and immutable decision/evidence link. Inspection cannot
return a continuation or clear the hold. A replacement worker is refused even
from a different private directory. Definitive failures after hold establishment
also retain the hold. Refusals before a hold do not consume approval.

The single scope approval remains permanently unique. Expiry is a time bound,
acquisition records the observations, consumption is the immutable decision
binding, and the claim and reservation record the admitted OPEN. A mutation
attempt is a separate future operation. Neither expiry nor uncertainty creates
replacement approval or lifecycle authority. A later policy for ending or
restarting an abandoned lifecycle would require maintainer review.

## Verification and release scope

The connected PostgreSQL tests use the actual issuer and admission roles and
the real native IG parsing path over synthetic I/O. They exercise an original
acknowledged session, exact durable bindings, an exclusive concurrent winner,
protected evidence substitution refusals, authority and gate refusals,
rollback faults, commit deadline expiry, lost acknowledgement in both outcomes,
and replacement-worker refusal after readback. The positive path invokes zero
order mutations and creates no dispatch attempt or pre-send marker.

65B strengthens R1–R4 and R6 through scoped evidence, immutable authority,
reviewed eligibility, atomic claim and acknowledgement recovery. It supplies
the original-worker boundary needed for R5. 65C must add durable dispatch
ownership, attempt and marker acknowledgement, same-session preflight and
bounded one-shot mocked mutation. 65D must add protected confirmation/read
budgets, independent reconciliation, successor gate replay and structural
CLOSE eligibility. B3 still requires separate maintainer authorization and
protected actual broker evidence. Maintainer deployment and normal operational
acceptance remain separate from this synthetic verification.
