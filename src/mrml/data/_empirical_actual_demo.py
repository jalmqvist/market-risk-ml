"""Actual-demo transport substitution for the existing protected worker."""

from decimal import Decimal
from time import monotonic
from typing import cast
from uuid import UUID

from requests import Session

from mrml.data import _protected_acquisition_diagnostics as diagnostics
from mrml.data._empirical_open_capture import _ReadOnlySyntheticSession
from mrml.data._empirical_open_dispatch import _Continuity
from mrml.data._empirical_open_reconciliation import (
    ProtectedSyntheticEmpiricalOpenReads,
)
from mrml.data._ig_demo_http import _DemoHTTP
from mrml.data._ig_dispatch import _FixtureReply, _FrozenRequest
from mrml.data.ig import IGClient
from mrml.data.protected_acquisition import (
    AcquisitionRefused,
    ProtectedAcquisitionConfig,
)


class ProtectedActualDemoWorker(ProtectedSyntheticEmpiricalOpenReads):
    """Use actual HTTP only when the protected database permits the actual lane."""

    _lane = "connected-demo-actual"

    def __init__(self, config: ProtectedAcquisitionConfig) -> None:
        self._http = _DemoHTTP()
        self._mutation_response: tuple[str, _FixtureReply] | None = None
        super().__init__(config, self._http, None)

    def _client(self) -> IGClient:
        config = self._config
        return IGClient(
            config.api_key,
            config.username,
            config.password,
            session=cast(Session, _ReadOnlySyntheticSession(self._http)),
            strict_native=True,
        )

    def _invoke_mutation(
        self, wire: _FrozenRequest, client: IGClient, clock: _Continuity
    ) -> _FixtureReply | str:
        active = self._continuation
        if (
            active is None
            or active[1] is not client
            or wire.scope.account_id != self._config.account_id
            or client._active_account_id != wire.scope.account_id
        ):
            raise AcquisitionRefused("Original protected demo session required")
        clock.check()
        wall_left = Decimal(str((clock.wall_before - clock.wall).total_seconds()))
        before = float(min(clock.tick_before, Decimal(str(clock.tick)) + wall_left))
        if monotonic() >= before:
            raise AcquisitionRefused("Original demo send deadline elapsed")
        reply = self._http._mutate(
            wire, {"X-IG-API-KEY": self._config.api_key, **client._tokens}, before
        )
        self._mutation_response = (
            (wire.method, reply) if isinstance(reply, _FixtureReply) else None
        )
        return reply

    def _after_dispatch(self, attempt: UUID, principal: UUID, client: IGClient) -> None:
        try:
            super()._after_dispatch(attempt, principal, client)
        finally:
            response, self._mutation_response = self._mutation_response, None
            if response is not None:
                method, reply = response
                operation = {"POST": "OPEN", "DELETE": "CLOSE"}.get(method)
                if operation is not None and reply.status != 200:
                    try:
                        diagnostics.report_mutation_http_error(
                            attempt, operation, reply.status, reply.body
                        )
                    except Exception:
                        pass
