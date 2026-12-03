# MRML E2C-2C.1 — EUR/USD Mini empirical execution verification

Version: 1.0.0  
Study date: 2026-12-03  
Status: consolidated research checkpoint (C1-S5); review before implementation  
Repository baseline: `38de252a23f0f5e3278108099d3fc3856ae77564` (PR #47); migration 0014 accepted on komplett.  
Scope: IG demo, enabled SEK CFD account, EUR/USD Mini `CS.D.EURUSD.CEEM.IP` only.

## 1. Purpose and authority boundary

Resolve native execution uncertainties using ticket previews, authenticated read-only REST observations, and operator-performed WEB demo transactions. This is empirical research, not a protected acquisition attestation, operational decision, approval, reservation, claim, or dispatch. Diagnostic reports explicitly deny operational eligibility. No MRML database writes or order submissions occurred; manual WEB transactions did occur. Do not import research reports as trusted evidence or lift production barriers on their basis. Retain the disabled decision constraint, existing approval/principal/claim integrity, and separate controlled B3 OPEN / B4 CLOSE milestones. No live capital, API mutation, or pending-order submission capability is authorized by this audit.

Evidence levels: **observed** = directly recorded or operator-reported; **corroborated** = arithmetic or cross-surface agreement within tested scope; **hypothesis** = plausible interpretation not established as general contract; **unresolved** = needs additional evidence or explicit policy. All times UTC unless stated. Raw JSON is allowlisted projection, not full wire payload. Decimal strings preserve numeric precision.

## 2. C1-S1 — ticket boundaries

Operator confirmed minimum quantity 0.10 contracts and ordinary stop minimum 2 displayed points. Fractional quantities 0.11, 0.15, 0.20 accepted in previews (S2B). Do not infer universal 0.01 lattice or REST acceptance/precision from these tests. Market v2 declares `unit=CONTRACTS`, `contractSize=10000`, `lotSize=1.0`, `onePipMeans=0.0001 USD/EUR`, `valueOfOnePip=1.00`, expiry `-`. Mini is distinct from standard EUR/USD (`CS.D.EURUSD.CEE.IP`). Economic exposure Q*10,000 EUR, pip value Q USD; strongly corroborated by booked S4A economics. `minDealSize` reports unit POINTS and value 0.1; do not interpret lotSize as a size increment.

## 3. C1-S2 — stop-dependent margin previews

Operator-transcribed ticket data, quantity 0.10, no take-profit limit. Direction not independently captured. All previews accepted. Candidate USD margin Q*native_price*0.0333.

| Ordinary stop points | Reported USD | Reported SEK | Native quote | Candidate USD |
|---:|---:|---:|---:|---:|
| none | 36.02 | 373.01 | 10818.1 | 36.024273 |
| 2 | 36.03 | 373.01 | 10816.9 | 36.020277 |
| 5 | 36.3 | 372.98 | 10819.2 | 36.027936 |
| 20 | 36.03 | 372.98 | 10819.1 | 36.027603 |
| 50 | 36.03 | 372.97 | 10818.7 | 36.026271 |
| 100 | 36.03 | 372.96 | 10819.6 | 36.029268 |
| 200 | 36.03 | 372.98 | 10818.6 | 36.025938 |

SEK range 0.05; no material ordinary-stop margin relief observed. The 5-point USD value is preserved verbatim (possible transcription anomaly, unconfirmed); 2-point value differs by one cent from candidate rounding. Do not silently correct either. Not proof of general margin policy, guaranteed-stop behavior, or stop grid. Ordinary stops do not bound realized loss against gaps/slippage.

## 4. C1-S2B — quantity-dependent margin previews

No stop/limit, operator-transcribed values. Direction not independently confirmed.

| Q | USD | SEK | Native quote | Candidate USD | Implied SEK/USD |
|---:|---:|---:|---:|---:|---:|
| .10 | 36.02 | 372.95 | 10817.6 | 36.022608 | 10.353970 |
| .11 | 39.63 | 410.25 | 10818.8 | 39.6292644 | 10.352006 |
| .15 | 54.04 | 559.46 | 10818.4 | 54.037908 | 10.352702 |
| .20 | 72.05 | 745.93 | 10818.7 | 72.052542 | 10.352949 |
| .50 | 180.13 | 1864.79 | 10818.5 | 180.128025 | 10.352468 |
| 1.00 | 360.25 | 3729.72 | 10818.2 | 360.246060 | 10.353144 |

All USD candidate values round to displayed cents. Acceptance explicitly noted through .50; 1.00 has preview values but acceptance note blank. Inferred FX rates from rounded amounts are not independent FX evidence. Linear formula corroborated in tested range only.

## 5. C1-S3A — REST version comparison

Local `inspect_ig_mini_c1_s3a.py` reused MRML IGClient and ProbeConfig; demo gateway only, private environment, no browser API Companion, no secret headers. Initial configuration refusal resolved by temporary `MRML_IG_EPIC=CS.D.EURUSD.CEEM.IP`. Four market reads completed HTTP 200 within 265.310 ms from first start to last receipt. Enabled SEK CFD identity confirmed before/after. Local session closed; remote expiry/termination not established.

| Read | Start UTC 17:42 | Receipt UTC 17:42 | Duration ms |
|---|---|---|---:|
| v2 before | 29.545593 | 29.623207 | 77.613 |
| v3 | 29.624839 | 29.682696 | 57.857 |
| v4 | 29.684079 | 29.751477 | 67.398 |
| v2 after | 29.752870 | 29.810903 | 58.033 |

Programmatic equality: all three v2/v3 projected market objects identical. Bid 10811.8, offer 10813.1, updateTime 17:42:28. v4 first ladder level exactly matches; five price levels bid 10811.8/.7/.6/.5/.4, ask 10813.1/.2/.3/.4/.5. USD currency ladder bidSizes/askSizes 320,640,1280,1920,2560; units/execution meaning not established. Do not assume contracts. Native grid observed 0.1 point, candidate conventional price native/10000; scalingFactor=1, decimalPlacesFactor=1 do not by themselves establish this economic scaling. v4 projection lacks some v2 fields (margin bands, slippage, forceOpenAllowed, onePipMeans); absence from projection does not prove absence from raw response. Retain v2 for detailed rules and v4 for dated quote; v3 adds no observed benefit.

`updateTimestampUTC=1796319748523` decoded as epoch milliseconds -> 17:42:28.523 UTC, age at receipt 1.228477 s. Original script correctly flagged `invalid_epoch_seconds` under its seconds assumption. Prior discussion described documented seconds; verify current official documentation independently before claiming a documentation defect (reference https://labs.ig.com/reference/markets-epic.html). Actual wire magnitude and cross-version time support milliseconds.

USD currency object: `baseExchangeRate=0.09651955`, `exchangeRate=0.66`, `isDefault=false`, symbol `$`. Reciprocal base rate ~10.360595 SEK/USD, close to earlier ticket ratios. Unknown meaning of 0.66; do not use it as conversion. Candidate margin for .10 BUY at 10813.1: USD 36.007623, SEK ~373.06.

## 6. C1-S3B — repeated timestamp and currency observations (partial)

Workstation `timedatectl`: Europe/Stockholm, NTP=yes, NTPSynchronized=yes before/after; exact clock-error bound unknown. Planned 20 v2/v4 pairs every 2 s. Initial account flat, available funds present. 11 complete pairs plus twelfth v2 succeeded; twelfth v4 HTTP 403 stopped capture, final account check not reached. 23 successful market requests. Exact cause unknown: quota/throttle plausible but not proven. Underlying code suppressed; no automatic retry. Preserve partial report; do not treat as full success or infer quota limit. Future low-rate bounded sampling and safe allowlisted error category; no automatic reauthentication/retry to bypass quotas.

| Pair | Apparent age at v4 receipt (s) |
|---:|---:|
| 1 | 0.136891 |
| 2 | 0.052212 |
| 3 | 0.506058 |
| 4 | 2.504076 |
| 5 | 4.498385 |
| 6 | 6.487969 |
| 7 | 0.163250 |
| 8 | 1.741875 |
| 9 | 3.743342 |
| 10 | 0.298954 |
| 11 | 0.056979 |

11 valid nonfuture decoded timestamps, 7 distinct, 0 regressions; min 0.052212, median 0.506058, mean 1.835454, max 6.487969 s. All 11 quote pairs exactly matched, TRADEABLE, delayTime=0; base rates matched 8/11. Pairs 3–6 fixed quote timestamp 17:48:32.312, fixed bid/ask 10811.8/10812.8, increasing age; v4 base rates varied 0.09650861, 0.096506655, 0.09650805, 0.096510425. Price timestamp is not currency-rate timestamp. Negative age at request start (pair 2, -0.005714 s) is compatible with update during request; receipt age positive. Do not reject merely because a quote update occurs after request start.

Reciprocal v4 rates 10.3612201083–10.3619796997; candidate BUY USD 36.006624–36.007956, SEK 373.077234–373.099907; SELL USD 36.003294–36.004626, SEK 373.042731–373.065402.

Architecture: distinguish broker update, wall receipt, monotonic acquisition deadline, admission and dispatch clocks. Zero reported delay and fast HTTP do not prove freshness. No production age threshold selected; small sample, sequential reads, uncertain clock bound. Require explicit validated timestamp units, finite ranges, rejection of malformed/future/stale values per reviewed policy, and bounded cross-version compatibility. Repeated timestamp can be legitimate; no silent freshness renewal. Separate FX receipt provenance and age policy; no fabricated FX source timestamp.

## 7. C1-S4A — manual market position lifecycle (completed)

All 29 diagnostic requests HTTP 200 across four stages (4 logins + 25 GET). Same scoped account alias within experiment, account identity verified before/after each session. All diagnostic reads sequential; sessions distinct between stages. Operator executed WEB BUY .10 Mini, ordinary stop 100, no take profit, no trailing/guaranteed stop; manually closed full position.

| UTC | Event |
|---|---|
| 18:00:13 | Flat baseline |
| 18:05:45 | POSITION_OPENED, ACCEPTED, WEB |
| 18:06:03 | Open-position readback |
| 18:06:17 | POSITION_CLOSED, ACCEPTED, WEB |
| 18:06:26 | Flat after capture |
| 18:06:32 | History capture |

History window 18:00:11–18:06:29; single page confirmed, 2 activity rows, 1 transaction. Position held 32 s. Opening deal identity and reference match position list and opening history; close has distinct deal/reference, affected_deal_alias explicitly links original. Transaction-history reference differs from both activity references; no assumed common reference. Reconcile this isolated experiment via instrument, quantity, open/close times and levels, affected-deal linkage, account arithmetic; not a general attribution algorithm. Closing activity retains original stop fields, which does not establish an active stop. WEB channel must not be attributed to MRML.

Booked position `/positions` v2: `size=0.1`, `level=10814.4`, `stopLevel=10714.4`, `currency=USD`, `controlledRisk=false`, null limit/trailing fields. History `stopDistance=100`, `stopLevel=10714.4`. Exact booked distance 100 native points = 100 conventional pips under corroborated scaling; nominal loss USD 10, not a guaranteed maximum. Position `contractSize=1.0` differs from market `contractSize=10000`; endpoint-specific semantics, do not overwrite economic contract multiplier. `createdDate=2026/12/03 19:05:45:000` vs `createdDateUTC=2026-12-03T18:05:45` agrees with Stockholm offset on this date; do not generalize timezone from single observation. Position embedded market time-only update and bid/offer 10812.6/10813.9 differ from separate market 10812.5/10813.8; sequential updates expected.

### Margin and balances

| SEK field | Before | Open | After |
|---|---:|---:|---:|
| Balance | 117500.95 | 117500.95 | 117499.18 |
| Deposit | 0 | 373.11 | 0 |
| Unrealized P&L | 0 | -1.97 | 0 |
| Available | 117500.95 | 117125.87 | 117499.18 |
| Positions | 0 | 1 | 0 |
| Working orders | 0 | 0 | 0 |

Available = balance + unrealized P&L - deposit, exact in observed states. Attached stop does not appear as independent working order. Booked entry formula Q*10814.4*.0333 = USD 36.011952; /0.09651783 = SEK 373.1119110324, rounds 373.11, residual +0.0019110324 vs actual. Current ask candidate 373.091210, not booked-entry calculation. Conversion field is observed after opening, not exact contemporaneous fill rate. Before/open/after v4 age 0.139218/0.183867/0.172943 s; all v2/v4 quotes and base rates match. Margin base rate orientation strongly corroborated, not universal contract.

### Settlement and marking

Close level 10812.7; native difference -1.7; P&L -0.17 USD. History `instrumentName="EUR/USD Mini converted at 10.4125638"`, `currency="SK"`, `profitAndLoss="SK-1.77"`, `transactionType="Handel"`, `size="+0.10"`, `cashTransaction=false`. -0.17*10.4125638=-1.770135846 -> -1.77 SEK exactly matches balance delta. Preserve original localized fields, strict version-specific currency-aware parser; SK is observed alias in this SEK account, not general ISO code. Rate embedded in name is not a structured rate field.

Settlement rate +0.499806% relative to open indicative reciprocal (10.3607799719); +0.505190% relative to after indicative rate (10.3602250241). Possible ~0.5% conversion adjustment; no simultaneous close rate or profitable transaction; do not hardcode a fee or universal sign rule. Unrealized P&L candidate using open-stage separate bid: (10812.5-10814.4)*.10*10.36077997 ≈ -1.97 SEK; sequential account/quote reads, not atomic. Keep margin, marking and settlement rate concepts separate.

## 8. C1-S4B — manual working-order lifecycle (completed)

All 29 authenticated diagnostic requests HTTP 200. Initial history command refused locally because after stage had not been completed; no network used, completed after then history. Improve error message to name missing prerequisite. New study uses independent alias key; compare account alias within study only, not across S4A/S4B; account scope checked by configured identity.

History window 18:54:43–19:01:27 UTC; 4 accepted WEB activity rows, 0 transaction rows, single-page coverage confirmed. Unexpected supplementary order observed in history; not a protocol failure, but disclose that two sequential lifecycles occurred rather than one.

| UTC | Action | Object | Stop |
|---|---|---|---|
| 18:54:45 | baseline | flat | — |
| 18:57:33 | LIMIT_ORDER_OPENED | A | null |
| 18:58:06 | WORKING_ORDER_DELETED | A | null |
| 18:58:39 | LIMIT_ORDER_OPENED | B | 100 |
| 18:59:32 | pending readback | B | 100 |
| 18:59:43 | WORKING_ORDER_DELETED | B | 100 |
| 19:01:25 | after readback | flat | — |
| 19:01:38 | history | 4 activities, 0 transactions | — |

Both BUY LIMIT .10 at 10714.6; separate identifiers; A lasted 33 s, B 64 s. A not observed pending, so its margin unknown; no controlled stop/no-stop comparison. B active `workingOrderData`: `orderSize=0.10`, `orderLevel=10714.6`, `orderType=LIMIT`, `timeInForce=GOOD_TILL_CANCELLED`, `goodTillDate=null`, `currencyCode=USD`, `guaranteedStop=false`, `stopDistance=100.0`, `limitDistance=null`, deal ID present, reference null. Creation activity `goodTillDate=GTC`, cancellation null; history stopLevel=10614.6, stopDistance=100. Creation and deletion transaction IDs/references distinct; affected-deal link points original active order. Retained stop fields do not imply active contingent exposure. Equal economic terms do not establish identity. Type WORKING_ORDER and ACCEPTED are action semantics, not proof of present state. No fill observed in covered history; after flat and no realized transaction.

| SEK field | Before | Pending B | After |
|---|---:|---:|---:|
| Balance | 117499.18 | 117499.18 | 117499.18 |
| Deposit | 0 | 369.57 | 0 |
| Unrealized P&L | 0 | 0 | 0 |
| Available | 117499.18 | 117129.61 | 117499.18 |
| Positions | 0 | 0 | 0 |
| Working orders | 0 | 1 | 0 |

Reserved margin observed despite zero positions. Candidate Q*10714.6*.0333=35.679618 USD; /0.09654374=369.569461469 SEK, rounds 369.57 (residual -0.000538531). Current ask 10815.5 would predict 373.049718 SEK. Requested entry level model supported for this one pending order. Full release on cancellation, no net balance impact. Do not implement working-order placement; this evidence supports independent account-wide position/order checks, conservative holds and reconciliation. Before/pending/after apparent v4 age 0.823362/1.768787/0.153831 s; quote and base-rate parity all three.

## 9. Native terms inventory and restricted candidate model

Repeated v2 market metadata: marginFactor exact Decimal `3.3300000000000000710542735760100185871124267578125`, unit PERCENTAGE; retain original (consistent with binary float representation, not proof of origin). Margin bands USD 0–578,578–2890,2890–4624 each 3.33%; 4624+ 15%; tier dimension, aggregation and boundary semantics unresolved. `slippageFactor={unit:pct,value:50.0}` meaning unresolved. `minNormalStopOrLimitDistance=2 POINTS`, `minStepDistance=5 POINTS`, `maxStopOrLimitDistance=75 PERCENTAGE`, `minControlledRiskStopDistance=5 POINTS`, `controlledRiskSpacing=20 POINTS`; marketOrderPreference AVAILABLE_DEFAULT_OFF; forceOpenAllowed, stopsLimitsAllowed, controlledRiskAllowed true; trailingStopsPreference AVAILABLE. No inference that minStepDistance is size or ordinary stop lattice; no proof of percentage basis, exact stop serialization, tick rounding or market order preference behavior.

Restricted candidate arithmetic (not operational contract):
- Economic EUR exposure = Q*10000; conventional price = native/10000; USD notional = Q*native.
- Margin USD = Q*native*.0333; margin SEK = margin USD / native USD baseExchangeRate. For candidate OPEN reference ask BUY, bid SELL; observed booked deposit agrees with booked entry, pending with requested entry. Do not assume indicative amount guarantees booked amount.
- P&L USD = signed native difference * Q; ordinary stop nominal USD risk = Q*distance. Include conservative slippage/gap/FX buffers in independent risk policy; no guarantee.
- Use Decimal; preserve native numbers and semantic units; no silent rounding of submitted terms. Exact tolerance/rounding and conservative funds rules require explicit design review.
- Do not use settlement rate as margin rate, or price timestamp as FX timestamp.

## 10. Remaining blockers and implementation guidance

| Existing blocker | Evidence now | Disposition before production |
|---|---|---|
| broker_session_expiry_unknown | short authenticated sessions matched | Still unresolved; verify session continuity, lifetime/expiry semantics and dispatch recheck |
| mini_size_increment_unsupported | .10 booked WEB; .11/.15/.20 etc preview | Tested examples only; exact REST increment and precision unresolved |
| mini_rest_size_acceptance_unverified | .10 WEB and REST readback | REST submission not tested; distinguish safe pre-execution contract from first approved attempt outcome |
| native_quote_scaling_unverified | cross-version, ticket and booked economics corroborate | Candidate narrow profile; review exact conversion, grid, reference side and ladder applicability |
| broker_quote_update_freshness_unverified | repeated v4 epoch ms, 0–6.49 s observed | implement and test explicit freshness policy, clock uncertainty, recheck, no timestamp transfer to FX |
| rest_protective_stop_conversion_unverified | WEB booked 100 points and history distance/level | REST submission encoding, min/step/rounding and reference semantics unresolved |
| sek_execution_margin_unverified | preview, booked position and pending parity | narrow candidate formula; independently assess funds, tier/aggregation scope, buffers, FX age and rounding |

All seven remain formally active until reviewed production implementation and evidence requirements are met. Do not waive on report import, synthetic test, or manual trade history. Additional unresolved: exact quota error cause and budget; REST confirmation and request-id attribution for actual REST deals; non-atomic broker read race; protected reconciliation provenance and hold clearance; positive settlement and stop-trigger behavior; multi-position/tier margin. A full historical research programme is not necessary for initial tightly scoped demo, but every operational safety dependency must be addressed explicitly.

Suggested next implementation planning: read this audit plus existing E2A/E2B/E2C contracts and migrations. Split bounded read-only endpoint/parser/fixture work from execution profile and risk policy, then protected admission/recovery, protected reconciliation, session/dispatch safeguards. Add v4 alongside v2 without regressing existing price ingestion; capture exact versions and per-request timing. Preserve full-account scope and distinct position/order IDs, strict coverage and malformed/unknown rejection. Tests: epoch ms and unexpected seconds, stale/future/malformed/non-regressing cases, quotes differing between sequential reads, independent FX updates, endpoint contractSize conflict, nonempty positions/orders, missing references, duplicate economics/different IDs, affected-deal linking, GTC normalization, localized monetary fields, unknown history/channel and quota refusal. Use sanitized synthetic fixtures only in CI, no network/credentials. Preserve existing roles, CHECK(false), no new execution grants, no database mutation from diagnostics. Do not treat WEB activities as operational predecessors or clear holds. No next Codex prompt until this checkpoint reviewed.

## 11. Evidence inventory and reproducibility

Original local evidence under ignored `trash/c1_s3a/`, `trash/c1_s3b/`, `trash/c1_s4a/`, `trash/c1_s4b/`. Keep diagnostic scripts and reports out of repository; never commit `.link-key`, credentials, account IDs, raw tokens, or private reports. This document contains no identifier aliases; absolute demo balances included because supplied for reconciliation (review before sharing publicly). S1/S2/S2B are operator-transcribed chat observations, not captured JSON; retain exact anomalies and missing notes. Prior ticket/audit context from Nov 30–Dec 1 in `docs/audit/MRML_B2_S4C3B_EURUSD_MINI_TICKET_EVIDENCE.md`, `MRML_B2_S4C3C_MINI_EXECUTION_VERIFICATION.md`, `MRML_B2_S4E2A_IG_DEMO_EVIDENCE.md`. This is a new empirical checkpoint, not a replacement for those audits.

SHA-256 of exact uploaded report bytes (local logical names; upload suffixes distinguish repeated filenames):

```text
3a61dac41db6c0162e4eb10664171c4ee4c3e3c6ef4b5d6ed6c8e02d9d1ea354  c1_s3a/investigation_report.json
fa4666871062686ad3bd0826aca7dec57b6c90828dd844b51a67505d730e2400  c1_s3a/market_v2_before.json
f95ddc01313e5af2474076aa720d16b3692684ade4f987125c51de65515c3206  c1_s3a/market_v3.json
e0dc0aa59bb2211b858257acd9bb22328c13d6ff04bd9708167cb38d8e3e2e55  c1_s3a/market_v4.json
4d95e643556546bf637cd703974562da55fd7152d7ee33533508283109ad126b  c1_s3a/market_v2_after.json
33c1e4968a8ff9825590344f9dfba8084c07f90c190390a1ed2d21c6288d488c  c1_s3b/investigation_report.json
8f973cc0f500b649f7efcc2d5a5a243d138167a1aa4e33d7aa12f6be3316a8a3  c1_s4a/before-01.json
669136f2949c970a577d1f6c94ad4c345a9334cb46356959c45b6883ab897e19  c1_s4a/open-01.json
045cd867e9ef7514712d30d60bb109ce9891e1b4c7a421dd631e8dc54ae75862  c1_s4a/after-01.json
fe6e17c3c2829612feb19820a19e4ab485b059f1a6d69b1d19457656a14d6991  c1_s4a/history-01.json
775c9f817cbd2d9759f73dcd6b6efe61f9cd5a24bfbcd5c8bac59956c54a04f4  c1_s4b/before-01.json
3a46dd5e6a840d1145c772ee4198562701bc96caec0c29c13ec26dfe33c44279  c1_s4b/pending-01.json
510e46c3fb23b5b65eb1697679b6abbcd0b215e0f1a248fed9584b82915be6ef  c1_s4b/after-01.json
66f3390863f5a6711e9f25fffc7e9fa025dd13d38c583f73bc850fd894dadf8c  c1_s4b/history-01.json
```

Diagnostic scripts (uploaded versions, for local provenance only):
```text
35475d32d2bb5088eb8092f0de1f3af11f5b05aa7a1757c3970946ceae7456c6  inspect_ig_mini_c1_s3a.py
337ce1406da9258dde58ed3e62533fb481ef456cc42c3a4ca23a2f21e1d6e6e6  inspect_ig_mini_c1_s3b.py
59e6f750a2a03c209fd9ef377a450e60d49bab39ab46b8b0c6e957a501d360d8  inspect_ig_mini_c1_s4a.py
a9a477d075e2425cfef817e086f098015817cdf3232d76d1d34dab6c1e0ad5d0  inspect_ig_mini_c1_s4b.py
```

## 12. Checkpoint

S1, S2, S2B, S3A, S4A, S4B complete within stated scope; S3B partial/informative; S5 consolidated. Final observed state 19:01:25 UTC: zero positions, zero working orders, zero deposit; balance 117499.18 SEK. Not a current account assertion. No production changes. This document is ready for maintainer review before the next PR prompt.
