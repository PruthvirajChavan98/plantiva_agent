"""Shared pytest fixtures for Plantiva tests.

Provides:
- `settings` — a cached Settings instance from `.env`.
- `engine` — session-scoped async SQLAlchemy engine.
- `session_factory` — bound to the engine.
- `session` — function-scoped AsyncSession that rolls back on teardown
  for test isolation.

Phase 2 tests assume Phase 1 Postgres container is reachable on the
configured DATABASE_URL (host-mapped port 5434 when running from host,
service DNS `postgres:5432` when running inside the app container).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import TYPE_CHECKING

import pytest
import pytest_asyncio

from app.core.config import Settings, get_settings
from app.db.connection import create_engine, create_session_factory

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker


@pytest.fixture(scope="session")
def settings() -> Settings:
    """Load settings from `.env` — tests fail fast if env vars are missing."""
    return get_settings()


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def engine(settings: Settings) -> AsyncIterator[AsyncEngine]:
    """Session-scoped async engine bound to `DATABASE_URL`."""
    eng = create_engine(settings)
    try:
        yield eng
    finally:
        await eng.dispose()


@pytest.fixture(scope="session")
def session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Session factory bound to the engine fixture."""
    return create_session_factory(engine)


@pytest_asyncio.fixture(loop_scope="session")
async def session(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    """Function-scoped session that rolls back on teardown for isolation."""
    async with session_factory() as sess:
        try:
            yield sess
        finally:
            await sess.rollback()
