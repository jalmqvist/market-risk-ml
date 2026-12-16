"""One-shot dispatch into an in-memory synthetic response fixture."""

import hashlib
import json
import os
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from threading import current_thread
from time import monotonic
from typing import Any, cast
from uuid import UUID, uuid4

import psycopg
from psycopg.types.json import Jsonb

from mrml.broker.evidence import Position
from mrml.data._admission_recovery import (
    AdmissionRecoveryPending,
    _locked_marker,
    establish_pending,
)
from mrml.data._empirical_open_capture import (
    ProtectedSyntheticEmpiricalAdmission,
    _AcknowledgedEmpiricalAdmission,
    _ReadOnlySyntheticSession,
    _SyntheticResponses,
)
from mrml.data._empirical_open_evidence import canonical, replay_empirical_open
from mrml.data._ig_dispatch import (
    _acknowledgement,
    _FixtureReply,
    _freeze_request,
    _FrozenRequest,
)
from mrml.data.ig import (
    IGClient,
    IGSessionError,
    IGTransportError,
    _native_wire_object,
    validate_deal_reference,
)
from mrml.data.ig_empirical_policy import APPROVED, empirical_policy_for_digest
from mrml.data.protected_acquisition import (
    AcquisitionRefused,
    ProtectedAcquisitionConfig,
)


@dataclass(frozen=True)
class SyntheticOpenFixture:
    """Preloaded transport outcome with no HTTP client, callback or network path."""

    reply: _FixtureReply | str
    calls: list[_FrozenRequest]

    def _invoke(self, wire: _FrozenRequest) -> _FixtureReply | str:
        self.calls.append(wire)
        return self.reply


@dataclass
class _Continuity:
    wall: datetime
    tick: float
    wall_before: datetime
    tick_before: Decimal
    anchors: tuple[tuple[datetime, float], ...]
    _origin: datetime = field(init=False)
    _minimum: Decimal = field(init=False)
    _maximum: Decimal = field(init=False)

    def __post_init__(self) -> None:
        self._origin = self.wall
        offsets = [
            self._offset(wall, tick)
            for wall, tick in (*self.anchors, (self.wall, self.tick))
        ]
        self._minimum, self._maximum = min(offsets), max(offsets)
        self._check_width(self._minimum, self._maximum)

    def _offset(self, wall: datetime, tick: float) -> Decimal:
        return Decimal((wall - self._origin) // timedelta(microseconds=1)).scaleb(
            -6
        ) - Decimal(str(tick))

    @staticmethod
    def _check_width(minimum: Decimal, maximum: Decimal) -> None:
        tolerance = Decimal(
            APPROVED.timing.elapsed_disagreement // timedelta(microseconds=1)
        ).scaleb(-6)
        if maximum - minimum >= tolerance:
            raise AcquisitionRefused("Original empirical clock or deadline refused")

    def observe(self, wall: datetime, tick: float) -> None:
        if (
            not self.wall <= wall < self.wall_before
            or not Decimal(str(self.tick)) <= Decimal(str(tick)) < self.tick_before
        ):
            raise AcquisitionRefused("Original empirical clock or deadline refused")
        offset = self._offset(wall, tick)
        minimum, maximum = min(self._minimum, offset), max(self._maximum, offset)
        self._check_width(minimum, maximum)
        self._minimum, self._maximum = minimum, maximum
        self.wall, self.tick = wall, tick

    def check(self) -> None:
        self.observe(datetime.now(UTC), monotonic())


def _report_preflight_failure(attempt: UUID, phase: str, clock: _Continuity) -> None:
    # The protected daemon disables all Python logging, including dependencies.
    # Emit only worker-generated identifiers, constant phase labels and timing.
    try:
        remaining = int((float(clock.tick_before) - monotonic()) * 1000)
        message = f"dispatch attempt={attempt} phase={phase} remaining_ms={remaining}\n"
        os.write(2, message.encode("ascii"))
    except OSError:
        pass  # Diagnostics must not change the original refusal.


class ProtectedSyntheticEmpiricalDispatch(ProtectedSyntheticEmpiricalAdmission):
    """Continue only inside the original peer-checked acknowledged admission."""

    def __init__(
        self,
        config: ProtectedAcquisitionConfig,
        responses: _SyntheticResponses,
        mutation: SyntheticOpenFixture | None,
    ) -> None:
        super().__init__(config, responses)
        if self._lane == "connected-demo-actual" and mutation is None:
            self._mutation = None
            return
        if (
            type(mutation) is not SyntheticOpenFixture
            or type(mutation.calls) is not list
        ):
            raise TypeError("An in-memory synthetic OPEN fixture is required")
        reply = mutation.reply
        if type(reply) is _FixtureReply:
            if (
                type(reply.body) is not bytes
                or len(reply.body) > 65536
                or type(reply.status) is not int
            ):
                raise TypeError("Invalid in-memory synthetic OPEN response")
        elif type(reply) is not str:
            raise TypeError("Invalid in-memory synthetic OPEN outcome")
        self._mutation = mutation

    def _invoke_mutation(
        self, wire: _FrozenRequest, client: IGClient, clock: _Continuity
    ) -> _FixtureReply | str:
        if self._lane != "connected-synthetic" or self._mutation is None:
            raise AcquisitionRefused("Synthetic mutation authority required")
        return self._mutation._invoke(wire)

    @staticmethod
    def _phase(
        db: psycopg.Connection, binding: dict[str, Any], stage: str, payload: Any = None
    ) -> str | None:
        row = db.execute(
            "SELECT mrml_acquisition_api.empirical_dispatch_phase(%s,%s,%s)",
            (Jsonb(binding), stage, Jsonb(payload)),
        ).fetchone()
        return row[0] if row is not None else None

    def _dispatch_commit(self, db: psycopg.Connection, stage: str) -> None:
        self._acknowledge(db)

    def _transaction(self) -> psycopg.Connection:
        db = self._connect()
        try:
            db.execute("BEGIN ISOLATION LEVEL READ COMMITTED")
            db.execute("SET LOCAL synchronous_commit = on")
            db.execute("SET LOCAL idle_in_transaction_session_timeout = '4s'")
        except BaseException:
            db.close()
            raise
        return db

    def _after_admission(
        self, receipt: _AcknowledgedEmpiricalAdmission, client: IGClient
    ) -> None:
        active = self._continuation
        if active is None or active[0] is not receipt or active[1] is not client:
            raise AcquisitionRefused("Original acknowledged worker required")
        _, _, assessment, now, tick = active
        live = client._session_observation
        if live is not assessment.capture.session:
            raise AcquisitionRefused("Original authenticated session required")
        process, thread = os.getpid(), current_thread()
        transport = cast(_ReadOnlySyntheticSession, client._session)
        reads = tuple(transport.reads)
        capture = assessment.capture
        brackets = (
            capture.acquisition,
            *(binding.timing for binding in capture.observations),
            *(read.timing for read in reads),
        )
        clock = _Continuity(
            now,
            tick,
            receipt.valid_before,
            receipt.monotonic_before,
            (
                (live.authenticated_at, live.authenticated_tick),
                *(
                    point
                    for frame in brackets
                    for point in (
                        (frame.started_at, frame.started_tick),
                        (frame.received_at, frame.received_tick),
                    )
                ),
            ),
        )

        def verify_worker() -> None:
            if (
                process != os.getpid()
                or thread is not current_thread()
                or self._continuation is not active
                or client._session_observation is not live
            ):
                raise AcquisitionRefused("Original empirical worker or session changed")
            clock.check()

        verify_worker()
        prior = assessment.predecessor
        position = (
            Position(
                prior["deal"],
                prior["instrument"],
                prior["side"],
                Decimal(prior["quantity"]),
            )
            if prior is not None
            else None
        )
        try:
            policy = empirical_policy_for_digest(receipt.action.policy_sha256)
            wire = _freeze_request(
                receipt.action.scope,
                self._config.account_id,
                receipt.action.canonical,
                receipt.action.fingerprint,
                predecessor=position,
                policy_version=policy.version,
            )
        except ValueError:
            raise AcquisitionRefused("Unrecognized empirical policy or wire") from None
        if wire.digest != receipt.action.wire_sha256:
            raise AcquisitionRefused("Exact approved wire unavailable")
        attempt, worker = uuid4(), uuid4()
        directory = self._config.state_directory
        info = directory.lstat()

        with _locked_marker(self._pending) as (marker, check_marker):
            if marker is None:
                raise AcquisitionRefused(
                    "Original empirical recovery context unavailable"
                )
            binding = {
                "scope": str(receipt.scope),
                "decision": str(receipt.decision),
                "intent": str(assessment.intent_id),
                "approval": str(receipt.approval),
                "principal": marker["principal"],
                "acquisition": str(receipt.acquisition),
                "attestation": str(receipt.attestation),
                "claim": str(receipt.claim),
                "reservation": str(receipt.reservation),
                "hold": str(receipt.hold),
                "admission_xid": receipt.transaction,
                "admission_marker": marker,
                "session": str(live.generation),
                "policy": str(receipt.policy_id),
                "policy_digest": receipt.action.policy_sha256,
                "fingerprint": receipt.action.fingerprint,
                "wire": wire.digest,
                "deadline": receipt.valid_before.isoformat(),
                "account": self._config.account_id,
                "state_device": info.st_dev,
                "state_inode": info.st_ino,
                "attempt": str(attempt),
                "worker": str(worker),
            }
            if self._lane != "connected-synthetic":
                binding["lane"] = self._lane
            ownership = directory / f"dispatch-{assessment.intent_id}.json"
            with self._transaction() as db:
                document = self._phase(db, binding, "verify")
                verify_worker()
                check_marker()
                if document is None:
                    raise AcquisitionRefused(
                        "Exact durable empirical evidence unavailable"
                    )
                replay_empirical_open(
                    document,
                    marker["sha256"],
                    expected_action=receipt.action,
                    capture=assessment.capture,
                    reads=reads,
                    predecessor=prior,
                    lane=self._lane,
                )
                establish_pending(ownership, binding)
                binding["fence_xid"] = self._phase(db, binding, "fence")
                verify_worker()
                self._commit_phase(db, "fence")
            verify_worker()
            if len(reads) > APPROVED.reconciliation.rolling_reads:
                raise AcquisitionRefused("Empirical preflight read budget exhausted")
            with self._transaction() as db:
                self._phase(db, binding, "verify")
                verify_worker()
                binding["marker_xid"] = self._phase(db, binding, "mark")
                verify_worker()
                try:
                    self._commit_phase(db, "marker")
                except Exception:
                    if self._lane == "connected-demo-actual":
                        _report_preflight_failure(attempt, "marker_commit", clock)
                    raise
            phase = "continuity"
            try:
                verify_worker()

                # An additional authenticated session read independently confirms
                # current broker identity. Original flat inventory
                # and market evidence keep their original, tighter deadlines.
                preflight_started_wall, preflight_started_tick = (
                    datetime.now(UTC),
                    monotonic(),
                )
                transport.preflight_enabled = True
                transport.read_before = float(clock.tick_before)
                phase = "session"
                currency = client._check_execution_session(
                    self._config.account_id,
                    live,
                    confirm_client=True,
                    require_dealing=True,
                )
                phase = "timing"
                preflight = transport.reads[-1]
                clock.observe(preflight_started_wall, preflight_started_tick)
                clock.observe(
                    preflight.timing.started_at, preflight.timing.started_tick
                )
                clock.observe(
                    preflight.timing.received_at, preflight.timing.received_tick
                )
                verify_worker()
                if currency != "SEK" or (
                    preflight.kind != "preflight"
                    or monotonic() - preflight_started_tick
                    >= APPROVED.timing.request.total_seconds()
                    or datetime.now(UTC) - preflight_started_wall
                    >= APPROVED.timing.request
                ):
                    raise AcquisitionRefused(
                        "Empirical immediate session preflight refused"
                    )
                phase = "preflight_sql"
                with self._transaction() as db:
                    self._phase(
                        db,
                        binding,
                        "preflight",
                        [
                            json.loads(canonical(preflight))
                            | {
                                "session": str(live.generation),
                                "account": self._config.account_id,
                                "currency": currency,
                                "dealing_enabled": live.dealing_enabled,
                                "entitlement_source": "login_v2",
                                "identity_source": "session_v1",
                            }
                        ],
                    )
                    phase = "continuity"
                    verify_worker()
                    phase = "preflight_commit"
                    self._commit_phase(db, "preflight")
            except Exception as error:
                if isinstance(error, IGTransportError):
                    phase = "transport"
                elif isinstance(error, IGSessionError):
                    phase = "session_validation"
                if self._lane == "connected-demo-actual":
                    _report_preflight_failure(attempt, phase, clock)
                raise
            with (
                _locked_marker(ownership) as (owner, check_owner),
                self._transaction() as db,
            ):
                if owner != {
                    key: value
                    for key, value in binding.items()
                    if key not in ("fence_xid", "marker_xid")
                }:
                    raise AcquisitionRefused(
                        "Original empirical dispatch ownership unavailable"
                    )
                if self._phase(db, binding, "send") != document:
                    raise AcquisitionRefused(
                        "Original empirical pre-send evidence changed"
                    )
                check_owner()
                check_marker()
                verify_worker()
                reply = self._invoke_mutation(wire, client, clock)
                self._phase(
                    db,
                    binding,
                    "outcome",
                    self._outcome(
                        reply,
                        wire,
                        open_reference=prior["confirmation"]["returned_reference"]
                        if prior
                        else None,
                    ),
                )
                self._commit_phase(db, "outcome")
        # From this point the live session can only be used for reconciliation.
        self._continuation = None
        self._after_dispatch(attempt, UUID(marker["principal"]), client)

    def _after_dispatch(self, attempt: UUID, principal: UUID, client: IGClient) -> None:
        """End the default dispatch checkpoint without reading broker evidence."""

    def _commit_phase(self, db: psycopg.Connection, stage: str) -> None:
        try:
            self._dispatch_commit(db, stage)
        except (OSError, psycopg.Error):
            raise AdmissionRecoveryPending(
                f"Empirical dispatch {stage} acknowledgement unavailable"
            ) from None

    @staticmethod
    def _outcome(
        reply: _FixtureReply | str,
        wire: _FrozenRequest,
        *,
        open_reference: str | None = None,
    ) -> dict[str, Any]:
        if isinstance(reply, str):
            return {
                "outcome": reply
                if reply in ("refused", "timeout", "lost_response")
                else "unknown"
            }
        response = {
            "status": reply.status,
            "sha256": hashlib.sha256(reply.body).hexdigest(),
        }
        if reply.status != 200:
            return response | {"outcome": "unknown"}
        try:
            reference = _acknowledgement(reply, wire)
            if reference is not None:
                return response | {"outcome": "acknowledged", "reference": reference}
            if len(reply.body) <= 1024:
                data = json.loads(reply.body, object_pairs_hook=_native_wire_object)
                if (
                    isinstance(data, dict)
                    and set(data) == {"dealReference"}
                    and isinstance(data["dealReference"], str)
                ):
                    if wire.operation == "CLOSE":
                        reference = data["dealReference"]
                        validate_deal_reference(reference)
                        if reference != open_reference:
                            return response | {
                                "outcome": "acknowledged",
                                "reference": reference,
                            }
                    return response | {"outcome": "reference_mismatch"}
        except ValueError:
            pass
        return response | {"outcome": "malformed"}
