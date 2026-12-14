"""Peer-scoped terminal service for the protected actual-demo lifecycle."""

import json
from pathlib import Path
from socket import socket
from typing import Any
from uuid import UUID

import psycopg
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from mrml.broker.evidence import Scope
from mrml.broker.protected_reconciliation import (
    ProtectedOpenReconciliation,
    ReconciliationRefused,
)
from mrml.data._empirical_actual_demo import ProtectedActualDemoWorker
from mrml.data._protected_service_config import ServiceConfig, exact, uuid
from mrml.data._protected_service_inventory import RECONCILIATION_ROLE
from mrml.data.protected_acquisition import AcquisitionRefused, _operator

RECONCILIATION_CONFIG = Path("/etc/mrml/reconciliation/service.json")
RECONCILIATION_CREDENTIALS = Path("/etc/mrml/reconciliation/credentials.json")
RECONCILIATION_SOCKET = Path("/run/mrml-reconciliation/reconciliation.sock")
ACTIONS = ("OPEN", "CLOSE")


class ActualDemoService:
    def __init__(
        self,
        config: ServiceConfig,
        credentials: Path,
        gid: int,
        *,
        reconciliation: bool,
    ) -> None:
        self.config = config
        self.reconciliation = reconciliation
        if reconciliation:
            self.dsn = config.reconciliation_dsn(credentials, gid)
            engine = create_engine(
                "postgresql+psycopg://",
                creator=self.connect,
                poolclass=NullPool,
                hide_parameters=True,
            )
            self.finalizer = ProtectedOpenReconciliation(
                engine, Scope("IG", "demo", config.account), config.operators
            )
        else:
            acquisition = config.acquisition(credentials, gid)
            self.dsn = acquisition.database_dsn
            self.worker = ProtectedActualDemoWorker(acquisition)

    def connect(self) -> psycopg.Connection:
        return psycopg.connect(
            self.dsn,
            connect_timeout=4,
            options="-c statement_timeout=5000 -c lock_timeout=4000",
        )

    def status(self, operator: UUID, attempt: UUID | None = None) -> dict[str, Any]:
        with self.connect() as db:
            db.execute("SET TRANSACTION READ ONLY")
            if self.reconciliation and db.execute(
                "SELECT session_user, current_user"
            ).fetchone() != (RECONCILIATION_ROLE, RECONCILIATION_ROLE):
                raise AcquisitionRefused("Protected reconciliation role required")
            row = db.execute(
                "SELECT mrml_acquisition_api.actual_demo_status(%s,%s,%s,%s)",
                (self.config.scope, operator, self.config.account, attempt),
            ).fetchone()
        if row is None or not isinstance(row[0], dict):
            raise AcquisitionRefused("Protected demo status unavailable")
        return row[0]

    def _terms(self, operator: UUID, intent: UUID) -> dict[str, Any]:
        with self.connect() as db:
            db.execute("SET TRANSACTION READ ONLY")
            row = db.execute(
                """
                SELECT scope_id, account_id, authorization_id, canonical, wire_digest,
                    expires_at, mrml_acquisition_api.empirical_dispatch_lane(%s,%s)
                FROM mrml_acquisition_api.read_empirical_open(%s,%s)
            """,
                (intent, operator, intent, operator),
            ).fetchone()
        if (
            row is None
            or row[:2] != (self.config.scope, self.config.account)
            or row[6] != "connected-demo-actual"
        ):
            raise AcquisitionRefused("Exact actual approval unavailable")
        terms = json.loads(row[3])
        return {
            "intent": str(intent),
            "scope": str(row[0]),
            "account": row[1],
            "principal": str(operator),
            "authorization": str(row[2]),
            "wire": row[4],
            "expires_at": row[5].isoformat(),
            "action": terms["operation"],
            "instrument": terms["instrument"],
            "side": terms["side"],
            "quantity": terms["quantity"],
            "stop_distance": terms["stop_distance"],
            "stop_distance_unit": terms.get("stop_distance_unit"),
            "guaranteed_stop": terms.get("guaranteed_stop"),
            "deal": terms["target_deal_id"],
        }

    def _recover_unsent(self, operator: UUID, attempt: UUID) -> dict[str, Any]:
        # Never retry a write on a lost COMMIT acknowledgement. Only a fresh
        # primary read of this peer's exact attempt can establish completion.
        try:
            with self.connect() as db:
                row = db.execute(
                    "SELECT mrml_acquisition_api.finalize_empirical_non_execution"
                    "(%s,%s,%s,%s)",
                    (attempt, operator, self.config.scope, self.config.account),
                ).fetchone()
                if row != (True,):
                    raise ReconciliationRefused("Non-execution unavailable")
        except psycopg.Error:
            pass
        result = self.status(operator, attempt)["attempts"].get("OPEN")
        if (
            not isinstance(result, dict)
            or result.get("attempt") != str(attempt)
            or result.get("preflight_committed") is not False
            or result.get("hold") != "committed"
            or result.get("outcome") != "unrecorded"
            or result.get("final") != "pre_transport_non_execution"
        ):
            raise ReconciliationRefused("Non-execution unconfirmed")
        return result

    def request(self, peer: socket) -> dict[str, Any]:
        from mrml.data.protected_service import READ_SECONDS, error, receive

        try:
            operator = _operator(peer, self.config.operators)
        except AcquisitionRefused:
            return error("unauthorized")
        request = receive(peer, READ_SECONDS)
        if type(request.get("version")) is not int or request["version"] != 1:
            return error("invalid_request")
        action = request.get("operation")
        base = ("version", "operation")
        if self.reconciliation and action in ("inspect", "reconcile"):
            exact(request, *base, "attempt")
            attempt = uuid(request["attempt"])
            status = self.status(operator, attempt)
            matches = status["attempts"]
            if len(matches) != 1:
                return error("refused")
            operation, result = next(iter(matches.items()))
            if action == "reconcile":
                finalize = (
                    self.finalizer.reconcile_empirical_open
                    if operation == "OPEN"
                    else self.finalizer.reconcile_empirical_close
                )
                try:
                    if (
                        operation == "OPEN"
                        and result["outcome"] == "unrecorded"
                        and result.get("preflight_committed") is False
                    ):
                        result = self._recover_unsent(operator, attempt)
                    else:
                        result["final"] = finalize(attempt, peer)
                except ReconciliationRefused:
                    return error("refused")
            payload = {"action": operation, **result}
        elif not self.reconciliation and action == "status":
            exact(request, *base)
            payload = self.status(operator)
            payload["gets_needed_for_full_action"] = 14
            payload["restriction"] = "Hold for reconciliation; never resend an attempt."
        elif not self.reconciliation and action == "terms":
            exact(request, *base, "intent")
            payload = self._terms(operator, uuid(request["intent"]))
        elif not self.reconciliation and action == "execute":
            exact(request, *base, "intent", "authorization")
            intent = uuid(request["intent"])
            terms = self._terms(operator, intent)
            if terms["authorization"] != str(uuid(request["authorization"])):
                return error("refused")
            status = self.status(operator)
            operation = terms["action"]
            if (
                operation not in ACTIONS
                or not status["active"]
                or status["remaining_gets"] < 14
                or status["slots"].get(operation)
                or status["unresolved_hold"]
            ):
                return error("refused")
            self.worker._admit(intent, peer, close=operation == "CLOSE")
            matches = self.status(operator)["attempts"]
            payload = {"action": operation, **matches[operation]}
        else:
            return error("invalid_request")
        return {"version": 1, "status": "ok", "operation": action, **payload}
