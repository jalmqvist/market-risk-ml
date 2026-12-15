"""Isolated checks for policy identity within native OPEN validation."""

import importlib.util
import json
from copy import deepcopy
from pathlib import Path

from alembic import command
from sqlalchemy import text
from test_postgres_roles import isolated_db  # noqa: F401

from mrml.data.ig_empirical_policy import (
    CANONICAL,
    SHA256,
    SUCCESSOR_CANONICAL,
    SUCCESSOR_SHA256,
)

spec = importlib.util.spec_from_file_location(
    "empirical_migration_0040",
    Path(__file__).resolve().parents[1]
    / "migrations/versions/0040_empirical_close_override.py",
)
assert spec is not None and spec.loader is not None
migration_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration_module)


def policy_matches(db, source, opening):
    return db.exec_driver_sql(
        f"SELECT {migration_module._POLICY_MATCH} FROM "
        "(SELECT %s::jsonb AS source, %s::jsonb AS opening) AS fixture",
        (json.dumps(source), json.dumps(opening)),
    ).scalar_one()


def fixture(canonical, digest):
    source = {
        "policy": "11111111-1111-1111-1111-111111111111",
        "authorization": "22222222-2222-2222-2222-222222222222",
        "policy_digest": digest,
        "policy_approved_at": "2026-12-15T10:00:00+00:00",
    }
    opening = {
        "policy_id": source["policy"],
        "policy_approved_at": "2026-12-15T11:00:00+01:00",
        "policy_canonical": canonical,
        "action": {
            "authorization": source["authorization"],
            "policy_sha256": digest,
        },
    }
    return source, opening


def test_policy_identity_predicate_and_migration(isolated_db):  # noqa: F811
    owner, _, migration = isolated_db
    command.upgrade(migration, "0039_empirical_pretransport")
    with owner.connect() as db:
        old = db.scalar(
            text("SELECT pg_get_functiondef(CAST(:name AS regprocedure))"),
            {"name": migration_module._PREDICATE},
        )
    command.upgrade(migration, "0040_empirical_close_override")
    with owner.connect() as db:
        current = db.scalar(
            text("SELECT pg_get_functiondef(CAST(:name AS regprocedure))"),
            {"name": migration_module._PREDICATE},
        )
        assert current == old.replace(
            migration_module._OLD_POLICY_CHECK, migration_module._NEW_POLICY_CHECK
        )
        for canonical, digest in (
            (CANONICAL, SHA256),
            (SUCCESSOR_CANONICAL, SUCCESSOR_SHA256),
        ):
            source, opening = fixture(canonical, digest)
            assert policy_matches(db, source, opening)
            other = SUCCESSOR_SHA256 if digest == SHA256 else SHA256
            assert policy_matches(
                db, dict(source, current_policy_digest=other), opening
            )
            altered = deepcopy(opening)
            altered["action"]["policy_sha256"] = other
            assert not policy_matches(db, source, altered)
            for field in (
                "policy",
                "policy_digest",
                "authorization",
                "policy_approved_at",
            ):
                changed = dict(source)
                changed[field] = None
                assert not policy_matches(db, changed, opening)
            for field in ("policy_id", "policy_canonical", "policy_approved_at"):
                changed = dict(opening)
                changed[field] = None
                assert not policy_matches(db, source, changed)
            changed = dict(opening, policy_approved_at="invalid")
            assert not policy_matches(db, source, changed)
            changed = dict(opening, policy_approved_at="2026-12-16T00:00:00Z")
            assert not policy_matches(db, source, changed)
            changed = dict(source, policy_digest="0" * 64)
            assert not policy_matches(db, changed, opening)
            changed = dict(opening, policy_id="33333333-3333-3333-3333-333333333333")
            assert not policy_matches(db, source, changed)
            changed = deepcopy(opening)
            changed["action"]["authorization"] = "33333333-3333-3333-3333-333333333333"
            assert not policy_matches(db, source, changed)
    command.downgrade(migration, "0039_empirical_pretransport")
    with owner.connect() as db:
        assert (
            db.scalar(
                text("SELECT pg_get_functiondef(CAST(:name AS regprocedure))"),
                {"name": migration_module._PREDICATE},
            )
            == old
        )
