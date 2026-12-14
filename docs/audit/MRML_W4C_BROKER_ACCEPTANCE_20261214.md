# W4C actual read-only broker acceptance — 2026-12-14

**Disposition:** W4C accepted on komplett. W4D remains separately
authorized. Actual execution remains disabled; no MRML order submitted.

## Baseline and scope

W4C.1 (December 13) confirmed the three installed applications at
`6c673a14233d9924947c74c60300819b3648e7d2`, migration 0037, all four
units stopped, zero enabled scopes, approvals, attempts and protected
sessions. Local NTP was synchronized (reported offset -6.393 ms,
root distance 3.639 ms); no broker-relative UTC bound is established.
December 14 preflight reconfirmed NTP synchronization, stopped units
and zero enabled scopes, approvals and attempts.

The maintainer authorized two separate read-only diagnostics in the
reviewed IG demo SEK CFD EUR/USD Mini scope, using the installed
admission identity and actual _DemoHTTP transport, ordered native
session wrapper, strict native parser and evidence projection. Each
was limited to one session authentication and seven GETs, no retry,
no database connection and no broker order mutation. The diagnostics
ran outside the systemd daemon and protected admission transaction.
The frozen policy SHA256 was
`e51321b71a560724414884791164b24e05f1fe95e3cdd7f3d3a8913649ef53b5`.
Raw maintainer logs remain private.

## Transport and timing observations

| Measurement | W4C.2 (11:33 CET) | W4C.3 (11:42 CET) |
| --- | ---: | ---: |
| HTTP 200 | 8/8 | 8/8 |
| Authentication (ms) | 443.261 | 376.612 |
| GET min/max (ms) | 280.135 / 419.044 | 277.197 / 408.215 |
| Native capture (ms) | 2221.309 | 2204.062 |
| Apparent quote age at receipt (ms) | 1719.216 | 108.721 |
| Quote/FX receipt age at completion (ms) | 900.067 | 869.534 |
| Account receipt age (ms) | 1487.332 | 1483.535 |
| Position receipt age (ms) | 601.959 | 585.482 |
| Working-order receipt age (ms) | 321.105 | 278.290 |
| Native spread (points) | 1.3 | 1.3 |

All exchanges were inside the 1.5-second transport cap and both captures
inside the five-second acquisition limit. W4C.3 cross-bracket elapsed
clock disagreement was 0.004995 ms; chronology passed. Apparent quote age
and receipt age are distinct; FX does not inherit quote source time.
Two captures are not a latency distribution or worst-case guarantee.

## Scope, metadata and risk observations

W4C.2 verified configured account identity, ENABLED SEK CFD account,
dealing entitlement, complete empty positions/orders and financially
flat balances. Both markets were TRADEABLE, zero delay, exact Mini
contract metadata. W4C.3 repeated the capture and called the installed
pure predicates: market v2, market v4, dealing rules, margin metadata,
v2 currency provenance, v4 USD conversion, flat account and funds,
and quote timestamp. All eight passed without issues. All 18 additional
diagnostic checks passed.

Dealing metadata matched the reviewed minimum deal size 0.1 POINTS,
ordinary stop minimum 2 POINTS, step 5 POINTS, maximum 75 PERCENTAGE,
market preference AVAILABLE_DEFAULT_OFF, expiry "-", force-open and
stops/limits allowed, conventional pip 0.0001 USD/EUR and pip value
1.00. Margin factor matched the supported binary representation of
3.33%; bands 0–578, 578–2890, 2890–4624 at 3.33%, and 4624 onward at
15%, USD-designated, and slippage factor 50 pct all passed exact
installed predicates. No new tolerance or policy change.

W4C.3 v2/v4 top prices differed by 0.1 native point, consistent with
sequential non-atomic acquisition; no equality assumption is added.
V4 USD base exchange rate 0.09540228. Diagnostic arithmetic for the
fixed 0.10 contract and 100-pip stop yielded gross EUR 1000, nominal
loss approximately SEK 104.82, stressed loss SEK 166.53, stressed
margin SEK 396.22 (BUY) or 396.17 (SELL), required funds including
reserve SEK 1562.75 or 1562.70, respectively. Both candidates passed
the frozen risk limits at capture; available funds exceeded the
requirement. These are indicative calculations, not a directional
recommendation or authoritative admission. Ordinary stops do not
guarantee maximum loss.

## Acceptance and limitations

Both captures completed without retries, totaling two authentication
requests and 14 GETs. Final W4C.3 result: observations_compatible,
predicate_issues=[], failed_checks=[], dispatch_authorized=false.
Post-diagnostic read-only database query confirmed zero enabled scopes,
empirical approvals and dispatch attempts. No action approval or
protected execution evidence was created.

The diagnostic exercises the actual read transport and installed
metadata predicates, with separate diagnostic timing and risk
arithmetic. It does not exercise the complete approval-bound evaluator,
durable read reservations, admission-to-send timing, final session
preflight, actual one-second mutation exchange, REST size/stop
acceptance, booked margin or independent actual reconciliation.
The seven named empirical uncertainties remain governed by the unchanged
frozen policy. No ordinary execution blocker is waived. Observations
are historical and may not authorize B3.

## Next checkpoint

W4D operational preparation must recheck the accepted local baseline,
clock synchronization, quiet account-wide read window, unused slots,
clear hold, and fresh read budget before separate authorization. Follow
the [operator runbook](MRML_W3B_OPERATOR_RUNBOOK.md) for exact bounded
B3 OPEN, independent attribution and separately authorized full B4 CLOSE,
then terminal replay and independent final-flat evidence. No resend,
renewal, blind close or repair on uncertainty. No new architecture,
policy change or additional general read study is indicated by W4C.
W5 packaging follows successful W4D.

See [deployment acceptance](MRML_W4B_DEPLOYMENT_ACCEPTANCE_20261212.md)
and [frozen empirical policy](MRML_RC1_EMPIRICAL_DEMO_POLICY.md).
