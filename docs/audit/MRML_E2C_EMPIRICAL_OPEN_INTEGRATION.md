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

## 65D development checkpoint

This checkpoint starts from `eadad0d2655ebabbf2b7940635d6ce93053a2709`.
F4 now checks the complete original offset envelope across the authenticated
session, acquisition and evaluation anchors, native observation brackets and
the physical request transcript. The extrema extend over subsequent dispatch
samples and preflight brackets. The regression rejects an exact 100 ms
cumulative spread even when the successive and evaluation-relative differences
stay under 100 ms. Original exclusive deadlines remain intact.

Migration `0026_empirical_open_read_budget` adds restricted historical
inspection and immutable read reservations and observations. Historical replay
uses the exact consumed approval, protected decision and evidence, attempt,
marker and preflight. It has no broker or mutation interface and can inspect
a retired policy or a missing transport outcome. The normal synthetic path
retires the mutation continuation before confirmation and separate
account-wide readback. The positive collection test reads one confirmation
and five independent inventory and session responses, for 14 lifecycle GETs
plus one authentication. It invokes only the original synthetic OPEN mutation.

The durable preflight timestamp is a conservative confirmation-window anchor.
It precedes the earliest permitted mutation and cannot be changed by a
replacement process. PostgreSQL reserves read credits before I/O, counts
acquisition and preflight requests, and enforces the rolling 20-read budget,
five confirmation credits and two-second confirmation spacing. The protected
worker uses the original bounded window and checks whole confirmation read
duration. Abandoned credits remain counted. This checkpoint limits the
synthetic collection procedure to that original window and supplies no
late-window broker recovery authorization.

This work strengthens R5 and R6 and supplies protected source evidence for R7.
At this development checkpoint, attribution and financial comparison remained
open. The extension below adds that replay. Protected successor gate replay,
supported hold resolution, and structural full CLOSE eligibility remain open. Historical inspection of a
committed attempt does not authorize dispatch or extend the polling window.
The admission and dispatch markers remain in place. The complete synthetic
OPEN lifecycle has not reached acceptance. The frozen policy and normal
operational barriers remain in effect. Actual B3 requires separate
authorization, verified broker provenance, and an approved mutation
transport policy.

### Attribution replay extension

Starting from `b2685298ad923d5251eb246590b3c312d1c7f868`,
`0027_empirical_open_attribution` exposes the exact immutable observation
documents and their digests through the existing scoped historical snapshot.
Service replay validates the consumed approval and original evaluator again,
then checks the confirmation reference, affected deal, ordered receipt
brackets, and the separate complete account inventory. It derives observed
OPEN exposure and distinguishes expected protection and size from abnormal
exposure. Partial quantity and guaranteed protection retain their attributed
deal with an abnormal result.

Replay computes side-adjusted execution deviation from the original quote and
compares the isolated account's reported SEK deposit with the original
candidate and stressed margin. The deposit remains an account observation.
Independent broker proof of per-position booked margin remains a B3 concern.
The derived attribution is repeatable from durable source rows and does not
write a successor gate, clear the hold, or grant a structural CLOSE predecessor.

### 65D reconciliation integrity follow-on (in progress; not accepted)

The PR #65 working tree adds migration `0028_empirical_reconciliation_integrity`
to expose every durable read reservation in historical replay. The source path
now checks request ID, scope, attempt, kind, reservation and receipt chronology,
rejects reused identities, and enforces the strict per-request and collection
deadlines for composite inventory reads. Attribution also records quantity,
execution/protection and SEK balance-arithmetic anomalies using the frozen
SEK 0.01 tolerance, without reapplying the OPEN funds reserve.

This is not a verified lifecycle checkpoint. The draft has only passed Python
compilation and whitespace checks; PostgreSQL migration execution and focused
tests have not run. It does not yet write a protected successor gate replay,
resolve the original recovery hold, handle final reconciliation commit
uncertainty, or establish structural CLOSE eligibility. PR #65 remains open
and actual broker execution remains disabled.

### 65D.2 protected reconciliation boundary (implementation in progress)

The maintainer-verified pre-change baseline, reported for disposable PostgreSQL
16 and Python 3.12.3, is 77 connected empirical OPEN tests and 231 protected
architecture regression tests passing; the full suite reported 1,556 passed,
7 skipped and no failures. The seven skips require the pinned MPML runtime
checkout. Those results verify the corrected 0028 checkpoint and F8–F10; they
are the maintainer's baseline, not a result reproduced against this follow-on.

The current working tree adds migration `0029_empirical_open_recon`. Its
immutable result binds the exact acknowledged attempt, consumed decision,
admission evidence digest, original recovery hold and canonical attribution
digest. It also exposes the dispatch outcome timestamp in the restricted
historical snapshot. Deterministic attribution and independent confirmation
and complete account inventory are converted into provider-neutral broker
observations and a successor assessment. Under the protected account lock,
the expected result, narrowly authorized successor transition and committed
hold event are written atomically. The legacy trigger still rejects ordinary
empirical claim resolution; it permits only the result-linked `OPENING_RESOLVED`
transition. An expected attribution without a replayed successor refuses.

If reconciliation commit acknowledgement is lost, the writer performs only
exact read-only result, transition and hold-state verification. A verified
commit returns the stored outcome; a missing or conflicting result refuses and
leaves the hold pending. No second authority write or broker mutation is
attempted. Abnormal attribution remains durable and cannot provide a full-CLOSE
predecessor. Structural full CLOSE is limited to an expected attributed OPEN,
the exact deal and full 0.10 residual, opposite direction, ordinary protection,
fresh current positions and orders, and a separate independent CLOSE approval.
It remains structural only: CLOSE admission, dispatch, and actual broker access
are non-goals.

Connected synthetic regressions now cover expected and abnormal attribution,
commit-acknowledgement loss with both committed and rolled-back transactions,
and structural CLOSE eligibility/refusal. The expected lifecycle retains one
synthetic OPEN mutation invocation. Local `ruff check`, `ruff format --check`,
`mypy src`, Python compilation, `git diff --check`, and Alembic history
validation pass. The focused connected test selection collected but skipped
eight cases because `MRML_TEST_ROLE_ADMIN_URL` is unavailable; no disposable
PostgreSQL operation was attempted. Migration execution, connected test
results, and final acceptance remain pending established CI on the pushed head.

The push workflow for `fd0feab4958d2fd82655e269f85c1da0c872431a`
(`48383993334`) ended `action_required` without jobs or logs, and the PR
reported zero check runs at that head. It therefore supplies no PostgreSQL or
test result. Maintainer-side verification must use the disposable PostgreSQL
16 cluster and run:

```text
MRML_TEST_ROLE_ADMIN_URL=<disposable-admin-url> pytest -q tests/test_connected_empirical_open.py -k empirical_postdispatch_reads_are_durable
MRML_TEST_ROLE_ADMIN_URL=<disposable-admin-url> pytest -q tests/test_protected_reconciliation.py tests/test_account_gate.py
MRML_TEST_ROLE_ADMIN_URL=<disposable-admin-url> MRML_TEST_POSTGRES_URL=<disposable-test-url> pytest -q
```

This implementation strengthens R7 and establishes only the structural
predecessor portion of R8. Implementation verification, maintainer deployment
acceptance, and operational acceptance remain separate checkpoints. PR #65
remains open for independent review; no actual broker requests, orders, or
maintainer deployment changes were made.

### 65D.2 review corrections (incomplete)

The maintainer reports that 0029 installs on disposable PostgreSQL and that
the connected synthetic OPEN reaches independently verified attribution. The
previous paragraph's claimed structural CLOSE eligibility is not established:
the test reused historical exposure after replacing its timestamps and IDs.
That fabricated-freshness path has been removed. Empirical structural CLOSE
evaluation now refuses until a separately authorized CLOSE workstream supplies
independently acquired, protected current exposure and verifies ordinary
non-guaranteed protection. This does not implement CLOSE admission or dispatch.

The provider-neutral positions and working-orders projections now use the
physical request and receipt times for their collection intervals, matching
their observation timestamps. The original native enclosing brackets and
physical wall and monotonic timing remain in the immutable source observations.
The journal's interval invariant is unchanged. Local database-free tests
exercise both projections against the journal's interval check; PostgreSQL
replay and successor resolution have not been verified for this correction.

Independent review also found that final empirical reconciliation remains
database-owner-bound and accepts caller-supplied attribution and evidence
(F11); it incorrectly requires the admission deadline and acknowledged
transport (F12–F13). Durable abnormal and definitive rejection handling and
restricted-service successor/hold resolution (F15) remain unverified. These
are blockers, not accepted behavior or authorization. The current draft must
not be used for operational authority or declared ready for independent
acceptance until those findings are corrected and the connected role-bound
PostgreSQL regressions pass. No actual broker requests or deployment changes
were made.

### 65D.3 protected reconciliation authority (implementation in progress)

The 65D.3 change adds revision `0030_empirical_recon_service` and narrowly
extends the existing admission service boundary. The expected empirical OPEN
entry point now accepts the authenticated Unix peer, obtains the principal
through the configured operator mapping, and retrieves the exact immutable
admission, dispatch, and reconciliation snapshot through the existing scoped
API. It derives attribution and provider-neutral gate evidence from that
snapshot; caller-supplied attribution and readback are no longer inputs to the
expected-success path. The database owner remains limited to fixture
provisioning and result inspection in the connected regression.

The service's broker journal access is constrained by row-level scope policies
to `acquisition_service_scope`. It has no direct DML grant on
`mrml_authority`; scoped `SECURITY DEFINER` routines lock the account, write
the immutable reconciliation result, successor transition and original hold
resolution in one transaction, and provide exact read-only recovery after a
lost commit acknowledgement. No routine creates or extends dispatch authority.
Historical reconciliation no longer requires `now < admission.expires_at`;
the original dispatch and evidence-collection contracts continue to be replayed
from their immutable timestamps and reservations.

The connected expected-OPEN case now shortens only its independent admission
validity interval, waits until that interval has expired, and then exercises
the protected service operation. It retains synthetic-only transport,
one mutation invocation, and both committed and rolled-back lost-acknowledgment
checks. Local verification: `ruff check` on the changed Python files, `mypy` on the
reconciliation modules, `python -m compileall` on the changed Python files,
and `alembic heads` pass. `pytest -q tests/test_connected_empirical_open.py`
reports 3 passed and 77 skipped. The PostgreSQL-dependent cases skip because
`MRML_TEST_ROLE_ADMIN_URL` is unavailable. On a disposable PostgreSQL 16
cluster, run
`MRML_TEST_ROLE_ADMIN_URL=postgresql+psycopg://<role-admin>@<host>:<port>/<database> pytest -q tests/test_connected_empirical_open.py`
to verify migration, restricted-role, post-expiry, and commit-uncertainty
behavior through the existing fixtures. These database results remain
unverified locally and require the existing PostgreSQL CI job or maintainer
verification.

65D.3 is limited to expected acknowledged synthetic OPEN reconciliation and
F11–F12. Definitive rejection and uncertain transport extensions are deferred
to 65D.4. Independent fresh protected CLOSE acquisition, CLOSE eligibility
with that evidence, CLOSE admission, and CLOSE dispatch are non-goals for this
PR #65 checkpoint. The frozen empirical policy, one-shot guarantee,
rolling read budget, operational barriers, and permanent no-second-OPEN rule
remain unchanged. No broker requests or deployment changes were made.

### 65D.4 protected OPEN reconciliation (incomplete; F18 blocks acceptance)

The accepted maintainer-corrected baseline is
`ed66988ff0f1c8ecd046907b3fcf8bb5a9efb791`. Its PostgreSQL 16 verification is
recorded as separate selected test runs, not a full-suite result: L7I passed
10 tests; L7D2 passed 107 tests before the outdated ownership inventory
assertion; L7K passed 75 native atomic-admission tests. The reported coverage
is 163 distinct selected cases. Corrections F22–F28 are preserved.

This checkpoint adds migration `0032_empirical_recon_uncertain`, which permits
a protected successor transition when transport acknowledgement is absent
only for the frozen uncertain outcomes and when independent confirmation,
exposure, and a matched gate assessment support the expected OPEN. No synthetic
acknowledgement is created in that path; the assessment binds only the
confirmation transaction. The reconciliation readback returns the immutable
transport outcome separately from the attribution outcome. Assessment,
confirmation, and inventory journal identities are deterministic from the
attempt and retained physical receipt identities, so interruption after the
first protected transaction can replay without replacing evidence.

Abnormal and independently definitive rejection attributions are persisted
through a restricted service writer, without a successor transition or hold
clearance. The rejection writer checks a definitive rejection confirmation
and complete flat positions/orders in the retained observation snapshot.
Abnormal deal and quantity must match the independent inventory. A rejection
does not yet have a safe successor/hold-resolution transition; the durable
hold intentionally remains pending. Abnormal exposure is not made CLOSE
eligible. No CLOSE evidence is manufactured and no CLOSE admission or dispatch
is implemented.

Connected synthetic regressions cover the expected path, uncertain accepted
exposure, abnormal quantity/protection, definitive rejection, commit
acknowledgement loss, interruption between the journal and result transactions,
competing reconcilers, direct SQL calls, and migration round-trip. At head
`e5c5fadd0b9d446fce20efc0c8b943cdf877b9aa`, the local connected module reports
3 passed and 82 skipped; the full suite reports 1,021 passed and 552 skipped.
Both skip counts include tests requiring the disposable PostgreSQL role
fixture; `MRML_TEST_ROLE_ADMIN_URL` is unset, so these runs do not verify
PostgreSQL behavior. `ruff check .`, `ruff format --check .`, `mypy src`,
`alembic heads`, compileall, and `git diff --check` pass. The separate selected
maintainer baseline runs above are not combined or represented as a full-suite
run.

An F18 security review found a high-confidence direct-SQL bypass that blocks
acceptance: `mrml_admission_service` has INSERT on `broker_observations`,
`broker_assessments`, and `broker_assessment_inputs`. Migration 0032 binds
identities, kinds, assessment markers, and input membership, but does not bind
journal payloads to the immutable native observation documents or prove the
assessment was replayed from those facts. A caller with the restricted service
role can therefore create internally consistent fabricated journal evidence
and attempt to resolve the genuine original hold. The connected direct-SQL
test currently uses nonexistent random evidence IDs and does not exercise this
case. Do not treat native-observation-to-assessment binding, F18, or 65D.4 as
complete until the insertion path prevents this bypass and a connected
restricted-role regression proves it.

The abnormal/rejection writer intentionally retains the durable hold and does
not create a successor; safe definitive-rejection resolution remains
unsupported. The complete protected privilege-dependency matrix,
cross-account isolation, idempotent provisioning, migration round-trip, and
the current direct-SQL bypass need disposable PostgreSQL 16 verification. Run
the focused connected checks with:

```sh
MRML_TEST_ROLE_ADMIN_URL=postgresql+psycopg://<role-admin>@<host>:<port>/<database> \
  pytest -q tests/test_connected_empirical_open.py tests/test_postgres_roles.py \
  tests/test_native_atomic_admission.py tests/test_protected_reconciliation.py
```

The available CI run on the listed implementation head is `action_required`;
required checks have not passed on that exact head. No implementation result is
maintainer deployment acceptance or operational acceptance. The scope
strengthens R6–R7; independent CLOSE acquisition, eligibility, admission,
dispatch, fresh CLOSE evidence, broker requests, and deployment changes remain
explicit non-goals.

### 65D.4B exact evidence authority correction (incomplete)

The trusted source boundary remains the existing protected native acquisition
path and its immutable canonical admission and reconciliation documents,
receipt IDs, physical request/receipt timing and digests. These retained records
are the only durable source from which a connected empirical reconciliation may
claim factual support. The downstream provider-neutral journal is currently
materialized by Python in
`replay_empirical_gate_evidence()` and then written through the
`mrml_admission_service` login. PostgreSQL verifies row scope, identities,
foreign keys, assessment labels and manifest membership, but does not compare
the journal payloads/digests to those retained native documents or independently
derive the assessment result.

F18 is therefore **not closed**. A caller holding only the restricted service
database login can directly insert structurally valid but fabricated
`broker_observations`, `broker_assessments` and `broker_assessment_inputs`,
then call the protected reconciliation writer with their IDs. The writer and
its triggers currently treat those journal rows as sufficient evidence for a
successor and hold resolution. Direct INSERT denial on the private result table
does not prevent that path. The current connected substitution cases use
missing/random IDs; they do not prove refusal for existing identities with
altered confirmation/inventory contents, inputs, assessment status, attribution,
predecessor binding, or another account's observations. Runtime and issuer
journal writes also require explicit testing as potential sources for an
empirical predecessor. Python replay is not enforced at the database boundary.

The current trusted computing boundary ends at the retained, immutable native
evidence. The restricted database service login and all caller-supplied
provider-neutral journal rows must be considered untrusted; their database
identity and RLS scope do not establish that the facts came from the retained
source. Closing F18 requires one of these reviewed architectures:

1. Revoke service INSERT on `execution_accounts` and the three broker journal
   tables, then replace caller-supplied journal writes with a database-owned,
   versioned projection API that takes only the exact attempt/principal/account,
   reads its immutable native source itself, constructs the journal rows and
   input manifest, and computes the assessment predicate from those rows.
   The database checks should be limited to deterministic source bindings and
   gate predicates; any Python-only evaluator results must not be represented
   as independently verified by SQL.
2. Introduce a separately trusted reconciliation attestor with signing
   material inaccessible to the service login. The attestation must cover the
   exact source digests, deterministic projection, assessment inputs/results,
   predecessor and outcome; a protected database verifier must reject missing,
   invalid, replayed or cross-scope attestations. No signer interface may accept
   arbitrary SQL-caller payloads.
3. Stop using generic broker journal rows as the empirical authority
   predecessor and make the successor gate consume a native-evidence-backed
   reconciliation record whose lineage and minimal gate predicates are checked
   within the protected database boundary.

Revoking table INSERT alone, moving arbitrary payload acceptance into another
`SECURITY DEFINER` wrapper, deterministic IDs, caller-generated digests,
foreign keys, RLS or assessment labels alone are insufficient. The current
repository has no database-owned native-to-provider-neutral projection, no
cryptographic attestation/verifier boundary, and no separate trusted writer
credential. Implementing any of these requires a focused design increment;
the mandatory fabricated-evidence, exact-valid-identity, altered-payload,
assessment/input substitution, attribution/predecessor and cross-account
refusal tests are not implemented or executed here. The expected acknowledged
and uncertain-transport paths are not re-certified as source-bound until those
tests pass.

F29 provisioning is corrected independently: the shared 0030–0032 provisioning
block now guards the 0032-only attribution function grant and owner assignment
by function existence, assigns the existing reconciliation-result trigger
function to `mrml_admission_owner` from revision 0030 onward, and assigns the
0031 input-binding trigger function only after it exists. The owner receives
the required SELECT on assessment inputs. A PostgreSQL regression now provisions
and reprovisions at 0030, 0031, 0032 and head, checking function presence,
owners, service execution grant and installed trigger inventory. This test is
implemented but not executed: the current environment has no `pytest`, Ruff or
disposable `MRML_TEST_ROLE_ADMIN_URL`. Run it with the role-provisioning suite:

```sh
MRML_TEST_ROLE_ADMIN_URL=postgresql+psycopg://<role-admin>@<host>:<port>/<database> \
  pytest -q tests/test_postgres_roles.py::test_empirical_reconciliation_provisioning_tracks_revision
```

The independently required PostgreSQL adversarial and privilege-dependency
suite remains unexecuted and incomplete while F18 is open. The 65D.3 accepted
baseline remains `ed66988ff0f1c8ecd046907b3fcf8bb5a9efb791`; its L7I/L7D2/L7K
counts remain separate selected runs, not a single suite. There are no broker
requests, orders, deployment changes, CLOSE work or merge in this checkpoint.

### 65D.4C native-evidence-backed successor design checkpoint

The maintainer selected alternative 3. A design-only proposal is recorded in
[`MRML_E2C_EMPIRICAL_OPEN_RECONCILIATION_DESIGN.md`](../architecture/MRML_E2C_EMPIRICAL_OPEN_RECONCILIATION_DESIGN.md).
It separates the private native-backed result from the provider-neutral
journal's analytical/replay role, preserves the existing single account gate
and required assessment foreign keys with database-generated source-bound
projections, specifies the expected/uncertain/abnormal/rejected outcomes and
atomic hold/transition handling, and defines the structural predecessor for a
separately authorized CLOSE workstream without implementing CLOSE.

The initial 65D.4C draft proposed another native-collector identity; that
proposal is superseded by the final refinement below. The source-writing
collector remains `mrml_admission_service`, while only finalization moves to
the new restricted reconciliation identity.

The initial draft also noted that the same `mrml_admission_service` can invoke
the caller-payload native observation writer and the reconciliation writer,
so PostgreSQL cannot distinguish the trusted collection process from direct
SQL using that login. This is addressed for the direct reconciliation-login
threat by separating finalizer credentials; the admission credential/process
continues to be an explicitly trusted collector boundary. The database still
does not claim to prove broker authorship or protect against collector
compromise.

No authority-changing migration was made. Alternative 1 is retained only as a
reviewed fallback with the same no-payload source-derived writer and least-
privilege requirements. F18 remains open until the credential boundary is
implemented and the adversarial database tests pass.
The prior F29 revision-specific provisioning correction and its tests are
preserved. No further F29 provisioning defect was identified in this design
checkpoint; its PostgreSQL reprovisioning regression remains unexecuted.
No broker requests, orders, deployment changes, CLOSE work or merge occurred.

### 65D.5A investigation — implementation not completed

The accepted 65D.3 baseline `ed66988ff0f1c8ecd046907b3fcf8bb5a9efb791`
was verified as an ancestor of the starting head
`b22010a2cc31c20571514c89a331f87a9542378d` after fetching full history.
No 0033 migration, source predicate, lineage contract, privilege changes or
F34 tests were implemented. F18 remains open: the existing 0032 path still
accepts caller-derived attribution and journal evidence. **This checkpoint is
not a non-authorizing foundation and must not be used as evidence that the
legacy finalization path has been disabled.**

The proposed finalizer cannot simply call the existing snapshot unchanged:
`empirical_reconciliation_snapshot` checks `session_user =
'mrml_admission_service'`. A separate finalizer identity needs a separately
scoped source reader and complete nested privilege/ownership inventory. The
source predicate must independently decode the exact original pre-dispatch
quote as well as native observation envelopes, receipt reservations and
timestamps; a caller-provided digest or Python-computed value is insufficient.
The native decoder accepts specific typed canonical values, and the original
read sequence can include empty confirmation polls before a terminal
confirmation. These cases and SQL NULL/decimal handling need differential
coverage before a protected result can be trusted.

One design/source classification detail needs explicit resolution:
`_replay_attribution` rejects when `exposure.account.currency != "SEK"` before
calling `attribute_open`, while the 65D.4C table describes that field as an
abnormal classifier finding. The finalizer must never treat either as expected;
the intended protected readback classification should be agreed and tested.
Implementation was stopped rather than introducing an inadequately verified
authority migration or claiming F18 closure.

Verification on the unchanged starting head used Python 3.12.3 and disposable
PostgreSQL 16.16. `ruff check .` passed; `ruff format --check .` failed on the
pre-existing formatting of `tests/test_postgres_roles.py:172–174`; `mypy src`
passed. The focused connected/privilege run produced **85 passed, 3 failed**:

- `test_empirical_reconciliation_migration_roundtrips`: reprovisioning refused
  `mrml_admission_service` as an unsafe existing role.
- `test_empirical_postdispatch_reads_are_durable` with `lost_response` and
  expected outcome: protected successor gate refused.
- The same test with acknowledged transport and rejected outcome: commit
  readback could not be verified.

These are observed failures, not diagnoses or 0033 regressions. The run included
the historical provisioning test and both selected native privilege tests,
but does not establish F29, F34, or reconciliation acceptance. Full PostgreSQL
acceptance was not run. The latest starting-head draft CI run
`48534301881` was `action_required` with zero jobs; no CI result is asserted.

The focused local reproduction commands, using an independently created
disposable PostgreSQL 16 instance and project dependencies, are:

```sh
export MRML_TEST_POSTGRES_URL='postgresql+psycopg://USER@HOST:PORT/postgres'
export MRML_TEST_ROLE_ADMIN_URL="$MRML_TEST_POSTGRES_URL"
ruff check .
ruff format --check .
mypy src
pytest -q tests/test_connected_empirical_open.py \
  tests/test_postgres_roles.py::test_empirical_reconciliation_provisioning_tracks_revision \
  tests/test_native_atomic_admission.py::test_scoped_api_denials_and_backing_privileges \
  tests/test_native_atomic_admission.py::test_writer_direct_invocation_and_reprovisioning
```

Use the full PostgreSQL-enabled suite in the staged CI contract for the
subsystem checkpoint; the manual small `postgres` profile does not cover this
acceptance. No broker requests, orders, CLOSE implementation, operational
enablement or deployment changes were made.

### 65D.5A continuation — F35–F39 investigation and bounded corrections

The current continuation started at `91bb67256cb29930957b62c3df927569da8b2ba0`.
Both the accepted 65D.3 baseline
`ed66988ff0f1c8ecd046907b3fcf8bb5a9efb791` and the requested continuation
baseline `b22010a2cc31c20571514c89a331f87a9542378d` are ancestors of that
head.

The F35 failure is a test-fixture lifecycle issue, not an unsafe ownership or
membership dependency and not a provisioning guard defect. The
`native_db` fixture deliberately changes `mrml_admission_service` to LOGIN and
grants CONNECT so it can exercise the restricted service. The migration
round-trip test then reprovisions the same role without restoring the reviewed
staged NOLOGIN/no-CONNECT state, so the role-safety guard correctly refuses it.
The regression now restores NOLOGIN and revokes database CONNECT before
reprovisioning. The provisioning checks remain unchanged; the focused
round-trip test passes.

F38 was the existing Ruff formatting failure in
`tests/test_postgres_roles.py`. The file was formatted with the repository's
Ruff version; focused `ruff check` and `ruff format --check` now pass.

F39 was confirmed in `replay_empirical_gate_evidence`: it counted every
confirmation observation and required exactly one, even though the retained
replay permits not-found polls before terminal evidence. Gate replay now
selects exactly one non-null terminal confirmation and rejects any later
confirmation poll. A connected synthetic regression records two spaced
not-found polls followed by one accepted confirmation and verifies the
receipt sequence and resulting replay. It passes on disposable PostgreSQL 16.
No polling spacing, deadline, receipt, read-budget or reservation rule was
relaxed.

F36 and F37 were failures of the superseded caller-payload finalization path.
F36's lost-response case reached the protected successor gate without
native-backed successor evidence; F37's definitive-rejection path could not
verify the legacy finalizer's commit readback. Migration 0033 now revokes the
legacy finalizer and attribution writer from `mrml_admission_service` and
`PUBLIC`, and the finalizer-only `mrml_reconciliation_service` cannot execute
them. The connected lost-response and definitive-rejection regressions now
verify that the original hold remains pending and no reconciliation result,
lineage or `OPENING_RESOLVED` transition is created. This removes the defective
authority path; it does not implement or authorize the replacement finalizer.
No retry or weaker gate was added.

The currency decision is now explicit in the design: protected replay's
upstream guard treats either non-SEK `account_scope.currency` or
`account.currency` as unresolved/refused, retaining the original hold and
creating no terminal attribution or successor. Standalone `attribute_open()`
is unchanged; its financial-consistency and margin findings remain abnormal
when the protected source/scope guard has already passed.

Migration `0033_empirical_native_successor` now adds an immutable private
lineage table and a separately scoped native-source reader. The reader is
derived from the existing receipt-bound snapshot, requires
`session_user = 'mrml_reconciliation_service'`, and continues to bind the
underlying scope and recovery hold to `mrml_admission_service`; it does not
grant the new service direct table access, source-write APIs, read reservation
rights, generic journal writes, role membership, login or database CONNECT.
Revision-aware provisioning accepts 0033, preserves the existing NOLOGIN
staging policy, assigns the reader to the existing no-login admission owner,
and grants the new service only schema usage and reader execution. Connected
synthetic coverage confirms exact source readback and cross-account refusal.

Migration 0033 now also installs a source-derived SQL classification predicate.
Its only inputs are attempt UUID, principal UUID and account identifier. It
re-reads the immutable admission/dispatch source and receipt-bound native
reconciliation snapshot, verifies recorded-observation digests and identity,
preserves unrecorded reservation rows, and returns unresolved on malformed
source. It checks the protected SEK account guards before classification,
validates confirmation and exposure identities/protection, and derives the
same expected/abnormal/rejected findings as `attribute_open()` for the
connected synthetic cases. The new service can execute this predicate, but
cannot write its own inputs or invoke the legacy caller-payload writers. The
predicate is diagnostic/classificatory only: no lineage row is written, no
expected successor is exposed to gate recovery, and no hold is resolved.

The connected regression now invokes the SQL predicate using the identical
retained source as Python replay and compares outcome and findings. It covers
both BUY and SELL and the existing synthetic expected/polling/transport,
definitive rejection, quantity, confirmation-size, protection and financial
consistency cases. This is focused differential evidence, not complete F34
closure: malformed/null native fields, numeric threshold boundaries,
additional positions/orders, broader confirmation-position combinations,
SQL-level non-SEK refusal versus standalone abnormal financial attribution,
and compound abnormal findings still require explicit differential cases.
F34 therefore remains open. F18 remains open, as do the accepted 65D.5B
atomic projection/result, protected successor gate replay and supported hold
resolution boundaries. No expected successor is authoritative at this
checkpoint.

The first connected expected case initially exposed that the snapshot includes
durable read reservations with no observation yet recorded. The SQL predicate
now skips only entries whose canonical payload and digest are both absent;
one-sided absence or a digest mismatch refuses the source. The rejection case
also established that the canonical response represents no affected deals as
JSON `null`, not an empty array. The predicate handles that exact representation
and uses explicit JSON shape guards so scalar values cannot be passed to
`jsonb_array_length`. Migration downgrade now removes the predicate while
retaining its existing refusal to discard populated immutable lineage.

Focused verification on disposable PostgreSQL 16 and Python 3.12.3:

- Complete connected empirical OPEN suite, including bidirectional SQL/Python
  classification and migration round-trip: **101 passed**.
- Restricted 0033 reader authority and revision-aware provisioning tests:
  **2 passed**.
- The predicate remains deliberately non-authorizing; there are no lineage
  writes or finalizer API tests because those operations do not exist yet.
- Broader malformed/null/boundary differential tests, all historical role
  inventories, the full repository suite, CodeQL, and comprehensive staged CI
  have not yet been verified for this checkpoint.

Exact focused commands:

```sh
export MRML_TEST_POSTGRES_URL='postgresql+psycopg://USER@HOST:PORT/postgres'
export MRML_TEST_ROLE_ADMIN_URL="$MRML_TEST_POSTGRES_URL"
pytest -q tests/test_postgres_roles.py::test_empirical_reconciliation_provisioning_tracks_revision \
  tests/test_postgres_roles.py::test_empirical_reconciliation_0033_reader_authority \
  tests/test_connected_empirical_open.py::test_empirical_reconciliation_migration_roundtrips
pytest -q tests/test_connected_empirical_open.py -k polling
pytest -q tests/test_connected_empirical_open.py -k source-reader
pytest -q tests/test_connected_empirical_open.py::test_empirical_postdispatch_reads_are_durable \
  -k lost_response
pytest -q tests/test_connected_empirical_open.py::test_empirical_postdispatch_reads_are_durable \
  -k 'rejected and acknowledged'
pytest -q tests/test_connected_empirical_open.py
pytest -q tests/test_postgres_roles.py \
  tests/test_native_atomic_admission.py::test_scoped_api_denials_and_backing_privileges \
  tests/test_native_atomic_admission.py::test_writer_direct_invocation_and_reprovisioning
ruff check .
ruff format --check .
mypy src
```

No broker requests, orders, CLOSE implementation, operational enablement,
deployment changes or merge occurred.

### 65D.5A.2 continuation — F34 predicate hardening (unverified)

This continuation began from the accepted intermediate 65D.5A foundation
`83da069c83e4d4c3e65707fd03a1820b3c6411b3`. It adds defensive checks to the
diagnostic-only SQL predicate in migration 0033; it does not connect the
predicate to lineage, successor transitions, hold resolution, CLOSE authority,
or operational enablement.

The predicate now validates typed finite receipt and inventory timing fields,
UTC wall-clock representations, receipt chronology and deadlines, unique
request/receipt/reservation identities, reservation-to-receipt coverage,
observation recording chronology, and the account/positions/working-orders
native timing brackets around their physical receipts. It also checks native
account and position JSON object shapes, requires finite supported numeric
financial and upstream margin values before arithmetic, and maps SQL data
exceptions to an unresolved result while replacing other database failures
with a generic error. The two protected SEK currency guards remain in the
predicate; standalone `attribute_open()` was not changed.

This is not F34 completion. No differential or privilege tests were added in
this continuation, and no PostgreSQL execution was available to validate the
new SQL. In particular, canonical typed-source equivalence is partial: the
predicate does not yet reproduce every Python decoder shape/type prerequisite,
and observation chronology, source/action/transport binding and exact
confirmation/inventory edge cases require differential proof. Reservation,
timing, numeric-boundary, nonfinite-value, malformed-representation,
compound-abnormal and privilege/provisioning regressions remain required.
F34 and the non-authorizing checkpoint therefore remain open; do not begin
65D.5B on this evidence.

Verification on this continuation:

- `python -m py_compile migrations/versions/0033_empirical_native_successor.py tests/test_connected_empirical_open.py tests/test_postgres_roles.py` — passed.
- `git diff --check` — passed.
- `pytest --version`, `ruff --version`, and `mypy --version` — unavailable (`command not found`).
- `pg_isready -h 127.0.0.1 -p 55439` — no PostgreSQL response.
- The prior 101 connected tests and two privilege/provisioning tests listed
  above apply to the earlier 0033 foundation, not this SQL change. No current
  PostgreSQL, differential, historical-role, migration, gate, native
  admission, or full-suite result is claimed.

The exact focused commands to run once the disposable PostgreSQL 16 test
service and project environment are available are:

```sh
export MRML_TEST_POSTGRES_URL='postgresql+psycopg://USER@HOST:PORT/postgres'
export MRML_TEST_ROLE_ADMIN_URL="$MRML_TEST_POSTGRES_URL"
pytest -q tests/test_connected_empirical_open.py
pytest -q tests/test_postgres_roles.py \
  tests/test_native_atomic_admission.py::test_scoped_api_denials_and_backing_privileges \
  tests/test_native_atomic_admission.py::test_writer_direct_invocation_and_reprovisioning
pytest -q tests/test_ig_empirical_policy.py \
  tests/test_account_gate.py tests/test_native_atomic_admission.py
ruff check .
ruff format --check .
mypy src
```

Current code head: `26176a6856c8d8cc8cc4b523cb4e36fdc759abd5`. No actual broker
requests, orders, deployment changes, CLOSE implementation, or merge occurred.

### 65D.5A.3 — test-driven F34 differential continuation

The maintainer's accepted migration 0033 corrections and L8 evidence are
preserved: F40 renamed only the PL/pgSQL local timestamp variable to avoid an
ambiguous column reference; F41 parenthesized all seven affected nested
exposure JSONB expressions; F42 casts the malformed-source findings value to
JSONB. L8F's 28 predicate cases are a subset of L8G, not additional cases.
The maintainer reports L8G passed the complete connected suite on disposable
PostgreSQL 16.16 / Python 3.12.3: 101 passed, zero skipped, 101 Alembic
deprecation warnings, in 148.35 seconds. These results establish the
non-authorizing predicate baseline only, not complete F34 acceptance or
authoritative reconciliation.

This continuation adds retained-source Python/SQL differential coverage for
missing position stop, missing confirmation stop, mismatched protection,
absent booked terms, and malformed numeric representations. Additional cases
cover missing/null/nonnumeric position size, incorrectly typed account
balances, malformed array shape, substituted attempt/session/reference and
confirmation identities, digest mismatch, invalid receipt timestamp brackets,
and financial-consistency boundaries on both signs. The existing matrix also
covers signed execution-deviation boundaries, actual margin at zero/500 and
outside those bounds, both SEK currency guards, extra positions/orders,
compound abnormal evidence, reused/unreserved receipt and request IDs, receipt
chronology, supported lost-response classification, nonterminal polling and
terminal confirmation.

Test-only fixture construction alters retained evidence only inside disposable
PostgreSQL databases; the digest-mismatch case drops the relevant check
constraint only in that isolated fixture. No production source mutation
interface or source-write grant was added. The tests compare classifications,
findings arrays and factual attribution where the Python replay returns facts,
and execute the SQL predicate under PostgreSQL `UTC` and
`Europe/Stockholm`. Python's generic unresolved result can carry no finding
while SQL returns a specific refusal finding; the comparison requires equal
classification and verifies the SQL result remains a findings array.
Database-generated snapshot timestamps may carry the session's explicit
offset, while canonical native receipt/bracket timestamps retain their UTC
representation and existing chronology/deadline validation.

The initial differential run exposed that valid missing protection was being
classified as unresolved by SQL despite Python supporting factual attribution.
SQL now records `unexpected_protection` for a valid position with missing
booked terms or stop evidence, while malformed typed representations remain
unresolved. Refusal findings are emitted as JSON arrays. Derived
margin-difference values are compared to Python Decimal arithmetic within
`1e-24` solely to account for Python's default Decimal context rounding; source
values and other returned financial facts are compared exactly.

Verification on disposable PostgreSQL 16.16 / Python 3.12.3:

- `MRML_TEST_ROLE_ADMIN_URL=postgresql+psycopg://postgres@127.0.0.1:55439/postgres MRML_DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:55439/postgres pytest -q tests/test_connected_empirical_open.py` — 191 passed, zero skipped, 191 Alembic deprecation warnings, 304.99 seconds.
- `MRML_TEST_ROLE_ADMIN_URL=postgresql+psycopg://postgres@127.0.0.1:55439/postgres MRML_DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:55439/postgres pytest -q tests/test_postgres_roles.py tests/test_ig_empirical_policy.py tests/test_account_gate.py tests/test_native_atomic_admission.py` — 150 passed, 39 skipped, 88 Alembic deprecation warnings, 77.79 seconds.
- Focused expanded differential cases — 22 passed and 12 passed in separate runs; these are subsets of the 191-test connected suite, not additional tests.
- `ruff check` and `ruff format --check` on the changed migration and Python tests, plus `python -m compileall` — passed.
- All documented `tests/*.py` paths in this audit were checked against the repository tree and exist.

This improves F34 differential coverage but does not close the entire requested
matrix: the differential suite does not yet enumerate every required field's
missing/null/wrong-type variant or every canonical JSON representation
corruption (for example duplicate object keys) against both replay and SQL.
F34 therefore remains open; do not claim predicate completion. The predicate
remains diagnostic and non-authorizing. No lineage/result insertion, accepted
successor transition, hold resolution, CLOSE authority, or operational
enablement is introduced. No actual broker requests, orders, deployment
changes, or merge occurred.

### 65D.4C final design refinement (F30–F33)

The reconciliation architecture document now records the refined trust
boundary and bounded role arrangement: the existing `mrml_admission_service`
remains the trusted native collector/admission/one-shot dispatch identity, and
a separate DB-only `mrml_reconciliation_service` may invoke only the
source-derived finalizer/readback APIs. The earlier suggestion to add another
native collector identity is superseded. The deployed diagnostic socket
currently exposes only `health`/`acquire`; the separate reconciliation unit,
socket, credential, empirical production wiring and role activation are
proposals, not implemented or deployment-verified. Collector-process and DBA
compromise remain explicitly trusted risks.

The design now maps the immutable admission, dispatch, confirmation, booked
position, inventory, SEK balance and margin source fields to the exact
expected/abnormal/rejected/unresolved classification of `attribute_open()`
and the frozen policy. It also specifies the privilege/dependency matrix,
outcome-specific readback, immutable historical attribution versus fresh
current exposure, and the negative/acceptance test matrix. The 65D.3 baseline
and F29 provisioning correction remain preserved; F29 reprovisioning tests
are still unexecuted in this environment.

F18 is not implementation-verified or closed by this design checkpoint.
Migration 0033, its actual restricted-role adversarial tests, PostgreSQL
provision/reprovision checks, independent fresh-exposure consumer and
deployment acceptance remain outstanding. No authority-changing migration,
broker request, order, deployment change or CLOSE work occurred.

### 65D.3 PostgreSQL integration corrections (in progress)

Maintainer L6 verification confirms migration `0030` installs and both F16
chronology regressions pass, but the first connected reconciliation attempt
reported restricted-role privilege errors. Migration `0031` replaces protected
readback with exact scope, account, principal, attempt, intent, decision,
claim, hold, and source-digest binding, and keeps RLS scope enforcement in the
read API. A wrong principal or account now returns no result; a database error
during readback raises a distinct fail-closed refusal instead of being treated
as an absent result. The admission owner receives only the additional
column-level SELECT required for exact transition verification. Direct service
INSERT on the immutable reconciliation-result table remains denied.

F17 review found ambiguous writer comparisons for position and order IDs;
migration `0031` makes those references positional and unambiguous. For F21,
provider-neutral successor evidence is now persisted inside a transaction
opened through the protected service lock API. The journal skips a redundant
`SELECT FOR UPDATE` only when that same session carries the matching protected
account-lock scope; ordinary journal callers retain their existing row locks.
No broad UPDATE grant was added. These changes strengthen R6 and R7; acceptance
evidence is the connected post-expiry synthetic OPEN reconciliation and exact
readback under the restricted service role.

Local regression results after these corrections: the focused readback and
account-lock unit tests pass, with 5 passed and 77 PostgreSQL cases skipped
across the focused files. The connected empirical OPEN suite remains
database-dependent and is skipped because `MRML_TEST_ROLE_ADMIN_URL` is
unavailable. The disposable PostgreSQL 16 maintainer command is:

`MRML_TEST_ROLE_ADMIN_URL=postgresql+psycopg://<role-admin>@<host>:<port>/<database> pytest -q tests/test_connected_empirical_open.py -k empirical_postdispatch_reads_are_durable`

The fixture applies `alembic upgrade head` and runs
`scripts/postgres/provision_roles.sql` before exercising the test. Then run
`MRML_TEST_ROLE_ADMIN_URL=postgresql+psycopg://<role-admin>@<host>:<port>/<database> pytest -q tests/test_postgres_roles.py tests/test_protected_reconciliation.py`.
Migration installation, service-role reconciliation, exact readback, and the
connected path remain unverified in this environment. No actual broker requests
or deployment changes were made.

## W1 / 65D.5B acceptance matrix (2026-12-10)

This is the bounded acceptance matrix for connecting an authoritative positive
result. It applies the maintainer's finite assurance decision in the rc1
contract; it does not require exhaustive Python/SQL decoder equivalence.

| Assurance group / invariant | Existing evidence | Targeted W1 evidence |
| --- | --- | --- |
| Exact source, principal, account, and role binding (R6–R7; preserve R1–R5) | `test_empirical_postdispatch_reads_are_durable`; `test_empirical_reconciliation_0033_reader_authority`; `test_empirical_reconciliation_provisioning_tracks_revision` | Wrong attempt/principal/account and source-projection substitutions cannot create or read a result; actual reconciliation-role call graph remains read-source/finalize/readback only; migration reprovisioning preserves exact grants. |
| Expected vs abnormal/rejected/unresolved outcome, including uncertain transport (R6–R7) | Existing BUY/SELL and factual differential cases in `test_empirical_postdispatch_reads_are_durable`; `test_empirical_dispatch_records_one_transport_outcome`; `test_empirical_observation_commit_uncertainty_never_retries_open` | Expected source creates the successor only when the protected SQL predicate returns `expected`; accepted evidence after an independently recorded `lost_response` remains unacknowledged; abnormal/rejected stay pending and unresolved cannot write a terminal result or successor. |
| Durable result, exact source lineage, projection/assessment and successor gate replay (F18, R7; structural R8 predecessor) | Existing journal/gate replay in `test_protected_reconciliation.py`; current immutable result and legacy-resolution guards in migrations 0029–0033 | Finalizer creates exact native-read-linked provider-neutral rows and assessment; gate recovery verifies that result/lineage/transition/hold event rather than adopting caller or later generic rows. |
| Atomicity, recovery and no renewed authority (R6) | `test_empirical_atomic_failure`; `test_empirical_dispatch_worker_interruption`; `test_lost_empirical_commit_acknowledgement`; existing one-shot and no-retry tests | Injected finalization failure rolls back every authority write; committed and aborted acknowledgement loss resolve only by fresh exact readback; interruption and competing finalizers yield either no write set or one immutable result; no second dispatch. |
| Privilege, ordinary gate and migration regression (F18; preserve R1–R5) | `test_postgres_roles.py`; `test_native_atomic_admission.py`; `test_ig_empirical_policy.py`; `test_account_gate.py`; `test_empirical_reconciliation_migration_roundtrips` | Test with actual restricted roles that legacy caller-payload writers, direct bridge/result/hold writes and role escalation cannot finalize; exact head migrations and reprovisioning retain ordinary non-empirical semantics. |

Baseline on this exact starting head `b7edc38c2290d87c59569b9f921f84063550aa92`:
disposable PostgreSQL 16, Python 3.12; `MRML_TEST_ROLE_ADMIN_URL=postgresql+psycopg://postgres@127.0.0.1:55439/postgres MRML_DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:55439/postgres pytest -q tests/test_connected_empirical_open.py`
passed **191 tests, zero skipped**, with 191 Alembic deprecation warnings, in
273.06 seconds. This is the regression baseline; it predates the W1 changes.

Migration 0033 intentionally supplies only an immutable source reader and a
non-authorizing predicate; it has no database-owned transaction that creates
the compatibility projection, assessment, successor transition and original
hold event atomically. The legacy payload-taking result writers are revoked
from the admission service. A new migration is therefore required for the
already-approved no-payload finalizer/readback contract, its private source
lineage and exact role grants. This is the minimum schema change needed for
R6/R7 and F18; no new service process, general execution framework or broker
support is included in this checkpoint.

The bounded F34 review covers the immutable source reader, typed canonical
producer, restricted source-writing API and the predicate's authority-critical
expected conditions. The reconciliation role cannot mutate or substitute
native source; the existing admission/collector remains the trusted source
writer and its typed producer and digest-bound API are the documented trust
boundary. Duplicate-key and arbitrary malformed-object permutations are
deferred as exhaustive representation equivalence only where they cannot be
introduced through the permitted reconciliation path or produce a positive
result through the reviewed predicate. Any reachable unsafe positive result
remains a blocker. Actual broker authorship, compromised trusted collector,
deployment/process isolation and credential activation remain explicit trust
or later W3/W4 acceptance boundaries. CLOSE, broker requests/orders,
deployment/operational enablement and merge remain explicit non-goals here.

## W1 / 65D.5C bounded acceptance (2026-12-10)

Reviewed starting head: `0db56af2a87064f750fe2be7b4f835704d403351`.
Implementation and regression revision:
`529a101530da29e5bcaa511734b43dc751a4cec4`. Its predecessor,
`d7ac79ad88e6180260b7c990b132c6849432896c`, fixes projection replay and
adds the bounded connected cases. The follow-up audit commit records this
evidence without changing the tested code or fixtures.

### Failure recovery and correction

The handoff reported complete-run failures in committed acknowledgement loss
and competing finalization, with successful individual reruns. The original
tracebacks and per-case timing were unavailable in the PR discussion, Git
history, integration audit, and the original GitHub Actions run. PR run
[48583493836](https://github.com/jalmqvist/market-risk-ml/actions/runs/48583493836)
had zero jobs and zero artifacts.

A new manual full run on the exact reviewed SHA recovered the same failure
signature independently. The [PostgreSQL job](https://github.com/jalmqvist/market-risk-ml/actions/runs/48608850125/job/149375320533)
reported 9 failed, 1665 passed, 7 skipped in 430.46 s. Its runtime replay
failures were BUY competing, SELL committed, BUY/SELL normal finalization,
and BUY uncertain transport, all at the outstanding-claim assertion. The
other failures were two historical downgrade cases, one shipped role audit
and one scoped native admission role audit. The manual static job stopped at
Ruff. Pinned MPML integration passed.

A local complete run (`pytest -q -rs --tb=long tests/test_connected_empirical_open.py`)
started from the reviewed checkout and reproduced the BUY
`competing` and SELL `committed` failures. Both reached the final
runtime gate replay, where the outstanding-claim assertion failed with
`EVIDENCE_UNREPLAYABLE`, `CLAIM_UNRESOLVED` and `UNATTRIBUTED_POSITION`.
The matching result, successor transition and original hold had already
committed and passed readback. The run ended with 189 passed and 2 failed
in 323.38 s. Alembic imports migrations per fixture, and work on the candidate
overlapped the tail of that run, so the count is diagnostic evidence and is
not an isolated exact-head acceptance run. Pre-fix focused runs also failed
at the outstanding-claim assertion across multiple modes, including direct
SQL on the uncertain-transport path.

Migration 0034's projection timestamp codec stripped trailing zeros from
nonzero fractional seconds. The journal hashes Python UTC
`datetime.isoformat()` with six fractional digits when microseconds are
nonzero. A timestamp ending in a zero therefore made physically valid
projection rows fail journal digest verification. This was an intermittent
functional replay defect, independent of the commit hook or competing
transaction mechanics. The original tracebacks would be needed to attribute
every historical failure conclusively. The corrected SQL codec preserves
six digits and omits the fraction at zero. The migration round-trip checks
zero, trailing-zero and full-precision fractions deterministically.
Empirical gate recovery also requires the assessment identified by the
native-backed replay result before resolving the claim. It cannot consume a
generic assessment merely because a transition names one. The candidate
removes the debug print, fixes the pre-existing Ruff, format, mypy and
trailing-whitespace errors, and evaluates gate recovery at the persisted
transition recording timestamp. Concurrency starts both callers through a
barrier. Broker or database authority deadlines retain their original bounds.

The [first corrected workflow](https://github.com/jalmqvist/market-risk-ml/actions/runs/48610206635)
passed default verification and pinned MPML integration. Its PostgreSQL job
reported 1672 passed, 4 failed and 7 skipped in 667.46 s. Every connected OPEN
case passed. The four remaining failures were the historical downgrade and
privilege cases identified on the reviewed SHA.

The historical downgrade had left the public assessment-manifest trigger
function owned by `mrml_admission_owner` after the acquisition schema was
removed. That caused provisioning to reject the role as owning an unexpected
routine. Migration 0034 now restores the journal owner, security-invoker
behavior, search path, and original execute grant on downgrade. The two
role assertions now check the exact 0034 routine ownership and privilege
surface, including the read-only gate replay function for runtime and issuer
and the explicit absence of admission authority to invoke finalization.
No broadened grants were introduced to satisfy the regressions.

### Bounded F18/F34 evidence

| Acceptance matrix row | Evidence |
| --- | --- |
| Exact source, identity and privilege binding | Connected BUY/SELL sessions log in as `mrml_reconciliation_service` and call `finalize_empirical_open(uuid, uuid, text)` directly. Random attempt, unrelated principal and wrong account are refused by source binding. Runtime, issuer and admission logins receive SQLSTATE 42501 for finalization. Direct inserts into observation, assessment, transition, native source, result, lineage and recovery tables, legacy caller-payload finalization, and role escalation are denied. Fixtures provision twice before opening restricted logins. Revision-aware provisioning separately walks historical revisions and reapplies grants. |
| Source substitution and contradictory evidence | Existing digest-valid attempt, reference and session substitutions, missing and malformed authority values, confirmation identity, missing protection, SEK scope, risk and financial boundaries, terminal evidence, and receipt coverage/chronology cases retain their differential checks. All unresolved atomic cases also call the SQL finalizer directly through the restricted login and require unresolved with zero result or transition. The generic journal ACK is refused by the ordinary write path; the finalizer separately refuses an unrelated historical ACK seeded by the disposable fixture owner. |
| Native result and successor | BUY/SELL expected cases commit direct SQL and require matching source digest, one native result lineage, one result, five linked projections with recorded ACK or four with `lost_response`, one assessment, one transition and one original committed hold event. Exact readback and runtime replay reproduce the booked demo deal and the 0.10 structural predecessor. The retained supported lost response has no manufactured ACK. Abnormal and definitive rejection retain pending holds and establish neither successor nor assessment. |
| Rollback, readback and one-shot authority | Interrupted and aborted transactions leave no result, projection, assessment, transition, or hold resolution. The lost-ack fixture commits before raising its synthetic error and exercises wrapper readback, followed by independent SQL readback. Competing finalizers both report the same outcome, leaving one result, transition and hold event. The existing connected, consumed-approval and dispatch regressions cover the original one-shot mutation and refusal of renewed OPEN authority. |
| Compatibility | Focused role and historical provisioning, migration round-trip, protected reconciliation, ordinary gate, native atomic admission and frozen empirical policy regressions are listed below. |

The permitted reconciliation login can read exact sources and request a
source-derived operation, but cannot supply canonical or projection payloads,
write source tables, or assume the owning role. The typed canonical collector
and reviewed scoped administrator remain within the accepted trust boundary.
The negative mutations made by the disposable fixture owner check refusal
consequences beyond that login's reachable write surface. Exhaustive
duplicate-key, missing/null/wrong-type permutation, and arbitrary JSON
representation equivalence remain deferred under the finite rc1 contract.
The native source/receipt binding, canonical producer and positive predicate
remain required. Broker authorship, trusted collector or DBA compromise,
production credential/service isolation, and separate fresh CLOSE evidence
remain outside this W1 checkpoint.

### Verification commands and results

The local runs used Python 3.12.14, pytest 8.4.2 and disposable PostgreSQL
16.16. Both Docker instances bound to loopback and used trust authentication
for passwordless test roles, as the staged CI workflow does. The first
attempt with password authentication was stopped when fixtures could not log
in with the passwordless issuer role. An intermediate local full run was
interrupted after a disposable container initialization exhausted local disk
space. Its results are excluded. The clean full run uses a separate fresh
cluster. No maintainer database was involved.

```sh
# Use 55465 for the connected and grouped runs and 55467 for the final full run.
export MRML_TEST_POSTGRES_URL=postgresql+psycopg://postgres@127.0.0.1:55465/mrml_test
export MRML_TEST_ROLE_ADMIN_URL=postgresql+psycopg://postgres@127.0.0.1:55465/postgres

pytest -q -rfs --tb=short tests/test_connected_empirical_open.py
pytest -q -rfs --tb=short tests/test_postgres_roles.py tests/test_journal_migration.py \
  tests/test_protected_reconciliation.py tests/test_account_gate.py \
  tests/test_native_atomic_admission.py tests/test_ig_empirical_policy.py
pytest -q -rfs --tb=short \
  tests/test_account_integrity.py::test_shipped_barriers_and_roles \
  tests/test_atomic_admission_foundation.py::test_upgrade_provision_and_empty_downgrade \
  tests/test_native_atomic_admission.py::test_scoped_api_denials_and_backing_privileges \
  tests/test_connected_empirical_open.py::test_empirical_reconciliation_migration_roundtrips
for iteration in 1 2 3 4 5; do
  pytest -q -rfs --tb=short tests/test_connected_empirical_open.py \
    -k 'postdispatch and (committed or competing)' || exit
done
pytest -q -rfs --tb=short 'tests/test_connected_empirical_open.py::test_empirical_postdispatch_reads_are_durable[BUY-0.10-False-0.00-0.10-10711-expected-competing-acknowledged-False-None]'
pytest -q -rfs --tb=short 'tests/test_connected_empirical_open.py::test_empirical_postdispatch_reads_are_durable[SELL-0.10-False-0.01-0.10-10711-expected-committed-acknowledged-False-None]'
pytest -q -rfs --tb=short
# The staged full workflow uses the selected branch's exact head.
gh workflow run ci.yml --repo jalmqvist/market-risk-ml \
  --ref codex/connected-empirical-open -f verification=full
ruff check .
ruff format --check .
mypy src
git diff --check
git diff --check origin/main...HEAD
```

| Local verification | Result |
| --- | --- |
| Focused boundary and recovery run at `d7ac79ad88e6180260b7c990b132c6849432896c`, with `-k 'journal-substitution or postdispatch and (finalized or committed or aborted or competing or interrupted or source-attempt-mismatch) or migration_roundtrips'` on the connected file | 23 passed, 170 deselected, 0 skipped, 57.36 s. |
| Complete connected suite on the first corrected revision | 193 passed, 0 skipped, 350.05 s. The separate historical downgrade fix landed after this run started. |
| Complete connected suite at the final implementation revision | 193 passed, 0 skipped, 348.94 s. |
| Focused historical migration and role corrections | 5 passed, 0 skipped, 5.83 s. |
| Grouped regression | 227 passed, 0 skipped, 169.46 s. |
| Five selected recovery reruns | 4 passed per run, 20 total, 0 skipped. Durations 15.28, 15.23, 14.68, 14.37 and 14.46 s. |
| Individual reproducer reruns | BUY competing 1 passed in 4.72 s. SELL committed 1 passed in 4.38 s. No skips. |
| Complete repository PostgreSQL suite | 1676 passed, 7 skipped, 808.72 s. Six require the pinned MPML runtime checkout and one requires the separate canonical MPML parity checkout. Zero PostgreSQL-related skips. |
| Ruff, Ruff format, mypy, working-tree and PR diff checks | Passed. Ruff 0.025 s, format 0.015 s (225 files), mypy 0.251 s (79 source files), working-tree diff 0.004 s, PR diff 0.027 s. |

The warnings in these runs come from Alembic's legacy `prepend_sys_path`
separator configuration. Focused runs and repeats are subsets of the complete
suites. Deselections are selections by the command, distinct from skips.

### Staged CI and merge disposition

[Manual full run 48610968516](https://github.com/jalmqvist/market-risk-ml/actions/runs/48610968516)
passed on implementation revision `529a101530da29e5bcaa511734b43dc751a4cec4`.
The default job passed Ruff, formatting and mypy, with 1021 pytest cases
passed and 662 skipped in 16.12 s. That job omits PostgreSQL configuration
and MPML checkouts by design. The PostgreSQL job passed 1676 with 7 MPML-dependent
skips in 664.16 s. Pinned MPML passed 5 with 1 existing strict expected
failure for the frozen fixture prefix in 11.86 s, with zero skips, and its
binding suite passed all 22 in 0.64 s. The aggregate manual verification
job passed.

The ready transition [run 48613713099](https://github.com/jalmqvist/market-risk-ml/actions/runs/48613713099)
used candidate `40a904b09bf8c87906ee07d4dfb8af7fb1b7b4ab` and evaluated
`DRAFT=true` even though the PR API reported it as ready. It passed draft
smoke tests, skipped PostgreSQL and MPML, and failed acceptance as designed
for a draft payload. The audit update triggers a fresh synchronize event
while the PR is ready. Track the current candidate and tested synthetic
merge SHA via [PR #65 checks](https://github.com/jalmqvist/market-risk-ml/pull/65/checks).
Independent review and a passing ready-PR acceptance check remain merge gates.

Implementation verification here covers the bounded synthetic OPEN checkpoint
and structural predecessor only. Independent final review remains required.
PR #65 remains open. Actual broker requests, orders, CLOSE implementation,
W2, deployment changes, and operational enablement are outside this record.
