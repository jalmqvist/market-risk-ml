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

## 65C connected synthetic dispatch

65C starts from `f7e1abbc9c79463df6e149ce7fea2d2140802942` and strengthens
R1–R6. The versioned `protected-empirical-open-v1` decoder verifies canonical
bytes, SHA-256, native types, complete physical request and receipt identities,
sequential wall and monotonic brackets, and the shared v4 quote and FX response.
The protected service replays the reviewed evaluator using the stored original
anchors, compares the full result including economics, conversion, refusals
and deadlines, and checks the physical transcript against the original live
worker before admission and again during dispatch. PostgreSQL verifies the
exact held decision, consumption, scoped claim and reservation, active policy
and principal, evidence digest, session, gate and original wall deadline. The
database does not duplicate the evaluator's quantitative calculations.
Historical diagnostic canonical evidence uses its existing format. A 65B
document without the new replay contract cannot authorize 65C dispatch.

Migration `0025_empirical_open_dispatch` connects the shared attempt and marker
tables to consumed empirical OPEN authority. It leaves the isolated rehearsal
with its original approval bindings and keeps actual authority disabled. The
protected service uses a scoped phase routine owned by the existing admission
owner, with no direct authority-table grants to the login role. No deployment
inventory or installation was activated.

The sole continuation is scoped to the original synchronous post-COMMIT call
and authenticated client. The private directory's device and inode are bound
in the original admission hold. Under the account lock the worker verifies
that hold and durably creates an exclusive ownership file with the shared
file and directory fsync helper. It keeps both the ownership and admission
markers through refusal, commit uncertainty, and success. Positive fence and
separate marker acknowledgements are required. The server verifies their exact
transaction identities on subsequent phases. Readback remains historical.
The worker checks the same wall and monotonic deadlines and original elapsed
agreement at each protected phase. These checks do not establish broker UTC
accuracy.

The final preflight uses one additional authenticated GET on the same
synthetic session. It verifies broker-reported account, client, currency and
dealing entitlement. The earlier market, enabled account and flat exposure
evidence remain subject to the original evaluator deadlines. The client
never reauthenticates, and the fresh session read cannot extend any deadline.
Admission retains one authentication, seven acquisition GETs and their exact
chronology. The pre-send marker reserves one further GET before the read, and
the committed preflight records its exact receipt and scope. The successful
path uses eight GETs in the rolling 60-second window, excluding authentication.
Complete durable polling and budget reconstruction are deferred to 65D.

The final account lock covers exact authority verification and the in-memory
invocation. The bounded mutation fixture accepts a preloaded response and
records the frozen method, URL, headers and body. It has no runnable HTTP
callback or real transport. The database work uses finite statement, lock and
idle-in-transaction timeouts. The additional read occurs outside the database
lock and retains the original worker continuity and reviewed request deadline.
No broker mutation timeout has been approved for B3. A transport response is
recorded as acknowledgement, definitive synthetic refusal, timeout, lost
response, malformed response, reference mismatch or unknown. Response status
and digest exclude raw response secrets. A missing outcome after an invocation
leaves the marker and hold as unresolved. A matching acknowledgement does not
attribute exposure or resolve the account gate.

65D must link this outcome to protected confirmation, independent attribution,
successor replay and structural full CLOSE. Actual empirical execution
requires separate authorization, real protected session provenance and review
of bounded mutation I/O before B3.
