"""Read-only post-dispatch collection for the connected synthetic OPEN."""

import json
import socket
from datetime import UTC, datetime, timedelta
from time import monotonic, sleep
from typing import Any
from uuid import UUID, uuid4

import psycopg

from mrml.data._empirical_open_attribution import (
    EmpiricalOpenAttribution,
    attribute_open,
)
from mrml.data._empirical_open_capture import _ReadOnlySyntheticSession
from mrml.data._empirical_open_dispatch import ProtectedSyntheticEmpiricalDispatch
from mrml.data._empirical_open_evidence import (
    PhysicalRead,
    _decode,
    canonical,
    replay_empirical_open,
)
from mrml.data.ig import IGClient, IGLookupNotFound, IGNativeExposure
from mrml.data.ig_broker_state import IGConfirmation
from mrml.data.ig_empirical_eligibility import ActionTerms, Eligibility
from mrml.data.ig_empirical_policy import APPROVED
from mrml.data.protected_acquisition import (
    AcquisitionRefused,
    ProtectedAcquisitionConfig,
    _operator,
)
from mrml.data.protected_native_evidence import _unique_pairs, digest


def _replay_attribution(
    snapshot: dict[str, Any], action: ActionTerms, eligibility: Eligibility
) -> EmpiricalOpenAttribution:
    confirmation = None
    prior: PhysicalRead | None = None
    anchor = datetime.fromisoformat(snapshot["anchor"])
    deadline = anchor + APPROVED.reconciliation.confirmation_window
    reservations = snapshot["observations"]
    reservation_by_id = {row["id"]: row for row in reservations}
    if len(reservation_by_id) != len(reservations):
        raise AcquisitionRefused("Reused empirical reconciliation reservation")
    used_reservations: set[str] = set()
    used_receipts: set[UUID] = set()
    for index, row in enumerate(snapshot["observations"]):
        raw = row["canonical"]
        if raw is None and row["digest"] is None and row["recorded_at"] is None:
            continue
        if raw is None or row["digest"] is None or row["recorded_at"] is None:
            raise AcquisitionRefused("Incomplete empirical reconciliation observation")
        if digest(raw) != row["digest"]:
            raise AcquisitionRefused("Empirical observation digest mismatch")
        document = json.loads(raw, object_pairs_hook=_unique_pairs)
        if (
            canonical(document) != raw
            or document["contract"] != "empirical-open-observation-v1"
            or any(
                document[key] != snapshot[key]
                for key in ("attempt", "session", "reference")
            )
        ):
            raise AcquisitionRefused("Empirical observation identity mismatch")
        reads = _decode(document["receipts"], tuple[PhysicalRead, ...])
        if not reads or row["id"] != str(reads[-1].request_id):
            raise AcquisitionRefused("Empirical observation reservation mismatch")
        for read in reads:
            timing = read.timing
            reservation_id = str(read.request_id)
            reservation = reservation_by_id.get(reservation_id)
            if (
                reservation is None
                or reservation_id in used_reservations
                or read.receipt_id in used_receipts
                or reservation["scope"] != snapshot["scope"]
                or reservation["attempt"] != snapshot["attempt"]
                or reservation["kind"] != read.kind
                or datetime.fromisoformat(reservation["reserved_at"])
                > timing.started_at
                or timing.received_at > datetime.fromisoformat(row["recorded_at"])
                or datetime.fromisoformat(row["recorded_at"]) >= deadline
                or timing.started_at < anchor
                or timing.received_at >= deadline
                or not anchor <= timing.started_at <= timing.received_at
                or not timing.started_tick <= timing.received_tick
                or timing.received_at - timing.started_at
                >= APPROVED.reconciliation.confirmation_request
                or timing.received_tick - timing.started_tick
                >= APPROVED.reconciliation.confirmation_request.total_seconds()
                or (
                    prior is not None
                    and (
                        prior.timing.received_at > timing.started_at
                        or prior.timing.received_tick > timing.started_tick
                    )
                )
            ):
                raise AcquisitionRefused(
                    "Empirical observation reservation chronology mismatch"
                )
            used_reservations.add(reservation_id)
            used_receipts.add(read.receipt_id)
            prior = read
        kinds = tuple(read.kind for read in reads)
        if kinds == ("confirmation",) and confirmation is None:
            if document["value"] is not None:
                confirmation = _decode(document["value"], IGConfirmation)
        elif kinds == ("session", "accounts", "positions", "working_orders", "session"):
            if confirmation is None:
                return EmpiricalOpenAttribution("unresolved")
            if index != len(snapshot["observations"]) - 1 or used_reservations != set(
                reservation_by_id
            ):
                raise AcquisitionRefused(
                    "Unobserved empirical reconciliation reservation"
                )
            exposure = _decode(document["value"], IGNativeExposure)
            if (
                exposure.account_scope.scope != action.scope
                or exposure.account.account_id != action.scope.account_id
                or exposure.account.active is not True
                or exposure.account.account_type != "CFD"
                or exposure.account.status != "ENABLED"
                or exposure.account_scope.currency != "SEK"
                or exposure.account.currency != "SEK"
            ):
                raise AcquisitionRefused("Empirical inventory scope mismatch")
            for bracket, physical in (
                (exposure.account_timing, reads[1].timing),
                (exposure.positions_timing, reads[2].timing),
                (exposure.working_orders_timing, reads[3].timing),
            ):
                if not (
                    bracket.started_at
                    <= physical.started_at
                    <= physical.received_at
                    <= bracket.received_at
                    and bracket.started_tick
                    <= physical.started_tick
                    <= physical.received_tick
                    <= bracket.received_tick
                ):
                    raise AcquisitionRefused("Empirical inventory receipt mismatch")
            return attribute_open(
                confirmation,
                exposure,
                eligibility,
                snapshot["reference"],
                json.loads(action.canonical)["side"],
            )
        else:
            return EmpiricalOpenAttribution("unresolved")
    if used_reservations != set(reservation_by_id):
        raise AcquisitionRefused("Unobserved empirical reconciliation reservation")
    return EmpiricalOpenAttribution("unresolved")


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
        eligibility = replay_empirical_open(
            result["document"], result["digest"], expected_action=action
        )
        result["attribution"] = _replay_attribution(result, action, eligibility)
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
        tick_anchor = (
            base_tick
            + (datetime.fromisoformat(historical["anchor"]) - base_wall).total_seconds()
        )
        tick_before = base_tick + (before - base_wall).total_seconds()

        def check_window(reads: list[Any]) -> None:
            for read in reads:
                timing = read.timing
                if (
                    timing.started_at < datetime.fromisoformat(historical["anchor"])
                    or timing.started_at > timing.received_at
                    or timing.started_tick > timing.received_tick
                    or timing.received_at >= before
                    or timing.started_tick < tick_anchor
                    or timing.received_tick >= tick_before
                    or timing.received_at - timing.started_at
                    >= rules.confirmation_request
                    or timing.received_tick - timing.started_tick
                    >= rules.confirmation_request.total_seconds()
                ):
                    raise AcquisitionRefused(
                        "Empirical reconciliation request deadline reached"
                    )
            if datetime.now(UTC) >= before or monotonic() >= tick_before:
                raise AcquisitionRefused("Empirical reconciliation window elapsed")

        def reserve(path: str) -> tuple[str, UUID]:
            if (
                client._session_observation is not live
                or datetime.now(UTC) >= before
                or monotonic() >= tick_before
                or datetime.now(UTC) < datetime.fromisoformat(historical["anchor"])
                or monotonic() < tick_anchor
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
            check_window(reads)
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
            check_window(reads)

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
