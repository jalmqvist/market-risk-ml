"""Read-only post-dispatch collection for the connected synthetic OPEN."""

import json
import socket
from datetime import UTC, datetime, timedelta
from time import monotonic, sleep
from typing import Any
from uuid import UUID, uuid4

import psycopg

from mrml.data._empirical_open_capture import _ReadOnlySyntheticSession
from mrml.data._empirical_open_dispatch import ProtectedSyntheticEmpiricalDispatch
from mrml.data._empirical_open_evidence import _decode, canonical, replay_empirical_open
from mrml.data.ig import IGClient, IGLookupNotFound
from mrml.data.ig_empirical_eligibility import ActionTerms
from mrml.data.ig_empirical_policy import APPROVED
from mrml.data.protected_acquisition import (
    AcquisitionRefused,
    ProtectedAcquisitionConfig,
    _operator,
)


class HistoricalEmpiricalOpen:
    """Peer-scoped historical readback without an admission or broker client."""

    def __init__(self, config: ProtectedAcquisitionConfig) -> None:
        self._config = config
        self._operators = dict(config.operators)

    def inspect(self, attempt: UUID, peer: socket.socket) -> dict[str, Any]:
        return self._historical(attempt, _operator(peer, self._operators))

    def _historical(self, attempt: UUID, principal: UUID) -> dict[str, Any]:
        with psycopg.connect(
            self._config.database_dsn,
            autocommit=True,
            connect_timeout=5,
            options="-c statement_timeout=5000 -c lock_timeout=4000",
        ) as db:
            row = db.execute(
                "SELECT mrml_acquisition_api.empirical_reconciliation_snapshot"
                "(%s,%s,%s)",
                (attempt, principal, self._config.account_id),
            ).fetchone()
        if row is None or not isinstance(row[0], dict):
            raise AcquisitionRefused("Exact historical empirical attempt unavailable")
        result = row[0]
        action = _decode(json.loads(result["document"])["action"], ActionTerms)
        if (
            str(action.authorization) != result["authorization"]
            or action.fingerprint != result["fingerprint"]
            or action.wire_sha256 != result["wire"]
            or action.policy_sha256 != result["policy_digest"]
            or action.scope.account_id != self._config.account_id
        ):
            raise AcquisitionRefused("Exact historical empirical approval unavailable")
        replay_empirical_open(
            result["document"], result["digest"], expected_action=action
        )
        return result


class ProtectedSyntheticEmpiricalOpenReads(ProtectedSyntheticEmpiricalDispatch):
    """Continue with budgeted reads after retiring the mutation continuation."""

    def _after_dispatch(self, attempt: UUID, principal: UUID, client: IGClient) -> None:
        historical = HistoricalEmpiricalOpen(self._config)._historical(
            attempt, principal
        )
        live = client._session_observation
        if self._continuation is not None or (
            live is None or str(live.generation) != historical["session"]
        ):
            raise AcquisitionRefused("Original reconciliation session unavailable")
        reference = historical["reference"]
        allowed = {
            f"/confirms/{reference}": "confirmation",
            "/session": "session",
            "/accounts": "accounts",
            "/positions": "positions",
            "/workingorders": "working_orders",
        }
        transport: object = client._session
        if type(transport) is not _ReadOnlySyntheticSession:
            raise AcquisitionRefused("Synthetic reconciliation transport required")
        account = self._config.account_id
        rules = APPROVED.reconciliation
        before = (
            datetime.fromisoformat(historical["anchor"]) + rules.confirmation_window
        )
        base_wall, base_tick = datetime.now(UTC), monotonic()
        tick_before = base_tick + (before - base_wall).total_seconds()

        def reserve(path: str) -> tuple[str, UUID]:
            if (
                client._session_observation is not live
                or datetime.now(UTC) >= before
                or monotonic() >= tick_before
                or path not in allowed
            ):
                raise AcquisitionRefused("Empirical reconciliation read refused")
            identity = uuid4()
            with self._connect() as db:
                db.execute("SET synchronous_commit = on")
                db.execute(
                    "SELECT mrml_acquisition_api.reserve_empirical_reconciliation_read"
                    "(%s,%s,%s,%s,%s)",
                    (attempt, principal, account, identity, allowed[path]),
                )
            return allowed[path], identity

        def record(value: Any, start: int) -> None:
            reads = transport.reads[start:]
            if not reads or client._session_observation is not live:
                raise AcquisitionRefused("Incomplete empirical reconciliation receipt")
            document = canonical(
                {
                    "contract": "empirical-open-observation-v1",
                    "attempt": attempt,
                    "reference": reference,
                    "session": live.generation,
                    "last_kind": reads[-1].kind,
                    "receipts": tuple(reads),
                    "value": value,
                }
            )
            with self._connect() as db:
                db.execute("SET synchronous_commit = on")
                db.execute(
                    "SELECT mrml_acquisition_api."
                    "record_empirical_reconciliation_observation"
                    "(%s,%s,%s,%s,%s)",
                    (attempt, principal, account, reads[-1].request_id, document),
                )

        transport.reserve_reconciliation = reserve
        try:
            for index in range(rules.confirmation_gets):
                start = len(transport.reads)
                wall, tick = datetime.now(UTC), monotonic()
                try:
                    confirmation = client._read_confirmation(reference)
                except IGLookupNotFound:
                    confirmation = None
                if (
                    not wall <= datetime.now(UTC) < before
                    or not tick <= monotonic() < tick_before
                    or datetime.now(UTC) - wall >= rules.confirmation_request
                    or monotonic() - tick >= rules.confirmation_request.total_seconds()
                ):
                    raise AcquisitionRefused("Empirical confirmation deadline reached")
                record(confirmation, start)
                if confirmation is not None and confirmation.deal_status in {
                    "ACCEPTED",
                    "REJECTED",
                }:
                    break
                if index + 1 == rules.confirmation_gets or (
                    datetime.now(UTC) + rules.confirmation_spacing >= before
                ):
                    return
                sleep(rules.confirmation_spacing / timedelta(seconds=1))
            start = len(transport.reads)
            exposure = client.get_native_exposure(account_id=account)
            record(exposure, start)
        except psycopg.Error:
            raise AcquisitionRefused(
                "Protected empirical read persistence refused"
            ) from None
        finally:
            transport.reserve_reconciliation = None
