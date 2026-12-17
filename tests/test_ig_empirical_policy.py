"""Maintainer-reviewed empirical contract without broker or deployment access."""

import json
from dataclasses import replace
from datetime import timedelta
from decimal import ROUND_DOWN, Decimal, localcontext
from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from test_approval_policy import approve, publish
from test_ig_broker_state import POSITION
from test_ig_mini_risk import (
    BASE,
    POLICY,
    SCOPE,
    assess,
    exposure,
    native_v2,
    native_v4,
)
from test_ig_mini_risk import timing as frame
from test_postgres_roles import assert_denied, isolated_db, provision  # noqa: F401
from test_protected_native_evidence import REQUEST_V2

from mrml.broker.evidence import AffectedDeal, Confirmation, Position, Provenance
from mrml.broker.gate import GateJournal
from mrml.broker.journal import ApprovedRequest, _canonical, _json
from mrml.broker.mini_policy_admin import (
    approve_empirical_policy,
    approve_policy,
    publish_empirical_policy,
)
from mrml.data._ig_dispatch import _freeze_request
from mrml.data.ig import _position
from mrml.data.ig_broker_state import IGSessionObservation
from mrml.data.ig_empirical_eligibility import (
    ActionTerms,
    EmpiricalCapture,
    ObservationBinding,
    SyntheticOpening,
    _readings,
    evaluate_empirical,
)
from mrml.data.ig_empirical_policy import (
    APPROVED,
    CANONICAL,
    ENCODING,
    PROFILE,
    SHA256,
    SUCCESSOR_CANONICAL,
    SUCCESSOR_SHA256,
    decode_empirical_policy,
    encode_empirical_policy,
)
from mrml.data.ig_mini_risk import MiniDiagnosticClock
from mrml.data.protected_native_evidence import BLOCKERS, decode_policy, digest

D = Decimal
SECOND = timedelta(seconds=1)
OPEN = replace(REQUEST_V2, request_reference="empirical-ref")


def capture(*, quote=None, fx=None, account=None, acquisition=None):
    session = IGSessionObservation(uuid4(), BASE - 5 * SECOND, 95.0, True, False)
    shared = quote is None or fx is None
    if shared:
        quote = fx = quote or fx or native_v4()
    receipt_ids = {
        kind: uuid4()
        for kind in ("account", "market_v2", "quote", "fx", "positions", "orders")
    }
    if shared:
        receipt_ids["fx"] = receipt_ids["quote"]
    account = replace(account or exposure("2000"), account_timing=frame(0, 0.1))
    first = EmpiricalCapture(
        SCOPE,
        session,
        acquisition or frame(0, 4),
        retime(native_v2(), frame(0.1, 0.2)),
        quote,
        fx,
        account,
        (),
    )
    return replace(
        first,
        observations=tuple(
            ObservationBinding(
                kind, receipt_ids[kind], SCOPE, session.generation, bracket
            )
            for kind, bracket in _readings(first).items()
            if bracket is not None
        ),
    )


def action(request=OPEN, *, position=None, issued=None, expires=None):
    canonical = _json(_canonical(request))
    fingerprint = digest(canonical)
    wire = _freeze_request(
        SCOPE, SCOPE.account_id, canonical, fingerprint, predecessor=position
    )
    return ActionTerms(
        SCOPE,
        uuid4(),
        canonical,
        fingerprint,
        wire.digest,
        SHA256,
        issued or BASE - SECOND,
        expires or BASE + 60 * SECOND,
    )


def evaluate(**overrides):
    args = {
        "canonical_policy": CANONICAL,
        "action": action(),
        "expected_scope": SCOPE,
        "capture": capture(),
        "now": BASE + 4.5 * SECOND,
        "tick": 104.5,
        "database_before": BASE + 10 * SECOND,
    }
    return evaluate_empirical(**(args | overrides))


def test_reviewed_canonical_encoding_and_digest():
    encoding, body = json.loads(CANONICAL)
    assert encoding == ENCODING
    assert body["timing"]["elapsed_disagreement"] == 100_000
    assert body["risk"]["fx_stress"] == "0.05"
    assert body["quantity_token"] == "0.10"
    assert decode_empirical_policy(CANONICAL, SHA256) == APPROVED
    for change in (
        replace(APPROVED, purpose="OTHER"),
        replace(APPROVED, version="9"),
        replace(APPROVED, risk=replace(APPROVED.risk, nominal_loss_sek=D("126"))),
        replace(APPROVED, opening_wire=replace(APPROVED.opening_wire, version="9")),
        replace(APPROVED, timing=replace(APPROVED.timing, session=SECOND)),
    ):
        changed = encode_empirical_policy(change)
        assert digest(changed) != SHA256
        with pytest.raises(ValueError):
            decode_empirical_policy(changed, digest(changed))
    with pytest.raises(ValueError):
        decode_policy(CANONICAL, SHA256)


def test_successor_open_eligibility_binds_reviewed_policy_and_wire():
    opening = replace(action(), policy_sha256=SUCCESSOR_SHA256)
    result = evaluate(canonical_policy=SUCCESSOR_CANONICAL, action=opening)
    assert result.eligible, result.refusals
    assert result.policy_sha256 == SUCCESSOR_SHA256
    refused = evaluate(
        canonical_policy=SUCCESSOR_CANONICAL,
        action=replace(opening, wire_sha256="0" * 64),
    )
    assert not refused.eligible


@pytest.mark.parametrize(("side", "price"), [("BUY", "10814.4"), ("SELL", "10813.1")])
def test_open_arithmetic_and_no_source_age_or_authority(side, price):
    result = evaluate(action=action(replace(OPEN, side=side)))
    assert result.eligible, result.refusals
    assert result.economics.native_reference == D(price)
    assert result.economics.gross_eur == D("1000")
    assert result.conversion.nominal_stop_sek.quantize(D(".01")) == D("103.61")
    assert result.conversion.stressed_stop_sek == D("164.60")
    assert result.conversion.stressed_margin_sek <= D("500")
    assert result.required_sek == (
        result.conversion.stressed_margin_sek
        + result.conversion.stressed_stop_sek
        + APPROVED.risk.reserve_sek
    )
    assert result.headroom_sek == D("2000") - result.required_sek
    assert not result.dispatch_authorized and not result.source_freshness_verified
    assert assess(clock=MiniDiagnosticClock(BASE + 5 * SECOND, 105.0, None)).refusals


@pytest.mark.parametrize("blocker", BLOCKERS)
def test_only_reviewed_named_uncertainties_are_tolerated(blocker):
    result = evaluate(blockers=(blocker,))
    assert result.eligible and blocker in dict(result.uncertainties)
    assert not evaluate(blockers=(blocker, "unexpected")).eligible
    assert not evaluate(blockers=(blocker,), action=None).eligible


@pytest.mark.parametrize(
    ("offset", "passes"), [(5.499999, True), (5.5, False), (5.500001, False)]
)
def test_quote_receipt_is_exclusive(offset, passes):
    c = capture(quote=native_v4(broker_second=0.5, start=0.25, end=0.5))
    result = evaluate(capture=c, now=BASE + offset * SECOND, tick=100 + offset)
    assert result.eligible is passes, result.refusals


@pytest.mark.parametrize(
    ("duration", "passes"), [(1.999999, True), (2.0, False), (2.000001, False)]
)
def test_individual_request_limit(duration, passes):
    c = capture(quote=native_v4(broker_second=1.0, start=0.25, end=0.25 + duration))
    assert evaluate(capture=c).eligible is passes


@pytest.mark.parametrize(
    ("span", "passes"), [(4.999999, True), (5.0, False), (5.000001, False)]
)
def test_acquisition_span(span, passes):
    result = evaluate(
        capture=capture(acquisition=frame(0, span)),
        now=BASE + span * SECOND,
        tick=100 + span,
    )
    assert result.eligible is passes, result.refusals


@pytest.mark.parametrize(
    ("span", "passes"), [(119.999999, True), (120.0, False), (120.000001, False)]
)
def test_original_approval_lifetime(span, passes):
    result = evaluate(action=action(expires=BASE - SECOND + span * SECOND))
    assert result.eligible is passes


@pytest.mark.parametrize(
    ("skew", "passes"), [(0.099999, True), (0.100000, False), (0.100001, False)]
)
def test_local_elapsed_disagreement(skew, passes):
    assert evaluate(tick=104.5 + skew).eligible is passes


def test_wall_and_monotonic_deadlines_stay_fixed_on_reevaluation():
    c = capture()
    opening = action()
    expiry = BASE + 5 * SECOND
    first = evaluate(capture=c, action=opening, database_before=expiry)
    later = evaluate(
        capture=c,
        action=opening,
        database_before=expiry,
        now=BASE + 4.7 * SECOND,
        tick=104.65,
    )
    assert first.eligible and later.eligible
    assert first.valid_before == later.valid_before == expiry
    assert first.monotonic_before == later.monotonic_before == D("105")
    assert not evaluate(
        capture=c, now=expiry, tick=105, database_before=expiry
    ).eligible


def test_timing_and_risk_ignore_caller_decimal_context():
    c = capture()
    binding = action()
    original = evaluate(
        capture=c, action=binding, tick=104.512345, now=BASE + 4.512345 * SECOND
    )
    with localcontext() as context:
        context.prec = 3
        context.rounding = ROUND_DOWN
        altered = evaluate(
            capture=c, action=binding, tick=104.512345, now=BASE + 4.512345 * SECOND
        )
    assert original.eligible and altered == original


def previous_quote(c, prior):
    binding = ObservationBinding(
        "quote", uuid4(), SCOPE, c.session.generation, prior.timing
    )
    return replace(c, previous_quote=prior, previous_binding=binding)


def test_quote_series_and_provenance_conflicts():
    observed = native_v4(broker_second=-0.6)
    prior = native_v4(broker_second=-0.6, start=-1.5, end=-0.5)
    c = capture(quote=observed)
    assert evaluate(capture=previous_quote(c, prior)).eligible
    regressed = native_v4(broker_second=-0.7)
    assert ("quote_series", "conflict") in evaluate(
        capture=previous_quote(capture(quote=regressed), prior)
    ).refusals
    assert not evaluate(capture=capture(quote=native_v4(broker_second=2.01))).eligible
    binding, *rest = c.observations
    assert not evaluate(
        capture=replace(c, observations=(replace(binding, session=uuid4()), *rest))
    ).eligible
    q = observed.v4_quote
    assert not evaluate(
        capture=capture(
            quote=replace(
                observed,
                v4_quote=replace(
                    q, timestamp=replace(q.timestamp, native_milliseconds=5)
                ),
            )
        )
    ).eligible


def test_open_refuses_bad_finances_market_or_wire():
    for overrides in (
        {"capture": capture(account=exposure("1400"))},
        {"capture": capture(fx=native_v4(rate="0.07"))},
        {"capture": capture(fx=native_v4(rate="0"))},
        {"capture": capture(account=replace(exposure(), positions=None))},
        {
            "capture": capture(
                account=replace(exposure(), working_orders=("unexpected",))
            )
        },
        {"capture": replace(capture(), market_v2=native_v2(factor="4"))},
        {"capture": replace(capture(), market_v2=native_v2(rules={"minDealSize": {}}))},
        {"action": replace(action(), wire_sha256="0" * 64)},
        {"action": replace(action(), consumed=True)},
        {"expected_scope": replace(SCOPE, account_id="another")},
    ):
        assert not evaluate(**overrides).eligible


def wider_quote(spread):
    quote = native_v4()
    native = quote.v4_quote
    level, *rest = native.price_ladder
    return replace(
        quote,
        v4_quote=replace(
            native, price_ladder=(replace(level, ask=level.bid + D(spread)), *rest)
        ),
    )


def test_close_uses_separate_spread_and_current_protection_without_open_risk():
    position = _position(
        {
            "market": {**POSITION["market"], "epic": APPROVED.epic},
            "position": {
                **POSITION["position"],
                "dealId": "CLOSE01",
                "dealReference": "open-ref",
                "direction": "BUY",
                "size": "0.10",
                "level": "10814.4",
                "stopLevel": "10714.4",
                "controlledRisk": False,
            },
        },
        size_field="size",
        level_field="level",
    )
    confirmation = Confirmation(
        Provenance("confirmation", SCOPE, BASE - 500 * SECOND, "synthetic"),
        "open-ref",
        "ACCEPTED",
        "CLOSE01",
        (AffectedDeal("CLOSE01", "OPENED"),),
        APPROVED.epic,
        "BUY",
        D(".10"),
        object_status="OPEN",
        level=D("10814.4"),
        stop_level=D("10714.4"),
    )
    prior = SyntheticOpening(uuid4(), confirmation)
    request = ApprovedRequest(
        "CLOSE",
        APPROVED.epic,
        "SELL",
        D(".10"),
        "MARKET",
        "-",
        target_deal_id="CLOSE01",
    )
    binding = action(
        request, position=Position("CLOSE01", APPROVED.epic, "BUY", D(".10"))
    )
    account = replace(exposure("1"), positions=(position,))
    result = evaluate(
        action=binding,
        predecessor=prior,
        capture=capture(quote=wider_quote("5"), account=account),
    )
    assert result.eligible, result.refusals
    assert result.economics is None and result.required_sek is None
    successor_wire = _freeze_request(
        SCOPE,
        SCOPE.account_id,
        binding.canonical,
        binding.fingerprint,
        predecessor=Position("CLOSE01", APPROVED.epic, "BUY", D(".10")),
        policy_version="0.1.1",
    )
    successor_action = replace(
        binding, policy_sha256=SUCCESSOR_SHA256, wire_sha256=successor_wire.digest
    )
    successor_result = evaluate(
        canonical_policy=SUCCESSOR_CANONICAL,
        action=successor_action,
        predecessor=prior,
        capture=capture(quote=wider_quote("5"), account=account),
    )
    assert successor_result.eligible, successor_result.refusals
    assert successor_result.policy_sha256 == SUCCESSOR_SHA256
    assert not evaluate(
        canonical_policy=SUCCESSOR_CANONICAL,
        action=replace(successor_action, wire_sha256=binding.wire_sha256),
        predecessor=prior,
        capture=capture(quote=wider_quote("5"), account=account),
    ).eligible
    assert not evaluate(capture=capture(quote=wider_quote("2.001"))).eligible
    later = native_v4(broker_second=2, start=2, end=2.4)
    for spread, permitted in (("5", True), ("5.001", False)):
        updated = update_quote(later, "10813.1", str(D("10813.1") + D(spread)))
        result = evaluate(
            action=binding,
            predecessor=prior,
            capture=capture(quote=native_v4(), fx=updated, account=account),
        )
        assert result.eligible is permitted
        assert (("spread_limit", "policy") in result.refusals) is not permitted
    assert not evaluate(action=binding, capture=capture(account=account)).eligible
    assert not evaluate(
        action=replace(binding, authorization=prior.authorization),
        predecessor=prior,
        capture=capture(account=account),
    ).eligible
    assert not evaluate(
        action=binding,
        predecessor=prior,
        capture=capture(
            account=replace(account, positions=(replace(position, booked_terms=None),))
        ),
    ).eligible


def test_empirical_catalog_upgrade_publication_approval_and_retirement(isolated_db):  # noqa: F811
    owner, url, migration = isolated_db
    command.upgrade(migration, "0021_dispatch_attempt")
    GateJournal(owner).create_intent(
        SCOPE, idempotency_key="empirical", request=OPEN, authorization_id=str(uuid4())
    )
    historic = publish(owner, SCOPE, POLICY)
    with owner.begin() as conn:
        approve(conn, historic)
    command.upgrade(migration, "head")
    provision(owner)
    with owner.begin() as conn:
        conn.exec_driver_sql("ALTER ROLE mrml_runtime LOGIN")
        empirical = publish_empirical_policy(conn, SCOPE.account_id, CANONICAL, SHA256)
        with pytest.raises(ValueError):
            approve_policy(conn, SCOPE.account_id, empirical, SHA256)
        with pytest.raises(ValueError):
            approve_empirical_policy(
                conn, SCOPE.account_id, empirical, historic["digest"]
            )
        approve_empirical_policy(conn, SCOPE.account_id, empirical, SHA256)
    with owner.begin() as conn:
        conn.execute(
            text("""
            UPDATE mrml_authority.mini_policy_approvals
            SET retired_at = clock_timestamp()
            WHERE policy_id = :id
        """),
            {"id": empirical},
        )
        rows = conn.execute(
            text("""
            SELECT d.profile, d.canonical, d.digest, a.retired_at
            FROM mrml_authority.mini_policy_definitions d
            JOIN mrml_authority.mini_policy_approvals a ON a.policy_id = d.id
        """)
        ).all()
        old, new = (
            next(row for row in rows if row.profile != PROFILE),
            next(row for row in rows if row.profile == PROFILE),
        )
        assert (
            decode_policy(old.canonical, old.digest) == POLICY
            and old.retired_at is None
        )
        assert decode_empirical_policy(new.canonical, new.digest) == APPROVED
        assert new.retired_at is not None
    with owner.begin() as conn, pytest.raises(DBAPIError):
        conn.exec_driver_sql("DELETE FROM mrml_authority.mini_policy_definitions")
    with owner.begin() as conn, pytest.raises(DBAPIError) as error:
        conn.execute(
            text("""
                INSERT INTO mrml_authority.mini_policy_definitions
                    (scope_id, profile, encoding, assessment_contract, canonical)
                SELECT scope_id, profile, encoding, assessment_contract, :canonical
                FROM mrml_authority.mini_policy_definitions WHERE id = :id
            """),
            {"id": empirical, "canonical": CANONICAL.replace("0.1.0", "0.1.1")},
        )
    assert error.value.orig.sqlstate == "23514"
    with owner.connect() as conn:
        assert not conn.scalar(
            text("""
            SELECT EXISTS (
                SELECT FROM pg_class c
                CROSS JOIN LATERAL aclexplode(
                    coalesce(c.relacl, acldefault('r', c.relowner))
                ) a
                WHERE c.oid IN (
                    'mrml_authority.mini_policy_definitions'::regclass,
                    'mrml_authority.mini_policy_approvals'::regclass
                ) AND (a.grantee = 0 OR (a.grantee <> c.relowner AND a.is_grantable))
            )
        """)
        )
        assert not conn.scalar(
            text("""
            SELECT has_table_privilege('mrml_admission_service',
                'mrml_authority.mini_policy_definitions', 'INSERT,SELECT')
            OR has_table_privilege('mrml_issuer',
                'mrml_authority.mini_policy_approvals', 'INSERT,SELECT')
        """)
        )
    runtime = create_engine(url.set(username="mrml_runtime"))
    try:
        assert_denied(
            runtime, "INSERT INTO mrml_authority.mini_policy_definitions DEFAULT VALUES"
        )
    finally:
        runtime.dispose()


@pytest.mark.parametrize(
    ("age", "passes"), [(4.999999, True), (5, False), (5.000001, False)]
)
def test_apparent_receipt_age_boundary(age, passes):
    # The fixture parser accepts strict milliseconds. Replace the receipt
    # bracket instead of introducing sub-millisecond broker timestamps.
    quote = native_v4(broker_second=-3, start=1.5, end=2)
    end = age - 3
    timestamp = replace(quote.v4_quote.timestamp, apparent_age=age * SECOND)
    quote = replace(
        retime(quote, frame(1.5, end)),
        v4_quote=replace(quote.v4_quote, timestamp=timestamp),
    )
    result = evaluate(capture=capture(quote=quote))
    assert result.eligible is passes, result.refusals


@pytest.mark.parametrize(
    ("age", "passes"), [(7.999999, True), (8, False), (8.000001, False)]
)
def test_apparent_dispatch_age_boundary(age, passes):
    c = capture(quote=native_v4(broker_second=-3.5, start=0.25, end=0.5))
    result = evaluate(capture=c, now=BASE + (age - 3.5) * SECOND, tick=100 + age - 3.5)
    assert result.eligible is passes, result.refusals


def retime(market, timing):
    return replace(
        market,
        timing=timing,
        currencies=replace(market.currencies, received_at=timing.received_at),
    )


def rebind(c, **changes):
    updated = replace(c, **changes)
    return replace(
        updated,
        observations=tuple(
            replace(binding, timing=_readings(updated)[binding.kind])
            for binding in c.observations
        ),
    )


@pytest.mark.parametrize(
    ("age", "passes"), [(5.999999, True), (6, False), (6.000001, False)]
)
def test_fx_receipt_has_its_own_boundary(age, passes):
    c = capture(quote=native_v4(), fx=native_v4(broker_second=0, start=0.2, end=0.4))
    result = evaluate(capture=c, now=BASE + (age + 0.4) * SECOND, tick=100 + age + 0.4)
    assert result.eligible is passes, result.refusals
    assert (("fx_receipt_age", "policy") in result.refusals) is not passes


@pytest.mark.parametrize(
    ("age", "passes"), [(59.999999, True), (60, False), (60.000001, False)]
)
def test_session_elapsed_boundary(age, passes):
    c = capture()
    c = replace(
        c,
        session=replace(
            c.session,
            authenticated_at=BASE + (4.5 - age) * SECOND,
            authenticated_tick=104.5 - age,
        ),
    )
    result = evaluate(capture=c)
    assert result.eligible is passes, result.refusals


@pytest.mark.parametrize(
    ("age", "passes"), [(2.999999, True), (3, False), (3.000001, False)]
)
def test_capture_ttl_boundary(age, passes):
    c = capture(quote=native_v4(broker_second=2, start=2.5, end=3))
    c = rebind(c, market_v2=retime(c.market_v2, frame(1.0, 2.5)))
    result = evaluate(capture=c, now=BASE + (4 + age) * SECOND, tick=104 + age)
    assert result.eligible is passes, result.refusals


@pytest.mark.parametrize(("funds", "passes"), [("1558.18", True), ("1558.17", False)])
def test_funds_reserve_and_rounding_boundary(funds, passes):
    result = evaluate(capture=capture(account=exposure(funds)))
    assert result.conversion.stressed_margin_sek == D("393.58")
    assert result.required_sek == D("1558.18")
    assert result.eligible is passes


@pytest.mark.parametrize(("rate", "refused"), [("0.08", False), ("0.0799999", True)])
def test_nominal_ceiling_uses_unrounded_value(rate, refused):
    result = evaluate(capture=capture(fx=native_v4(rate=rate)))
    assert (("nominal_loss_limit", "policy") in result.refusals) is refused


@pytest.mark.parametrize(
    ("rate", "refused"), [("0.0794325", False), ("0.0794324", True)]
)
def test_stressed_loss_ceiling_inclusive(rate, refused):
    result = evaluate(capture=capture(fx=native_v4(rate=rate)))
    assert (("stressed_loss_limit", "policy") in result.refusals) is refused


@pytest.mark.parametrize("adjacent", [False, True])
def test_sequential_distinct_v4_requests(adjacent):
    q = native_v4()
    fx = native_v4(broker_second=1, start=2 if adjacent else 2.1, end=2.4)
    result = evaluate(capture=capture(quote=q, fx=fx))
    assert result.eligible, result.refusals


def test_shared_response_requires_same_identity_and_full_projection():
    c = capture()
    assert c.quote is c.fx and evaluate(capture=c).eligible
    bindings = tuple(
        replace(binding, receipt_id=uuid4()) if binding.kind == "fx" else binding
        for binding in c.observations
    )
    assert ("observation_identity", "conflict") in evaluate(
        capture=replace(c, observations=bindings)
    ).refusals
    fx = native_v4(rate="0.09")
    assert ("observation_identity", "conflict") in evaluate(
        capture=replace(c, fx=fx)
    ).refusals


@pytest.mark.parametrize("clock", ["wall", "monotonic", "both"])
def test_overlapping_distinct_requests_refuse(clock):
    q = native_v4()
    fx = native_v4(start=1.96, end=2.4)
    if clock == "wall":
        fx = retime(fx, replace(fx.timing, started_tick=102.01))
    elif clock == "monotonic":
        fx = retime(fx, replace(fx.timing, started_at=BASE + 2.01 * SECOND))
    assert ("sequential_read_order", "conflict") in evaluate(
        capture=capture(quote=q, fx=fx)
    ).refusals


def test_account_must_precede_market_reads():
    c = capture()
    assert ("sequential_read_order", "conflict") in evaluate(
        capture=rebind(c, exposure=replace(c.exposure, account_timing=frame(0.21, 0.3)))
    ).refusals


@pytest.mark.parametrize("case", ["before_session", "overlap", "elapsed", "source"])
def test_previous_quote_is_in_same_session_and_consistent(case):
    c = capture()
    prior = native_v4(broker_second=-1, start=-1, end=-0.5)
    if case == "before_session":
        prior = native_v4(broker_second=-6, start=-6, end=-5.5)
    elif case == "overlap":
        prior = native_v4(broker_second=1, start=1.4, end=1.6)
    elif case == "elapsed":
        prior = retime(prior, replace(prior.timing, started_tick=98.8))
    else:
        prior = replace(prior, epic="OTHER")
    result = evaluate(capture=previous_quote(c, prior))
    label = (
        "local_elapsed_disagreement"
        if case == "elapsed"
        else "previous_quote_provenance"
    )
    kind = "policy" if case == "elapsed" else "conflict"
    assert (label, kind) in result.refusals


def test_later_fx_updates_rate_without_renewing_apparent_quote_age():
    earlier = native_v4(broker_second=-3, start=0.25, end=1.0)
    later = native_v4(broker_second=-3, start=1.0, end=1.5, rate="0.09")
    later = retime(later, replace(later.timing, received_tick=101.55))
    c = capture(quote=earlier, fx=later)
    result = evaluate(capture=c)
    assert result.eligible and result.conversion.usd_base_exchange_rate == D(".09")
    assert result.valid_before == BASE + 5 * SECOND
    assert result.monotonic_before == D("105")
    assert not result.source_freshness_verified
    assert ("apparent_age_at_dispatch", "policy") in evaluate(
        capture=c, now=BASE + 5 * SECOND, tick=105.0
    ).refusals


@pytest.mark.parametrize(("side", "price"), [("BUY", "10901.3"), ("SELL", "10900")])
def test_latest_valid_updated_quote_selects_reference_side(side, price):
    later = update_quote(
        native_v4(broker_second=2, start=2, end=2.4), "10900", "10901.3"
    )
    result = evaluate(
        capture=capture(quote=native_v4(), fx=later),
        action=action(replace(OPEN, side=side)),
    )
    assert result.eligible, result.refusals
    assert result.economics.native_reference == D(price)


def update_quote(market, bid, ask):
    native = market.v4_quote
    top, *rest = native.price_ladder
    return replace(
        market,
        v4_quote=replace(
            native, price_ladder=(replace(top, bid=D(bid), ask=D(ask)), *rest)
        ),
    )


@pytest.mark.parametrize(
    ("case", "label"),
    [
        ("spread", "spread_limit"),
        ("regression", "quote_series"),
        ("malformed", "broker_quote_timestamp"),
        ("same_age_changed_price", "quote_series"),
    ],
)
def test_later_fx_quote_cannot_hide_invalid_evidence(case, label):
    quote = native_v4()
    fx = native_v4(broker_second=2, start=2, end=2.4)
    if case == "spread":
        fx = update_quote(fx, "10813.1", "10816")
    elif case == "regression":
        fx = native_v4(broker_second=0.5, start=2, end=2.4)
    elif case == "malformed":
        fx = replace(
            fx,
            v4_quote=replace(
                fx.v4_quote,
                timestamp=replace(fx.v4_quote.timestamp, native_milliseconds=7),
            ),
        )
    else:
        fx = update_quote(
            native_v4(broker_second=1, start=2, end=2.4), "10813.1", "10814.3"
        )
    result = evaluate(capture=capture(quote=quote, fx=fx))
    assert not result.eligible and label in dict(result.refusals)


def test_selected_quote_receipt_can_expire_while_fx_receipt_remains_valid():
    c = capture(
        quote=native_v4(broker_second=0, start=0.25, end=0.5),
        fx=native_v4(broker_second=0, start=0.2, end=0.25),
    )
    result = evaluate(capture=c, now=BASE + 5.5 * SECOND, tick=105.5)
    assert ("quote_receipt_age", "policy") in result.refusals
    assert ("fx_receipt_age", "policy") not in result.refusals
