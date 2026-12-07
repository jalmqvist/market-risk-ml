"""Private service entry point for the native evidence contract."""

import fcntl
import os
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from time import monotonic
from typing import Final
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row
from requests.exceptions import RequestException

from mrml.broker.approval import _verified_request
from mrml.broker.evidence import Scope
from mrml.broker.journal_models import IntentRow
from mrml.data._protected_acquisition_diagnostics import (
    ClockRegression,
    Stage,
    WindowExpired,
    reach,
    retain_classification,
)
from mrml.data.ig import IGClient, IGError, _IGNativeCapture, validate_deal_reference
from mrml.data.ig_eurusd_mini import MINI
from mrml.data.ig_execution_market import NativeField
from mrml.data.ig_mini_risk import MiniDiagnosticClock, MiniRiskPolicy
from mrml.data.ig_native_market import IGReadTiming
from mrml.data.protected_acquisition import (
    AcquisitionIdentity,
    AcquisitionRefused,
    ProtectedAcquisitionConfig,
    ProtectedAcquisitionService,
    _broker_date,
)
from mrml.data.protected_native_evidence import (
    BLOCKERS,
    COLLECTOR,
    CONTRACT,
    NativeCapture,
    NativeEvidence,
    NativeIdentity,
    diagnostic_result,
    digest,
    encode_native_evidence,
    policy_digest,
    restricted_intent,
)

_DB_OPTIONS: Final = "-c statement_timeout=5000 -c lock_timeout=4000"
_RECORD_WINDOW: Final = timedelta(seconds=30)


@dataclass(frozen=True, repr=False)
class ProtectedNativeAcquisitionConfig(ProtectedAcquisitionConfig):
    diagnostic_policy: MiniRiskPolicy
    expected_scope: UUID | None = None


def _reference(value: str | None) -> str | None:
    if value is not None:
        try:
            validate_deal_reference(value)
        except ValueError:
            return None
    return value


def _native_observations(raw: _IGNativeCapture) -> NativeCapture:
    origin = raw.session.authenticated_tick

    def relative(timing: IGReadTiming) -> IGReadTiming:
        return replace(
            timing,
            started_tick=timing.started_tick - origin,
            received_tick=timing.received_tick - origin,
        )

    v2_timing, v4_timing = (
        relative(raw.market_v2_timing),
        relative(raw.market_v4_timing),
    )
    v2, v4 = raw.market_v2, raw.market_v4
    if v2.value is not None:
        v2 = replace(v2, value=replace(v2.value, timing=v2_timing))
    if v4.value is not None:
        v4 = replace(v4, value=replace(v4.value, timing=v4_timing))
    positions, orders = raw.positions, raw.working_orders
    if positions.value is not None:
        positions = replace(
            positions,
            value=tuple(
                replace(
                    row,
                    deal_reference=_reference(row.deal_reference),
                    created_date=_broker_date(row.created_date),
                    created_date_utc=_broker_date(row.created_date_utc),
                )
                for row in positions.value
            ),
        )
    if orders.value is not None:
        orders = replace(
            orders,
            value=tuple(
                replace(
                    row,
                    deal_reference=_reference(row.deal_reference),
                    created_date=_broker_date(row.created_date),
                    created_date_utc=_broker_date(row.created_date_utc),
                    good_till_date=_broker_date(row.good_till_date),
                )
                for row in orders.value
            ),
        )
    entitlement = raw.session.dealing_enabled
    return NativeCapture(
        raw.session.authenticated_at,
        raw.started_at,
        raw.started_tick - origin,
        raw.completed_at,
        raw.completed_tick - origin,
        NativeField("malformed" if raw.session.dealing_enabled_malformed else "missing")
        if entitlement is None
        else NativeField("available", entitlement),
        raw.account.scope,
        raw.account.account,
        relative(raw.account.timing),
        v2,
        v2_timing,
        v4,
        v4_timing,
        positions,
        relative(raw.positions_timing),
        orders,
        relative(raw.orders_timing),
        "ACCOUNT_WIDE_SEQUENTIAL",
    )


def _record_native_capture(
    db: psycopg.Connection,
    evidence: NativeEvidence,
    authenticated_tick: float,
    previous: tuple[float, datetime] | None = None,
) -> tuple[float, datetime]:
    """Stage an immutable record in the caller's transaction."""
    if db.autocommit:
        raise AcquisitionRefused("Protected capture requires an owned transaction")
    canonical = encode_native_evidence(evidence)
    before_write = _check_record_window(evidence, authenticated_tick, previous)
    identity = evidence.identity
    db.execute(
        "SELECT mrml_acquisition_api.record_native_capture(%s,%s,%s,%s,%s)",
        (
            identity.intent_id,
            identity.scope_id,
            identity.operator_id,
            canonical,
            digest(canonical),
        ),
    )
    return _check_record_window(evidence, authenticated_tick, before_write)


def _check_record_window(
    evidence: NativeEvidence,
    authenticated_tick: float,
    previous: tuple[float, datetime] | None = None,
) -> tuple[float, datetime]:
    elapsed = monotonic() - authenticated_tick
    wall = datetime.now(UTC)
    previous_elapsed, previous_wall = (
        previous
        if previous is not None
        else (evidence.clock.evaluated_tick, evidence.assessed_at)
    )
    budget = (
        evidence.record_before - evidence.capture.authenticated_at
    ).total_seconds()
    if elapsed < previous_elapsed or wall < previous_wall:
        raise ClockRegression("Protected native capture recording clock regressed")
    if not (previous_elapsed <= elapsed < budget and wall < evidence.record_before):
        raise WindowExpired("Protected native capture recording window expired")
    return elapsed, wall


class ProtectedNativeAcquisitionService(ProtectedAcquisitionService):
    """The OS dispatcher supplies only the committed intent UUID and its peer."""

    def __init__(self, config: ProtectedNativeAcquisitionConfig) -> None:
        super().__init__(config)
        if type(config.diagnostic_policy) is not MiniRiskPolicy:
            raise ValueError("Protected diagnostic policy required")
        self._policy = config.diagnostic_policy
        self._expected_scope = config.expected_scope
        self._policy_digest = policy_digest(self._policy)

    def _acquire(self, intent: UUID, operator: UUID) -> AcquisitionIdentity:
        try:
            directory = os.open(
                self._config.state_directory,
                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
            )
        except OSError:
            pass
        else:
            try:
                fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                os.close(directory)
            else:
                try:
                    self._require_clear_state()
                    return self._collect_and_record(intent, operator)
                finally:
                    os.close(directory)
        raise AcquisitionRefused("Protected native request context unavailable")

    def _collect_native(
        self, intent: UUID, operator: UUID
    ) -> tuple[NativeEvidence, float]:
        config = self._config
        reach(Stage.INTENT_RESOLUTION)
        with psycopg.connect(
            config.database_dsn,
            autocommit=True,
            row_factory=dict_row,
            connect_timeout=5,
            options=_DB_OPTIONS,
        ) as db:
            row = db.execute(
                "SELECT * FROM mrml_acquisition_api.resolve_native_intent(%s,%s)",
                (intent, operator),
            ).fetchone()
        if (
            not isinstance(row, dict)
            or row.pop("account_id", None) != config.account_id
            or self._expected_scope is not None
            and row.get("scope_id") != self._expected_scope
        ):
            raise AcquisitionRefused("Protected native account refused")
        reach(Stage.RESTRICTED_INTENT)
        stored = IntentRow(**row)
        canonical_intent = _verified_request(stored, version=2)
        terms = restricted_intent(canonical_intent)

        reach(Stage.BROKER_CLIENT)
        with IGClient(
            config.api_key, config.username, config.password, strict_native=True
        ) as client:
            reach(Stage.BROKER_AUTHENTICATION)
            client.authenticate(bounded=True)
            reach(Stage.BROKER_COLLECTION)
            raw = client._collect_native_capture(
                MINI.epic, account_id=config.account_id
            )
            reach(Stage.INTERNAL)  # Broker client teardown.
        reach(Stage.NORMALIZATION)
        capture = _native_observations(raw)
        reach(Stage.EVIDENCE)
        clock = MiniDiagnosticClock(
            datetime.now(UTC), monotonic() - raw.session.authenticated_tick, None
        )
        identity = AcquisitionIdentity(
            uuid4(), uuid4(), raw.session.generation, uuid4()
        )
        evidence = NativeEvidence(
            CONTRACT,
            COLLECTOR,
            NativeIdentity(
                stored.scope_id,
                Scope("IG", "demo", config.account_id),
                intent,
                stored.fingerprint,
                operator,
                "mrml_admission_service",
                identity.acquisition,
                identity.request,
                identity.session,
                identity.attestation,
            ),
            canonical_intent,
            terms,
            "mini-diagnostic-policy-v1",
            self._policy,
            self._policy_digest,
            capture,
            clock,
            clock.evaluated_at,
            capture.authenticated_at + _RECORD_WINDOW,
            diagnostic_result(capture, terms, self._policy, clock),
            BLOCKERS,
        )
        return evidence, raw.session.authenticated_tick

    def _collect_and_record(self, intent: UUID, operator: UUID) -> AcquisitionIdentity:
        config = self._config
        try:
            evidence, authenticated_tick = self._collect_native(intent, operator)
            reach(Stage.EVIDENCE)
            native_id = evidence.identity
            identity = AcquisitionIdentity(
                native_id.acquisition_id,
                native_id.request_id,
                native_id.session_id,
                native_id.attestation_id,
            )
            canonical = encode_native_evidence(evidence)
            reach(Stage.RECORDING_WINDOW)
            before_marker = _check_record_window(evidence, authenticated_tick)
        except (
            psycopg.Error,
            IGError,
            RequestException,
            KeyError,
            TypeError,
            ValueError,
            AcquisitionRefused,
        ) as error:
            retain_classification(error)
        else:

            def write() -> None:
                reach(Stage.DATABASE_RECORDING)
                try:
                    with psycopg.connect(
                        config.database_dsn, connect_timeout=5, options=_DB_OPTIONS
                    ) as db:
                        db.execute("SET LOCAL synchronous_commit = on")
                        after_write = _record_native_capture(
                            db, evidence, authenticated_tick, before_marker
                        )
                        _check_record_window(evidence, authenticated_tick, after_write)
                        reach(Stage.COMMIT)
                        db.commit()
                        reach(Stage.FINALIZATION)
                except (OSError, psycopg.Error, AcquisitionRefused) as error:
                    retain_classification(error)
                    raise

            reach(Stage.PRIVATE_MARKER)
            self._write_with_marker(
                intent,
                identity,
                write,
                contract=CONTRACT,
                evidence_digest=digest(canonical),
            )
            return identity
        raise AcquisitionRefused("Protected native acquisition refused")
