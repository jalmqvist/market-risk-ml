# MRML B2-S4B pre-execution admission

B2-S4B implements an offline evaluator for a bounded IG demo opening and
a separately proposed full close. Operational admission remains disabled.
There is no broker mutation transport and no route from an evaluation
result to a dispatch claim.

## Evidence and authority

`AdmissionJournal.evaluate_offline` compares an exact proposed request with
a committed intent and its canonical fingerprint. Its versioned result binds
the request, scope, intent, supplied evidence, recovered gate revision and
ordered claim history, evaluation time and evidence expiry. It returns
`REFUSED` for contradictions or a blocked account and `INCOMPLETE` when
verification is missing. `ADMISSIBLE` is reserved for a future trusted
implementation. Even a complete, internally consistent fixture reports
that broker and operator verification are unavailable. The result is
read-only and reproducible from the same fixtures and committed inputs.

The offline session fixture identifies one enabled account, its currency, a
session generation, a verification time and expiry. Exposure, rules and risk
fixtures refer to that generation. Exposure must use the currently selected
complete account-wide positions and working orders. Their collection windows
must start during the fixture session, fit inside the 30-second freshness
window, and span at most 10 seconds from the earliest collection start to the
latest observation. Separate broker reads can give different views within
that interval. A current conflicting observation, an operational restriction
or unresolved claim keeps the action blocked.

B2-S2 accepts supplied broker observations. Their scope, digests and replay
results support consistency checks. Trusted broker provenance requires a
controlled acquisition path that binds authenticated IG demo account reads
and their completeness to the active session, invalidates them on expiry,
account switching or reauthentication, and persists only sanitized evidence.
The existing read-only IG adapter has in-memory credentials and account reads
but does not provide this durable binding.

Offline authorization binds an operator label and unique reference to the
account, intent fingerprint, exact request, issuance and expiry. The evaluator
also detects a scoped authorization reference already associated with a
historical claim. This is an offline check of supplied approval terms.
Authenticated operator interaction and transactional one-time consumption
are still required for dispatch. The evaluator accepts no credential,
session token, or caller-selected admission outcome.

## Dealing and risk evaluation

The narrow fixture contract supports market orders, contract quantities,
explicit instrument currency and contract value per absolute quote-level
movement, known minimum size and increment, and exact Decimal precision.
Opening requires a supplied protective stop within the explicit bounds.
Unsupported guaranteed stops and take-profit options are refused. A trusted
IG adapter must validate the conversion from native instrument units,
order and stop rules, and executable quote semantics. Historical market-data
prices supply no dealing quote.

Opening requires flat account-wide exposure and an empty claim history.
The offline checks enforce the supplied maximum quantity and notional,
position limit, daily-loss and drawdown bounds and account-currency stop risk.
The estimate uses exact quantity, stop distance, contract value and explicit
currency conversion. Margin and available funds are supplied account-currency
evidence tied to the exact intent and session. Their origin and calculation
still need independent verification. MRML's general-purpose risk controller
continues to serve its existing callers.

Closing reuses the B2-S4A full-close checks within the account lock. It
requires one resolved opening, exact affected deal ID and opposite direction,
unchanged residual quantity, complete current exposure and a separate
authorization reference. Position reduction has no opening risk budget.
Partial closes, another opening, and multi-position or live accounts remain
outside the supported lifecycle.

## PostgreSQL and readiness

No migration is needed. Version `0008_successive_claims` remains the schema
head. The evaluator reads an account and replays its committed gate under
the account row lock. It writes no claim, evidence, evaluation or approval
records. The existing legacy first-opening claim remains a preparatory
journal mechanism. Both the legacy repository gate and the PostgreSQL
trigger continue to refuse successors. Historical claims, ordering,
scoped links and evidence remain immutable.

A future operational path requires an authenticated acquisition and
authorization boundary, reviewed IG constraints and risk/margin evidence,
production execution configuration, and serialized revalidation against
concurrent restrictions and conflicting evidence. That transaction must
consume exact operator approval once and commit the claim, dispatch evidence
and verification linkage atomically. Only a separate future broker
integration can make a single mutation after that commit. No automated
retry or claim replacement is permitted. B3 is awaiting those capabilities.

## B2-S4E1 reservation foundation

Migration `0010_execution_reservations` adds an immutable, PostgreSQL
owner-only ledger for exact-action approval consumption. One row records
both consumption and its reservation. The authorization UUID is unique.
The account scope and gate revision are also unique as a pair, so
competing records for one account revision cannot both succeed. The
lock is the same account row used by the gate journal. The insert
requires PostgreSQL READ COMMITTED, checks the latest gate revision
under that lock and stamps the decision using `clock_timestamp()`.
The decision must fall within the original approval interval.
Restrict or reconcile operations still use the existing gate rules.
An account revision is a concurrency check and confers no admission.

The immutable approval supplies the intent UUID, account, canonical
request, fingerprint, operation and operator recorded at issuance.
The transaction verifies those bindings against the committed Mini
intent. OPEN and CLOSE use different authorizations. The protected
issuer retains its existing exact-deal, opposite-side and full-residual
quantity checks for CLOSE. The reservation ledger does not replace
historical preparatory claims or affect claim history.

| Stage | Durable meaning |
| --- | --- |
| Approval issued | D2B2 records the operator's confirmation on one exact intent with a fixed expiry. |
| Approval consumed | A committed reservation row exhausts the referenced approval's single use in this ledger. The approval row remains immutable. |
| Reservation recorded | The same row binds the account and gate revision to the approval and database decision time. The trusted broker-evidence set is empty in E1. |
| Operational admission granted | Unavailable. Requires authenticated broker evidence, live gate and risk checks and a reviewed transaction that binds them to the exact request. |
| Broker mutation attempted | Unavailable. A distinct one-shot transport and a durable attempt record are future work. |
| Broker outcome confirmed | Unavailable. Independent broker readback and reconciliation are required after an attempt. |

The runtime and issuer receive no read or write grants on the new table
or execution grant on its trigger function. Reservation writes are separate from the evaluator and issuer. The migration and
role provisioner leave service permissions for the existing D2B2 issuer
unchanged. The ledger accepts no fixture evidence, caller timestamp or
trust flag. E1 is verified on disposable PostgreSQL.

An exact replay returns the original immutable record, including its
original decision time and approval interval. After an uncertain commit,
the journal discards the connection and performs read-only recovery
through a fresh checkout. It compares the original reservation and
authorization UUIDs and all immutable bindings, including the decision
time and approval interval. Missing or conflicting readback requires
operator review. Expiry never renews the approval or permits a fresh
attempt. No broker action is part of recovery.

Trusted acquisition must establish a durable binding to the authenticated
IG demo session, complete fresh account exposure, native dealing rules and
reviewed risk and margin evidence before real admission can be enabled.
Existing E1 reservations have no such binding and carry no dispatch
authority. [D2B2 issuance](MRML_B2_S4D2B2_EXACT_ACTION_APPROVAL.md)

## B2-S4E2B trusted operational evaluation

The maintainer's December 1 workstation acceptance verified platform
revision `0010_execution_reservations`, restoration of the verified
backup in isolated PostgreSQL 16, and denial of E1 reservation grants to
service roles. The historical database stayed at `0004_ig_gap_revisit`.
Positive protected D2B2 issuance and database readback verified one
immutable diagnostic OPEN approval without a protective stop. The test
created zero execution claims or reservations and submitted zero orders.
Credentialed E2A collection passed. Merged PR #40 preserves the exact
native slippage token and verifies Decimal margin-factor fidelity. These
observations are historical audit evidence.
[Mini execution-verification matrix](MRML_B2_S4C3C_MINI_EXECUTION_VERIFICATION.md)

`OperationalAdmissionEvaluator.evaluate(scope, intent_id)` checks the
configured IG demo account and committed Mini intent before acquiring E2A
evidence. The evaluator's deployment supplies the credentials and explicit
account configuration. Only the evaluator invokes acquisition, with a
fresh login and before/after session identity reads. It takes no supplied
evidence, timestamps or authorization terms. Under the journal account
row lock in READ COMMITTED, it rereads the committed canonical request and verifies the
fingerprint, then recovers the actual gate. An in-window capture from this
call can satisfy the gate's identity requirement for this evaluation.
The result preserves the recovered blocker set, including the underlying
identity blocker. Gate history and restrictions remain durable and the
evaluation makes no journal changes.

The latest stored full-account positions and orders must be replayable,
fresh and collected within the same 10-second bound. Their typed member
sets must agree with the fresh E2A position and working-order facts;
missing, extra or conflicting facts stop evaluation. OPEN requires a
flat account, compatible history and an ordinary protective stop. CLOSE
reuses full-close preparation for the attributed deal, opposite side, full
residual quantity and distinct approval. Contingent orders, unreconciled
claims and unresolved exposure remain blockers. This check compares
observations and does not reconcile or persist them automatically.

The locked transaction reads the immutable approval by the authorization
UUID from the intent. It checks account scope, intent UUID, operation,
the same canonical request and fingerprint, the recorded authenticated
operator, successful confirmation, original validity against PostgreSQL
`clock_timestamp()`, and reservation and historical claim use. Access
to read the owner-only reservation ledger is required. The evaluator
fails closed if its database connection cannot check that ledger. No
grants or role changes accompany this increment.

The in-memory result identifies the scope, intent, canonical fingerprint,
recovered blockers, approval and acquisition status, and distinct risk,
margin and native findings. E2A reads are sequential, and broker session
expiry and broker quote freshness remain unknown. The final check uses elapsed monotonic time and the database wall clock
before leaving the account lock. The diagnostic
expiry is bounded by the local capture window, stored exposure window
and original approval expiry. A refusal has no validity window. Even
within that window the result is evidence of an evaluation only. The
database lock serializes journal writers for the account. Broker state
can change externally during or after the read sequence.

### Future atomic admission and recovery

Resolve the Mini size lattice, native tick and quote age, protective
stop convention, risk limits, SEK tier and FX treatment, and funds
coverage before designing an eligible decision. Acquire fresh trusted
evidence outside the lock and bind it to a stable internal evidence
identity. Within the account-serialized transaction recover actual gate
restrictions, revalidate the evidence and exact parameters against the
locked account and intent, and check original approval expiry and use.
Commit the admission evidence, one-time consumption and exactly one
operational claim together. Recheck the short validity boundary before
the separate B3 mutation and treat external broker changes conservatively.

The current `0010` reservation records approval consumption and gate
revision. A reviewed durable contract needs an immutable decision UUID,
exact scope, intent, operation, fingerprint and approval IDs, trusted
session and evidence identities, stored exposure/replay references,
gate and policy revisions, verified contract/risk/margin inputs, database
decision time and validity boundary, plus explicit claim linkage. Enforce
one-time approval use across E1 and operational records, one operational
claim per decision and account-serialized lifecycle ordering. A full
CLOSE successor must point to a resolved OPEN and the verified affected
deal and residual quantity, with its own exact authorization. Existing
E1 reservations and preparatory claims cannot supply that authority.

On missing commit acknowledgement, discard the connection and recover
only by the original decision, authorization and claim identities.
Require an exact immutable match across all bindings and determine
whether an attempt has already occurred. Unknown, conflicting, stale or
missing readback stops for reconciliation. Recovery neither inserts a
replacement claim nor authorizes a second mutation. The claim guard has
to support this lifecycle before the first operational OPEN. The schema
and transaction are deferred pending review of that durable contract.
