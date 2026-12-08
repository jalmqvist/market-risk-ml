# E2C-2C.5 IG request and one-shot dispatch rehearsal

## Wire contract

The fixed endpoint is the existing IG demo gateway and the instrument is
EUR/USD Mini. The public IG reference specifies `POST /positions/otc`
version 2 for OPEN, `DELETE /positions/otc` version 1 for CLOSE, and a
`dealReference` response for each. The OPEN reference is supplied in the
request. The CLOSE request targets the original `dealId` and has no
client-supplied deal reference. The candidate uses documented DELETE
directly. The header-override alternative and gateway support for a
DELETE body remain unverified. [IG endpoint reference](https://labs.ig.com/reference/positions-otc.html)

Both candidates send a market order, `FILL_OR_KILL`, and the numeric token
`0.10`. OPEN includes the allocated reference, USD, force-open, ordinary
non-guaranteed and non-trailing protection, and numeric `stopDistance: 100`.
CLOSE uses the opposite side and the complete residual for the attributed
deal. The fixed candidate FOK and stop mapping require separate empirical
review. Manual web execution supplied evidence about a booked stop distance
and size. It did not establish the REST mapping or fill behavior. The
synthetic reconciliation check now requires an exact 100-point signed
distance in its fixtures. Production protection remains unverified.
[Mini empirical audit](MRML_E2C_2C1_MINI_EXECUTION_EMPIRICAL_VERIFICATION.md)

The wire digest includes the scoped account, method, complete demo URL,
version and content headers, and exact frozen body bytes. The mock receives
that object. The canonical approval fingerprint is a separate value.
Credential and token material stays outside both the digest and the ledger.

## Durable marker and continuity

Revision `0021_dispatch_attempt` adds a protected attempt fence and a
separate pre-send marker. The database-owner rehearsal uses the existing
account lock, independent approval and principal, current diagnostic policy
identity, preparatory OPEN claim and exact reservation. It refuses an
unresolved 0019 recovery hold or changed gate revision. Real native
decision linkage has a scoped foreign key. The purpose constraint only
permits offline rehearsal records. Revision 0020 synthetic attempts and
resolutions cannot supply an actual submission attempt. Runtime, issuer,
and the parked service receive zero new grants.

The worker pins the capture and exact IG client session generation to its
process and thread. It checks active SEK CFD account, dealing entitlement,
tradeable Mini market and flat complete exposure. Database time and an
exclusive synthetic monotonic deadline are rechecked under the account
lock, after committing the marker, and immediately before the single mocked
call. The diagnostic freshness ceiling measures observation freshness.
Production session lifetime, broker source freshness and empirical timing
limits are still prerequisites.

The first synchronous commit makes the attempt identity durable. A second
synchronous commit writes the pre-send marker. Only the original worker
that received both positive acknowledgements can proceed. A rolled-back
marker, lost commit acknowledgement, expired deadline, changed request or
session, or a worker ending after the marker leaves no send authority.
Persisted state is available for reconciliation and the original action
cannot acquire a replacement fence. The callback has one invocation.
Redirects, throttling, malformed responses and transport failures yield
unknown outcomes. A matching response reference is an acknowledgement.
Definitive rejection and accepted execution require separately protected
confirmation and independent readback.

## Verification and release checkpoints

The mocked suite exercises exact frozen bytes and SHA separation, request
and authority refusals, session substitution, account-lock and commit
deadline exhaustion, concurrent workers, rollback, ambiguous commit,
restart, one-shot invocation and transport responses. It uses disposable
PostgreSQL and the existing fake IG client. The reviewed 0019 deployment
inventory stays pinned. GitHub CI records the repository suites for the
exact pull request head.

The implementation strengthens R1–R3 through scope, exact request identity
and explicit prerequisites. The durable fence, committed marker and original
worker checks strengthen R4–R6 for the OPEN rehearsal. CLOSE currently has
a deterministic candidate serializer. A mocked or actual CLOSE invocation
requires a protected atomic CLOSE decision, claim and policy binding.
Production still requires service-owned session continuity and preflight,
reviewed empirical policy and wire semantics, a credentialed transport
integration, actual protected response provenance and independent final-flat
reconciliation. Implementation verification, maintainer deployment and
operational acceptance are separate checkpoints. Both operational decision
barriers remain active.
