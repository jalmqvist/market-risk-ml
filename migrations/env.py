from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, inspect, pool

from mrml.broker import (
    approval_models,  # noqa: F401
    gate_models,
    observation_models,  # noqa: F401
    reservation_models,  # noqa: F401
)
from mrml.data.storage_models import MarketDataBase
from mrml.journal.models import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)
if database_url := os.environ.get("MRML_DATABASE_URL"):
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
target_metadata = [
    Base.metadata,
    MarketDataBase.metadata,
    gate_models.ExecutionBase.metadata,
]


# The parked authority schema is migration-owned. These reflected journal
# objects bind to it without expanding the historical ORM contract.
_AUTHORITY_BINDINGS = {
    ("broker_observations", "index", "uq_observation_admission_binding"),
    ("execution_claims", "column", "operational_decision_id"),
    ("execution_claims", "unique_constraint", "uq_claim_decision_binding"),
    ("execution_claims", "foreign_key_constraint", "fk_claim_operational_decision"),
    ("execution_claims", "column", "native_decision_id"),
    ("execution_claims", "unique_constraint", "uq_claim_native_binding"),
    ("execution_claims", "foreign_key_constraint", "fk_claim_native_decision"),
    ("execution_reservations", "column", "native_decision_id"),
    ("execution_reservations", "unique_constraint", "uq_reservation_native_binding"),
    (
        "execution_reservations",
        "foreign_key_constraint",
        "fk_reservation_native_decision",
    ),
    ("execution_claims", "column", "empirical_decision_id"),
    ("execution_claims", "unique_constraint", "uq_claim_empirical_binding"),
    ("execution_claims", "foreign_key_constraint", "fk_claim_empirical_decision"),
    ("execution_reservations", "column", "empirical_decision_id"),
    ("execution_reservations", "column", "legacy_authorization_id"),
    ("execution_reservations", "unique_constraint", "uq_reservation_empirical_binding"),
    (
        "execution_reservations",
        "foreign_key_constraint",
        "execution_reservations_legacy_authorization_id_fkey",
    ),
    (
        "execution_reservations",
        "foreign_key_constraint",
        "fk_reservation_empirical_decision",
    ),
    ("execution_approvals", "unique_constraint", "uq_approval_time_binding"),
    ("execution_reservations", "unique_constraint", "uq_reservation_decision_binding"),
}


def include_object(obj, name, type_, reflected, compare_to) -> bool:
    if (
        reflected
        and compare_to is None
        and type_ in {"column", "unique_constraint", "foreign_key_constraint", "index"}
    ):
        return (obj.table.name, type_, name) not in _AUTHORITY_BINDINGS
    if (
        not reflected
        and compare_to is None
        and type_ == "foreign_key_constraint"
        and obj.table.name == "execution_reservations"
        and list(obj.columns.keys()) == ["authorization_id"]
    ):
        # Revision 0024 routes the legacy FK through a stored discriminator.
        # Keep the original ORM FK for SQLite and older PostgreSQL revisions.
        bind = context.get_bind()
        if bind.dialect.name == "postgresql":
            return not any(
                column["name"] == "legacy_authorization_id"
                for column in inspect(bind).get_columns("execution_reservations")
            )
    return True


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_object=include_object,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
