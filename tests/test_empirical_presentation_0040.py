"""Presentation ownership and provisioning across the 0040 migration."""

import pytest
from alembic import command
from sqlalchemy import text
from test_postgres_roles import isolated_db, provision  # noqa: F401


@pytest.mark.parametrize("provision_first", [False, True])
def test_presentation_upgrade_downgrade_and_role_boundary(isolated_db, provision_first):  # noqa: F811
    owner, _, migration = isolated_db
    command.upgrade(migration, "0039_empirical_pretransport")
    if provision_first:
        provision(owner)
    names = [
        "public.mrml_present_empirical_close(uuid,text,text)",
        "public.mrml_present_empirical_close_actual(uuid,text,text)",
    ]
    with owner.connect() as db:
        before = [
            db.execute(
                text("""
            SELECT pg_get_userbyid(proowner), prosecdef, proconfig, proacl::text,
                   pg_get_functiondef(oid)
            FROM pg_proc WHERE oid = CAST(:name AS regprocedure)
        """),
                {"name": name},
            ).one()
            for name in names
        ]
    command.upgrade(migration, "0040_empirical_close_override")
    provision(owner)
    provision(owner)
    with owner.connect() as db:
        for name, old in zip(names, before, strict=True):
            row = db.execute(
                text("""
                SELECT pg_get_userbyid(proowner), prosecdef, proconfig, proacl::text,
                       pg_get_functiondef(oid)
                FROM pg_proc WHERE oid = CAST(:name AS regprocedure)
            """),
                {"name": name},
            ).one()
            if provision_first:
                assert row[:4] == old[:4]
            assert row.prosecdef and row.proconfig == [
                "search_path=pg_catalog, pg_temp"
            ]
            assert "mrml_authority.empirical_close_wire(" in row.pg_get_functiondef
        assert not db.scalar(
            text("""
            SELECT prosecdef FROM pg_proc WHERE oid =
              'mrml_authority.empirical_close_wire(text,text,text,text)'::regprocedure
        """)
        )
        for role, expected in (
            ("mrml_admission_owner", True),
            ("mrml_runtime", False),
            ("mrml_issuer", False),
            ("mrml_admission_service", False),
            ("mrml_reconciliation_service", False),
        ):
            assert (
                db.scalar(
                    text("""
                SELECT has_function_privilege(:role,
                    'mrml_authority.empirical_close_wire(text,text,text,text)',
                    'EXECUTE')
            """),
                    {"role": role},
                )
                is expected
            )
        db.exec_driver_sql("SET LOCAL ROLE mrml_admission_owner")
        assert db.scalar(text("""
            SELECT wire_digest FROM mrml_authority.empirical_close_wire(
                'e51321b71a560724414884791164b24e05f1fe95e3cdd7f3d3a8913649ef53b5',
                'synthetic-account-id', 'DEAL1', 'SELL')
        """)) == "acfa54d470c09f9876487f0388c82d6504ad6d3c588c470b1205e987c86f545a"
        db.exec_driver_sql("RESET ROLE")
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
        for name, old in zip(names, before, strict=True):
            definition = db.scalar(
                text("SELECT pg_get_functiondef(CAST(:name AS regprocedure))"),
                {"name": name},
            )
            assert definition == old.pg_get_functiondef
