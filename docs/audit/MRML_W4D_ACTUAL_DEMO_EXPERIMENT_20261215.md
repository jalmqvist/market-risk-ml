# W4D · Actual IG demo experiment — 2026-12-15

## Disposition

**B3 actual OPEN demonstrated; B4 actual full CLOSE not accepted.** An independently approved EUR/USD Mini SELL of 0.10 contracts was acknowledged by IG and independently attributed and reconciled as `expected`. The separately approved full CLOSE returned HTTP 400; its protected outcome remains `unknown` and its hold pending. The operator subsequently closed the position through the IG demo web interface and reported a flat account. Manual closure is not MRML terminal acceptance.

The release gate remains unchanged. This record supplements, rather than replaces, the [original B3 recovery acceptance](MRML_W4D_B3_RECOVERY_ACCEPTANCE_20261215.md).

## Experimental deployment and provenance

- Host: `komplett`; installed implementation: `634253826c2f44dc422a12eacfc7305aada5511b` (PR #73); database revision `0039_empirical_pretransport`.
- Fresh isolated PostgreSQL 16 cluster/container `mrml-rc1-demo-db`, dedicated volume `mrml-rc1-demo-data`, and separate protected service state directories. The original deployment was stopped and preserved during exclusive endpoint handover.
- The operator confirmed only one IG demo account was available and explicitly accepted a fresh-installation experiment on that same account. This is not a successor admission in the original journal, nor evidence of supported same-account lifecycle multiplicity. Original spent slot and terminal non-execution evidence remain historical.
- Fresh deployment acceptance: 33/33 consolidated checks observed after correction of temporary systemd state-directory permissions to 0700. No application changes were introduced for the experiment.
- Frozen policy `mini-empirical-demo-policy-v1`, v0.1.0; digest `e51321b71a560724414884791164b24e05f1fe95e3cdd7f3d3a8913649ef53b5`. Policy, risk thresholds and timing limits unchanged.
- Demo only; configured SEK CFD account; EUR/USD Mini EPIC `CS.D.EURUSD.CEEM.IP`; ordinary 100-conventional-pip protective stop; exact 0.10 market quantity. No live capital or recommendation provider involved.

## Operator preparation and unused approval

An initial SQL activation failed because a pasted psql metacommand absorbed subsequent SQL into a variable. The failed transaction was rolled back; literal scope selection subsequently activated exactly one row. An OPEN approval expired unused. Read-only inspection established zero decisions, attempts, capture credits, evidence, claims, reservations, holds and dispatch-claim evidence at that checkpoint.

Attempting to approve the same intent again was refused: the presentation reused the original authorization identity. An eight-character confirmation challenge was also mistakenly supplied as an authorization UUID; the request failed without a recorded attempt. Migration 0038 retains identity keys while allowing fresh independent issuance after unused expiry. A new draft intent and authorization identity, presented independently before approval, resolved the operator workflow problem. No slot reset, deletion of historical approvals or implementation change occurred. Pre-staging the complete presented UUIDs before issuing approval avoided manual transfer during the short approval window.

## B3 — Actual OPEN

The approved request was POST `/positions/otc`, version 2, market SELL 0.10, FILL_OR_KILL, USD settlement, force-open, ordinary stop distance 100, no limit or trailing stop. Independent approval succeeded. The protected worker committed admission, dispatch attempt, marker and execution preflight; IG returned HTTP 200 with acknowledgement. Independent reconciliation was invoked once and fresh protected status showed `final=expected`, `hold=committed`, an attributed broker deal, and `unresolved_hold=false`. Six independent reconciliation-read rows were recorded for OPEN. The OPEN slot was consumed. The CLOSE slot was still absent at that checkpoint.

The IG web platform later corroborated the position: signed size -0.10, opening level 10733.8 and stop level 10833.8 (100 conventional pips above the short entry). The web observation is supplementary operator evidence, not the native reconciliation authority.

## B4 — Actual CLOSE attempt

The separately presented and approved request targeted exactly the attributed OPEN deal, opposite BUY, market, FILL_OR_KILL, size 0.10, DELETE `/positions/otc`, version 1. No replacement position or partial close was intended.

| Observation | OPEN | CLOSE |
| --- | --- | --- |
| Preflight start (UTC) | 11:39:56.354203 | 11:49:46.237170 |
| Preflight receipt (UTC) | 11:39:56.445913 | 11:49:46.298739 |
| Preflight recorded (UTC) | 11:39:56.523487 | 11:49:46.334681 |
| Preflight read duration | 91.710 ms | 61.569 ms |
| Outcome recorded (UTC) | 11:39:56.639730 | 11:49:46.433006 |
| Preflight-record to outcome-record interval | 116.243 ms | 98.325 ms |
| HTTP status | 200 | 400 |
| Journal outcome | acknowledged | unknown |
| Independent reconciliation reads | 6 | 0 |
| Final durable result | expected | null |
| Hold | committed | pending |

Both preflights recorded `dealing_enabled=true`, entitlement source `login_v2`, identity source `session_v1`, and SEK currency. This is actual positive evidence for the corrected session-provenance boundary. The record-to-record intervals are not direct HTTP latency measurements, but are consistent with a promptly returned response rather than a mutation timeout.

The CLOSE response digest is `3509184dcaebcc37d5011c65f25caed42c8060c4deed947c331247ec326814f8`. No acknowledgement was recorded. Independent reconciliation was invoked once and returned `unresolved`; subsequent status at 11:49:58.325927 UTC showed both slots consumed, CLOSE final null, pending hold, `unresolved_hold=true`, and 12 remaining GETs. Read-only SQL later confirmed that all six reconciliation-read rows belonged to OPEN. No CLOSE read inventory or independently verified final flat result was recorded. No resend was reported.

## External operator intervention

The operator observed the original short position still open after the CLOSE attempt and reported no IG order-history entry for that attempt. These observations corroborate the absence of an observed successful CLOSE, but do not by themselves prove the exact broker rejection reason or exclude every delayed outcome.

At 13:05 CET (12:05 UTC) the operator manually closed the position in IG's demo web interface and subsequently reported the account flat.

| Broker web history field | Value |
| --- | --- |
| Instrument | EUR/USD Mini |
| Signed size | -0.10 |
| Opening level | 10733.8 |
| Manual closing level | 10730.2 |
| Favourable movement | 3.6 conventional pips |
| Reported conversion rate | 10.516169925 |
| Realized demo P/L | +3.79 SEK |

The profit is a descriptive transaction observation, not evidence of strategy performance. External closure is not an MRML CLOSE, native flat-inventory proof, terminal replay or permission to clear the hold. The experimental database and marker evidence must be retained. Actual execution was instructed to be disabled before manual intervention; a final post-intervention protected status/zero-enabled-row verification has not yet been supplied and must be obtained before archival or endpoint restoration.

## Failure localization and diagnostic limitations

**Established:** HTTP 400 was received for the protected CLOSE; committed preflight and response digest exist; the broker web position remained open; no native CLOSE reconciliation reads or final result exist. The admission journal returned no systemd log entries for the queried interval. The readable broker error body is not present in the supplied outcome evidence.

**Source review at the deployed revision:** `src/mrml/data/_ig_dispatch.py` constructs the frozen native DELETE v1 request with the exact attributed deal ID, opposite direction, market order, FILL_OR_KILL and numeric size 0.10. `src/mrml/data/_ig_demo_http.py` sets PycURL `CUSTOMREQUEST` and `POSTFIELDS`, HTTP/1.1, no redirects/proxy, fresh connection, suppressed Expect header and bounded synchronous transfer. There is no obvious missing-body error in the reviewed source; actual emitted bytes have not been independently captured. The transport returns status and response content, but the persisted outcome exposed here contains status and digest, not a readable error code.

**Open hypotheses:** native DELETE-body interoperability, actual serialization/framing discrepancy, additional broker validation or a broker-side business-rule rejection. No root cause is established. IG's [CLOSE endpoint reference](https://labs.ig.com/reference/positions-otc.html) and [FAQ](https://labs.ig.com/faq.html) are relevant to the native DELETE versus POST with `_method: DELETE` convention; the [trading-ig client](https://github.com/ig-python/trading-ig/blob/master/trading_ig/rest.py) is a comparison implementation. Recheck the relevant exact contract before proposing a change. A method override is a distinct wire contract, not an automatic fallback.

An earlier conversational digest-search attempt was reported as 720 candidates with no match. Candidate inventory, executable script and run log are not available in this record; treat that report as exploratory and not reproducible acceptance evidence. The exact error code remains unknown.

## Next steps and stopping rules

1. Verify actual switch disabled and preserve final read-only status, unresolved CLOSE hold, both slots, native journal records, protected filesystem evidence, and operator web closure evidence. Make a private database dump/configuration/state archive with checksums; retain the experimental cluster/volume. Do not edit the journal to represent a successful CLOSE.
2. Restore the original accepted deployment only after evidence preservation and verification of exclusive endpoint handover. Verify original cluster identity, disabled execution, original terminal non-execution result and marker integrity. Restoration is outstanding, not claimed here.
3. Conduct a bounded offline CLOSE investigation: independently capture the exact emitted HTTP request using a controlled test fixture (no IG credentials or mutation); compare method, headers, body and framing with the frozen request and documented IG examples. If useful, reproduce the error-digest candidate search with an explicit inventory and script. Review why unknown CLOSE cannot obtain read-only attribution in the current path; do not broaden recovery authority merely to clear this incident.
4. Decide whether a narrowly scoped, explicitly approved transport correction and sanitized error-code observation are warranted. If adopting method override, bind it into the frozen wire and independent approval, with no retry or fallback. Do not change policy limits, admission, independent issuer, session provenance or permanent one-shot slots to bypass the failure.
5. A subsequent actual end-to-end experiment requires a separately reviewed deployment/account route and fresh authorization. No replacement or execution is authorized by this record. W5 packaging remains gated by actual B3/B4 terminal acceptance under the unchanged release contract.

## Evidence custody

Local deployment evidence is maintained under `~/mrml-deployment/rc1-demo/` (including corrected 33/33 acceptance log). Preserve the original recovery evidence separately under `~/mrml-deployment/recovery-0039/`. This repository document is a sanitized synthesis of maintainer terminal outputs, SQL results, broker web observations and source review. No account IDs, private deal/intent/authorization identifiers, credentials, session tokens, raw protected payloads or database dumps are included. Final archival, checksums and restoration are outstanding. No new PR, migration, application change or broker request is required by this documentation update.
