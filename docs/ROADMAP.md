# MRML Roadmap (v0.16, actual demo experiment checkpoint 2026-12-15)

> **Current experiment checkpoint (2026-12-15).** A fresh isolated 0039
> deployment on the same IG demo account passed 33/33 consolidated checks.
> Actual B3 OPEN succeeded: 0.10 EUR/USD Mini SELL, HTTP 200, independent
> attribution and `expected` reconciliation with committed hold resolution.
> The separately approved B4 full CLOSE returned HTTP 400, classified
> `unknown`; independent reconciliation was unresolved, with no CLOSE read
> records. The operator manually closed the position and reported a flat
> demo account (+3.79 SEK realized). This is not native final flat acceptance.
> Both experimental action slots are consumed; retain the unresolved CLOSE
> hold and all evidence. Final disablement verification, evidence archival
> and original-deployment restoration remain outstanding. **B3 demonstrated;
> B4 and rc1 terminal acceptance outstanding.** See the
> [actual demo experiment](audit/MRML_W4D_ACTUAL_DEMO_EXPERIMENT_20261215.md).
>
> **Original recovery acceptance (2026-12-15, before the experiment).** W4D-B3 incident recovered on
> `komplett/mrml` at `0039_empirical_pretransport`; all three installations
> at `634253826c2f44dc422a12eacfc7305aada5511b` (PR #73).
> The 0038 actual OPEN stopped before committed preflight and broker mutation.
> Independent terminal result `pre_transport_non_execution` is durable;
> 33/33 consolidated checks passed. The hold is resolved, original OPEN slot
> remains spent, both historical marker files are preserved, and actual
> execution is disabled. **Zero IG orders have been opened or closed through
> MRML.** Successful actual B3/B4 remains the release gate. See the
> [recovery acceptance](audit/MRML_W4D_B3_RECOVERY_ACCEPTANCE_20261215.md)
> and [corrective design](audit/MRML_W4D_B3_PRETRANSPORT.md).

> **Historical acceptance (2026-12-14, before actual mutation).** W4A/W4B accepted on
> `komplett/mrml` at `0037_empirical_actual_demo`, all three installed
> applications at `6c673a14233d9924947c74c60300819b3648e7d2`.
> W4C accepted: two actual read-only captures, all 16 HTTP exchanges
> successful, eight installed predicate groups and 18 diagnostic checks
> passed in the final capture. Post-diagnostic enabled scopes, empirical
> approvals and dispatch attempts all zero. Both sockets/services remain
> stopped at last preflight; actual-demo execution disabled.
> **Zero IG orders have been opened or closed through MRML.**
> W4D paused after an unused OPEN approval expired before dispatch.
> Migration 0038 permits fresh independent issuance after unused expiry
> and preserves the permanent OPEN and CLOSE decision limits. Deployment
> verification and separately authorized B3/B4 remain outstanding.
> [Deployment acceptance](audit/MRML_W4B_DEPLOYMENT_ACCEPTANCE_20261212.md) ·
> [Broker acceptance](audit/MRML_W4C_BROKER_ACCEPTANCE_20261214.md).

## rc1 implementation focus (decision 2026-12-10; checkpoint 2026-12-15)

The release contract is unchanged: one configured IG demo SEK CFD account,
EUR/USD Mini, one exact 0.10-contract market OPEN with the reviewed ordinary
stop, and one independently approved full CLOSE, followed by independently
verified flat exposure and reconciled journal. No live trading, strategy
integration, additional instruments/accounts, GUI or general execution
framework is a prerequisite. See the [rc1 lifecycle contract](architecture/MRML_RC1_DEMO_LIFECYCLE_CONTRACT.md).

### Current position and scope reset

W1–W3 implementation, W4A/W4B maintainer deployment and W4C read-only
broker acceptance are complete. Actual B3 OPEN has now been independently
reconciled in the isolated experiment. B4 returned HTTP 400; the remaining
empirical gate is a complete actual lifecycle, not missing general platform
foundations. Preserve the existing architecture and safety invariants. The cost of duplicated Python/SQL decoding, role provisioning,
migrations and differential verification must not turn rc1 into an open-ended
production assurance programme. Retain the protected authority boundary
and F18 fix; replace exhaustive F34 representation equivalence with the
finite, threat-model-based acceptance contract below and in the release
contract. No known reachable unsafe positive authority result may be waived.
Do not start another general predicate-hardening phase.

### Critical path (five work packages)

| Package | Deliverable and exit criterion | Status |
| --- | --- | --- |
| W1 — Finish PR #65 | Native-backed atomic OPEN result, exact source-linked journal projection, successor transition and hold resolution; connected synthetic OPEN and bounded adversarial acceptance | Complete |
| W2 — Connected CLOSE | Fresh exact attributed residual, separate approval/consumption, one-shot full CLOSE, independent final flat reconciliation; complete synthetic lifecycle and abnormal/uncertain refusal tests | Complete |
| W3 — Actual demo adapter and minimal terminal workflow | Fixed demo transport and same-session safeguards, bounded mutation I/O, separate finalizer, minimal operator commands and abnormal runbook; offline review and CI | Complete |
| W4 — Consolidated deployment and B3/B4 | W4A/W4B/W4C and original B3 recovery accepted; isolated actual B3 demonstrated; B4 HTTP 400, unresolved hold, manual closure; complete actual lifecycle outstanding | In progress |
| W5 — Package rc1 | Versioned artifacts, instructions/configuration, sanitized acceptance evidence and explicit limitations | Pending |

W1 completed in merged PR #65 at `3db5d5ccc5229bfc60d2e3559f60cfafa165ff36`.
W2 completed in PR #67 at `68b84e2547966a6a386c6e7109aede94b657da40`,
including migrations 0035–0036. See the
[W2A handoff audit](audit/MRML_W2A_PROTECTED_CLOSE.md) and
[W2B terminal reconciliation audit](audit/MRML_W2B_TERMINAL_CLOSE.md).

W3 completed in PR #68 at `58e3d9abae4f446d17f2dd38fb86b74f8cb195f8`
(migration 0037). See the [W3A transport audit](audit/MRML_W3A_PROTECTED_IG_TRANSPORT.md),
[W3B acceptance](audit/MRML_W3B_CONSOLIDATED_OPERATOR_ACCEPTANCE.md) and
[operator runbook](audit/MRML_W3B_OPERATOR_RUNBOOK.md).

W4A migrated the accepted 0019 database to 0037 and verified the exact
frozen empirical policy and protected catalog. W4B installed and verified
independent services and operator/issuer interface. F-W4-01, a deterministic
cross-interpreter verifier defect, was corrected in PR #69 and the actual
deployment passed all 33 consolidated checks after redeployment. See the
[dated deployment record](audit/MRML_W4B_DEPLOYMENT_ACCEPTANCE_20261212.md).
The historical database and ryzzie were not upgraded.

W4C verified the actual installed read transport, native scope, flat account,
metadata, timing and indicative risk compatibility in two bounded captures.
No policy change is indicated. See the [W4C record](audit/MRML_W4C_BROKER_ACCEPTANCE_20261214.md).

W4D-B3 recovery completed in merged PR #73 at
`634253826c2f44dc422a12eacfc7305aada5511b`. The original actual OPEN was
admitted and fenced but never reached committed preflight or mutation.
Migration 0039 corrects native session entitlement provenance and adds
independent terminal non-execution recovery. Full CI passed (1,715 PostgreSQL
passed, seven skipped). Actual held-state deployment and terminal recovery
are accepted; no new execution authority was created. See the
[dated recovery record](audit/MRML_W4D_B3_RECOVERY_ACCEPTANCE_20261215.md).
The historical exception is unconfirmed; the documented IG session
contract discrepancy was reproduced offline and corrected.

### Remaining work after the actual demo experiment

| Checkpoint | Exit criterion | Status |
| --- | --- | --- |
| W4D — Preserve and restore | Verify disabled execution; retain experimental journal, hold, markers, database/configuration/state backups and manual closure evidence; restore and verify original accepted deployment | Pending |
| W4D — Bounded CLOSE diagnosis | D1 confirmed that installed PycURL/libcurl transmit the exact native DELETE JSON body; add bounded, sanitized HTTP error diagnostics while retaining native DELETE. The historical HTTP 400 cause remains unidentified. | Diagnostics-only correction B4.1; no transport conclusion |
| W4D — Complete actual B3/B4 lifecycle | Separately reviewed deployment/account route, fresh authorization, exact OPEN then independently approved full CLOSE, native final flat evidence and terminal replay | Blocked by CLOSE interoperability investigation and deployment feasibility |
| W5 — rc1 packaging | Versioned artifacts, sanitized evidence, operational instructions and explicit limitations | Pending actual lifecycle acceptance |

The same-account fresh-installation experiment was explicitly accepted after
only one demo account was found available. It is not a successor admission
in the original journal or approval of general same-account multiplicity.
Preserve both the original spent scope and the experimental consumed slots.
The earlier 1–2 focused days estimate is not a current completion estimate:
CLOSE diagnosis and subsequent experimental feasibility remain unresolved.
Do not schedule another connected experiment merely to obtain an error body.

The remaining investigation is concentrated on actual IG CLOSE REST
interoperability and diagnostic evidence. The HTTP 400 rejection reason is
unknown; neither a native DELETE-body defect nor a need for method override
has been established. If a correction is later approved, bind the exact
changed transport to the independently approved frozen wire, not an automatic
fallback. No policy relaxation, general hardening programme, new migration
or PR is authorized by this documentation checkpoint. A later change must
be justified by concrete evidence and separately agreed. Keep the existing
one-shot dispatch, independent approval and uncertainty containment.
No retry, renewal, blind CLOSE or fabricated terminal result. Manual broker
closure is not MRML terminal acceptance.

W4D-B4.1 is a narrowly scoped diagnostics-only correction. It reports a
sanitized IG error code, when conservatively available, after the existing
HTTP outcome is durably recorded. It does not identify the historical CLOSE
rejection or change the blocked B4/rc1 acceptance gates. See the
[B4.1 implementation record](audit/MRML_W4D_B4_1_IG_MUTATION_ERROR_DIAGNOSTICS_20261215.md).

Historical context: the December 8 deployed 0019 checkpoint and December 10
scope-reset planning are retained in the dated audit records and Git history.
See [3C.3C acceptance](audit/MRML_E2C_2C3C3C_AUTHENTICATED_ACQUISITION_ACCEPTANCE.md)
and [pre-release readiness](audit/MRML_IG_DEMO_PRERELEASE_READINESS_20261128.md#e2c-2c3c3c-maintainer-checkpoint-2026-12-08).

### Development stopping rules

Define the package's acceptance tests, named R-invariants and non-goals
before implementation. Reuse existing code and journals; require a concrete
release-blocking invariant or demonstrated defect for any new migration,
service, abstraction or security layer. Keep changes reviewable and run
focused tests before substantial SQL changes; perform full required CI and
PostgreSQL verification at merge boundaries, with explicit skip inventory.
Do not relax safety or required checks to meet an estimate. Report any
unavailable environment or failed check as a blocker, not a pass.
Preserve all historical audits and evidence. The dated implementation
records below remain historical; their earlier sequencing is superseded
where it conflicts with this five-package critical path.

## Scope baseline and guiding principle (v0)

MRML is an independent, minimalistic trading, risk, and operational
platform. Its first objective is to establish a reliable end-to-end
connection to an IG Markets demo account: retrieve market and account
data, open and manage positions, close positions, and reconcile broker
state with its own journal.

MRML must remain useful without MSML or MPML. Those repositories are
upstream research and recommendation providers, not authorities over
MRML's market-data, risk, execution, or broker contracts. Integration
with MPML is planned after the basic trading platform is operational.

The initial strategy/phase interpretation may reuse MPML's current
TF4/MR42 trend-volatility conventions as a practical starting point.
These definitions are provisional research choices, not ground truth
or permanent MRML architecture. MRML will calculate its own market phase
from its own price data. Differences between IG and the historical
broker/data used by MPML are acceptable for the proof of concept and are
not a reason to block platform development. Their effects should be
measured later through benchmarking and back-testing.

### Product and interface design principles

- Keep the platform minimalistic in both implementation and appearance.
- Prefer a small, clear operational interface and concise status/report
  views over a feature-rich graphical trading terminal.
- Do not imitate the layout, charting, or feature set of an existing
  retail or professional trading platform.
- Do not build a GUI as a prerequisite for the proof of concept. A
  command-line workflow, configuration files, structured logs, and
  compact operational summaries are sufficient initially.
- Prioritise correctness, observability, safety, and recoverability over
  visual polish or convenience features.

### Core architectural boundaries

Keep these interfaces independent and replaceable:

1. **MarketDataProvider:** supplies broker or other source market data;
   MRML normalises it into its own canonical price/bar representation.
2. **RecommendationProvider:** supplies strategy recommendations.
   MPML is the first planned provider, not a mandatory dependency of the
   platform.
3. **BrokerExecutionProvider:** submits and manages orders and retrieves
   account, position, and transaction state. IG demo is the first
   operational implementation.

IG may initially implement both market-data and execution interfaces.
That convenience must not couple the canonical MRML data contract to
IG-specific details. Likewise, recommendations must remain distinct
from executable orders: MRML independently applies risk limits, checks
freshness and validity, verifies broker constraints, and may refuse a
recommendation.

No live capital is in scope for v0. All broker-connected development
must explicitly use the IG demo environment until a separate
future decision changes that boundary.

### Durable persistence architecture — PostgreSQL (decision 2026-11-19)

**Decision:** PostgreSQL is the preferred primary durable store for MRML's
operational records **and** broker market data. This extends the existing
SQLAlchemy/Alembic journal and database infrastructure; it does not replace
IG as the authority for actual account balances, orders, fills, and positions.
MRML's stored broker state must be reconciled with fresh broker reads.

The initial implementation may use one PostgreSQL instance with logically
separated market-data and operational tables. Separate databases, specialised
time-series extensions, and distributed services are not prerequisites. The
canonical `MarketDataProvider` and price models must remain usable without
PostgreSQL or SQLAlchemy, including in deterministic offline tests.

**Planned persistence responsibilities:**

- **Source observations:** retain original IG bid/ask OHLC values, source EPIC,
  timeframe, source timestamp, response metadata where useful, retrieval time,
  and provenance sufficient to reproduce canonical transformations. Do not
  invent volume or broker-confirmed completeness fields absent from the source.
- **Canonical data:** store explicitly versioned MRML instrument mappings,
  interval boundaries, price-component and derivation policies, completion and
  availability evidence, and validation results. Permit deterministic rebuilding
  when interpretation or normalization rules change.
- **Ingestion state:** track bounded request windows, successfully committed
  intervals, gaps and their evidential classification, provisional observations,
  failures, and available quota information. Checkpoints must advance only
  after durable, validated writes; retries and restarts must be idempotent.
- **Operational state:** retain independent risk decisions, order intents,
  broker confirmations, fills, reconciliation outcomes, and audit history in
  the existing journal architecture. These records must not be conflated with
  market-data observations.

Use stable source keys (provider, source instrument ID, resolution, interval)
and explicitly defined update/revision semantics. Repeated retrievals of a
provisional candle must not silently destroy earlier evidence. Avoid writing
credentials, session tokens, private account details, or unredacted sensitive
responses to the database or logs.

**Sequencing:** A2 defines persistence-compatible canonical structures,
identity, temporal semantics, and validation with no database migrations.
A3 implements PostgreSQL market-data tables, incremental ingestion, recovery,
and quota-aware reuse of stored history. Later milestones reuse the same
durable infrastructure for execution and reconciliation. A database is not a
prerequisite for the existing A1 diagnostic.

**Quota rationale:** IG's default historical-data allowance is 10,000 price
data points per week (subject to account/API policy). Routine H1 ingestion for
a small FX universe should be comparatively modest when each completed
interval is fetched once; repeated overlapping history downloads and bulk
backfills can exhaust the allowance. Prefer cached/local history and bounded
catch-up requests, with explicit accounting for re-fetches, provisional bars,
and historical-data quotas. Do not equate the historical-price allowance with
all REST or streaming operations.

## Existing MPML integration — implementation record (2026-11-10)

This section records the MPML runtime and historical-replay integration
work already completed. It is retained for provenance and future reuse;
it does not define the new MRML product objective or critical path. MRML's
primary purpose is now to provide an independent broker-connected trading
and risk platform. MPML is an optional upstream recommendation provider
that will be integrated after the core platform proof of concept.

The canonical standalone MPML `PhaseAwareStrategy("TF4", "MR42")` +
`Backtester` path has been audited and frozen in a one-fold EURUSD D1
fixture. The fixture includes hash-pinned signals, execution timeline,
trades, accounting diagnostics, metrics, and provenance. The opt-in
parity test regenerates the artifacts with the pinned MPML checkout and
verifies exact output hashes. This fixture establishes a reproducible
historical reference; it does not by itself prove that MRML's
per-decision runner is equivalent to MPML's strategy runtime.

### Repository responsibilities and interface boundary

**MPML owns research and evaluation:** walk-forward folds, historical
strategy evaluation, evaluation evidence, strategy ranking,
Recommendation generation, and research provenance. MPML also owns
behavioral-prediction consumption and H1→D1 behavioral-feature
aggregation inside its research pipeline.

**MRML owns platform operation:** broker-facing market-data ingestion,
canonical price-bar construction, independent phase interpretation,
risk controls, broker interaction, operational journaling,
reconciliation, and fail-closed behavior. Strategy recommendations
may be supplied by MPML or another provider through a replaceable
interface; MRML does not depend on MPML to operate its core platform.

MRML MUST NOT run MPML walk-forward evaluation, retrain models, rank
strategies, reconstruct evaluation evidence, or independently select a
historically best strategy. Walk-forward evaluation and Recommendation
generation remain MPML responsibilities.

Two interfaces must remain distinct:

1.  **Research-artifact interface:** MRML validates and consumes MPML
    Recommendation and manifest/provenance artifacts as versioned
    research inputs. `StrategyEvaluation` remains MPML's canonical
    internal evidence.
2.  **Strategy-runtime interface:** for the fixed v0 PhaseAware
    composition, MRML requires a pinned and explicitly supported way to
    obtain current strategy signals from MPML's canonical strategy
    logic. This interface must not invoke walk-forward evaluation,
    training, ranking, or the historical `Backtester` as part of the
    daily operating loop.

The existing `PhaseAwareStrategy` + `Backtester` fixture is a regression
oracle for the audited historical path. It must not be treated as proof
that the batch historical API can safely be called as a per-decision
runtime. If MPML does not expose a suitable causal runtime interface,
the gap must be resolved explicitly before the MRML adapter is
implemented; MRML must not silently duplicate strategy rules.

### Integration PR2 --- Establish and bind the MPML strategy-runtime interface

**Historical evidence:** historical replay parity is established for the
frozen EURUSD fixture at the pinned MPML revision. The opt-in parity
test was run in a detached worktree at MPML commit
`90d8ea733b4a7fad1ebca8df95f6554bb3ae6e3d` and passed
(`1 passed, 68 deselected`). A separate baseline run on the newer
checkout was reported byte-identical, but the pinned-revision run
remains the canonical historical regression check. This proves
historical fixture reproducibility; it does **not** prove per-decision
runtime parity.

**MRML PR2 status at 2026-11-10:** the OHLCV-only boundary is bound to
MPML's merged causal runtime (`mpml.runtime.phaseaware.latest_decision`,
MPML `ef6b1b84c7393a1bb4dbd6f92a1442115c6cbb57`). MRML supplies no phase
or other prepared field and calculates no MPML feature, indicator or
signal. Not yet wired into `DailyRunner`. Evidence, kept separate:

-   Fake-module binding tests run in CI (mapping, error handling,
    revision verification). They are not MPML parity.
-   Real-MPML tests need `MPML_ROOT` at the pinned revision and skip
    otherwise. They were run against a real git clone at
    `ef6b1b84c7393a1bb4dbd6f92a1442115c6cbb57` (HEAD verified, tracked
    tree clean, no bypass): `test_mpml_runtime_integration.py` 5 passed,
    1 xfailed (the strict fixture-prefix test); `test_mpml_binding.py`
    22 passed. Synthetic causal-prefix parity against MPML's canonical
    detector and strategy matched at 69 cutoffs (126 to 600 bars),
    covering all four phases. A fresh local rerun on 2026-11-10 used
    `/tmp/mpml/market-phase-ml`, verified at the pinned revision with a
    clean tracked tree; `MPML_ROOT=/tmp/mpml/market-phase-ml python -m
    pytest tests/test_mpml_runtime_integration.py -rs` completed with
    `5 passed, 1 xfailed` in 12.89 seconds. The xfail is the strict
    frozen-fixture full-prefix parity test, whose known phase-only
    divergence is characterized by a separate passing test. An initial
    attempt to run pytest from the MPML directory collected MPML's own
    suite and failed collection because `ta` and `matplotlib` were
    missing; that was not an MRML integration-test failure. The targeted
    MRML test command is the valid evidence.
-   Historical causal-prefix fixture: **not investigated.** No search
    for suitable historical D1 OHLCV data with sufficient prehistory was
    carried out, and no separate historical causal-prefix fixture was
    created. Causal-prefix evidence is therefore synthetic only, plus
    the frozen-fixture comparison above, which is not a valid oracle.
    This remains open work.
-   Historical replay (separate evidence): `test_replay_parity.py`
    passed (3 tests) against a separate git-verified checkout at the
    fixture generation revision
    `90d8ea733b4a7fad1ebca8df95f6554bb3ae6e3d`. Its pin is unchanged and
    it is not run against the runtime revision.
-   CI: a dedicated `mpml-runtime` job clones MPML at the runtime
    revision, verifies HEAD and clean tracked tree, and runs the real
    integration and binding tests; a skipped real-MPML test fails it.
-   Frozen EURUSD fixture prefixes (126 to 157 bars, 32 prefixes): 10
    match and 22 differ, all in `phase` only (signal direction and SL/TP
    agree). The fixture's `adx`/`atr`/`phase` were computed on a longer
    upstream history, so they cannot be reproduced from its 157 OHLCV
    bars. This is recorded as a strict `xfail`; the fixture is
    unchanged.
-   Open decision: TF4 has no fixed stop, so its non-flat signals are
    refused as unexecutable until a stop policy is agreed.

The following scaffold baseline is historical (taken before the MPML
binding above): `make test` passed (`68 passed, 1 skipped`); the skip is
canonical historical replay because `MPML_ROOT` was not set.
`pytest -m parity -q` reported `1 skipped, 68 deselected`. `mypy src`
passed. Baseline `ruff check .` reported 16 existing `E501` violations
in the replay exporter and replay parity test; `ruff format --check .`
reported those same two existing files unformatted. No application
startup command is declared; configuration requires `MRML_DATABASE_URL`,
and actual broker/database services were not exercised. Tests use
offline stubs and local SQLite only.

The exercised scaffold components are the contracts/configuration,
price-bar transformations, pure risk gates, injected daily/strategy
orchestration, and journal schema tests on temporary SQLite. OANDA
requests are mocked; no credentialed service is called. The application
has no declared CLI/startup entry point, and the daily runner requires
injected market-data, reconciliation, risk-context, journal, bundle, and
strategy implementations.

After adding the boundary, `make test` passed (`92 passed, 1 skipped`);
`tests/test_strategy_runtime.py` passed all 24 interface tests and the
fixture test module reported `2 passed, 1 skipped`.
`pytest -m parity -q` reported `1 skipped, 92 deselected`, so canonical
historical replay was not run. The new and directly affected Python
files pass Ruff lint and format checks, and `mypy src` passes.
Full-repository Ruff continues to report only the same 16 baseline
`E501` violations.

The source-dependent evidence listed here at the time of the baseline
(preparation path, required fields, 126-bar warm-up, signal semantics,
and a causal per-decision entry point independent of the `Backtester`)
is now supplied by the MPML runtime at `ef6b1b8`. Remaining limits: the
frozen fixture is not a valid OHLCV-only oracle (22 of 32 prefix
mismatches, phase only); TF4 can emit non-flat signals with
`sl_pct = 0`, which MRML refuses as `UnexecutableDecision` because no
stop-loss policy is approved; `DailyRunner` is not wired to the
MPML-backed strategy by default; PR3 H1-to-D1 parity is separate.

**Motivation:** MRML needs current signals from the same canonical
strategy logic that MPML evaluates. Source inspection identified the
canonical PhaseAware entry point and the TF4/MR42 behavior, but a batch
historical API must not be presumed to be a supported incremental
runtime API.

#### Required design

This section implements the proposed boundary in
[ADR-007](adr/ADRs.md#adr-007-causal-phaseaware-strategy-runtime-interface);
ADR-006 remains authoritative for no live state resolution or selector
serving in v0.

-   Keep strategy logic owned by MPML. MRML must not port or
    independently reimplement the phase detector, TF4, MR42, or
    PhaseAware routing rules.
-   Bind MRML to an explicitly supported, pinned MPML-owned causal
    decision interface. If no suitable interface exists, define and test
    that interface in MPML before binding `StrategyRunner`; do not route
    the daily loop through the historical `Backtester`.
-   Use the frozen v0 composition `PhaseAwareStrategy("TF4", "MR42")`,
    unless the existing configuration contract explicitly resolves
    another approved composition. The strategy ID/configuration and MPML
    revision must be recorded with each decision.
-   Start with deterministic recomputation over the available historical
    prefix. Do not assume a 252-bar window is sufficient: the rolling
    volatility median is one dependency, while indicator warm-up and
    forward-filled signal state are additional dependencies. Consider
    bounded-window or incremental-state optimization only after tests
    demonstrate exact parity.
-   Keep signal generation distinct from order execution. The historical
    Backtester consumes the previous bar's signal on the current bar;
    preserve the agreed causal timing and do not execute a
    just-generated completed-bar signal on that same bar unless the
    documented runtime contract explicitly defines an equivalent
    next-bar execution convention.
-   The decision response should include, at minimum: pair,
    decision/signal bar timestamp, canonical signal, phase, SL
    percentage, TP percentage, strategy composition, MPML revision, and
    enough provenance to reproduce the decision.
-   Runtime inputs must contain only information available at the
    decision timestamp. Exclude forward-looking research labels such as
    `next_return`, `next_direction`, and `next_direction_binary`.
    `DataLoader.prepare()` creates these labels for ML targets; the
    audited PhaseAware strategy path does not need them.
-   Preserve existing MPML semantics exactly. The inspected phase
    detector uses ADX(14), threshold 25, ATR(14), and a 252-bar rolling
    median of ATR% by default. PhaseAware routes trend phases to TF4 and
    ranging phases to MR42, with existing phase size multipliers. TF4
    uses LWMA direction and stochastic extremes, and forward-fills
    signals; its current `stoch_d`/`smooth_window` wiring must not be
    silently changed. MR42 uses Bollinger Bands plus an ADX filter and
    forward-fills entry direction; the Backtester separately handles
    SL/TP execution. Preserve implementation behavior rather than fixing
    unrelated legacy semantics during integration.
-   Reject malformed history: unordered or duplicate timestamps,
    incomplete current bars, non-finite or missing required OHLC values,
    and insufficient history must fail closed according to the existing
    MRML policy.

#### Scope

1.  Inspect the current `StrategyRunner` protocol and its callers/tests
    before editing.
2.  Confirm the supported MPML entry point, input requirements,
    dependency versions, strategy parameters, causal timing, and output
    semantics.
3.  Pin the MPML source revision and runtime dependency contract used by
    MRML.
4.  Implement the smallest adapter/interface binding needed to return
    the latest canonical decision. Keep MRML risk, execution, order
    lifecycle, and journaling behavior unchanged.
5.  Add runtime-boundary tests, including prefix parity against
    canonical MPML outputs.
6.  Retain the frozen historical EURUSD replay/hash/accounting test
    unchanged as a separate regression test.

#### Required validation

-   **Determinism:** repeated evaluation over identical input history
    yields identical decision output and provenance.
-   **Causality:** for multiple historical cutoffs, the adapter only
    sees data available at each cutoff and its latest decision matches
    the canonical MPML result computed from that prefix.
-   **Prefix parity:** compare signal, phase, SL%, TP%, signal
    timestamp, and composition metadata. Include a carried-forward
    signal, signal reset/exit, phase transition, and indicator warm-up
    case.
-   **No label leakage:** tests demonstrate that future-label columns
    are neither required nor consumed by the runtime adapter.
-   **Timing:** explicitly test the relationship between the signal bar
    and the earliest permitted execution bar; no accidental same-bar
    execution.
-   **Fail-closed behavior:** malformed, stale, duplicated, unordered,
    incomplete, or insufficient inputs result in no actionable decision
    and a clear reason.
-   **Architecture boundary:** daily operation does not invoke MPML
    walk-forward evaluation, model training, strategy ranking,
    Recommendation generation, or the historical `Backtester`.
-   **Regression:** frozen EURUSD historical replay fixture still passes
    exactly; risk, execution, and journaling tests remain unchanged and
    pass.

#### Out of scope for the completed PR2 integration

-   Rewriting TF4/MR42 or correcting unrelated legacy indicator/parameter
    semantics as part of the adapter.
-   Adding live state resolution, selector model-serving, or
    behavioral-prediction aggregation to MRML.
-   Moving risk, sizing, broker execution, order lifecycle, or journaling
    into MPML.
-   Treating this adapter as a required dependency for OANDA platform
    connectivity or execution.

#### Historical implementation prompt note

The original PR2 implementation prompt treated this section as the
source of truth for the MPML adapter. That instruction applied to PR2
only. Future platform work must follow the platform-first delivery plan
below and must not expand MPML coupling or make MPML parity a prerequisite
for broker data and execution milestones.

## Broker selection decision — IG demo (2026-11-17)

**Decision:** IG Markets demo replaces OANDA practice as the initial operational
broker for the platform-first roadmap. The platform remains broker-independent;
this is a change of adapter and deployment target, not of MRML's responsibilities
or the A → B → C → D → E → F delivery sequence.

**Reason and evidence:** API availability for the intended OANDA practice
integration is constrained by regional/account arrangements, so credentialed
OANDA connectivity was not established. This is an access limitation, not a
failure of the existing client or its offline tests. IG Markets provides a
viable demo API integration path. A preliminary IG demo `POST /session`
authentication check on 2026-11-17 returned HTTP `200` with both `CST` and
`X-SECURITY-TOKEN` response headers present.

The preliminary result was superseded by the **A1-IG read-only operational
verification on 2026-11-18**, after PR #5 was merged: the diagnostic completed
authentication, account discovery, explicit EUR/USD EPIC validation, and a
bounded 32-observation H1 bid/ask history request. This does not verify
current-price ingestion, candle finality, execution, or reconciliation. Do not
record secrets, session tokens, or account-specific identifying information in
repository files or logs.

**OANDA retention:** GitHub PR #4 (`feat: add OANDA practice connectivity
diagnostic (A1)`) was merged on 2026-11-17. The read-only
`src/mrml/data/oanda.py` client, `python -m mrml.data.oanda_probe`, offline
tests, and documentation are preserved as implemented evidence. A1-OANDA passed
its reported offline checks and GitHub CI; authenticated API connectivity
was not verified. Its operational adoption is parked, not deleted and not represented
as completed broker connectivity. A separate documented decision would be
required to resume it as an operational provider.

**Broker-specific design constraints:** IG uses API-key/session-token
credentials and instrument EPIC identifiers, rather than OANDA's account and
instrument conventions. Keep these at the IG adapter boundary. The first IG
client should be independent of `OandaClient`; do not subclass it or reuse
OANDA-specific response models. The future canonical MRML representation must
handle bid/ask price components, timestamp/availability and completion
semantics, broker instrument metadata, and provenance without assuming a
universal mid-price convention. Respect applicable IG historical-price quotas
and rate limits; prefer bounded requests and eventual incremental local
persistence rather than bulk reconstruction by default.

**Configuration and secrets:** Supply IG demo credentials through environment
variables (`MRML_IG_API_KEY`, `MRML_IG_USERNAME`, `MRML_IG_PASSWORD`, with
`MRML_IG_ENVIRONMENT=demo`). A local Git-ignored `.env` file may supply these
values at a command-line entry point. Commit only an empty `.env.example`;
never commit `.env`, credentials, CST, or X-SECURITY-TOKEN. Session credentials
are ephemeral and must be managed in memory. There is no live endpoint option
in v0. A1-IG loads local `.env` values at its CLI boundary, with exported
environment variables taking precedence.

## Delivery plan: manual demo prototype first (status reconciled 2026-12-02)

The previous strategy-integration-first sequence remains superseded. The
critical path is to establish a minimal real **IG demo trading platform**, then
connect recommendations through a replaceable provider interface. Historical
MPML compatibility and strategy benchmarking are not prerequisites.

### Existing implementation and reusable work

The repository already contains configuration/contracts, journal schema and
persistence, risk components, injected orchestration, price-bar transformations,
a tested MPML causal-runtime adapter, and merged read-only OANDA and IG demo
adapters. Preserve these. Neither the OANDA adapter nor the MPML runtime is an
operational dependency of A2/A3. Existing database scaffolding is reusable; bounded IG demo PostgreSQL
market-data ingestion and source-only readback have now been verified.
Execution-journal, observation and account-gate persistence are merged and
verified offline, but no broker write lifecycle has been exercised.

The MPML runtime binding targets
`mpml.runtime.phaseaware.latest_decision` at pinned revision
`ef6b1b84c7393a1bb4dbd6f92a1442115c6cbb57`. The real-runtime test run
recorded 5 passed and 1 expected failure; synthetic prefix tests matched
at 69 cutoffs. The frozen EURUSD fixture's known phase-only prefix
divergence remains documented. TF4 can emit non-flat decisions with
`sl_pct = 0`, which MRML currently refuses as `UnexecutableDecision`;
no stop policy has been approved. `DailyRunner` is not yet wired to this
provider by default. These facts do not block IG connectivity.

The earlier historical EURUSD H1-to-D1 comparison remains compatibility
evidence: 175,790 H1 rows, 6,609 bars from the MRML aggregation path,
6,575 processed MPML D1 rows, 6,575 matching common dates, 34
aggregation-only dates, and no processed-only dates. Neither IG nor any
future provider is required to reproduce that historical broker's bar
conventions. Investigate coverage or cutoff differences only when relevant.

### Milestone A — IG demo connectivity and market-data ingestion

**Purpose:** make IG demo account and market data available through MRML's
independent market-data boundary, with observable, verified behavior.

**A1-IG — read-only connectivity:**

The standalone `python -m mrml.data.ig_probe` diagnostic implements demo
session authentication, a sanitized account list, explicit EUR/USD EPIC
selection, and a bounded H1 bid/ask sample. The implementation was merged in
PR #5. Offline tests cover the workflow with simulated IG responses. A
credentialed, read-only run on 2026-11-18 completed all stages and returned
`Result: PASS`, with 32 H1 observations and historical allowance metadata.
A1-IG is complete within this bounded read-only scope; canonical data,
operational ingestion, and execution remain separate milestones.

**A2-IG — canonical market-data contract:**

The offline contract defines immutable FX and H1 models, an explicit IG product
mapping, a pure adapter, and sequence and eligibility diagnostics. The
provider-neutral read protocol describes bounded H1 windows. A3-S0 provides
product-specific timestamp evidence. Canonical use requires explicit mapping
and timestamp-policy approval.
See [Canonical H1 market data](MARKET_DATA.md) for the schema, policy choices,
revision keys and A3 prerequisites.

**A3-IG — incremental ingestion and diagnostics:**

- **A3-S0 complete.** The demo audit documents the empirical H1 start-label
  evidence and same-label revisions for the audited EPIC. Product-wide
  semantics, finality, and first availability remain unresolved. See the
  [audit](audit/IG_H1_TIMESTAMP_SEMANTICS.md).
- **A3-S1 implemented and verified.** The additive SQLAlchemy/Alembic schema
  stores revision-aware source observations and versioned H1 interpretations
  with transactional retries and deterministic as-of reads. Isolated
  PostgreSQL 16 tests verify migrations, exact numeric and UTC timestamp
  round trips, concurrency, and reconstruction. See the
  [storage contract](MARKET_DATA.md#postgresql-persistence).
- **A3-S2 implemented and locally verified.** Explicit demo H1 date ranges
  and local quota limits bound each invocation. The PostgreSQL attempt journal
  supports durable staging, atomic commit, restart recovery and distinct source
  revisions. The CLI exposes offline planning, status, bounded ingestion and
  staged response recovery. The tests cover provisional rechecks, incomplete
  coverage, timestamp-policy approval, and historical as-of causality.
  [Market-data ingestion](MARKET_DATA.md#bounded-ig-demo-h1-ingestion)
- **A3-S3 source-only operational verification passed.** The corrected
  credentialed request for `CS.D.EURUSD.CEE.IP`, variant `standard`, committed
  four UTC observations from 06:00 through 09:00 on 2026-11-23. The operator
  read them directly from PostgreSQL under one retrieval ID and checked
  bid/ask OHLC decimals and source timestamp fidelity. Earlier credentialed
  attempts captured shifted request bounds and reported allowance.
  [A3-S3 acceptance report](audit/IG_A3_S3_ACCEPTANCE_REPORT.md)
- **Deferred research.** Evaluate IG retail client sentiment as a separately
  collected data source, including IG market-ID mapping and comparison with
  the MSML source. This work is outside Milestone A acceptance.
  [IG retail client sentiment](MARKET_DATA.md#ig-retail-client-sentiment-deferred)

**Milestone A acceptance review:** The bounded source-only deliverable is
demonstrated. Real demo evidence covers A1 read-only connectivity, the A3-S0
source-label and revision observations, and A3-S3 bounded historical ingestion,
edge labels, allowance reporting and PostgreSQL readback. Deterministic and
isolated PostgreSQL tests cover A2 policy and continuity semantics, A3
current-label planning and quota refusals, provisional rechecks, idempotency,
restart recovery, fresh status, and demo/live separation. No order submission
was required for this review.

**Remaining evidence:** `Europe/Stockholm` is provisional for IG request
serialization. Its successful November use does not independently establish
the account's named timezone or historical DST behavior. Quotation units,
explicit canonical mapping and timestamp-policy approval, and product-specific
historical session evidence remain open. Preserve source units and unknown gap
classification pending that evidence. These limitations bound the accepted
source-only scope.

**Deliverable:** tested, PostgreSQL-backed IG demo market-data ingestion behind
MRML's provider boundary, accepted for its bounded source-only scope.
[PR #10](https://github.com/jalmqvist/market-risk-ml/pull/10) retains the source-only
acceptance evidence; its historical review status is not a current blocker.

### Milestone B — Position and order lifecycle on IG demo

**Purpose:** demonstrate the complete demo position lifecycle independently
of any strategy or recommendation provider.

**B0 — Operational journal readiness (verified 2026-11-24).** Atomic
run and config snapshot creation on PostgreSQL was verified before broker-state
retrieval and order management. [B0 audit](audit/OPERATIONAL_JOURNAL_B0.md)

**B1-S1 — Read-only IG demo broker-state contracts (passed 2026-11-24).**
The implementation and B1-S2 bounded operator verification passed. IG demo
returned three accounts with balances and verified the active account. The
position and working-order collections and the bounded activity page were
empty. Nonempty position, working-order, and activity schemas remain
unverified against IG.
[Broker-state audit and operator verification](audit/IG_B1_S1_READ_ONLY_BROKER_STATE.md)

**B1-S3 — Broker identity and reconciliation design (merged).**
Established separate dispatch, confirmation and exposure states, scoped durable
identity and fail-closed recovery. The design precedes read-only confirmation,
execution-journal storage and restart verification, and separately authorized
bounded IG demo opening and closing.
[Lifecycle design](design/IG_B1_S3_BROKER_LIFECYCLE.md)

**B1-S4 — Read-only confirmation and evidence correlation (merged; offline verified).**
Scoped confirmation and individual-position lookups and pure opening-intent
assessment passed offline verification. Credentialed verification of these
lookups and nonempty broker responses remains pending.
[Confirmation and correlation audit](audit/IG_B1_S4_CONFIRMATION_CORRELATION.md)

**B2-S1 — Durable execution journal (implemented, PostgreSQL verified).**
Adds scoped immutable intents, one durable claim and hold per account, and
append-only evidence with replay and rollback checks. Broker dispatch and
hold release remain future implementation stages.
[Execution journal audit](audit/MRML_B2_S1_EXECUTION_JOURNAL.md)

**B2-S2 — Durable broker observations and replay (implemented, offline verified).**
Persists account collections, intent-scoped broker facts and versioned
reconciliation inputs. Replay uses the original clock and evidence, and
leaves the claim hold in place. [Persisted reconciliation audit](audit/MRML_B2_S2_PERSISTED_RECONCILIATION.md)

**B2-S3 — Auditable account gates and restart recovery (merged; offline verified).**
Records claim-specific uncertainty decisions against replayed evidence and
recovers account blockers after reconnect. The one-historical-claim limit
remains in place. Broker verification and action authorization are still
required. [Account gate audit](audit/MRML_B2_S3_ACCOUNT_GATE_RECOVERY.md)


**B2-S4 — Minimum safe pre-execution boundary for the demo prototype (in progress).**
Verify the existing read-only broker diagnostics and define the smallest
execution-specific contract necessary for one operator-authorized IG demo
opening: exact account/session identity, current complete account exposure,
dealing-rule and size constraints, risk/margin checks, immutable approved
request, durable claim and explicit operator authorization. No live-capital
support.

- **B2-S4A — Successive claim history and closing preparation (implemented
  offline).** The journal can represent ordered immutable claim history.
  PostgreSQL still admits only the first preparatory opening claim. Closing
  preparation binds a separate intent to the verified affected deal and
  fresh complete exposure. [Successive claims audit](audit/MRML_B2_S4A_SUCCESSIVE_CLAIMS.md)
- **B2-S4B — Pre-execution evaluation (offline implemented; operational
  admission pending).** Exact intent, exposure, dealing rules, risk and
  authorization terms can be checked against offline fixtures. Authenticated
  broker and operator evidence and atomic successor admission remain prerequisites
  for B3. [Pre-execution admission audit](audit/MRML_B2_S4B_PRE_EXECUTION_ADMISSION.md)
- **B2-S4C1 — IG demo read-only execution evidence discovery (credentialed
  capture completed 2026-11-27).** The bounded diagnostic recorded session
  scope, exposure coverage and timing, and native dealing and margin fields.
  [IG evidence discovery audit](audit/MRML_B2_S4C1_IG_EVIDENCE_DISCOVERY.md)
- **B2-S4C2 — EUR/USD execution unit semantics (read-only review complete;
  executable mapping pending).** Native pip labels are preserved safely.
  Published standard-contract and pip economics corroborate parts of the
  capture. Exact demo size increments, API stop and quote scaling, and
  SEK initial-margin conversion remain unverified. Operational admission
  remains disabled.
  [Execution unit semantics audit](audit/MRML_B2_S4C2_EXECUTION_UNIT_SEMANTICS.md)

- **B2-S4C3A — EUR/USD contract reconciliation (offline arithmetic complete).**
  Records the demo web ticket and API evidence and checks USD pip and
  supplied-input margin algebra. A non-submitting ticket check still needs to
  verify executable quantity increments, native quote and stop units, current
  dealing status, and SEK initial-margin treatment. Cross-surface stop and
  controlled-risk differences remain unresolved.
  [Contract reconciliation audit](audit/MRML_B2_S4C3A_CONTRACT_RECONCILIATION.md)

- **B2-S4D1 — Exact-action operator authorization (design implemented through D2B2 and E1).**
  Defines the independently authenticated protected issuer and separate
  OPEN/CLOSE approval records. D2B2 implements issuance and E1 provides
  a non-dispatchable consumption/reservation ledger. Full operational
  admission and broker dispatch remain pending.
  [Operator authorization design](audit/MRML_B2_S4D1_OPERATOR_AUTHORIZATION_DESIGN.md)

**B2-S4C3B — EUR/USD Mini web/API verification (read-only and ticket preview).**
The operator-selected first execution candidate is **EUR/USD Mini**
`CS.D.EURUSD.CEEM.IP`, distinct from the earlier standard-CFD
`CS.D.EURUSD.CEE.IP`. The authenticated read-only Mini API capture
confirms 10,000 EUR contract size, USD 1/pip/contract, compatible margin
bands and `TRADEABLE` status at capture. A non-submitting 0.10-contract
BUY ticket shows 100-point ordinary stop/limit, indicative USD 10
loss/gain, and USD 36.31 / SEK 372.68 margin. These observations do
not prove API order-size increments, native stop serialization, funds or
operational approval. Keep the standard-CFD C3A arithmetic unchanged.
[Mini product and ticket audit](audit/MRML_B2_S4C3B_EURUSD_MINI_TICKET_EVIDENCE.md)

**B2-S4C3C — EUR/USD Mini execution contract (offline implemented; broker acceptance unresolved).**
The [Mini product profile and Decimal helpers](../src/mrml/data/ig_eurusd_mini.py)
reproduce 1,000 EUR exposure, USD 0.10 per conventional pip and USD 10
indicative gross loss for 0.10 contracts and 100 conventional pips. The
[offline request assessment](../src/mrml/data/ig_eurusd_mini_assessment.py)
(PR #36) validates exact positive Decimal terms and the documented general
REST v2 12-decimal size limit, preserves native bid/offer evidence and local
receipt age (PR #35), and reports unresolved conversions rather than producing
an executable order request. USD margin algebra and sourced-rate SEK conversion
are **arithmetic only**. Broker size increment/accepted precision, native quote
scale and broker update age, stop distance/level mapping, current executable
dealing, account-specific SEK margin/funds and operational admission remain
unverified. `normalize_open()` still refuses.
[Mini evidence matrix](audit/MRML_B2_S4C3B_EURUSD_MINI_TICKET_EVIDENCE.md#c3c-offline-request-assessment).

**Prototype v0.1 pre-release gate (manual IG demo lifecycle).** The first
working pre-release requires: (1) reviewed native EUR/USD Mini trade size and
protective-stop/quote semantics, verified available margin in SEK and fresh
account-wide exposure; (2) independently authenticated, single-use exact OPEN
approval and atomic durable admission; (3) one-shot demo-only broker write
with independent confirmation and readback; (4) separately approved full CLOSE
of the confirmed position, admitted safely despite the immutable opening
history; and (5) reconciliation and fail-closed restart/unknown-outcome
behavior with a small terminal operator workflow. **A successful opening alone
is an integration checkpoint, not a working pre-release.** No MPML or MSML
provider, automatic strategy, broad portfolio optimization, GUI or live account
is required. Preserve a minimal per-order size, stop, funds/margin and
duplicate-exposure gate even though comprehensive risk management is deferred.
[Readiness inventory and acceptance sequence](audit/MRML_IG_DEMO_PRERELEASE_READINESS_20261128.md).

**B2-S4D2A — Local operator authentication feasibility (implemented further in D2B1/D2B2).**
The maintainer verified the required local interactive session and sudo/PAM
availability. Later D2B1/D2B2 checks established distinct protected runtime
and issuer identities and fresh password prompting on tested commands.
Broader alternate-session, ACL and socket routes remain unverified.
[Local authentication feasibility audit](audit/MRML_B2_S4D2A_LOCAL_AUTH_FEASIBILITY.md).

**B2-S4D2A-DB — Restricted PostgreSQL roles (workstation cutover verified by maintainer).**
PostgreSQL 16 uses the existing volume and loopback host binding.
The platform database `mrml` was subsequently upgraded through
`0009_exact_action_approvals`; dedicated issuer login was explicitly
activated with restricted permissions, while runtime remains unable to issue
approvals or reserve dispatch. E1 migration `0010_execution_reservations`
is merged and disposable-PostgreSQL tested, **not yet confirmed deployed**
to `mrml`. The historical `mrml_a3_s3` remains at
`0004_ig_gap_revisit` and must not be modified.
[PostgreSQL privilege runbook](audit/MRML_B2_S4D2A_POSTGRES_ROLES.md).

**B2-S4D2B1 — Protected local runtime (reported acceptance checks passed).**
The maintainer verified dedicated identities, protected installation, Mini
database status, tested filesystem and Docker denials, fresh issuer-check
prompts and interactive refusal cases. ACLs, alternate sockets and broader
session-boundary properties remain unverified.
[Local runtime deployment and verification](audit/MRML_B2_S4D2B1_LOCAL_RUNTIME_ISOLATION.md).

**B2-S4D2B2 — Authenticated exact-action issuance (deployed and verified).**
The fixed protected issuer confirms one canonical committed Mini intent and
writes an immutable short-lived approval through a dedicated PostgreSQL
interface. The maintainer reported successful local deployment of revision
`0009`, issuer authentication, protected configuration and the fixed sudo
command, including password prompting and invalid/noninteractive/redirected
refusals. On December 1 the maintainer verified positive protected issuance
and exact database binding for one OPEN diagnostic without a protective
stop. The test produced zero claims and zero reservations.
[Exact-action approval audit](audit/MRML_B2_S4D2B2_EXACT_ACTION_APPROVAL.md).

**B2-S4E1 — Atomic approval consumption and reservation foundation (merged PR #37; disposable PostgreSQL verified).**
Migration `0010_execution_reservations` records a single exact-action
consumption/reservation in an immutable row, using an account lock, checked
gate revision and database clock. PostgreSQL uniqueness and read-only
uncertain-commit recovery were tested with concurrency and role denials. The
ledger is owner-only and disconnected from dispatch; gate *revision* agreement
does **not** establish an unrestricted gate. Existing E1 reservations have no
trusted broker-evidence identities and must never be retroactively promoted
to dispatch authority. On December 1 the maintainer verified platform
deployment, service-role denials, an empty reservation table and an
isolated PostgreSQL 16 backup restore.
[Reservation and admission audit](audit/MRML_B2_S4B_PRE_EXECUTION_ADMISSION.md#b2-s4e1-reservation-foundation).

**B2-S4E2A — Authenticated broker evidence acquisition (implemented).**
The read-only IG demo client verifies the configured account and Mini market,
collects bounded account-wide exposure, and preserves native rules and temporal
provenance in memory. Executable size, quote, stop and SEK margin evidence
remain unresolved. [E2A acquisition audit](audit/MRML_B2_S4E2A_IG_DEMO_EVIDENCE.md).

**B2-S4E2B — Trusted operational evaluation (implemented).** Acquire a
fresh authenticated demo capture for a committed Mini intent. Under the
account lock, recover the gate, compare account-wide exposure and verify
the original exact-action approval and its unused status. Results are
`REFUSED` or `INCOMPLETE` and carry no authority.
[Operational evaluation audit](audit/MRML_B2_S4B_PRE_EXECUTION_ADMISSION.md#b2-s4e2b-trusted-operational-evaluation).

**Atomic admission contract.** The versioned design binds trusted evidence,
one original unused approval and one operational claim. Historical
reservations and preparatory claims remain outside the operational lifecycle.
The increments below establish the parked database foundation and verify
atomic writes and recovery in fixtures. The isolated production service,
restricted PostgreSQL interface and dispatch attempt marker remain ahead.
[Atomic admission contract](architecture/MRML_ATOMIC_ADMISSION_CONTRACT.md).
[Mini verification matrix](audit/MRML_B2_S4C3C_MINI_EXECUTION_VERIFICATION.md).

**B2-S4E2C-1 — Non-dispatchable foundation.** PostgreSQL revision 0011
adds private immutable acquisition storage, staged roles and an unconditional
decision insertion barrier. The clean `ryzzie` installation passed 0011
acceptance on PostgreSQL 16 and Python 3.13.13 at `7a1f24a`. The maintainer
also accepted the historical `komplett` platform upgrade from 0010 to 0011
after private backup and network-isolated restore and migration rehearsals.
[Migration and provisioning audit](audit/MRML_E2C1_ATOMIC_ADMISSION_FOUNDATION.md).

**B2-S4E2C-2A — Protected acquisition provenance.** Revision 0012 adds
a separate immutable attestation written with a new acquisition through the
isolated service API. PostgreSQL binds the protected service login, scope and
evidence digests. The IG client discards its local session on collection
completion. The maintainer accepted `ryzzie` and the established `komplett`
platform upgrade from 0011 to 0012. Both admission roles remain staged.
`komplett` retained its diagnostic approval and execution and gate history.
Its separate historical `mrml_a3_s3` database remains at `0004_ig_gap_revisit`.
[Protected acquisition audit](audit/MRML_E2C2A_PROTECTED_ACQUISITION.md).

**B2-S4E2C-2B.1 — Relational integrity and serialization.** Revision 0013
enforces the shared PostgreSQL account lock on gate-relevant writes and binds
parked decisions to exact approval bounds, attestation, reservation and
reciprocal operational claim provenance. The decision insertion barrier and
first-OPEN claim guard remain in force.
[Account integrity audit](audit/MRML_E2C2B1_ACCOUNT_INTEGRITY.md).

The maintainer accepted 0013 on `komplett` after private backup, TOC
verification and a network-isolated restore and migration rehearsal. Execution
and gate history and the original diagnostic approval were preserved. Both
admission roles remained staged. The notebook `ryzzie` remains at 0012 and
`mrml_a3_s3` remains at `0004_ig_gap_revisit`.

**B2-S4E2C-2B.2 — Parked atomic admission foundation.** Revision 0014 binds
new protected approvals to a scoped stable operator principal and adds a typed
decision evidence manifest. Disposable PostgreSQL tests verified the atomic
initial OPEN write and exact recovery. PR #46 passed independent re-review
and GitHub CI after adding a final precommit freshness check, retaining the
persistent hold on exact readback and explicitly limiting synthetic
eligibility substitutions. The maintainer verified 0014 on `komplett` after
a private backup and isolated restore rehearsal. The notebook's deferred
0013/0014 upgrades are outside the E2C-2C critical path. Production has no
protected admission or recovery endpoint.
[Atomic transaction audit](audit/MRML_E2C2B2_ATOMIC_TRANSACTION.md).

**B2-S4E2C-2C — Operational readiness (next).** Verify Mini quantity and
REST size acceptance, increments and precision, quote scaling and tick and
timestamp semantics, stop conversion and rounding, exact execution parameter
serialization, SEK margin and available funds, and independent risk
calculations. Establish the production protected admission boundary, scoped
exact recovery and persistent hold clearance, and protected reconciliation
with accepted-and-attributed predecessor evidence. Verify session continuity,
the conservative dispatch deadline and broker-state race bounds. Review
final privileges and accept the protected service deployment before its
operational use. B3 and B4 require separate authorization.

**E2C-2C.2A — Native broker evidence.** Bounded, separately timed market,
inventory and history observations are available through the read-only IG
client. [Implementation audit](audit/MRML_E2C_2C2A_NATIVE_BROKER_EVIDENCE.md).

**E2C-2C.2B — Mini execution profile and diagnostic risk.** The offline
assessment evaluates the restricted 0.10-contract Mini market OPEN against
explicit evidence, clock, margin, risk and funds assumptions. Operational
eligibility remains deferred.
[Implementation audit](audit/MRML_E2C_2C2B_RESTRICTED_EXECUTION_RISK.md).

**E2C-2C.3A — Protected native evidence contract.** Capture v2/v4 market,
currency and independent account inventories under protected provenance.
Persist the exact committed intent, diagnostic policy, reproducible assessment
and original timing under revision 0015. [Implementation audit](audit/MRML_E2C_2C3A_PROTECTED_NATIVE_EVIDENCE.md).

The maintainer accepted deployment of 0015 on `komplett/mrml` on
December 6, 2026 after a private backup, isolated restore and rehearsal,
and workstation verification. Protected native acquisition still requires
authenticated service acceptance. [0015 deployment checkpoint](audit/MRML_E2C_2C3A_PROTECTED_NATIVE_EVIDENCE.md#maintainer-deployment-acceptance--2026-12-06).

**E2C-2C.3B.1 — Exact-action approval and approved-policy provenance.**
Bind a restricted version-2 approval to the existing scoped operator
principal and exact immutable policy independently approved by the database
administrator. Revision 0016 establishes the mechanism with empty policy
tables. [Implementation audit](audit/MRML_E2C_2C3B1_APPROVAL_POLICY_PROVENANCE.md).

The maintainer accepted revision 0016 on December 6, 2026. Policy and
operational authority tables were empty after deployment.
[0016 acceptance](audit/MRML_E2C_2C3B1_APPROVAL_POLICY_PROVENANCE.md#maintainer-deployment-acceptance--2026-12-06)

**E2C-2C.3B.2 — Protected atomic admission integration.** Revision 0017
integrates the original intent, approval, applicable policy, scoped
principal and live protected capture inside one parked transaction.
The synthetic write set exercises atomicity and exact readback in disposable
PostgreSQL. Production admission remains disabled.
[Implementation audit](audit/MRML_E2C_2C3B2_PROTECTED_ATOMIC_ADMISSION.md)

The maintainer accepted revision 0017 on December 6, 2026. Staged service
roles and the empty authority ledgers were verified.
[0017 deployment checkpoint](audit/MRML_E2C_2C3B2_PROTECTED_ATOMIC_ADMISSION.md#maintainer-deployment-acceptance--2026-12-06)

**E2C-2C.3C.1 — Protected transaction authority.** Revision 0018 adds
dedicated-service locked eligibility, the guarded atomic write and scoped
exact readback. The maintainer accepted local deployment on December 7, 2026.
Admission roles remain staged, and production authority remains disabled.
[0018 deployment acceptance](audit/MRML_E2C_2C3C1_PROTECTED_TRANSACTION_AUTHORITY.md#maintainer-deployment-acceptance-2026-12-07)

**E2C-2C.3C.2 — Protected recovery.** Revision 0019 implements durable
account-wide holds, restart recovery and administrative clearance for verified
aborts. Committed admission holds remain for 2C.4. The maintainer accepted
deployment on December 7, 2026. [0019 deployment acceptance](audit/MRML_E2C_2C3C2_PROTECTED_RECOVERY.md#maintainer-deployment-acceptance-2026-12-07)

**E2C-2C.3C.3A — Protected service deployment architecture.** Implements the
diagnostic Unix socket service, local installation and privilege procedure,
and offline acceptance tooling. [Protected service audit](audit/MRML_E2C_2C3C3A_PROTECTED_SERVICE_DEPLOYMENT.md)

**E2C-2C.3C.3B — Local deployment and offline acceptance (accepted 2026-12-07).**
The maintainer verified protected installation, filesystem boundaries,
restricted PostgreSQL activation and authentication, actual kernel peer
refusal and two offline socket activation cycles with a distinct restart
instance. Both units are stopped; history and operational barriers remain
intact. [Deployment acceptance](audit/MRML_E2C_2C3C3B_DEPLOYMENT_ACCEPTANCE.md)

**E2C-2C.3C.3C — Authenticated read-only acceptance (accepted on komplett).**
PR #58 documented accepted 3C.3B deployment. PR #59 upgrade and actual
journal observability are accepted. Following a username-only correction,
one authenticated native capture was acknowledged and independently verified.
[3C.3C checkpoint](audit/MRML_E2C_2C3C3C_AUTHENTICATED_ACQUISITION_ACCEPTANCE.md)

| Stage | Status |
| --- | --- |
| L1A diagnostic health | Accepted |
| L1B restricted diagnostic intent | Accepted |
| L1C.1 first authenticated acquisition | Refused, cause unknown |
| L1D.1 independent clean state and evidence readback | Verified, evidence absent |
| L1C.2A–F protected observability upgrade and acceptance | Accepted |
| L1C.3 second acquisition | Authentication refusal localized |
| L1D.2 independent readback | Verified, evidence absent |
| L1C.4A–C credential diagnosis and correction | Accepted |
| L1C.5 third acquisition | Accepted |
| L1D.3 committed evidence verification | Accepted, one native record |
| L2A local and PostgreSQL clock investigation | Accepted, local agreement only |
| L2B broker timestamp and freshness investigation | Accepted, observational only |
| L2C empirical findings and assessment | Accepted (PR #60); rc1 design baseline approved, exact empirical policy review pending |

Production clock quality remains unset and all seven empirical blockers
remain active. The rc1 design separates empirical demo authority and local
monotonic observation freshness from normal operational source freshness.
The exact empirical policy, residual uncertainty and blocker dispositions
require separate review before enablement; receipt timing never satisfies
the stronger clock contract. No broker mutation or new acquisition is
authorized. Both units remain stopped.

**E2C-2C.4 — Protected reconciliation (implemented offline).** Revision
`0020_open_reconciliation` binds synthetic attempt identity, broker response and
independent account-wide readback to a replayed successor OPEN resolution.
The protected full CLOSE check requires the exact current position and its
separate unconsumed approval. This strengthens R6–R8 and supplies the
predecessor for R9. Production attempt provenance, atomic CLOSE consumption,
the reviewed CLOSE policy and final-flat verification remain separate gates.
Maintainer deployment and operational acceptance are pending.
[Implementation audit](audit/MRML_E2C_2C4_PROTECTED_RECONCILIATION.md)

**PR #65 empirical OPEN reconciliation (in progress; not accepted).** The
current draft adds reservation-bound readback, bounded composite inventory
timing and post-execution attribution checks under a proposed revision 0028.
PostgreSQL validation is not yet available. Protected empirical successor-gate
replay, supported recovery-hold resolution, final reconciliation commit
uncertainty handling, and structural CLOSE eligibility remain incomplete;
this is not evidence that an OPEN lifecycle is ready for independent review.

**E2C-2C.5 — Minimal IG adapter, session continuity and dispatch (offline).**
Revision `0021_dispatch_attempt` adds private wire-bound attempt fences and
pre-send markers. The original-worker OPEN rehearsal exercises one mocked
invocation with both operational decision barriers active. The CLOSE
serializer remains a candidate pending atomic CLOSE authority. Production
session continuity, approved wire and empirical policy, protected actual
submission and reconciliation remain integration gates.
[Implementation audit](audit/MRML_E2C_2C5_ONE_SHOT_DISPATCH.md)

**PR #64 — Bounded empirical policy (implemented offline).** The reviewed
0.1.0 policy has immutable catalog provenance in revision 0022, exact
candidate wire transformations, separate observation timing, and OPEN
and full CLOSE applicability. Connected OPEN and atomic CLOSE integration
remain subsequent checkpoints. Maintainer deployment remains at 0019.
[Implementation audit](audit/MRML_RC1_EMPIRICAL_DEMO_POLICY.md)

**Empirical admission integration (planned).** Reuse protected authority to
implement the distinct reviewed demo contract, complete the synthetic
OPEN/CLOSE lifecycle on disposable PostgreSQL and review exact policy and
operator runbook (R1–R10) before B3. No ordinary operational bypass.

A dedicated continuously available PostgreSQL server is planned as
post-pre-release infrastructure work.

**B3 — First controlled IG demo opening (planned; not authorized).**
After the preceding rc1 integration and acceptance gates pass, separately authorize one bounded,
small demo opening via an explicit terminal command. Commit the intent and
claim before the single broker mutation, record acknowledgement/confirmation
separately, perform fresh independent readback, reconcile the exact affected
position and emit a sanitized audit report. On timeout, unknown reference,
account mismatch or conflicting evidence: stop, preserve the hold and do not
retry the write. A test plan and operator approval precede any credentialed
mutation. B3 does not require MPML or a strategy.

**B4 — Controlled demo closing and lifecycle completion (planned).**
Implement a separately authorized close of the known demo position, exact
deal-ID/quantity verification, independent fresh readback, residual-exposure
assessment, journal reconciliation and restart/uncertain-outcome drills.
Closing must not be blocked merely by the opening's permanent historical
claim: review a safe multi-action gate/claim path *before* B3 if the same
account must perform the close. No automatic replay, blind close or general
working-order/partial-close machinery is implied.

**Operational checkpoint:** B1/B2 offline tests are prerequisites, not
evidence of a successfully executed broker lifecycle. No first demo
opening or closing has been completed. Keep B3 and B4 independently
observable and independently authorized.

Scope:

- Retrieve account positions, working orders, activity/deal history and
  available broker identifiers through IG's documented read APIs.
- Submit a deliberately small, explicitly authorized **demo** test order;
  do not enable autonomous order submission at this stage.
- Confirm acceptance/rejection, fills, deal confirmation and resulting
  broker exposure using fresh reads; distinguish requests from confirmed fills.
- Close the exact attributed residual position in full; position or stop
  amendments and partial closes are outside rc1.
- Reconcile IG deal references/identifiers with MRML's internal journal and
  establish duplicate-submission protection under ambiguous responses.
- Test rejections, timeouts, partial/uncertain outcomes, retries, restarts,
  and broker-state reconciliation; no blind retry of ambiguous writes.
- Use the existing PostgreSQL operational journal for durable requests,
  responses, fills and reconciliation outcomes, without storing credentials,
  session tokens, or unredacted sensitive account data.

Acceptance evidence:

- An authorized IG demo test opens and closes a small position and verifies
  the outcome through an independent fresh broker read.
- Duplicate and ambiguous requests cannot silently create extra exposure.
- Restart/reconciliation tests detect journal/broker mismatches.
- Demo endpoints and account checks are enforced; live trading is unavailable.

**Deliverable:** a minimal, auditable IG demo order and position lifecycle.

### Milestone C — Independent risk and operational safeguards

**Purpose:** ensure MRML controls execution eligibility regardless of the
provider of a trading instruction. A minimal, specifically reviewed subset
of these checks is a B2-S4 prerequisite for B3; this milestone completes
broader safeguards without delaying the bounded proof of concept.

Scope:

- Establish conservative sizing with IG-specific units and contract semantics
  translated at the broker boundary.
- Enforce configured exposure and portfolio limits, daily loss limits,
  and a kill switch.
- Validate margin/available funds, minimum deal size, precision, dealing
  rules and broker constraints before submission where supported.
- Require protective levels or an explicitly approved alternative policy;
  do not invent a stop policy to make TF4 executable.
- Reject stale data, invalid instruments, malformed recommendations,
  duplicate intents, and unsafe account or session state.
- Journal every refusal with its reason; fail closed on uncertainty.
- Treat broker state as authoritative for actual positions and fills and
  reconcile it against MRML's journal.

Acceptance evidence:

- Unit/integration tests cover risk limits, size, kill switch and refusals.
- Reconciliation detects missing, duplicated and mismatched state.
- Failures default to no new exposure.

**Deliverable:** an IG demo-connected platform with independent risk
controls and recoverable operational state.

### Milestone D — Minimal end-to-end platform proof of concept

This is the first milestone at which MRML should be considered a working
trading platform, even though it is not yet strategy-driven.

Provide a small documented terminal workflow that:

- connects to IG demo and validates market/account data;
- accepts a deliberately explicit test instruction;
- applies MRML risk and eligibility checks;
- opens, monitors, and closes a demo position;
- reconciles broker state against the journal; and
- emits a concise report with timestamps, EPIC/instrument, deal identifiers,
  fills/costs where available, risk decisions and final position state.

It must not depend on MPML, MSML, a research bundle or a GUI. The manual test
trigger is scaffolding, not an approved production strategy.

**Acceptance evidence:** a repeatable IG demo lifecycle test including restart
and reconciliation, with no live endpoint or capital access.

**Deliverable:** a minimal IG demo trading platform.

### Milestone E — Generic recommendation interface and initial MPML provider

Only after Milestone D is operational, introduce recommendations.

Scope:

- Define provider-neutral `RecommendationProvider` objects carrying
  instrument, direction/intent, decision time, earliest eligibility,
  provenance/version, expiry/freshness and protective/sizing constraints.
- Keep recommendations separate from orders or broker instructions.
- Implement MPML as the first provider using the existing supported
  causal PhaseAware runtime where appropriate.
- MRML builds its own IG-derived price history and market-phase context.
  MPML's existing TF4/MR42 conventions may be a provisional starting point,
  not a permanent or uniquely correct partition of trend-volatility space.
- Record and later evaluate IG-versus-historical-broker price differences
  rather than forcing artificial MPML price parity.
- Keep MRML risk authoritative: any recommendation may be rejected or ignored.
- Preserve causal timing, phase-definition/version, instrument mapping,
  source/granularity and MPML revision in the audit trail.

Acceptance evidence:

- Provider contract tests are independent of MPML internals.
- MPML mapping/provenance/timing and invalid/stale-output refusals are tested.
- Risk and execution tests run independently of recommendation providers.
- Accepted, rejected and ignored recommendations have journal reasons.

**Deliverable:** MPML-backed recommendations behind a replaceable interface.

### Milestone F — Integrated demo forward test and research refinement

Scope:

- Run IG market data → MRML market-phase interpretation → MPML
  recommendation → MRML risk → IG demo execution.
- Maintain complete decision, order, fill, position and reconciliation logs.
- Benchmark outcomes against simple baselines and alternative phase
  definitions in separately controlled research and evaluation work.
- Evaluate differences between IG price data and historical MPML broker data;
  document, rather than force, parity.
- Incorporate MSML evidence without moving training/research into MRML.
- Add scheduling and concise operational reporting only once the manual
  lifecycle is reliable.

**Deliverable:** a stable IG demo forward test with MPML as the initial
recommendation provider. This is not authorization for live-capital trading.

### Critical path and explicit non-goals

The historical milestone mapping for the **first pre-release** is **bounded A foundation → B2-S4 → B3 → B4 → minimal D terminal verification**. The controlling delivery sequence is W1–W5 at the top of this roadmap. The execution-specific subset of C (correct size, stop, funds/margin, account scope, fresh exposure, single-use approval and duplicate protection) is mandatory before B3, while comprehensive C follows the manual platform prototype. The broader platform/research evolution remains A → B → C → D → E → F, but its exhaustive C program is **not** a gate for the first manual demo lifecycle. Broker operations and reconciliation precede strategy integration. MPML historical parity, full strategy benchmarking and new
MSML phase research are not prerequisites for the platform PoC.

Outside initial scope:

- live-capital trading and live IG endpoints;
- feature-rich GUIs or retail-terminal imitation;
- selector serving or behavioural-state resolution;
- behavioural aggregation, model training, walk-forward evaluation or
  strategy ranking inside MRML;
- bulk IG historical backfills that risk consuming broker quotas;
- specialized time-series databases, external message brokers, or distributed
  storage infrastructure before the ordinary PostgreSQL implementation is
  demonstrated;
- premature optimization, deployment and scheduling before manual proof.

Historical replay, synthetic prefix tests, real MPML runtime tests and the
historical H1-to-D1 comparison remain distinct compatibility evidence. None
substitutes for IG demo platform acceptance tests.

### Parked compatibility work — historical MPML data conventions

The former H1-to-D1 parity milestone remains optional compatibility research,
not a platform gate. Revisit only when explaining recommendation differences
or supporting a controlled historical benchmark, using the relevant source's
actual trading calendar, intervals, timestamps, availability and missing-data
policy. The existing MRML 24-hour D1 assembly and calendar-consecutive
`DailyRunner` checks were built for a constrained compatibility workflow; they
are not evidence that MPML requires weekend bars or that IG must provide one
bar for every calendar hour. Audit actual MPML D1 and source-broker conventions
before changing either interface. Do not force IG-derived MRML canonical bars
to reproduce another broker's historical conventions solely for nominal parity.

## Original foundation schedule (historical; superseded)

**Archive note (2026-11-17):** OANDA references below are retained verbatim
as historical planning records. They are not current implementation targets.

The dated Week 0 / Phase 1--4 schedule below is retained only as a
record of the original foundation plan. Its ordering and dependencies
are superseded by the platform-first delivery plan above. In particular,
MPML-identical bar boundaries and strategy integration are no longer
prerequisites for OANDA connectivity or the platform proof of concept.

## Week 0 (Thu Oct 8 - Fri Oct 9): unblock, don't build

-   Launch MPML runs on the server (A1 first, then A3/A2).
-   Decide initial candidate compositions for v0 bundle consumption.
-   Collect real artifact schema printouts for contracts hardening.
-   Create the MRML repo and enable branch protection on `main`.

## Phase 1: Foundations (Weeks 1-2)

PR1 (Wk1) Scaffold, config, CI, docker-compose Postgres, contracts +
bundle loader against synthetic fixtures. PR2 (Wk1-2) Journal:
SQLAlchemy models, Alembic migrations, repositories, idempotency keys.
**Implemented in current baseline; real-Postgres CI coverage should be
confirmed separately if not already enabled.** PR3 (Wk2) Bundle loader
v2 against real MPML artifacts; harden semantics and staleness/evidence
checks.

## Phase 2: Data, parity, and risk (Weeks 3-4)

PR4 (Wk3) OANDA practice client (historical and current data, retries,
timeouts) + MRML-owned canonical price-bar normalisation. PR5 (Wk3-4) RiskController: flat sizing, currency exposure
caps, kill switch, daily loss limit; property-style tests. PR6 (Wk4)
Keep strategy integration deferred until the OANDA practice platform
and position lifecycle are proven. No state resolver in v0.

## Phase 3: Execution and burn-in (Weeks 5-6)

PR7 (Wk5) Order manager (deterministic client_order_id), reconciler,
fail-closed behavior, dry-run mode. PR8 (Wk5-6) Daily runner, locking,
run summary, alerting. PR9 (Wk6) Deployment: server setup, scheduler
(cron/systemd), backups, runbook. Start Stage A on OANDA demo.

## Phase 4: Monitoring and operating cadence (Weeks 7-8)

PR10 (Wk7) Monitoring/reporting: slippage vs assumed costs, daily parity
checks, per-pair outcome report. PR11 (Wk8) Operational hardening:
reconciliation diagnostics, alert quality, runbook drills, restore-test
cadence.

## Later (after the platform proof of concept)

-   Alternative-composition bundles (config changes only where
    possible).
-   Sentiment ingest and shadow state logging for research.
-   Model-serving decision for selector path (out of v0).
-   Parallel MPML provenance improvements (dataset_version, data
    start/end, fingerprint).

## Superseded plan note

The previous roadmap structure (including state-resolver-first
sequencing in older Phase 2-5 text) was superseded by the 2026-10-08
architecture/ADR updates and consolidated here into a single canonical
plan.
