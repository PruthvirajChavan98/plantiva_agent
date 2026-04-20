"""FastAPI application entrypoint.

Lifespan wires up (spec lines 418-422):

1. ``configure_logging`` — structured JSON + secret redactor
2. Async SQLAlchemy engine + session factory — attached to app.state
3. ``AsyncRedisSaver`` context — the LangGraph checkpointer.
   `asetup()` provisions RediSearch indices; idempotent across
   restarts so repeated ``docker compose restart app`` is safe.
4. Teardown: ``engine.dispose()`` + exit the `AsyncRedisSaver`
   context, in a ``finally`` block so crashes still clean up.

No ``on_event`` — non-negotiable (line 29).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
import structlog
from fastapi import Depends, FastAPI
from langgraph.checkpoint.redis.aio import AsyncRedisSaver
from redis.asyncio import from_url as redis_from_url

from app.agents.graph import build_graph
from app.api.deps import require_internal_auth
from app.api.routes import (
    basket,
    catalog,
    customers,
    health,
    orders,
    payments,
    webhooks,
)
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.connection import create_engine, create_session_factory
from app.services.dedup import RedisDedupStore
from app.services.waha_client import WAHAClient

__all__ = ["app"]

_logger = structlog.get_logger(__name__)


@asynccontextmanager
async def lifespan(fastapi_app: FastAPI) -> AsyncIterator[None]:
    """Startup + shutdown hook. Runs once per process."""
    settings = get_settings()
    configure_logging(settings.log_level)
    _logger.info(
        "startup.begin",
        version=settings.app_version,
        timezone=settings.app_timezone,
    )

    engine = create_engine(settings)
    session_factory = create_session_factory(engine)
    fastapi_app.state.settings = settings
    fastapi_app.state.db_engine = engine
    fastapi_app.state.db_session_factory = session_factory

    # Loopback HTTP client for tools to call /api/v1/* in-process.
    # Pre-configured with base URL + pool; one client per process.
    http_client = httpx.AsyncClient(
        base_url="http://localhost:8000",
        timeout=httpx.Timeout(10.0, connect=2.0),
        limits=httpx.Limits(max_keepalive_connections=20, max_connections=40),
    )
    fastapi_app.state.http_client = http_client

    # Outbound WhatsApp client (Phase 3). Owns its own httpx.AsyncClient
    # because WAHA's base URL differs from the loopback client above.
    waha_client = WAHAClient(
        base_url=settings.waha_base_url,
        api_key=settings.waha_api_key.get_secret_value(),
        session_name=settings.waha_session_name,
    )
    fastapi_app.state.waha_client = waha_client

    # Dedicated Redis client for webhook dedup (Phase 3). Kept separate
    # from the checkpointer's internal connection so our lifecycle does
    # not depend on AsyncRedisSaver internals.
    dedup_redis = redis_from_url(  # type: ignore[no-untyped-call]
        settings.redis_url.get_secret_value(), decode_responses=False,
    )
    fastapi_app.state.dedup = RedisDedupStore(redis=dedup_redis)

    async with AsyncRedisSaver.from_conn_string(
        settings.redis_url.get_secret_value(),
    ) as checkpointer:
        # asetup() creates RediSearch indices the checkpointer needs.
        # Idempotent: safe to call on every restart.
        await checkpointer.asetup()
        fastapi_app.state.checkpointer = checkpointer
        fastapi_app.state.graph = build_graph(checkpointer=checkpointer)
        _logger.info("startup.complete")
        try:
            yield
        finally:
            _logger.info("shutdown.begin")
            await waha_client.aclose()
            await dedup_redis.aclose()
            await http_client.aclose()
            await engine.dispose()
            _logger.info("shutdown.complete")


# NOTE: do NOT call get_settings() at module import time — that would
# require env vars to be present for any import (e.g., type-checkers,
# unit tests). The ``version`` kwarg is OpenAPI metadata only; real
# runtime version lives on ``app.state.settings.app_version`` after
# the lifespan hook runs.
app = FastAPI(
    title="Plantiva",
    version="0.1.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url=None,
)
app.include_router(health.router)
app.include_router(
    catalog.router,
    prefix="/api/v1",
    dependencies=[Depends(require_internal_auth)],
    tags=["catalog"],
)
app.include_router(
    basket.router,
    prefix="/api/v1",
    dependencies=[Depends(require_internal_auth)],
    tags=["basket"],
)
app.include_router(
    orders.router,
    prefix="/api/v1",
    dependencies=[Depends(require_internal_auth)],
    tags=["orders"],
)
app.include_router(
    customers.router,
    prefix="/api/v1",
    dependencies=[Depends(require_internal_auth)],
    tags=["customers"],
)
app.include_router(
    payments.router,
    prefix="/api/v1",
    dependencies=[Depends(require_internal_auth)],
    tags=["payments"],
)
# Webhooks mount at root (no /api/v1 prefix) and use HMAC verification
# inside each handler — NO internal-auth dep. Public surface.
app.include_router(webhooks.router, tags=["webhooks"])
