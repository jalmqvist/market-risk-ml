# W3A protected IG demo transport assessment

Accepted W2 baseline `68b84e2547966a6a386c6e7109aede94b657da40`. W3A
targets R1–R6 and preserves R7–R9. The offline exit is an actual-lane OPEN
and CLOSE through mocked HTTP with independent reconciliation. Implementation
is paused at the requested infrastructure review checkpoint.

## Reuse and required changes

| Boundary | Reuse | Required change |
| --- | --- | --- |
| IG client and frozen serializer | Fixed demo gateway, native parsers, session proof, exact frozen body and version headers | Send the frozen body bytes with the original session credentials through a deadline-aware, single-invocation path |
| Approval, claim and dispatch | Immutable approvals, account lock, ownership fence, positive pre-send acknowledgement and outcome storage | Persist and validate actual-lane authority separately from synthetic and diagnostic authority. Require a separate default-disabled activation boundary |
| Independent reconciliation | Attempt-keyed reads, receipt storage, OPEN predecessor and terminal replay | Bind actual attempt and receipt provenance through both finalizers and restrict CLOSE to a predecessor from the same lane |
| Read budget | The 20 GET / 60 s account counter, CLOSE capture credits and per-GET reconciliation reservations | Extend advance capture and preflight charging to actual OPEN, including capture failure and restart |

## Concrete obstructions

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

The proposed review boundary is one same-session transport primitive and a
coordinated extension of the existing authority and read reservation
contracts. Keep the existing worker. Before send, check the exact durable
lane, activation, worker/session identity and remaining authority after lock
waits. Bound the total I/O interval by the earliest applicable deadline and
the account-lock lifetime with time reserved for outcome persistence. A
timeout or interrupted response after possible transmission is uncertain.
The existing durable restriction must remain, with zero resend. Exact
numeric I/O limits depend on the approved deadline-enforcement mechanism.

Both successful legs budget fourteen GETs each. W3B needs to schedule fresh
CLOSE acquisition when enough OPEN reads have aged out to leave room for
capture, preflight and independent reconciliation. Failed capture credits
also consume capacity. The 120-second holding target grants no authority.

## Offline acceptance at implementation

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
policy paths. Actual adapter acceptance remains pending.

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
