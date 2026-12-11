"""Protected read-only bridge from empirical approval to native eligibility."""

import json
import os
import socket
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from time import monotonic
from typing import Any, Protocol, cast
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from requests import Session
from requests.exceptions import RequestException

from mrml.broker.evidence import Scope
from mrml.data._admission_recovery import (
    AdmissionRecoveryPending,
    _locked_directory,
    _locked_marker,
    establish_pending,
    sync_directory,
)
from mrml.data._empirical_open_evidence import (
    PhysicalRead as _PhysicalRead,
)
from mrml.data._empirical_open_evidence import (
    canonical as _canonical,
)
from mrml.data._empirical_open_evidence import (
    decode_close_predecessor,
    replay_empirical_open,
)
from mrml.data._ig_demo_http import _DemoHTTP
from mrml.data.ig import (
    DEMO_GATEWAY,
    IGClient,
    IGError,
    IGNativeExposure,
    _IGNativeCapture,
)
from mrml.data.ig_empirical_eligibility import (
    ActionTerms,
    Eligibility,
    EmpiricalCapture,
    ObservationBinding,
    evaluate_empirical,
)
from mrml.data.ig_empirical_policy import APPROVED, decode_empirical_policy
from mrml.data.ig_eurusd_mini import MINI
from mrml.data.ig_native_market import IGReadTiming
from mrml.data.protected_acquisition import (
    AcquisitionRefused,
    ProtectedAcquisitionConfig,
    ProtectedAcquisitionService,
    _operator,
)
from mrml.data.protected_native_evidence import digest


def _project_capture(
    raw: _IGNativeCapture, receipts: dict[str, UUID] | None = None
) -> EmpiricalCapture:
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
    if receipts is None:
        receipts = {
            kind: uuid4()
            for kind in ("account", "market_v2", "quote", "positions", "orders")
        }
    v4_receipt = receipts["quote"]
    observations = tuple(
        ObservationBinding(kind, receipt, scope, raw.session.generation, bracket)
        for kind, receipt, bracket in (
            ("account", receipts["account"], raw.account.timing),
            ("market_v2", receipts["market_v2"], raw.market_v2_timing),
            ("quote", v4_receipt, raw.market_v4_timing),
            ("fx", v4_receipt, raw.market_v4_timing),
            ("positions", receipts["positions"], raw.positions_timing),
            ("orders", receipts["orders"], raw.orders_timing),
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
    predecessor: dict[str, Any] | None = None


class ProtectedEmpiricalOpenCapture(ProtectedAcquisitionService):
    """Assess one issuer-approved OPEN in the isolated process, without admission."""

    _lane = "connected-synthetic"

    def assess(self, intent: UUID, peer: socket.socket) -> EmpiricalOpenAssessment:
        if type(intent) is not UUID:
            raise AcquisitionRefused(
                "Protected empirical capture requires an intent UUID"
            )
        operator = _operator(peer, self._operators)
        try:
            with self._lock, _locked_directory(self._config.state_directory):
                self._require_clear_state()
                with self._capture(intent, operator) as (assessment, *_):
                    return assessment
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

    @contextmanager
    def _capture(
        self, intent: UUID, operator: UUID, *, close: bool = False
    ) -> Iterator[
        tuple[EmpiricalOpenAssessment, IGClient, dict[str, Any], datetime, float]
    ]:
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
            lane = self._lane
            installed = db.execute(
                "SELECT to_regprocedure("
                "'mrml_acquisition_api.empirical_dispatch_lane(uuid,uuid)') IS NOT NULL"
                " AS lane_api"
            ).fetchone()
            if installed and installed["lane_api"]:
                row = db.execute(
                    "SELECT mrml_acquisition_api.empirical_dispatch_lane(%s,%s)"
                    " AS lane",
                    (intent, operator),
                ).fetchone()
                if approval is not None and (row is None or row["lane"] != lane):
                    raise AcquisitionRefused(
                        "Protected empirical evidence lane refused"
                    )
            elif lane != "connected-synthetic":
                raise AcquisitionRefused("Actual demo execution authority unavailable")

            if (
                approval is None
                or approval["account_id"] != scope.account_id
                or json.loads(approval["canonical"])["operation"]
                != ("CLOSE" if close else "OPEN")
            ):
                raise AcquisitionRefused("Exact empirical action approval unavailable")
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

            def read_predecessor() -> dict[str, Any]:
                row = db.execute(
                    "SELECT mrml_acquisition_api.read_empirical_close_predecessor"
                    "(%s,%s) AS binding",
                    (intent, operator),
                ).fetchone()
                if row is None or not isinstance(row["binding"], dict):
                    raise AcquisitionRefused(
                        "Exact empirical CLOSE predecessor unavailable"
                    )
                return row["binding"]

            predecessor = read_predecessor() if close else None
            credit = None
            with self._client() as client:
                if close or lane != "connected-synthetic":
                    transport: object = client._session
                    if type(transport) is not _ReadOnlySyntheticSession:
                        raise AcquisitionRefused(
                            "Protected empirical receipt transport required"
                        )
                    credit = uuid4()
                    started_at, started_tick = datetime.now(UTC), monotonic()
                    db.execute("SET synchronous_commit = on")
                    reserved = db.execute(
                        "SELECT mrml_acquisition_api.reserve_empirical_close_capture"
                        "(%s,%s,%s) AS deadline",
                        (intent, operator, credit),
                    ).fetchone()
                    if reserved is None or reserved["deadline"] is None:
                        raise AcquisitionRefused(
                            "CLOSE capture read credit unavailable"
                        )
                    transport.close_read_deadline = (
                        min(reserved["deadline"], started_at + timedelta(seconds=20)),
                        started_tick + 20,
                    )
                client.authenticate(bounded=True)
                if isinstance(client._session, _ReadOnlySyntheticSession):
                    client._session.read_before = (
                        monotonic() + APPROVED.timing.acquisition.total_seconds()
                    )
                try:
                    raw = client._collect_native_capture(
                        MINI.epic, account_id=config.account_id
                    )
                finally:
                    if isinstance(client._session, _ReadOnlySyntheticSession):
                        client._session.read_before = None
                capture = _project_capture(raw, self._capture_receipts(client))
                current = db.execute(
                    "SELECT * FROM mrml_acquisition_api.read_empirical_open(%s,%s)",
                    (intent, operator),
                ).fetchone()
                if current != approval or (close and read_predecessor() != predecessor):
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
                    predecessor=decode_close_predecessor(predecessor)
                    if predecessor
                    else None,
                )
                assessment = EmpiricalOpenAssessment(
                    intent, approval["scope_id"], action, capture, result, predecessor
                )
                yield assessment, client, approval | {"read_credit": credit}, now, tick

    def _capture_receipts(self, client: IGClient) -> dict[str, UUID] | None:
        return None

    def _client(self) -> IGClient:
        config = self._config
        return IGClient(
            config.api_key, config.username, config.password, strict_native=True
        )


class _SyntheticResponses(Protocol):
    def request(self, method: str, url: str, **kwargs: Any) -> Any: ...


class _ReadOnlySyntheticSession:
    """An ordered test response source with no default HTTP implementation."""

    _routes = (
        ("authentication", "POST", "/session"),
        ("session_before", "GET", "/session"),
        ("account", "GET", "/accounts"),
        ("market_v2", "GET", f"/markets/{MINI.epic}"),
        ("quote", "GET", f"/markets/{MINI.epic}"),
        ("positions", "GET", "/positions"),
        ("orders", "GET", "/workingorders"),
        ("session_after", "GET", "/session"),
    )

    def __init__(self, source: _SyntheticResponses) -> None:
        self._source = source
        self.reads: list[_PhysicalRead] = []
        self.preflight_enabled = False
        self.read_before: float | None = None
        self.close_read_deadline: tuple[datetime, float] | None = None
        self.reserve_reconciliation: Callable[[str], tuple[str, UUID]] | None = None

    def request(self, method: str, url: str, **kwargs: Any) -> Any:
        if self.close_read_deadline is not None:
            wall_before, tick_before = self.close_read_deadline
            if datetime.now(UTC) >= wall_before or monotonic() >= tick_before:
                raise AcquisitionRefused("Original CLOSE capture read credit expired")
        index = len(self.reads)
        request = uuid4()
        if index > len(self._routes) and self.reserve_reconciliation is not None:
            if method != "GET" or not url.startswith(DEMO_GATEWAY + "/"):
                raise AcquisitionRefused("Empirical reconciliation is read-only")
            path = url.removeprefix(DEMO_GATEWAY)
            kind, request = self.reserve_reconciliation(path)
            expected_method = "GET"
        elif index == len(self._routes) and self.preflight_enabled:
            self.preflight_enabled = False
            kind, expected_method, path = ("preflight", "GET", "/session")
        elif index < len(self._routes):
            kind, expected_method, path = self._routes[index]
        else:
            raise AcquisitionRefused("Unexpected repeat or excess synthetic read")
        if (method, url) != (expected_method, DEMO_GATEWAY + path):
            raise AcquisitionRefused("Synthetic acquisition route refused")
        version = kwargs["headers"]["VERSION"]
        if (kind == "market_v2" and version != "2") or (
            kind == "quote" and version != "4"
        ):
            raise AcquisitionRefused("Synthetic market version refused")
        started_at, started_tick = datetime.now(UTC), monotonic()
        if isinstance(self._source, _DemoHTTP):
            deadlines = [
                deadline
                for deadline in (
                    self.read_before,
                    self.close_read_deadline[1]
                    if self.close_read_deadline is not None
                    else None,
                )
                if deadline is not None
            ]
            if deadlines:
                kwargs["protected_before"] = min(deadlines)
        response = self._source.request(method, url, **kwargs)
        timing = IGReadTiming(started_at, datetime.now(UTC), started_tick, monotonic())
        self.reads.append(_PhysicalRead(kind, request, uuid4(), timing))
        return response

    def bindings(self) -> dict[str, UUID]:
        if len(self.reads) != len(self._routes):
            raise AcquisitionRefused("Incomplete synthetic request provenance")
        previous = self.reads[0].timing
        for read in self.reads[1:]:
            timing = read.timing
            if (
                previous.received_at > timing.started_at
                or previous.received_tick > timing.started_tick
                or timing.started_at > timing.received_at
                or timing.started_tick > timing.received_tick
            ):
                raise AcquisitionRefused("Synthetic transport chronology refused")
            previous = timing
        return {read.kind: read.receipt_id for read in self.reads}


@dataclass(frozen=True, repr=False)
class _AcknowledgedEmpiricalAdmission:
    decision: UUID
    scope: UUID
    approval: UUID
    claim: UUID
    reservation: UUID
    acquisition: UUID
    attestation: UUID
    hold: UUID
    transaction: str
    valid_before: datetime
    monotonic_before: Decimal
    gate_revision: int
    action: ActionTerms
    policy_id: UUID


class ProtectedSyntheticEmpiricalAdmission(ProtectedEmpiricalOpenCapture):
    """Internal synthetic worker. A positive commit is observed inside the session."""

    def __init__(
        self, config: ProtectedAcquisitionConfig, responses: _SyntheticResponses
    ) -> None:
        super().__init__(config)
        self._responses = responses
        self._continuation: (
            tuple[
                _AcknowledgedEmpiricalAdmission,
                IGClient,
                EmpiricalOpenAssessment,
                datetime,
                float,
            ]
            | None
        ) = None

    def _capture_receipts(self, client: IGClient) -> dict[str, UUID]:
        transport = cast(_ReadOnlySyntheticSession, client._session)
        return transport.bindings()

    def _client(self) -> IGClient:
        # Only the synthetic response source sees these fixture credentials.
        return IGClient(
            "synthetic",
            "synthetic",
            "synthetic",
            session=cast(Session, _ReadOnlySyntheticSession(self._responses)),
            strict_native=True,
        )

    def _admit_close(self, intent: UUID, peer: socket.socket) -> None:
        self._admit(intent, peer, close=True)

    def _archive_open_marker(self, intent: UUID, operator: UUID) -> None:
        with self._connect() as db:
            if self._pending.exists():
                source = self._pending
            else:
                prior = db.execute(
                    "SELECT mrml_acquisition_api.read_empirical_close_predecessor"
                    "(%s,%s)",
                    (intent, operator),
                ).fetchone()
                if prior is None or prior[0] is None:
                    raise AdmissionRecoveryPending(
                        "Exact resolved OPEN marker required"
                    )
                opening = UUID(prior[0]["intent"])
                source = self._pending.with_name(
                    f"resolved-empirical-open-{opening}.json"
                )
            with _locked_marker(source) as (marker, check):
                if (
                    marker is None
                    or marker.get("version") != 5
                    or marker.get("operation", "OPEN") != "OPEN"
                ):
                    raise AdmissionRecoveryPending(
                        "Exact resolved OPEN marker required"
                    )
                info = self._config.state_directory.lstat()
                if (marker.get("state_device"), marker.get("state_inode")) != (
                    info.st_dev,
                    info.st_ino,
                ):
                    raise AdmissionRecoveryPending(
                        "Exact OPEN marker directory required"
                    )
                try:
                    opening = UUID(marker["intent"])
                except (KeyError, ValueError, TypeError, AttributeError):
                    raise AdmissionRecoveryPending(
                        "Exact OPEN marker identity required"
                    ) from None
                owner_path = self._pending.with_name(f"dispatch-{opening}.json")
                archive = self._pending.with_name(
                    f"resolved-empirical-open-{opening}.json"
                )
                with _locked_marker(owner_path) as (ownership, check_owner):
                    verified = db.execute(
                        "SELECT mrml_acquisition_api.archive_empirical_open_marker"
                        "(%s,%s,%s,%s)",
                        (intent, operator, Jsonb(marker), Jsonb(ownership)),
                    ).fetchone()
                    if verified != (True,):
                        raise AdmissionRecoveryPending(
                            "Exact authoritative OPEN resolution required"
                        )
                    check_owner()
                    check()
                    if source == archive:
                        return
                    try:
                        os.link(source, archive, follow_symlinks=False)
                    except FileExistsError:
                        check(archive, linked=True)
                    sync_directory(archive.parent)
                    check(archive, linked=True)
                    check(source, linked=True)
                    source.unlink()
                    sync_directory(archive.parent)

    def _admit(self, intent: UUID, peer: socket.socket, *, close: bool = False) -> None:
        if type(intent) is not UUID:
            raise AcquisitionRefused(
                "Protected empirical admission requires an intent UUID"
            )
        operator = _operator(peer, self._operators)
        try:
            with self._lock, _locked_directory(self._config.state_directory):
                if close:
                    self._archive_open_marker(intent, operator)
                self._require_clear_state()
                with self._capture(intent, operator, close=close) as (
                    assessment,
                    client,
                    approval,
                    now,
                    tick,
                ):
                    transport = cast(_ReadOnlySyntheticSession, client._session)
                    receipt = self._commit(
                        assessment,
                        operator,
                        approval,
                        now,
                        tick,
                        tuple(transport.reads),
                    )
                    if (
                        datetime.now(UTC) >= receipt.valid_before
                        or Decimal(str(monotonic())) >= receipt.monotonic_before
                    ):
                        raise AcquisitionRefused(
                            "Empirical admission expired after commit"
                        )
                    self._continuation = (receipt, client, assessment, now, tick)
                    try:
                        self._after_admission(receipt, client)
                    finally:
                        self._continuation = None
        except (OSError, psycopg.Error, IGError, RequestException):
            raise AcquisitionRefused(
                "Protected empirical admission unavailable"
            ) from None

    def _after_admission(
        self, receipt: _AcknowledgedEmpiricalAdmission, client: IGClient
    ) -> None:
        """End this checkpoint inside the original session, without a public receipt."""

    def _connect(self) -> psycopg.Connection:
        return psycopg.connect(
            self._config.database_dsn,
            autocommit=True,
            connect_timeout=5,
            options="-c statement_timeout=5000 -c lock_timeout=4000",
        )

    @staticmethod
    def _acknowledge(db: psycopg.Connection) -> None:
        if db.execute("COMMIT").statusmessage != "COMMIT":
            raise AcquisitionRefused("Empirical transaction rolled back")

    def _inspect_admission(self, scope: UUID, peer: socket.socket) -> str:
        operator = _operator(peer, self._operators)
        with self._lock, _locked_directory(self._config.state_directory):
            with _locked_marker(self._pending) as (record, check):
                if (
                    record is None
                    or record.get("version") != 5
                    or record.get("scope") != str(scope)
                    or record.get("principal") != str(operator)
                ):
                    raise AdmissionRecoveryPending(
                        "Exact empirical recovery context required"
                    )
                with self._connect() as db:
                    outcome = db.execute(
                        "SELECT mrml_acquisition_api.inspect_empirical_hold(%s,%s,%s)",
                        (scope, UUID(record["hold"]), Jsonb(record)),
                    ).fetchone()
                check()
                if not outcome or outcome[0] is None:
                    raise AdmissionRecoveryPending(
                        "Empirical recovery state unavailable"
                    )
                return str(outcome[0])

    def _commit(
        self,
        assessment: EmpiricalOpenAssessment,
        operator: UUID,
        approval: dict[str, Any],
        now: datetime,
        tick: float,
        physical_reads: tuple[_PhysicalRead, ...],
    ) -> _AcknowledgedEmpiricalAdmission:
        result = assessment.eligibility
        if (
            not result.eligible
            or result.valid_before is None
            or result.monotonic_before is None
        ):
            raise AcquisitionRefused("Empirical eligibility refused")
        remaining = result.monotonic_before - Decimal(str(tick))
        deadline = min(
            result.valid_before,
            now + timedelta(microseconds=int(remaining * 1_000_000)),
        )
        with self._connect() as db:
            db.execute("BEGIN ISOLATION LEVEL READ COMMITTED")
            db.execute("SET LOCAL synchronous_commit = on")
            db.execute("SET LOCAL timezone = 'UTC'")
            identity = db.execute(
                "SELECT pg_current_xact_id()::text, pg_backend_pid()"
            ).fetchone()
            assert identity is not None
            xid, backend = identity
            ids = {
                k: uuid4()
                for k in (
                    "hold",
                    "decision",
                    "claim",
                    "reservation",
                    "attestation",
                    "acquisition",
                )
            }
            info = self._config.state_directory.lstat()
            manifest = {
                "state_device": info.st_dev,
                "state_inode": info.st_ino,
                **{k: str(v) for k, v in ids.items()},
                "scope": str(assessment.scope_id),
                "intent": str(assessment.intent_id),
                "principal": str(operator),
                "session": str(assessment.capture.session.generation),
                "request": str(uuid4()),
                "service": "mrml_admission_service",
                "xid": xid,
                "version": 5,
            }
            predecessor = assessment.predecessor
            if predecessor is not None:
                manifest["operation"] = "CLOSE"
                manifest["read_credit"] = str(approval["read_credit"])
            if self._lane != "connected-synthetic":
                manifest["lane"] = self._lane
                manifest["read_credit"] = str(approval["read_credit"])
            document = _canonical(
                {
                    "manifest": manifest,
                    "contract": (
                        "protected-empirical-open-v1"
                        if predecessor is None
                        else "protected-empirical-close-v1"
                    ),
                    **({"predecessor": predecessor} if predecessor is not None else {}),
                    "purpose": "BOUNDED_DEMO_LIFECYCLE",
                    "lane": self._lane,
                    "evaluator": "mini-empirical-eligibility-v1",
                    "action": assessment.action,
                    "policy_id": approval["policy_id"],
                    "policy_approved_at": approval["policy_approved_at"],
                    "policy_canonical": approval["policy_bytes"],
                    "capture": assessment.capture,
                    "physical_reads": physical_reads,
                    "true_source_age_verified": False,
                    "broker_relative_utc_error_bound": None,
                    "evaluated_at": now,
                    "evaluated_tick": tick,
                    "effective_before": deadline,
                    "database_before": assessment.action.expires_at,
                    "eligibility": result,
                }
            )
            replay_empirical_open(
                document,
                digest(document),
                expected_action=assessment.action,
                capture=assessment.capture,
                reads=physical_reads,
                predecessor=predecessor,
                lane=self._lane,
            )
            hold_context = manifest | {"sha256": digest(document)}
            establish_pending(self._pending, hold_context)
            with self._connect() as hold_db:
                hold_db.execute("SET synchronous_commit = on")
                hold_db.execute(
                    "SELECT mrml_acquisition_api.establish_empirical_hold"
                    "(%s,%s,%s,%s,%s::xid8,%s,%s)",
                    (
                        assessment.intent_id,
                        operator,
                        assessment.scope_id,
                        ids["hold"],
                        xid,
                        backend,
                        Jsonb(hold_context),
                    ),
                )
            db.execute(
                "SELECT mrml_acquisition_api.write_empirical_open(%s,%s,%s)",
                (ids["hold"], document, deadline),
            )
            if (
                not now <= datetime.now(UTC) < deadline
                or not Decimal(str(tick))
                <= Decimal(str(monotonic()))
                < result.monotonic_before
            ):
                raise AcquisitionRefused(
                    "Original empirical admission deadline reached"
                )
            try:
                self._acknowledge(db)
            except psycopg.IntegrityError:
                raise AcquisitionRefused("Empirical admission commit refused") from None
            except (OSError, psycopg.Error):
                raise AdmissionRecoveryPending(
                    "Empirical admission acknowledgement unavailable"
                ) from None
        return _AcknowledgedEmpiricalAdmission(
            ids["decision"],
            assessment.scope_id,
            assessment.action.authorization,
            ids["claim"],
            ids["reservation"],
            ids["acquisition"],
            ids["attestation"],
            ids["hold"],
            xid,
            deadline,
            result.monotonic_before,
            predecessor["revision"] if predecessor is not None else 0,
            assessment.action,
            approval["policy_id"],
        )
