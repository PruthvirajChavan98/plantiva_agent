"""Alembic async environment for Plantiva.

Reads `DATABASE_URL` from the process environment rather than
alembic.ini so connection strings never land in committed config.
`target_metadata` is wired to `app.db.models.Base.metadata` when
available (post Phase 1 sub-phase 1e); until then autogenerate is
disabled and migrations are hand-written against `op`.
"""

from __future__ import annotations

import asyncio
import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Resolve DATABASE_URL at runtime. Must be the async DSN:
#   postgresql+asyncpg://user:password@host:5432/dbname
_database_url = os.environ.get("DATABASE_URL")
if not _database_url:
    raise RuntimeError(
        "DATABASE_URL is not set. Set it in .env (or the shell) before "
        "running alembic. Example: "
        "postgresql+asyncpg://plantiva:plantiva@localhost:5432/plantiva",
    )
config.set_main_option("sqlalchemy.url", _database_url)

# target_metadata — set to Base.metadata once ORM models land (sub-phase 1e).
# Autogenerate is disabled while this is None; hand-written migrations work.
try:
    from app.db.models import Base  # type: ignore[import-not-found]

    target_metadata = Base.metadata
except ImportError:
    target_metadata = None


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode — emits SQL without a DB connection."""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Run migrations using an async engine, then cleanly dispose it."""
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    """Entrypoint when invoked via `alembic upgrade head`."""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
