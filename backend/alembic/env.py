"""Alembic migration environment.

Alembic itself runs synchronously: the runtime application uses
SQLAlchemy 2.x + asyncpg, but migrations need a sync DSN
(``postgresql+psycopg2``). The sync DSN is read from
``DATABASE_SYNC_URL`` (matching the contract from
:mod:`app.database.config`).

This module is also where the deterministic naming convention
for constraints (PK / FK / UQ / CK / IX) is wired up: it is
applied to :attr:`Base.metadata` before any migration runs, so
future autogenerate runs and hand-written migrations both produce
the same constraint names.

Logging note: we deliberately skip ``fileConfig(config.config_file_name)``
because it would reset the application's root logger every time a
migration runs (either via the CLI or via a test). The alembic
loggers keep their default NullHandler, which is the recommended
pattern for a library that ships inside an application.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from alembic import context
from sqlalchemy import engine_from_config, pool

# ---------------------------------------------------------------------------
# Make `app` importable when alembic is invoked from any working directory.
# `__file__` resolves to .../alembic/env.py, so parents[1] is the backend root.
# ---------------------------------------------------------------------------
_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from app.database import Base  # noqa: E402

# ---------------------------------------------------------------------------
# Naming convention - applied to Base.metadata BEFORE any migration runs.
# New constraints (autogenerate, future migrations) get deterministic names
# like `pk_users`, `fk_devices_user_id_users`, `uq_users_email`, etc.
# ---------------------------------------------------------------------------
Base.metadata.naming_convention = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

# ---------------------------------------------------------------------------
# Alembic config object - reads alembic.ini. The DSN is overridden below
# from the environment (DATABASE_SYNC_URL) if present, so the same
# alembic.ini works for dev, CI, and production.
# ---------------------------------------------------------------------------
config = context.config

_env_url = os.environ.get("DATABASE_SYNC_URL")
if _env_url:
    config.set_main_option("sqlalchemy.url", _env_url)

# Surface alembic migrations at INFO level on the `alembic` logger.
# This is a no-op for the application root logger.
logging.getLogger("alembic").setLevel(logging.INFO)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode (emits SQL to stdout/file).

    A live database connection is not required - Alembic renders each
    operation as a SQL string using the configured dialect. The
    generated script is suitable for review or for execution by an
    out-of-band tool.
    """
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
        render_as_batch=False,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode (connects to the database).

    A sync engine is built from the [alembic] section of alembic.ini.
    The connection is wrapped in a transaction by context.begin_transaction
    so a failure mid-migration rolls back the partial DDL.
    """
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            compare_server_default=True,
            render_as_batch=False,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
