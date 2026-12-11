"""Create an explicit empirical intent or present it at the protected issuer."""

import argparse
import json
import os
import secrets
import sys
import time
from datetime import timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import NullPool

from mrml.broker.approval import ISSUER_URL, ApprovalRefused, _terminal_line
from mrml.broker.empirical_open_approval import (
    issue_empirical_close,
    issue_empirical_open,
    present_empirical_close,
    present_empirical_open,
)
from mrml.broker.evidence import Scope
from mrml.broker.journal import ApprovedRequest, ExecutionJournal, JournalConflict
from mrml.data.ig_eurusd_mini import MINI

RUNTIME_URL = "postgresql+psycopg://mrml_runtime@127.0.0.1:5432/mrml"


def proposal(action: str, side: str, deal: str | None) -> ApprovedRequest:
    if action not in ("OPEN", "CLOSE") or side not in ("BUY", "SELL"):
        raise ValueError("An explicit action and side are required")
    if (action == "CLOSE") != bool(deal):
        raise ValueError("CLOSE requires the exact deal from reconciled OPEN")
    opening = action == "OPEN"
    return ApprovedRequest(
        operation=action,
        side=side,
        instrument=MINI.epic,
        quantity=Decimal("0.10"),
        order_type="MARKET",
        expiry="-",
        target_deal_id=deal,
        request_reference=f"mrml-{uuid4().hex[:24]}" if opening else None,
        currency="USD" if opening else None,
        force_open=True if opening else None,
        guaranteed_stop=False if opening else None,
        stop_distance=Decimal("100") if opening else None,
        stop_distance_unit="CONVENTIONAL_PIPS" if opening else None,
    )


def issuer() -> None:
    if not sys.flags.isolated or not all(os.isatty(fd) for fd in (0, 1, 2)):
        raise ApprovalRefused("Protected interactive issuer required")
    operator = os.environ["MRML_ISSUER_OPERATOR"]
    scope = Scope("IG", "demo", os.environ["MRML_ISSUER_ACCOUNT"])
    deadline = time.monotonic() + 60
    mode = _terminal_line("Type present or approve: ", deadline)
    action = _terminal_line("Type OPEN or CLOSE: ", deadline)
    if mode not in ("present", "approve") or action not in ("OPEN", "CLOSE"):
        raise ApprovalRefused("Explicit mode and action required")
    intent = UUID(_terminal_line("Exact intent UUID: ", deadline))
    present = present_empirical_open if action == "OPEN" else present_empirical_close
    issue = issue_empirical_open if action == "OPEN" else issue_empirical_close
    engine = create_engine(
        ISSUER_URL,
        poolclass=NullPool,
        hide_parameters=True,
        connect_args={"connect_timeout": 5, "options": "-c statement_timeout=5000"},
    )
    try:
        with engine.begin() as db:
            terms = present(db, scope, intent, operator, actual=True)
        expiry = terms.started_at + timedelta(seconds=90)
        print(
            json.dumps(
                {
                    "action": action,
                    "account": scope.account_id,
                    "scope": str(terms.scope_id),
                    "intent": str(intent),
                    "principal": str(terms.principal_id),
                    "authorization": str(terms.authorization_id),
                    "policy": terms.policy_digest,
                    "instrument": MINI.epic,
                    "expires_if_approved": expiry.isoformat(),
                    "wire_sha256": terms.wire.digest,
                    "method": terms.wire.method,
                    "url": terms.wire.url,
                    "headers": dict(terms.wire.headers),
                    "body": terms.effective_terms,
                },
                indent=2,
            )
        )
        if mode == "approve":
            challenge = f"{action} {secrets.token_hex(4)}"
            if (
                _terminal_line(
                    f"To approve these exact terms, type {challenge}: ",
                    time.monotonic() + 30,
                )
                != challenge
            ):
                raise ApprovalRefused("Exact confirmation required")
            with engine.begin() as db:
                issue(db, terms, expiry)
            print(f"Approval {terms.authorization_id} expires {expiry.isoformat()}.")
    finally:
        engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("issuer")
    propose = commands.add_parser("propose")
    propose.add_argument("account")
    propose.add_argument("action", choices=("OPEN", "CLOSE"))
    propose.add_argument("side", choices=("BUY", "SELL"))
    propose.add_argument("--deal")
    args = parser.parse_args()
    try:
        if args.command == "issuer":
            issuer()
        else:
            request = proposal(args.action, args.side, args.deal)
            engine = create_engine(
                RUNTIME_URL,
                poolclass=NullPool,
                hide_parameters=True,
                connect_args={
                    "connect_timeout": 5,
                    "options": "-c statement_timeout=5000",
                },
            )
            try:
                identity = str(uuid4())
                intent = ExecutionJournal(engine).create_intent(
                    Scope("IG", "demo", args.account),
                    idempotency_key=identity,
                    request=request,
                    authorization_id=identity,
                )
                print(
                    json.dumps(
                        {
                            "intent": str(intent.id),
                            "terms": request.operation,
                            "account": args.account,
                            "side": request.side,
                        }
                    )
                )
            finally:
                engine.dispose()
    except (
        ValueError,
        KeyError,
        OSError,
        SQLAlchemyError,
        JournalConflict,
        KeyboardInterrupt,
    ):
        print(
            "Protected operator command refused. Inspect the exact intent.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
