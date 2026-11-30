# MRML B2-S4E2A authenticated IG demo acquisition

`acquire_demo_execution_evidence` opens one authenticated IG demo session
for the explicitly configured account and reads the exact EUR/USD Mini
EPIC `CS.D.EURUSD.CEEM.IP`. The function owns the existing read-only
client and transport. It accepts credentials and account configuration.
It has no input for broker payloads, a session generation, a timestamp
or a trust flag. The result is a private in-memory snapshot. Its Python
type carries no security claim when constructed outside the acquisition
call, and no operational verifier accepts it as proof.

## What acquisition establishes

| Read | Established at capture | Still unresolved |
| --- | --- | --- |
| Session and account | Login and both session reads agree on the active account and client. The before/after session currency agrees with the account read. The account must be enabled. The capture records the local login time, generated session identity, account type and currency, and the reported dealing flag. | Broker session expiry is unavailable. A missing, malformed or disabled dealing flag blocks execution. A successful read establishes session usability at that observation only. |
| Mini market | The returned EPIC and currency instrument identity agree with the request. The snapshot retains native Decimal bid/offer, market status, delay and dealing-rule fields, each with its existing availability status. | Native quote scaling, broker quote age, Mini quantity increments, accepted REST size and protective-stop conversion remain unresolved. TRADEABLE is observed status at receipt. |
| Positions and working orders | Each of the two account-wide endpoints supplies a bounded array for the active account. Empty arrays are valid. Nonempty rows retain all instruments and preserve exact deal identities and Decimal sizes. | The reads are sequential. They cannot establish a server-atomic snapshot or rule out intervening exposure changes. |
| Funds and margin | The capture retains private reported balance fields and native order currencies, margin factor, deposit bands and slippage fields where available. | Reported funds and native margin rules do not establish the margin for an exact request. SEK conversion, tier application and account-specific execution margin still require verification. |

The REST allowlist is `POST /session` v2, `GET /session` v1 with token
fetch disabled, `GET /accounts` v1, `GET /markets/{epic}` v2,
`GET /positions` v1 and `GET /workingorders` v2. Both session checks
must succeed with the same local session generation. Transport redirects
are refused. The existing byte and row budgets apply. The two exposure
endpoints are documented as full active-account reads. Missing arrays,
unreviewed pagination, truncation or filtering markers, conflicting
account identifiers and repeated deal IDs within or across the arrays
are rejected rather than treated as complete. [Session REST reference](https://labs.ig.com/reference/session.html) · [Positions REST reference](https://labs.ig.com/reference/positions.html) · [Working orders REST reference](https://labs.ig.com/reference/working-orders.html)

The capture distinguishes local request start and response observation
times for accounts, market, positions and working orders. It checks
wall-clock ordering from authentication through the final session read,
a maximum 10-second position-to-working-order span, and a maximum
30-second local freshness window through handoff. The exposure span and
freshness bounds are also checked against elapsed monotonic time.
The market REST v2 `updateTime` is an `hh:mm:ss` label. A valid label
is retained without inferring a date or timezone. Missing and malformed
labels are explicit. Broker-supplied creation dates on exposure rows are
retained as supplied. A recent local receipt establishes no broker
price update time. [Market REST v2 reference](https://labs.ig.com/reference/markets-epic.html)

## Boundary for E2B

Integration tests exercise the production request path with synthetic
responses. Credentialed behavior on the maintainer's demo account
remains unverified for this acquisition entry point. Identifiers, balances
and deal rows stay in process and are excluded from the result's default
representation. The session tokens and raw responses are not part of the
result. Existing journal rows preserve evidence and support replay, but
do not establish an authenticated acquisition origin. E2A introduces no
evidence persistence.

E2B must verify current authenticated provenance under the account lock,
including session validity, complete account-wide exposure and actual
gate blockers. It must bind the exact normalized Mini request, its
independent approval and reviewed quote, size, stop, risk, funds and
SEK margin evidence to a guarded operational decision. E2A's result
is non-dispatchable. It leaves approvals, reservations, historical claims
and the offline admission evaluator untouched. [C3C contract audit](MRML_B2_S4C3B_EURUSD_MINI_TICKET_EVIDENCE.md) · [E1 reservation audit](MRML_B2_S4B_PRE_EXECUTION_ADMISSION.md#b2-s4e1-reservation-foundation)
