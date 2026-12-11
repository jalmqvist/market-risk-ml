# W3A protected IG demo transport

Accepted W2 baseline `68b84e2547966a6a386c6e7109aede94b657da40`. W3A
targets R1–R6 and preserves R7–R9. The offline exit is an actual-lane OPEN
and CLOSE through mocked HTTP with independent reconciliation. Implementation
follows the maintainer's approved continuation at draft head
`448aa448c0da2516e1caf0bd17f489fccfe6c4d1`.

## Reuse and required changes

| Boundary | Reuse | Required change |
| --- | --- | --- |
| IG client and frozen serializer | Fixed demo gateway, native parsers, session proof, exact frozen body and version headers | Send the frozen body bytes with the original session credentials through a deadline-aware, single-invocation path |
| Approval, claim and dispatch | Immutable approvals, account lock, ownership fence, positive pre-send acknowledgement and outcome storage | Persist and validate actual-lane authority separately from synthetic and diagnostic authority. Require a separate default-disabled activation boundary |
| Independent reconciliation | Attempt-keyed reads, receipt storage, OPEN predecessor and terminal replay | Bind actual attempt and receipt provenance through both finalizers and restrict CLOSE to a predecessor from the same lane |
| Read budget | The 20 GET / 60 s account counter, CLOSE capture credits and per-GET reconciliation reservations | Extend advance capture and preflight charging to actual OPEN, including capture failure and restart |

## Reviewed baseline obstructions

1. **R2, R4, R7–R9.** Migrations 0023 and 0024 generate
   `connected-synthetic` on approvals and decisions. The dispatch constraint
   revised by 0035 admits connected attempts only in that lane. Migration
   0034 requires synthetic provenance for OPEN finalization, and the CLOSE
   predecessor and terminal source depend on those guarded rows. Substituting
   an HTTP callback would give a synthetic decision access to an actual
   mutation and leave the actual evidence without an authoritative replay
   path. The required change spans approval, evidence, admission, attempt,
   predecessor and finalization bindings, including the default-disabled
   actual authorization boundary.
2. **R3.** W2 charges capture/preflight in advance for CLOSE. OPEN capture
   reads enter the rolling count from admitted evidence, with preflight
   counted from its persisted row. An OPEN worker that reads the broker and
   stops before admission or preflight persistence can consume GETs without
   recording their cost. Real transport requires durable OPEN reservations
   before I/O, including charges retained on failure or restart.
3. **R4–R6.** The worker holds the account lock from `send` through mutation
   and outcome recording. Its PostgreSQL idle-in-transaction timeout is four
   seconds and its statement lock timeout is four seconds. The client uses
   Requests connect/read timeouts of five and ten seconds. These are socket
   phase/inactivity limits and do not bound elapsed time across DNS,
   handshake, write and streamed reads. The policy's dispatch TTL is three
   seconds. A timeout on a thread waiting for Requests would also leave the
   request running. The integration needs an I/O boundary that can stop
   sending by a monotonic deadline and a lock arrangement that preserves
   account serialization for the entire applicable interval.

## Implementation

Migration 0037 adds `connected-demo-actual` as a distinct protected lane.
The evidence and decision foreign keys carry the approval lane. The original
claim, reservation and attempt relationships carry the exact decision
forward, and outcomes and reconciliation remain keyed to that immutable
attempt. The CLOSE approval's predecessor lane is constrained to its OPEN
attempt. The original per-account OPEN and CLOSE uniqueness constraints
still apply across lanes. Historical synthetic proof documents and replay
digests retain their original format.

The separate scope switch is empty by default. It requires administrator
control and serializes changes with the execution account lock. The
protected worker checks the switch and approval lane before acquisition
and rechecks authority under lock through the send phase. The connected
fixtures use dummy credentials and a disposable database scope to exercise
this boundary with mocked responses.

The worker now reserves eight GETs before actual OPEN capture, using the
same protected credit record and positive commit rule as CLOSE. The credit
covers capture and preflight, remains charged on failure, and retires at
the start of the independent reconciliation sequence. The account counter
counts the persisted credit once. Reconciliation retains the individually
reserved confirmation, account and inventory reads. Consumed-read markers
and historical synthetic OPEN evidence keep their prior accounting.

The optional `protected-demo` installation extra provides PycURL. The
private transport requires libcurl with asynchronous DNS and uses synchronous
`perform` with a total timeout that covers lookup, connection, TLS,
transmission and response. HTTP/1.1 uses a fresh connection per request.
The IG authentication tokens, verified account and session generation stay
with the same protected worker. Redirects, proxy discovery, netrc and
connection reuse are disabled. The body comes from the approved serializer
and the mutation uses POST v2 or direct DELETE v1. The existing dispatch
outcome parser and independent readback remain in use.

Mutation authority is checked after the database account lock is acquired
and again before the only invocation. The complete exchange is capped at
one second and further clipped by the earlier wall/monotonic authority
deadline. The one-second cap is below the frozen two-second request limit
and leaves nominal room in the existing four-second database idle timeout
for outcome persistence. The worker keeps the account lock through that
persistence. Reads are capped at 1.5 seconds and clipped by capture,
preflight or reconciliation deadlines as applicable. Response bodies and
headers are byte-bounded. Curl cancellation ends the local HTTP exchange;
an asynchronous resolver can still finish its lookup. A request that may
have been transmitted remains uncertain and held irrespective of local
cancellation.

Both successful legs budget fourteen GETs each. W3B needs to schedule fresh
CLOSE acquisition when enough OPEN reads have aged out to leave room for
capture, preflight and independent reconciliation. Failed capture credits
also consume capacity. Credits can be charged through the end of their
20-second capture window and remain in the rolling count for another 60
seconds. Offline acceptance waited 81 seconds after OPEN finalization before
actual CLOSE. The 120-second holding target grants no authority.

## Offline acceptance matrix

Use mocked HTTP with dummy credentials and disposable PostgreSQL. Verify
the approved POST v2 and direct DELETE v1 bytes, fixed gateway, same session
and account, actual mode disabled by default, synthetic and diagnostic
refusal, and a single send after positive marker acknowledgement. Inject
timeout, transport loss, malformed acknowledgement and interruption. Verify
durable uncertainty and the existing protected confirmation and final-flat
replay without a second send.

W3B owns the operator interface, service and credential integration,
runbook and deployment preparation. Maintainer deployment remains at 0019.

## Baseline verification

Disposable PostgreSQL 16.16, with both test URLs set to the same loopback
instance. The selection passed 108 tests with zero skips, 198 deselections and
28 Alembic configuration deprecation warnings. Ruff lint and format, mypy
and the diff check passed. The results cover the accepted synthetic and
policy paths before the continuation. See the draft PR for the tested head.

```bash
mrml_pg_port=$(docker port mrml-w3a-pg 5432/tcp | cut -d: -f2)
export MRML_TEST_POSTGRES_URL="postgresql+psycopg://postgres@127.0.0.1:$mrml_pg_port/postgres"
export MRML_TEST_ROLE_ADMIN_URL="$MRML_TEST_POSTGRES_URL"
.venv/bin/pytest -q -rs tests/test_ig_dispatch.py tests/test_ig_empirical_policy.py tests/test_connected_empirical_open.py -k 'test_ig_dispatch or test_ig_empirical_policy or connected_open_dispatch'
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/mypy src
git diff --check
```

## Continuation verification

Functional head `6638ae927537d6d8adce1b7fbb10e0c97a384409` was verified
against base `68b84e2547966a6a386c6e7109aede94b657da40`. Both PostgreSQL
test URLs pointed at disposable loopback PostgreSQL 16.16. All broker HTTP
was mocked with dummy credentials.

- Focused selection passed 13 tests with zero skips, 311 deselections and
  13 Alembic configuration deprecation warnings in 13.41 seconds.
- Lifecycle selection passed two tests with zero skips, 203 deselections
  and two Alembic configuration deprecation warnings in 163.28 seconds.
  Actual BUY OPEN and SELL CLOSE reached independent reconciliation and
  terminal replay. The synthetic SELL lifecycle also passed.
- Ruff lint and format, mypy over 81 source files and the diff check passed.
  Comprehensive verification remains outstanding before merge. No manual
  comprehensive workflow was started.

```bash
.venv/bin/pytest -xq -rs --tb=short tests/test_ig_demo_http.py \
  tests/test_connected_empirical_open.py tests/test_account_integrity.py \
  tests/test_native_atomic_admission.py \
  -k 'test_ig_demo_http or test_actual_demo or migration_roundtrips or connected_open_dispatch or shipped_barriers_and_roles or scoped_api_denials_and_backing_privileges'
.venv/bin/pytest -xq -rs --tb=short tests/test_connected_empirical_open.py \
  -k 'connected_terminal_close and (actual or SELL)'
```
