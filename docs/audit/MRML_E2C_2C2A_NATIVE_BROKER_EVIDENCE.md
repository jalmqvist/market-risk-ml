# E2C-2C.2A native broker evidence

The [E2C-2C.1 empirical checkpoint](MRML_E2C_2C1_MINI_EXECUTION_EMPIRICAL_VERIFICATION.md)
motivated diagnostic reads on the existing demo-only `IGClient`. The new reads
verify the configured account and login client against the session, require the
active enabled CFD account and matching currency, and recheck session identity
and currency before returning. They use the existing bounded response reader,
connect and read timeouts, disabled redirects and no-retry path. A market or
history read uses four GETs including verification. The two-inventory read uses
five. Requests run sequentially under one explicitly authenticated session.

## Market and currency reads

- `get_native_market(..., version=2)` returns the existing v2 instrument,
  dealing-rule, margin and snapshot projection alongside native currency fields
  and request timing. The v2 time label has no authoritative date or zone.
- `get_native_market(..., version=4)` reads the v4 snapshot contract observed in
  S3A/S3B. Price levels contain paired bid and ask values. Each distinct
  currency ladder must contain matching counts of bid and ask sizes, aligned
  with the price ladder. Invalid, empty, oversized, crossed or unordered price
  ladders and inconsistent currency ladders fail with a sanitized response error.
  Prices and sizes remain Decimal values in native units. Both market versions
  enforce the same 100-digit coefficient bound without rounding. Overlong
  optional values are marked malformed and overlong required ladder values
  invalidate the v4 quote. The acquisition
  infers neither an executable quantity nor guaranteed liquidity from them.
- `compare_top_prices` reports equality, difference or unavailability between
  observations of the same EPIC, including across account scopes. The result
  compares raw prices only. Account-specific evidence compatibility requires
  equality of the retained provider, environment, account and currency scope.
  Each read has its own wall-clock start and
  local receipt, plus monotonic ticks. Sequential differences are valid. The
  v2 quote matching v4's first ladder level in S3A/S3B was empirical agreement
  only.
- v4 accepts only the observed 13-digit Unix-millisecond JSON integer contract
  (2001–2286). The [IG v4 reference](https://labs.ig.com/reference/markets-epic.html)
  describes seconds for the timestamp field. This reader deliberately rejects
  seconds and other representations. It stores the native integer, exact UTC
  decode and signed apparent age. A timestamp newer than request start can
  be valid. A timestamp newer than receipt is exposed as apparent future data.
  No clock-error tolerance or freshness threshold is applied. Wall-clock
  synchronization and absolute clock error are outside this interface.
  Monotonic ticks describe only local elapsed time. The receipt is measured
  when the bounded HTTP/body read returns to the caller.
- The explicit comparison between two quote timestamps distinguishes advance,
  repetition and regression. Repeat reads preserve the original update time,
  so apparent age can grow while reported delay is zero. None of these
  observations establishes operational freshness.
- Native currency fields retain code, symbol, default flag and both Decimal
  rates with their own receipt provenance and the verified demo account scope
  and account currency. The scope travels with the currency observation and
  omits account identifiers from ordinary representations. Missing or malformed
  values carry
  field status. S3B showed rate movement across unchanged quote timestamps.
  Reciprocal `baseExchangeRate` remains a candidate for scoped SEK margin
  conversion. Settlement and marking have separate provenance and policy.
  The reader exposes no derived conversion, and the observed `exchangeRate`
  is kept as received.

## Inventory and history

- `get_native_exposure` uses account-wide `/positions` v2 and
  `/workingorders` v2 and returns both inventories with separate timing and
  the scoped account balance fields. The earlier account-state GET has its own
  wall-clock and monotonic start and receipt interval. Account, position and
  working-order observations are sequential. The request count is unchanged.
  Each response must pass the existing
  coverage checks with distinct deal IDs within its own inventory. The reads
  are sequential. Booked position terms retain the v2 `size`, `level`,
  endpoint-specific `contractSize`, currency, stop/limit, controlled-risk
  and trailing terms, original creation labels and an embedded market view.
  The individual-position v1 lookup also exposes the booked terms it returns.
  S4A's position `contractSize=1.0` and market `contractSize=10000` have
  separate fields and no shared multiplier interpretation. An attached stop
  carries no inference about the working-order inventory.
- Working-order terms retain currency, guaranteed-stop flag and attachment
  distances alongside the existing order level, type, time in force and
  creation/expiry labels. An absent reference is supported. A LIMIT entry
  level is distinct from attached limit terms. Missing and null optional
  fields are unestablished facts. S4B demonstrated a separate pending
  inventory and margin deposit with zero open positions.
- `get_activity(..., account_id=...)` adds scoped access to the existing
  complete, one-page v3 history reader. The activity models retain native
  prices, protection terms and expiry labels in addition to the existing
  action and affected-deal identities, type, channel and status. Original
  `GTC` and `GOOD_TILL_CANCELLED` tokens remain endpoint-specific. Unknown
  enum tokens are represented as received. S4A/S4B illustrate why accepted
  WEB actions and attached terms in close/delete history carry no inference
  about MRML attribution or current exposure. Identical economics provide no
  object linkage.
- `get_transactions` reads one explicit v2 page for a whole-second UTC window
  of up to 24 hours, with coverage validated against the returned metadata.
  Localized fields such as `SK`, `SK-1.77`, `Handel`, and signed size are
  opaque strings. The conversion text remains part of the instrument name.
  Scoped SEK alias normalization, accounting parsing and settlement fee
  interpretation are deferred.

## Compatibility and remaining work

The new observations are diagnostic only. The existing price ingestion,
protected acquisition v1 field inventory and canonical digest, database
revision 0014, role grants, and approval, principal, reservation and claim
semantics are preserved. The existing v1 projection continues to use its
explicit allowlist. The operational decision `CHECK(false)` continues to
enforce the barrier. No credentialed broker requests or mutations occurred
during implementation and validation.

The existing sanitized HTTP error categories distinguish allowlisted quota
codes from unknown market/access refusals. The cause of the empirical S3B
403 remains unknown. There is no polling, retry or reauthentication workflow.

Synthetic tests exercise request versions and verbs, timings and chronology,
ladder shape and alignment, currency independence, account scope, separate
inventories, booked and pending terms, history identity and raw localized
money, sanitized refusals and v1 projection compatibility. Existing suites
cover the canonical encoding, database security and E2B admission behavior.

All seven E2B blockers remain active.

- `broker_session_expiry_unknown`
- `mini_size_increment_unsupported`
- `mini_rest_size_acceptance_unverified`
- `native_quote_scaling_unverified`
- `broker_quote_update_freshness_unverified`
- `rest_protective_stop_conversion_unverified`
- `sek_execution_margin_unverified`

E2C-2C.2B should review a narrow Mini execution profile and independent risk
policy for scaling, quantity, stop serialization, clock uncertainty, freshness,
FX provenance, margin and funds. The empirical arithmetic and settlement
adjustment remain hypotheses within their respective scopes. Protected
operational admission, recovery and reconciliation, session and dispatch
safeguards, and separately authorized B3/B4 trials remain subsequent work.

## Maintainer-run L1 authenticated read-only acceptance

On 2026-12-03 the maintainer reported all eight planned read-only objectives
completed at revision `c07a0bae59c21950d14fce54f9bb47d117361019` under report
schema `mrml-e2c-2c2a-l1-v1`. The supplied SHA-256 was
`0c2313ff3dcd3693a272edc9611b897966902e4aff6ba8d1ea86eb2665615b12`.
The private bytes were unavailable for independent digest recomputation.
The report and diagnostic script are outside the repository and CI.

- Exact IG demo account scope matched and currency was SEK. Both v2 and v4
  were TRADEABLE with bid 10814.8 and ask 10816.1. Native USD base rates
  were 0.09658942 on v2 and 0.09658901 on v4.
- v4 timestamp 1796332077964 decoded to 2026-12-03T21:07:57.964000Z,
  with apparent age 0.781335 s and future-at-receipt false. The response
  had five price levels and one currency ladder.
- Available funds was present. Positions and working orders were empty.
  Account, positions and working orders took approximately 102.724 ms,
  60.741 ms and 61.728 ms respectively. Combined wall span was 225.233 ms.
- S4A history identified WEB execution, one POSITION_OPENED and one
  POSITION_CLOSED with matching affected-deal linkage, and one transaction
  matching localized fields and settlement text. Currency was SK and
  profitAndLoss was SK-1.77.
- S4B history identified WEB execution, two LIMIT_ORDER_OPENED and two
  WORKING_ORDER_DELETED with matching affected-deal linkage, and zero
  transaction rows.

The maintainer reported zero broker mutations and database writes during L1.
Authenticated parsing of nonempty current inventories remains untested.
The funds check established field presence only. No REST order submission
or operational freshness, session lifetime or admission eligibility was
established. These are historical, sequential diagnostic observations.
