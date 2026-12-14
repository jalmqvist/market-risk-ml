# W4D-B3 · Preflight and terminal non-execution

## Scope and evidence

This correction strengthens R1, R3–R7 and R10. R2 and R8–R9 remain
regression obligations. It adds no execution eligibility, broker request,
retry, marker archival or replacement experiment.

At 0038 the maintainer verified a committed actual OPEN decision, fence
and pre-send marker, with no committed preflight, outcome, read reservations
or final result. Both Python and the database require committed preflight
before mutation. The exact historical exception is unavailable. The leading
candidate reproduces offline with the six documented GET fields. The old
worker raised IGSessionError because an omitted login-only flag failed
the immediate GET check.

[Session v2 login and v1 session GET](https://labs.ig.com/reference/session.html)
and [account discovery](https://labs.ig.com/reference/accounts.html) provide
different evidence. Positive, well-typed login entitlement belongs to the
original generation. Native acquisition requires the enabled CFD account.
The immediate GET confirms the same client, account and SEK currency.
A conflicting or malformed optional entitlement echo fails closed. The
preflight summary labels both sources and SQL verifies the original capture.
There is no claim of an independently refreshed GET entitlement. The frozen
policy requires continuity, entitlement and current preflight without
specifying that GET must repeat the login field. Its bytes, digest, time
limits, read charges and risk checks are unchanged.

The protected worker reports failed phases to service stderr with the
worker-generated attempt UUID and remaining monotonic milliseconds. It
keeps dependency logging disabled. Phase codes distinguish marker commit,
continuity, transport, session validation, timing, SQL and preflight commit.
No exception text, broker fields or credentials are emitted.

## Independent recovery

The existing independent reconcile operation may finalize a disabled,
expired actual OPEN with the exact committed predecessor chain above.
A fresh READ COMMITTED snapshot after the account lock excludes in-flight
preflight commits. A late worker must reacquire that lock and pass the
pending hold, activation and deadline checks. The non-execution record and
admission recovery event commit together. Fresh primary readback is required
even after acknowledgement loss. The write is never automatically retried.

The result is `pre_transport_non_execution`. The admission committed, the
transport outcome remains `unrecorded`, the OPEN slot stays spent and the
private files stay in place. The independent service verifies the database
copy of the original admission manifest and dispatch bindings. It has no
access to the admission directory and makes no claim of a fresh filesystem
inspection. No broker observation, transition, rejection, deal or flat
inventory is inferred. A committed preflight permanently excludes this
classification. Missing transaction history or conflicting evidence blocks
new finalization.

0039 adds one immutable relation and one restricted finalizer. Reprovision
and verify the 0039 inventory as part of a separately reviewed deployment.
Downgrade refuses to discard any non-execution result. Implementation
acceptance requires offline adapter and session checks, isolated PostgreSQL
race and refusal tests, migration round trips, 0038 issuance regressions and
full simulated OPEN/CLOSE independent replay. Deployment and operational
recovery are separate, outstanding maintainer decisions.

## Completing rc1 after independent resolution

* **Separate genuine demo account.** This avoids changing spent-slot
  invariants. It requires separate scope approval and independent verification
  of the actual broker identity, entitlement, SEK CFD terms, inventory, funds
  and policy. The database binds a unique provider/environment/account tuple
  (0005) and one admission service mapping (0012). A separate isolated
  installation or a reviewed cutover must preserve historical custody and
  access. Reverify both protected configurations, service credentials,
  operator and issuer bindings, policy approval, primary identity, state
  directories and deployment acceptance. Never alias the existing account.
* **Same account.** Terminal recovery leaves the 0038 issuance barrier,
  one-shot decision and hold, claim numbering, reservation revision,
  pending file and status semantics intact. A new experiment would require
  separate explicit authority and coordinated changes to those constraints,
  admission, predecessor selection and terminal replay. This needs a separate
  architecture decision. Neither option is authorized by this change.
