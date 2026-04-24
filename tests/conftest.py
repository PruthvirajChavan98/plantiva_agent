"""Shared pytest fixtures for Plantiva tests.

Provides:
- `settings` — a cached Settings instance from `.env`.
- `engine` — session-scoped async SQLAlchemy engine.
- `session_factory` — bound to the engine.
- `session` — function-scoped AsyncSession that rolls back on teardown
  for test isolation. (Per-function rollback only undoes UNCOMMITTED
  work — tests that call `await session.commit()` to make rows visible
  to the API leak those rows. The session-end `_wipe_test_residue`
  fixture below cleans that up at suite teardown.)

Phase 2 tests assume Phase 1 Postgres container is reachable on the
configured DATABASE_URL (host-mapped port 5434 when running from host,
service DNS `postgres:5432` when running inside the app container).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import TYPE_CHECKING

import pytest
import pytest_asyncio
from sqlalchemy import text

from app.core.config import Settings, get_settings
from app.db.connection import create_engine, create_session_factory
from app.db.repositories import ProductRepository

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


@pytest_asyncio.fixture(scope="session", autouse=True, loop_scope="session")
async def _wipe_test_residue(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[None]:
    """Wipe + re-seed mutable tables once at suite teardown.

    The function-scoped `session` fixture above only rolls back UNCOMMITTED
    state. Tests that need their writes visible to FastAPI endpoints (which
    open their own sessions via `Depends(get_db_session)`) call
    `await session.commit()`, durably persisting product/basket/order rows.
    Without this finalizer the dev DB inflates indefinitely — a real
    customer once saw test fixtures (`Test Basil`, `CRM Spinach`, …) in
    a live WhatsApp catalog reply (2026-04-23 19:27 IST).

    Plan: docs/plans (a-permanent-solution-pure-candy.md) Phase E1.
    """
    yield
    # Wipe mutable test residue. CASCADE handles FK ordering.
    # `customers` is intentionally NOT wiped — it carries real WhatsApp
    # phone numbers from live traffic that we don't want to lose. The
    # `baskets` table doesn't exist (basket is just `basket_items` keyed
    # by customer_id). RESTART IDENTITY clears sequence counters so any
    # tests that depend on deterministic surrogate ids see a clean slate.
    async with engine.begin() as conn:
        await conn.execute(text(
            "TRUNCATE basket_items, order_items, orders, payments, products "
            "RESTART IDENTITY CASCADE",
        ))
    # Re-seed the canonical 10-SKU catalog. Imports the same `_CATALOG`
    # constant `seed.py main()` uses, so test cleanup and prod seed stay
    # in lockstep without duplicating the SKU list.
    from seed import _CATALOG  # noqa: PLC0415 — lazy import keeps startup fast
    async with session_factory() as sess:
        await ProductRepository(sess).upsert_many(_CATALOG)
        await sess.commit()
