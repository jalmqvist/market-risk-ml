"""Disposable PostgreSQL checks for the 0040 policy catalog boundary."""

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from test_execution_journal import ACCOUNT, create
from test_ig_mini_risk import POLICY
from test_postgres_roles import isolated_db  # noqa: F401

from mrml.broker.journal import ExecutionJournal
from mrml.data.ig_empirical_policy import (
    CANONICAL,
    ENCODING,
    EVALUATOR,
    PROFILE,
    SHA256,
    SUCCESSOR_CANONICAL,
    SUCCESSOR_SHA256,
)
from mrml.data.protected_native_evidence import encode_policy


@pytest.fixture
def catalog(isolated_db):  # noqa: F811
    owner, _, migration = isolated_db
    command.upgrade(migration, "0039_empirical_pretransport")
    create(ExecutionJournal(owner))
    with owner.connect() as db:
        scope = db.scalar(
            text("SELECT id FROM execution_accounts WHERE account_id=:a"),
            {"a": ACCOUNT.account_id},
        )
    return owner, migration, scope


def insert_empirical(
    db, scope, canonical, *, profile=PROFILE, encoding=ENCODING, evaluator=EVALUATOR
):
    return db.execute(
        text("""
        INSERT INTO mrml_authority.mini_policy_definitions
            (scope_id, profile, encoding, assessment_contract, canonical)
        VALUES (:scope, :profile, :encoding, :evaluator, :canonical)
        RETURNING id, digest
    """),
        {
            "scope": scope,
            "profile": profile,
            "encoding": encoding,
            "evaluator": evaluator,
            "canonical": canonical,
        },
    ).one()


def snapshot(db):
    return tuple(
        db.execute(
            text("""
        SELECT 'definition', row_to_json(d)::text
        FROM mrml_authority.mini_policy_definitions d
        UNION ALL
        SELECT 'approval', row_to_json(a)::text
        FROM mrml_authority.mini_policy_approvals a
        ORDER BY 1, 2
    """)
        ).all()
    )


def test_catalog_upgrade_preserves_history_and_requires_explicit_publication(catalog):
    owner, migration, scope = catalog
    with owner.begin() as db:
        old = insert_empirical(db, scope, CANONICAL)
        assert old.digest == SHA256
        db.execute(
            text("""
            INSERT INTO mrml_authority.mini_policy_approvals
                (policy_id, scope_id, profile, digest)
            VALUES (:id, :scope, :profile, :digest)
        """),
            {"id": old.id, "scope": scope, "profile": PROFILE, "digest": SHA256},
        )
        before = snapshot(db)
    command.upgrade(migration, "0040_empirical_close_override")
    with owner.begin() as db:
        assert snapshot(db) == before
        assert (
            db.scalar(
                text("""
            SELECT count(*) FROM mrml_authority.mini_policy_definitions
            WHERE digest = :digest
        """),
                {"digest": SUCCESSOR_SHA256},
            )
            == 0
        )
        assert (
            db.scalar(
                text("""
            SELECT count(*) FROM mrml_authority.mini_policy_approvals
            WHERE digest = :digest
        """),
                {"digest": SUCCESSOR_SHA256},
            )
            == 0
        )
        new = insert_empirical(db, scope, SUCCESSOR_CANONICAL)
        assert new.digest == SUCCESSOR_SHA256
        with pytest.raises(DBAPIError), db.begin_nested():
            db.execute(
                text("""
                    UPDATE mrml_authority.mini_policy_definitions
                    SET canonical = :canonical WHERE id = :id
                """),
                {"canonical": CANONICAL, "id": new.id},
            )
        assert (
            db.scalar(
                text("""
            SELECT count(*) FROM mrml_authority.mini_policy_approvals
            WHERE policy_id = :id
        """),
                {"id": new.id},
            )
            == 0
        )
    with pytest.raises(
        DBAPIError, match="Cannot discard successor empirical policy history"
    ):
        command.downgrade(migration, "0039_empirical_pretransport")
    with owner.connect() as db:
        assert db.scalar(text("SELECT version_num FROM alembic_version")) == (
            "0040_empirical_close_override"
        )
        assert (
            db.scalar(
                text("""
            SELECT count(*) FROM mrml_authority.mini_policy_definitions
            WHERE digest = :digest
        """),
                {"digest": SUCCESSOR_SHA256},
            )
            == 1
        )


def test_unrecognized_and_inconsistent_policies_refused_and_diagnostic_unchanged(
    catalog,
):
    owner, migration, scope = catalog
    command.upgrade(migration, "0040_empirical_close_override")
    with owner.begin() as db:
        for canonical, changes in (
            (CANONICAL + " ", {}),
            (SUCCESSOR_CANONICAL, {"profile": "unexpected"}),
            (SUCCESSOR_CANONICAL, {"encoding": "unexpected"}),
            (SUCCESSOR_CANONICAL, {"evaluator": "unexpected"}),
        ):
            with pytest.raises(DBAPIError), db.begin_nested():
                insert_empirical(db, scope, canonical, **changes)
        diagnostic = db.execute(
            text("""
            INSERT INTO mrml_authority.mini_policy_definitions (scope_id, canonical)
            VALUES (:scope, :canonical) RETURNING id
        """),
            {"scope": scope, "canonical": encode_policy(POLICY)},
        ).scalar_one()
        assert diagnostic is not None
        with pytest.raises(DBAPIError), db.begin_nested():
            db.execute(
                text("""
                INSERT INTO mrml_authority.mini_policy_definitions (scope_id, canonical)
                VALUES (:scope, :canonical)
            """),
                {"scope": scope, "canonical": '["mini-diagnostic-policy-v1",{}]'},
            )
    command.downgrade(migration, "0039_empirical_pretransport")
    with owner.connect() as db:
        assert db.scalar(text("SELECT version_num FROM alembic_version")) == (
            "0039_empirical_pretransport"
        )
