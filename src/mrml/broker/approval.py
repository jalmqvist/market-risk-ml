"""Exact-action issuance through the protected local issuer. No dispatch authority."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import select
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import Engine, RowMapping, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from mrml.broker.approval_models import ApprovalRow
from mrml.broker.evidence import Scope
from mrml.broker.gate import GateEvidenceError, GateJournal
from mrml.broker.journal import (
    _AMOUNT_FIELDS,
    JournalConflict,
    _json,
    _request_from_canonical,
)
from mrml.broker.journal_models import IntentRow
from mrml.data.ig_eurusd_mini import MINI
from mrml.data.ig_mini_risk import MiniRiskPolicy
from mrml.data.protected_native_evidence import decode_policy, restricted_intent

ISSUER_URL = "postgresql+psycopg://mrml_issuer@127.0.0.1:5432/mrml"


class ApprovalRefused(ValueError):
    """An approval could not be established."""


@dataclass(frozen=True, repr=False)
class PolicyPresentation:
    scope_id: UUID
    principal_id: UUID
    policy_id: UUID
    digest: str
    limits: MiniRiskPolicy


@dataclass(frozen=True, repr=False)
class Presentation:
    intent_id: UUID
    authorization_id: UUID
    account: str
    operation: str
    canonical: str
    fingerprint: str
    close_evidence: tuple[UUID, UUID, int] | None
    policy: PolicyPresentation | None = None


def _clock(session: Session) -> datetime:
    return session.execute(text("SELECT clock_timestamp()")).scalar_one()


def _verified_request(row: IntentRow, *, version: int = 1) -> str:
    request = row.request
    if (
        not isinstance(request, dict)
        or type(request.get("version")) is not int
        or request["version"] != version
    ):
        raise ApprovalRefused("committed request binding refused")
    try:
        canonical = _json(request)
        terms = _request_from_canonical(canonical, version=version)
        for name in _AMOUNT_FIELDS:
            amount = getattr(row, name)
            if (amount is not None and type(amount) is not Decimal) or (
                getattr(terms, name) != amount
            ):
                raise ValueError("inconsistent stored amount")
    except (ArithmeticError, KeyError, RecursionError, TypeError, ValueError):
        raise ApprovalRefused("committed request binding refused") from None
    if (
        request.get("operation") != row.operation
        or request.get("instrument") != MINI.epic
        or request.get("request_reference") != row.request_reference
        or row.fingerprint != hashlib.sha256(canonical.encode()).hexdigest()
    ):
        raise ApprovalRefused("committed request binding refused")
    return canonical


class ApprovalJournal(GateJournal):
    def __init__(self, engine: Engine, *, account: str, operator: str) -> None:
        super().__init__(engine)
        self.engine = engine
        self.scope = Scope("IG", "demo", account)
        self.operator = operator

    def present(self, intent_id: UUID) -> tuple[Presentation, datetime]:
        # A read-only, coherent snapshot supports the existing full-close checks
        # without giving the issuer any account lock or journal UPDATE privilege.
        with (
            self.engine.connect().execution_options(
                isolation_level="REPEATABLE READ", postgresql_readonly=True
            ) as conn,
            Session(conn) as session,
        ):
            if session.scalar(text("SELECT session_user")) != "mrml_issuer":
                raise ApprovalRefused("dedicated issuer login required")
            started = _clock(session)
            row = self._scoped_intent(session, self.scope, intent_id)
            version = (
                2
                if isinstance(row.request, dict) and (row.request.get("version") == 2)
                else 1
            )
            canonical = _verified_request(row, version=version)
            policy = None
            if version == 2:
                try:
                    restricted_intent(canonical)
                except ValueError:
                    raise ApprovalRefused(
                        "restricted version-2 terms refused"
                    ) from None
                policy = self._present_policy(session, row.scope_id, started)
            try:
                reservation = UUID(row.authorization_id)
            except ValueError:
                raise ApprovalRefused("intent has no approval reservation") from None
            if str(reservation) != row.authorization_id:
                raise ApprovalRefused("intent has noncanonical approval reservation")
            close_evidence = None
            if row.operation == "CLOSE":
                state = self._recover(session, self.scope, row.scope_id, started)
                close = self._closing_preparation(session, row, state, started)
                close_evidence = (
                    close.positions_id,
                    close.orders_id,
                    close.gate_revision,
                )
            return Presentation(
                intent_id,
                reservation,
                self.scope.account_id,
                row.operation,
                canonical,
                row.fingerprint,
                close_evidence,
                policy,
            ), started

    def _present_policy(
        self, session: Session, scope_id: UUID, started: datetime
    ) -> PolicyPresentation:
        rows = (
            session.execute(
                text("""
                    SELECT * FROM public.mrml_present_approval_policy(
                        :account, :operator
                    )
                """),
                {"account": self.scope.account_id, "operator": self.operator},
            )
            .mappings()
            .fetchmany(2)
        )
        if len(rows) != 1 or rows[0]["scope_id"] != scope_id:
            raise ApprovalRefused(
                "exact active principal and applicable policy required"
            )
        row = rows[0]
        if row["approved_at"] > started:
            raise ApprovalRefused("policy must be approved before confirmation starts")
        try:
            limits = decode_policy(row["canonical"], row["policy_digest"])
        except ValueError:
            raise ApprovalRefused("applicable policy bytes refused") from None
        return PolicyPresentation(
            scope_id,
            row["principal_id"],
            row["policy_id"],
            row["policy_digest"],
            limits,
        )

    def issue(
        self, presented: Presentation, started: datetime
    ) -> tuple[UUID, datetime]:
        current, _ = self.present(presented.intent_id)
        if current != presented:
            raise ApprovalRefused(
                "request, close evidence, principal or policy changed"
            )
        params = {
            "intent": presented.intent_id,
            "authorization": presented.authorization_id,
            "account": presented.account,
            "canonical": presented.canonical,
            "fingerprint": presented.fingerprint,
            "operator": self.operator,
            "started": started,
        }
        issued: datetime | None = None
        with self.engine.connect() as conn:
            if presented.policy is None:
                conn.execute(
                    text("""
                        SELECT public.mrml_issue_approval(
                            :intent, :authorization, :account, :canonical,
                            :fingerprint, :operator, :started
                        )
                    """),
                    params,
                )
            else:
                issued = conn.execute(
                    text("""
                        SELECT public.mrml_issue_approval_v2(
                            :intent, :authorization, :account, :canonical,
                            :fingerprint, :operator, :started,
                            :principal, :policy, :digest
                        )
                    """),
                    params
                    | {
                        "principal": presented.policy.principal_id,
                        "policy": presented.policy.policy_id,
                        "digest": presented.policy.digest,
                    },
                ).scalar_one()
            try:
                conn.commit()
            except SQLAlchemyError:
                # Discard the uncertain connection. Recovery reads only.
                conn.invalidate()
        try:
            return self._readback(presented, started=started, issued=issued)
        except SQLAlchemyError:
            raise ApprovalRefused(
                "issuance outcome unverified; stop and review"
            ) from None

    def _readback(
        self,
        presented: Presentation,
        *,
        started: datetime,
        issued: datetime | None = None,
    ) -> tuple[UUID, datetime]:
        with (
            self.engine.connect().execution_options(postgresql_readonly=True) as conn,
            Session(conn) as session,
        ):
            row = session.get(ApprovalRow, presented.authorization_id)
            if row is None:
                raise ApprovalRefused("issuance unresolved; stop and review")
            if (
                row.intent_id != presented.intent_id
                or row.account_id != presented.account
                or row.operation != presented.operation
                or row.fingerprint != presented.fingerprint
                or row.canonical_request != presented.canonical
                or row.operator != self.operator
                or row.confirmation != "CONFIRMED"
            ):
                raise ApprovalRefused("conflicting approval reservation")
            if (
                presented.policy is None
                and json.loads(presented.canonical)["version"] == 2
            ):
                raise ApprovalRefused("version-2 recovery requires original provenance")
            if presented.policy is not None:
                binding = (
                    session.execute(
                        text("""
                            SELECT * FROM public.mrml_read_approval_v2(
                                :auth, :account, :operator
                            )
                        """),
                        {
                            "auth": presented.authorization_id,
                            "account": presented.account,
                            "operator": self.operator,
                        },
                    )
                    .mappings()
                    .one_or_none()
                )
                self._verify_readback(presented.policy, row, binding, started, issued)
            if _clock(session) >= row.expires_at:
                raise ApprovalRefused("original approval expired")
            return row.authorization_id, row.expires_at

    @staticmethod
    def _verify_readback(
        policy: PolicyPresentation,
        row: ApprovalRow,
        binding: RowMapping | None,
        started: datetime,
        issued: datetime | None,
    ) -> None:
        if (
            binding is None
            or row.scope_id != policy.scope_id
            or binding["scope_id"] != policy.scope_id
            or binding["principal_id"] != policy.principal_id
            or binding["policy_id"] != policy.policy_id
            or binding["policy_digest"] != policy.digest
            or binding["confirmation_started_at"] != started
            or binding["issued_at"] != row.issued_at
            or (issued is not None and row.issued_at != issued)
            or not started <= row.issued_at < started + timedelta(seconds=60)
            or binding["expires_at"] != row.expires_at
            or row.expires_at != started + timedelta(minutes=5)
        ):
            raise ApprovalRefused("conflicting approval provenance")


def confirm_one(
    journal: ApprovalJournal,
    read: Callable[[str, float], str],
    show: Callable[[str], None],
) -> tuple[UUID, datetime]:
    deadline = time.monotonic() + 60
    try:
        intent_id = UUID(read("Committed intent UUID: ", deadline))
    except ValueError:
        raise ApprovalRefused("intent selection refused") from None
    presented, started = journal.present(intent_id)
    show(
        f"IG demo account {json.dumps(presented.account)}\n"
        f"Intent {intent_id}\nFingerprint {presented.fingerprint}\n"
        f"{presented.canonical}\n"
        "Native dealing units, current prices and margin are unverified here.\n"
        "Approval records these terms only. Execution admission is separate.\n"
        f"Approval expires no later than {started + timedelta(minutes=5):%FT%T%z}."
    )
    if presented.policy is not None:
        policy = presented.policy
        limits = policy.limits
        show(
            "Stop distance 100 conventional pips.\n"
            f"Approved policy {policy.policy_id} SHA-256 {policy.digest}\n"
            f"Maximum gross exposure EUR {limits.max_gross_eur}, "
            f"stressed margin SEK {limits.max_margin_sek}, "
            f"stressed stop risk SEK {limits.max_stressed_stop_sek}, "
            f"spread {limits.max_spread_points} points. "
            f"Funds reserve SEK {limits.reserve_sek}.\n"
            "Live risk conditions have not been assessed."
        )
    challenge = f"{presented.operation} {secrets.token_hex(4)}"
    if read(f"To confirm this exact action, type {challenge}: ", deadline) != challenge:
        raise ApprovalRefused("confirmation refused")
    if time.monotonic() >= deadline:
        raise ApprovalRefused("confirmation timed out")
    return journal.issue(presented, started)


def _terminal_line(prompt: str, deadline: float) -> str:
    print(prompt, end="", flush=True)
    remaining = deadline - time.monotonic()
    if remaining <= 0 or not select.select([0], [], [], remaining)[0]:
        raise ApprovalRefused("confirmation timed out")
    data = os.read(0, 129)
    if not data.endswith(b"\n") or len(data) > 128 or data.count(b"\n") != 1:
        raise ApprovalRefused("terminal input interrupted")
    return data[:-1].decode("ascii")


def main() -> int:
    # The protected launcher is the sole authorized way for the configured
    # operator to run as the issuer and reach its private database credential.
    if (
        not sys.flags.isolated
        or len(sys.argv) != 1
        or not all(os.isatty(fd) for fd in (0, 1, 2))
    ):
        print("Protected interactive issuer required.", file=sys.stderr)
        return 1
    engine = create_engine(
        ISSUER_URL,
        hide_parameters=True,
        poolclass=NullPool,
        connect_args={"connect_timeout": 5, "options": "-c statement_timeout=5000"},
    )
    try:
        journal = ApprovalJournal(
            engine,
            account=os.environ["MRML_ISSUER_ACCOUNT"],
            operator=os.environ["MRML_ISSUER_OPERATOR"],
        )
        identity, expires = confirm_one(journal, _terminal_line, print)
        print(f"Approval {identity} recorded. Expires {expires.isoformat()}.")
    except ApprovalRefused as error:
        print(f"Approval refused: {error}", file=sys.stderr)
        return 1
    except (
        SQLAlchemyError,
        JournalConflict,
        GateEvidenceError,
        OSError,
        KeyboardInterrupt,
        LookupError,
        UnicodeError,
    ):
        print(
            "Approval stopped. Check the original intent before retrying.",
            file=sys.stderr,
        )
        return 1
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
