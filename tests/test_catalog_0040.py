"""Revision 0040 exact catalog on disposable PostgreSQL only."""

import psycopg
import pytest
from alembic import command
from test_postgres_roles import isolated_db, provision  # noqa: F401

from mrml.data._protected_service_inventory import catalog_checks


@pytest.mark.parametrize("upgrade", [False, True], ids=["fresh", "from-0039"])
def test_0040_exact_catalog_and_restricted_roles(isolated_db, upgrade):  # noqa: F811
    owner, url, migration = isolated_db
    if upgrade:
        command.upgrade(migration, "0039_empirical_pretransport")
        provision(owner)
    command.upgrade(migration, "0040_empirical_close_override")
    provision(owner)
    provision(owner)
    with psycopg.connect(
        url.set(drivername="postgresql").render_as_string(False)
    ) as db:
        assert all(catalog_checks(db, deployed=False, consolidated=True).values())
        signature = "mrml_authority.empirical_close_wire(text,text,text,text)"
        for role, expected in (
            ("mrml_admission_owner", True),
            ("mrml_runtime", False),
            ("mrml_issuer", False),
            ("mrml_admission_service", False),
            ("mrml_reconciliation_service", False),
        ):
            assert db.execute(
                "SELECT has_function_privilege(%s,%s,'EXECUTE')", (role, signature)
            ).fetchone() == (expected,)
        db.execute(
            "REVOKE EXECUTE ON FUNCTION "
            "mrml_authority.empirical_close_wire(text,text,text,text) "
            "FROM mrml_admission_owner"
        )
        assert not catalog_checks(db, deployed=False, consolidated=True)["privileges"]
        db.rollback()
