"""Protected read-only bridge from empirical approval to native eligibility."""

import socket
from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row
from requests.exceptions import RequestException

from mrml.broker.evidence import Scope
from mrml.data._admission_recovery import AdmissionRecoveryPending, _locked_directory
from mrml.data.ig import IGClient, IGError, IGNativeExposure, _IGNativeCapture
from mrml.data.ig_empirical_eligibility import (
    ActionTerms,
    Eligibility,
    EmpiricalCapture,
    ObservationBinding,
    evaluate_empirical,
)
from mrml.data.ig_empirical_policy import decode_empirical_policy
from mrml.data.ig_eurusd_mini import MINI
from mrml.data.ig_native_market import IGReadTiming
from mrml.data.protected_acquisition import (
    AcquisitionRefused,
    ProtectedAcquisitionService,
    _operator,
)


def _project_capture(raw: _IGNativeCapture) -> EmpiricalCapture:
    scope = raw.account.scope.scope
    if (
        raw.market_v2.status != "available"
        or raw.market_v2.value is None
        or raw.market_v4.status != "available"
        or raw.market_v4.value is None
        or raw.positions.status != "available"
        or raw.positions.value is None
        or raw.working_orders.status != "available"
        or raw.working_orders.value is None
    ):
        raise AcquisitionRefused("Incomplete empirical native capture")
    v4_receipt = uuid4()
    observations = tuple(
        ObservationBinding(kind, receipt, scope, raw.session.generation, bracket)
        for kind, receipt, bracket in (
            ("account", uuid4(), raw.account.timing),
            ("market_v2", uuid4(), raw.market_v2_timing),
            ("quote", v4_receipt, raw.market_v4_timing),
            ("fx", v4_receipt, raw.market_v4_timing),
            ("positions", uuid4(), raw.positions_timing),
            ("orders", uuid4(), raw.orders_timing),
        )
    )
    return EmpiricalCapture(
        scope,
        raw.session,
        IGReadTiming(
            raw.started_at, raw.completed_at, raw.started_tick, raw.completed_tick
        ),
        raw.market_v2.value,
        raw.market_v4.value,
        raw.market_v4.value,
        IGNativeExposure(
            raw.account.account,
            raw.account.scope,
            raw.account.timing,
            raw.positions.value,
            raw.working_orders.value,
            raw.positions_timing,
            raw.orders_timing,
        ),
        observations,
    )


@dataclass(frozen=True, repr=False)
class EmpiricalOpenAssessment:
    intent_id: UUID
    scope_id: UUID
    action: ActionTerms
    capture: EmpiricalCapture
    eligibility: Eligibility


class ProtectedEmpiricalOpenCapture(ProtectedAcquisitionService):
    """Assess one issuer-approved OPEN in the isolated process, without admission."""

    def assess(self, intent: UUID, peer: socket.socket) -> EmpiricalOpenAssessment:
        if type(intent) is not UUID:
            raise AcquisitionRefused(
                "Protected empirical capture requires an intent UUID"
            )
        operator = _operator(peer, self._operators)
        try:
            with self._lock, _locked_directory(self._config.state_directory):
                self._require_clear_state()
                return self._assess(intent, operator)
        except (
            AdmissionRecoveryPending,
            OSError,
            psycopg.Error,
            IGError,
            RequestException,
        ):
            raise AcquisitionRefused(
                "Protected empirical capture unavailable"
            ) from None

    def _assess(self, intent: UUID, operator: UUID) -> EmpiricalOpenAssessment:
        config = self._config
        scope = Scope("IG", "demo", config.account_id)
        with psycopg.connect(
            config.database_dsn,
            autocommit=True,
            row_factory=dict_row,
            connect_timeout=5,
            options="-c statement_timeout=5000 -c lock_timeout=4000",
        ) as db:
            cursor = db.execute(
                "SELECT * FROM mrml_acquisition_api.read_empirical_open(%s,%s)",
                (intent, operator),
            )
            approval = cursor.fetchone()
            if approval is None or approval["account_id"] != scope.account_id:
                raise AcquisitionRefused("Exact empirical OPEN approval unavailable")
            decode_empirical_policy(approval["policy_bytes"], approval["policy_digest"])
            action = ActionTerms(
                scope,
                approval["authorization_id"],
                approval["canonical"],
                approval["fingerprint"],
                approval["wire_digest"],
                approval["policy_digest"],
                approval["issued_at"],
                approval["expires_at"],
            )
            with IGClient(
                config.api_key, config.username, config.password, strict_native=True
            ) as client:
                client.authenticate(bounded=True)
                raw = client._collect_native_capture(
                    MINI.epic, account_id=config.account_id
                )
                capture = _project_capture(raw)
                current = db.execute(
                    "SELECT * FROM mrml_acquisition_api.read_empirical_open(%s,%s)",
                    (intent, operator),
                ).fetchone()
                if current != approval:
                    raise AcquisitionRefused(
                        "Empirical approval changed during capture"
                    )
                now, tick = datetime.now(UTC), monotonic()
                result = evaluate_empirical(
                    canonical_policy=approval["policy_bytes"],
                    action=action,
                    expected_scope=scope,
                    capture=capture,
                    now=now,
                    tick=tick,
                    database_before=action.expires_at,
                )
        return EmpiricalOpenAssessment(
            intent, approval["scope_id"], action, capture, result
        )
