"""Independent SQL and Python CLOSE wire parity on disposable PostgreSQL."""

import hashlib
import json
from dataclasses import replace

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from test_ig_dispatch import CLOSE, POSITION, SCOPE, freeze
from test_postgres_roles import isolated_db  # noqa: F401

from mrml.broker.journal import _canonical, _json
from mrml.data._ig_dispatch import _freeze_request
from mrml.data.ig_empirical_policy import SHA256, SUCCESSOR_SHA256


@pytest.fixture
def migrated(isolated_db):  # noqa: F811
    owner, _, migration = isolated_db
    command.upgrade(migration, "0040_empirical_close_override")
    return owner, migration


def sql_wire(db, policy, account, deal, direction):
    return db.execute(
        text("""
            SELECT wire, wire_digest FROM
                mrml_authority.empirical_close_wire(
                    :policy, :account, :deal, :direction)
        """),
        {"policy": policy, "account": account, "deal": deal, "direction": direction},
    ).one()


@pytest.mark.parametrize("direction", ["SELL", "BUY"])
@pytest.mark.parametrize("deal", ["DEAL1", "DEAL42"])
def test_sql_python_parity(migrated, direction, deal):
    owner, _ = migrated
    predecessor = replace(
        POSITION, deal_id=deal, side="BUY" if direction == "SELL" else "SELL"
    )
    request = replace(CLOSE, side=direction, target_deal_id=deal)
    canonical = _json(_canonical(request))
    fingerprint = hashlib.sha256(canonical.encode()).hexdigest()
    python_wires = [
        freeze(request, predecessor=predecessor),
        _freeze_request(
            SCOPE,
            SCOPE.account_id,
            canonical,
            fingerprint,
            predecessor=predecessor,
            policy_version="0.1.1",
        ),
    ]
    with owner.connect() as db:
        rows = [
            sql_wire(db, policy, SCOPE.account_id, deal, direction)
            for policy in (SHA256, SUCCESSOR_SHA256)
        ]
    for row, expected in zip(rows, python_wires, strict=True):
        envelope = json.loads(row.wire)
        assert envelope == [
            SCOPE.provider,
            SCOPE.environment,
            SCOPE.account_id,
            expected.method,
            expected.url,
            [list(h) for h in expected.headers],
            expected.body.hex(),
        ]
        assert row.wire == json.dumps(envelope, separators=(",", ":"))
        assert row.wire_digest == expected.digest
    assert python_wires[0].body == python_wires[1].body
    assert rows[0].wire_digest != rows[1].wire_digest
    if deal == "DEAL1" and direction == "SELL":
        assert python_wires[0].body == (
            b'{"dealId":"DEAL1","direction":"SELL","orderType":"MARKET",'
            b'"timeInForce":"FILL_OR_KILL","size":0.10}'
        )
        assert rows[0].wire_digest == (
            "acfa54d470c09f9876487f0388c82d6504ad6d3c588c470b1205e987c86f545a"
        )
        assert rows[1].wire_digest == (
            "905866e0f3c477ecb702d59f5d7a420d87a8d9df5f05f2c306f9cc6d0b650afb"
        )


def test_invalid_inputs_and_permissions(migrated):
    owner, _ = migrated
    with owner.begin() as db:
        for args in (
            ("0" * 64, SCOPE.account_id, "DEAL1", "SELL"),
            (None, SCOPE.account_id, "DEAL1", "SELL"),
            (SHA256, None, "DEAL1", "SELL"),
            (SHA256, "", "DEAL1", "SELL"),
            (SHA256, "account space", "DEAL1", "SELL"),
            (SHA256, SCOPE.account_id, "", "SELL"),
            (SHA256, SCOPE.account_id, None, "SELL"),
            (SHA256, SCOPE.account_id, "D" * 31, "SELL"),
            (SHA256, SCOPE.account_id, "DEAL-1", "SELL"),
            (SHA256, SCOPE.account_id, "DÉAL1", "SELL"),
            (SHA256, SCOPE.account_id, "DEAL1", "sell"),
            (SHA256, SCOPE.account_id, "DEAL1", None),
        ):
            with pytest.raises(DBAPIError), db.begin_nested():
                sql_wire(db, *args)
        for role in ("mrml_runtime", "mrml_issuer", "mrml_admission_service"):
            db.exec_driver_sql(f'CREATE ROLE "{role}"')
            assert not db.scalar(
                text("""
                SELECT has_function_privilege(:role,
                    'mrml_authority.empirical_close_wire(text,text,text,text)',
                    'EXECUTE')
            """),
                {"role": role},
            )
        assert not db.scalar(
            text("""
            SELECT EXISTS (
                SELECT FROM pg_proc p,
                    LATERAL aclexplode(
                        coalesce(p.proacl, acldefault('f', p.proowner))) a
                WHERE p.oid = 'mrml_authority.empirical_close_wire(text,text,text,text)'
                    ::regprocedure AND a.grantee = 0 AND a.privilege_type = 'EXECUTE'
            )
        """)
        )


def test_downgrade_removes_helper_and_upgrade_restores_it(migrated):
    owner, migration = migrated
    command.downgrade(migration, "0039_empirical_pretransport")
    with owner.connect() as db:
        assert (
            db.scalar(
                text("""
            SELECT to_regprocedure(
                'mrml_authority.empirical_close_wire(text,text,text,text)')
        """)
            )
            is None
        )
    command.upgrade(migration, "0040_empirical_close_override")
    with owner.connect() as db:
        assert sql_wire(db, SHA256, SCOPE.account_id, "DEAL1", "SELL").wire_digest == (
            "acfa54d470c09f9876487f0388c82d6504ad6d3c588c470b1205e987c86f545a"
        )
