"""Async SQLAlchemy engine + session factory.

Both functions are pure factories — no module-level state. The engine
and session factory are constructed inside the FastAPI ``lifespan``
hook and attached to ``app.state`` for request-time retrieval via
``Depends``.

Pool tuning is conservative; revisit once Phase 3 load data is
available.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings


def create_engine(settings: Settings) -> AsyncEngine:
    """Return a new async engine for the configured ``DATABASE_URL``.

    ``pool_pre_ping`` guards against stale connections after
    ``docker compose restart postgres``; ``pool_recycle`` rotates
    connections before Postgres' idle timeout can close them.
    """
    return create_async_engine(
        settings.database_url.get_secret_value(),
        echo=False,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
        pool_recycle=3600,
    )


def create_session_factory(
    engine: AsyncEngine,
) -> async_sessionmaker[AsyncSession]:
    """Return an async sessionmaker bound to ``engine``.

    ``expire_on_commit=False`` is the SQLAlchemy 2.x async idiom —
    without it, accessing ORM attributes after commit issues a lazy
    reload that breaks inside already-completed async scopes.
    """
    return async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )


async def check_postgres_health(engine: AsyncEngine) -> bool:
    """Liveness probe: run ``SELECT 1`` against the async engine.

    Returns ``True`` on success, ``False`` on any exception. Placed in
    `app.db.connection` so `/health` can call it without importing
    `sqlalchemy` directly — the repository-pattern invariant stays
    intact at the API layer.
    """
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001 — liveness probe swallows every failure
        return False
    return True
