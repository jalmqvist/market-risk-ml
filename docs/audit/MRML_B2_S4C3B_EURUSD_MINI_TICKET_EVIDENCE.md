# MRML B2-S4C3B — EUR/USD Mini demo contract and ticket evidence

Evidence date: **2026-11-30**. Status: **account-specific read-only API
capture and non-submitting web-ticket preview observed; operational mapping
incomplete**. This audit supersedes the *proposed v0.1 execution product* in
the earlier standard-CFD C3A study; C3A remains valid historical evidence
for **a different instrument**. No order was placed.

## Identity and provenance

- **Selected v0.1 candidate:** `EUR/USD Mini`, IG demo EPIC
  `CS.D.EURUSD.CEEM.IP`. This is **not** standard EUR/USD
  `CS.D.EURUSD.CEE.IP`; never combine their contract economics.
- Operator-provided IG demo web screenshots, Nov 30, showing browser URL
  with `CS.D.EURUSD.CEEM.IP`, EUR/USD Mini ticket, buy quote, quantity,
  ordinary stop, limit and the margin preview. Screenshots were reviewed
  in this conversation but are not checked into the repository.
- Operator-provided sanitized `ig-demo-eurusd-mini.json` report, schema
  `ig-demo-execution-evidence-v1`, read-only authenticated market
  observation `2026-11-30T11:14:11.026618+00:00`. Exact active account
  matched before/after; account `ENABLED`, `CFD`, `SEK`; market
  `TRADEABLE`; zero positions and zero working orders at observation
  time, with 0.1282-second exposure collection span. The report does not
  establish fresh authorization or present account state.
- Earlier standard EUR/USD diagnostic `ig-demo-execution-evidence-monday.json`
  captured `CS.D.EURUSD.CEE.IP`; retain as separate comparison evidence.

## Instrument comparison — do not silently interchange

| Field | Standard CEE | Mini CEEM |
| --- | --- | --- |
| Native size unit | CONTRACTS | CONTRACTS |
| Contract size | 100000 | 10000 |
| Lot size field | 10.0 | 1.0 |
| Native `onePipMeans` | 0.0001 USD/EUR | 0.0001 USD/EUR |
| Value of one pip per contract | USD 10.00 | USD 1.00 |
| Captured `minDealSize` | 0.1 with unit POINTS | 0.1 with unit POINTS |
| Size increment / precision | Unsupported | Unsupported |
| Ordinary stop minimum | 2.0 POINTS | 2.0 POINTS |
| Margin bands (units as reported) | 0, 57.8, 289, 462.4+ | 0, 578, 2890, 4624+ |
| Margin rates | 3.33%, 3.33%, 3.33%, 15% | 3.33%, 3.33%, 3.33%, 15% |
| Order currency listing | USD, isDefault=false | USD, isDefault=false |

The Mini is one-tenth the base-currency exposure and one-tenth the
conventional pip value *for the same contract count*. A confirmed 0.10
Mini contract corresponds economically to 1,000 EUR exposure and
USD 0.10 per conventional pip, prior to costs and account-currency
conversion. This is economic analysis, not a proof of all permitted
API quantities or a loss cap.

## Non-submitting Mini ticket observations

Operator reported the **0.10 Mini contract quantity was accepted** in
the demo web ticket. The screenshot shows:

| Ticket field | Observation |
| --- | --- |
| Instrument and EPIC | EUR/USD Mini, `CS.D.EURUSD.CEEM.IP` |
| Buy | 10902.0 |
| Sell | 10900.7 |
| Spread | 1.3 displayed points |
| Quantity | 0.10 Mini contracts; ticket says 0.10 USD per point |
| Ordinary stop | Normal, 100 displayed points below buy; level 10802.0 |
| Limit (take-profit) | 100 displayed points above buy; level 11002.0 |
| Indicative stop loss | -USD 10.00 |
| Indicative limit gain | +USD 10.00 |
| Displayed margin | USD 36.31; SEK 372.68 |
| Indicative opening cost | SEK 0.82 |
| Resulting position preview | +0.1 |
| Submission | **Not performed** |

The screenshot's separate chart and quote labels are broker-display
observations. The ticket supports the economic identity
`100 displayed points × USD 0.10/point = USD 10` for the shown
0.10 quantity. Together with the native `onePipMeans` this is
**consistent** with one ticket point equal to one conventional EUR/USD
pip, but does not establish that the IG REST `stopDistance` or
`stopLevel` accepts this exact displayed number without transformation.
Likewise, `10902.0` is consistent with `1.09020 USD/EUR`, but the
actual REST dealing quote/scale and side semantics remain unverified.

An illustrative no-stop formula using the ticket-derived conventional
quote, Mini size and observed first-tier 3.33%:
`0.10 × 10000 × 1.09020 × 0.0333 = USD 36.30366`.
The ticket displayed **USD 36.31** (and **SEK 372.68**).
The approximate agreement is useful cross-surface validation, **not**
proof of IG's exact quote convention, rounding, chosen FX rate,
stop treatment or final operational margin calculation. The stop
and limit were included in the observed ticket; the amount must **not**
be labeled a verified no-stop margin quote. The implied SEK/USD
ratio is preview-specific, not a reusable FX conversion source.
The stop is non-guaranteed; indicative loss is not a guaranteed maximum.

## Unresolved executable contract requirements

1. **API size lattice and precision:** ticket acceptance of 0.10 does
   not prove 0.11, 0.20 or any other increment works, nor that an
   API order accepts exactly 0.10. Determine source/contract and
   accepted API representation before mutation.
2. **API executable quote and stop fields:** bind native bid/ask,
   directional reference price, exact `stopDistance`/`stopLevel`
   conversion, distance unit and rounding. Ticket values alone are
   not an authenticated order API normalization rule.
3. **Margin/funds for this exact intent:** verify account-specific
   rule application, USD-to-SEK conversion, freshness, available
   funds and conservative buffer. Public schedules must not
   override account-specific demo bands. Ticket preview is not a
   durable authoritative margin calculation.
4. **Account state and close:** refresh session/exposure at actual
   approval/admission; test nonempty position, confirmation and exact
   full-close semantics before considering the full lifecycle ready.
5. **Discrepant controlled-risk fields:** API flags controlled risk as
   allowed while prior standard web terms say “No Controlled Risk”.
   Restrict v0.1 to ordinary protective stops; do not generalize
   standard-product web rules to Mini.
6. **Optional limit:** the observed take-profit is evidence of
   ticket functionality, but first implementation may restrict
   v0.1 to ordinary protective stop and no limit, if that simplifies
   the exact-intent contract. Do not silently drop a limit from a
   previously approved request.

## v0.1 implementation decision

Use **only** `CS.D.EURUSD.CEEM.IP` as the initial manual demo
execution candidate; retain CEE standard arithmetic and studies
unchanged as historical/comparative material. Future product-specific
calculation helpers should use explicit typed contract parameters,
not a blanket replacement of `100000` with `10000` in standard helpers.
Trusted operational admission, authenticated operator issuance and
broker-write transport remain disabled.

**B2-S4C3C implementation:** The offline Mini contract reproduces the
conventional-pip economics. `normalize_open` reports the evidence
required for operational normalization.
[Mini product profile and helpers](../../src/mrml/data/ig_eurusd_mini.py).
D2A local issuer feasibility remains a separate milestone.

## Subsequent read-only Mini evidence and C3C diagnostic extension

A later maintainer-reported capture selected the Mini EPIC using a
process-local `MRML_IG_EPIC` override while leaving the default standard
EUR/USD data configuration unchanged. The capture reported IG demo,
dealing enabled, market TRADEABLE, SEK account currency, CONTRACTS size unit,
and fresh exposure collection. The native market response continued to
report size increment and precision as **unsupported**; ordinary stop
minimum was 2.0 POINTS, the reported conventional pip was
0.0001 USD/EUR, and the four observed margin rates remained
3.33/3.33/3.33/15 percent in USD-denominated bands. These observations
were provided in sanitized form and are not broker-execution authorization.

The follow-up read-only diagnostic retains the native `snapshot.bid`
and `snapshot.offer` fields as exact decimal strings when valid, plus
the market observation timestamp. It intentionally does not rescale
the native values into USD/EUR or map displayed points onto REST
`stopDistance`. Missing, malformed, zero and inverted quote evidence
is marked unavailable or ambiguous. The report's
`mini_execution_contract` is **always incomplete / not authorized**
until a separately reviewed operational contract and admission exist.
Order-size lattice, REST stop units, SEK margin conversion and exact
approval/admission remain explicit blockers.

The report is diagnostic only; it does not persist requests, consume
approvals or access any broker order-submission endpoint. Tests use
synthetic broker responses. Running a fresh diagnostic does not establish
that an order can be executed at the captured quote.

## C3C offline request assessment

REST specification reviewed 2026-11-30 for
[POST /positions/otc v2](https://labs.ig.com/reference/positions-otc.html)
and [GET /markets/{epic} v2](https://labs.ig.com/reference/markets-epic.html).
The observations below come from the reviewed demo captures and ticket
described above. Request constraints come from the REST specification.

| Contract property | Observed | Documented | Verified for execution | Remaining blocker |
| --- | --- | --- | --- | --- |
| Identity and contract | Demo API identifies `CS.D.EURUSD.CEEM.IP`, `CURRENCIES`, and `CONTRACTS`. Reviewed Mini economics give 10,000 EUR per contract and USD 1 per conventional pip per contract. | POST v2 requires an EPIC and expiry. | Product identity and conventional arithmetic only. | Confirm current instrument terms and permissions for the exact request. |
| Size | Demo market metadata supplies no size increment or accepted precision. Web ticket accepted 0.10 in a preview. | POST v2 requires a numeric `size` with at most 12 decimal places. | General schema constraint. | Mini contract increment, usable precision, size minimum and accepted quantities. |
| Native quote | Demo v2 evidence preserves numeric `snapshot.bid` and `snapshot.offer` and local receipt time. | GET v2 describes native bid, offer, decimal places, scaling, delay and update time. BUY references offer and SELL references bid. | Native snapshot fields only. | Establish broker-side quote age and Mini price scaling, tick size and executable reference price. Local receipt age cannot establish quote age. |
| Ordinary stop distance | Demo API ordinary minimum reported as 2.0 POINTS. The web BUY ticket showed a distance input. | POST v2 has numeric `stopDistance` and `stopLevel`. Only one may be supplied. An attached stop requires `forceOpen=true`. | Schema constraints only. | Exact mapping from conventional pips to REST distance, reference quote, applicable limits, increment and rounding. |
| Ordinary stop level | The reviewed capture establishes no accepted absolute stop level. | POST v2 describes `stopLevel` as a stop level and leaves its Mini-specific encoding and rounding unspecified. | Schema field only. | Map USD/EUR to the native absolute stop level and verify side, tick and boundary rules. |
| Stop flags | The web ticket exposed an ordinary stop. | `guaranteedStop` is required. An ordinary fixed stop uses `guaranteedStop=false` and `trailingStop=false`, with no trailing increment. | Schema constraints only. | Verify acceptance of the attached stop for the exact Mini request. |
| Market order | A demo capture showed `TRADEABLE`. | `MARKET` omits `level` and `quoteId`. IG uses its price at booking. A protective stop requires force-open, which opens a new position rather than netting existing exposure. | Schema constraints only. | Confirm current market-order, force-open and dealing eligibility. A snapshot is a diagnostic reference. |
| Currency and margin | Demo account currency SEK. API and ticket show USD-denominated bands of 3.33%, 3.33%, 3.33% and 15%. The web margin preview is historical. | POST v2 requires `currencyCode` from the instrument's available currencies. This field describes the order currency. | Offline USD formulas with explicit inputs. | Establish the exact account, eligible order currency, available funds, aggregate exposure, applied tiers, and broker FX source, side, markup and rounding. |

The [offline assessment](../../src/mrml/data/ig_eurusd_mini_assessment.py)
accepts positive finite Decimal values, an explicit ordinary stop mode and
a dated native Mini snapshot when available. Excess significant fractional
digits in size are rejected. The original quantities, stop values and
native quote digits are retained. The proposal and native quote are
diagnostic evidence. Stop conversion and serialization remain blocked
in both modes. The existing `normalize_open()` continues to refuse.

The existing conventional-pip and USD margin formulas use independently
established units. A supplied formula amount can be converted with an
explicitly sourced, dated SEK/USD rate. The converted amount is arithmetic
only. The demo margin schedule retains 15% as the observed top tier.
Execution margin and account funds remain unresolved. C3C remains open.
The planned demo OPEN and separate full CLOSE remain subject to their
own exact-action approvals. [D2B2 design](MRML_B2_S4D2B2_EXACT_ACTION_APPROVAL.md)
