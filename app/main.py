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

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

import httpx
import structlog
from fastapi import Depends, FastAPI, Request
from fastapi.staticfiles import StaticFiles
from langgraph.checkpoint.redis.aio import AsyncRedisSaver
from redis.asyncio import from_url as redis_from_url
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from app.agents.graph import build_graph
from app.api.deps import require_internal_auth, require_staff_basic
from app.api.routes import (
    basket,
    catalog,
    customers,
    health,
    internal,
    orders,
    payments,
    staff_actions,
    staff_customers,
    staff_orders,
    webhooks,
    widget,
    widget_audio,
)
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.connection import create_engine, create_session_factory
from app.services.dedup import RedisDedupStore
from app.services.scheduler import build_scheduler
from app.services.transcription import GroqWhisperTranscriber
from app.services.waha_client import WAHAClient
from app.services.widget_rate_limit import WidgetRateLimiter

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

    # Phase 4: Groq Whisper transcriber for inbound voice notes. No
    # owned resources — `litellm.atranscription` uses an ad-hoc httpx
    # client per call, so no shutdown step is required.
    fastapi_app.state.transcriber = GroqWhisperTranscriber(
        api_key=settings.groq_api_key.get_secret_value(),
    )

    # Phase 7: widget rate limiter (shares dedup_redis) + session registry.
    fastapi_app.state.widget_rate_limiter = WidgetRateLimiter(
        redis=dedup_redis,
        limit_per_minute=settings.widget_rate_limit_per_minute,
        session_ttl_seconds=settings.widget_session_ttl_seconds,
    )

    async with AsyncRedisSaver.from_conn_string(
        settings.redis_url.get_secret_value(),
    ) as checkpointer:
        # asetup() creates RediSearch indices the checkpointer needs.
        # Idempotent: safe to call on every restart.
        await checkpointer.asetup()
        fastapi_app.state.checkpointer = checkpointer
        fastapi_app.state.graph = build_graph(checkpointer=checkpointer)

        # Phase 5: APScheduler runs four cron jobs in-process. Tests and
        # CI set `SCHEDULER_ENABLED=false` so the loop doesn't fire
        # during test windows. Scheduler MUST shut down before the WAHA
        # client / Redis / DB — otherwise a firing job hits closed
        # resources.
        scheduler = None
        if settings.scheduler_enabled:
            scheduler = build_scheduler(fastapi_app)
            scheduler.start()
            fastapi_app.state.scheduler = scheduler
            _logger.info(
                "scheduler.started",
                job_ids=[j.id for j in scheduler.get_jobs()],
            )

        _logger.info("startup.complete")
        try:
            yield
        finally:
            _logger.info("shutdown.begin")
            if scheduler is not None:
                scheduler.shutdown(wait=False)
                _logger.info("scheduler.stopped")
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
# Internal routes — operator + scheduler-counterpart surface. Shares
# the same Bearer auth as /api/v1/*.
app.include_router(
    internal.router,
    prefix="/internal",
    dependencies=[Depends(require_internal_auth)],
    tags=["internal"],
)
# Staff dashboard routes — HTTP Basic auth gate. Mounted at root so
# the SPA can call `/staff/orders/…` directly without a prefix that
# duplicates the `/staff/static/` static-asset mount below.
app.include_router(
    staff_orders.router,
    dependencies=[Depends(require_staff_basic)],
    tags=["staff"],
)
app.include_router(
    staff_customers.router,
    dependencies=[Depends(require_staff_basic)],
    tags=["staff"],
)
app.include_router(
    staff_actions.router,
    dependencies=[Depends(require_staff_basic)],
    tags=["staff"],
)

# Widget routes — unauthenticated public surface. Security lives
# inside the handlers (origin allow-list + rate limit + session auth).
app.include_router(widget.router, tags=["widget"])
app.include_router(widget_audio.router, tags=["widget"])
# Static assets for the widget (JS/CSS/demo.html). Path traversal is
# blocked by StaticFiles. CSP header added by the middleware below.
app.mount(
    "/widget/static",
    StaticFiles(directory="app/widget/static"),
    name="widget_static",
)
# Static assets for the staff dashboard (Phase 8). Same StaticFiles
# hardening as the widget. API routes at /staff/* are mounted ABOVE
# this (earlier in include_router calls), so path precedence is:
# router matches first, static only if no router hit.
app.mount(
    "/staff/static",
    StaticFiles(directory="app/dashboard/static"),
    name="staff_static",
)


def _build_csp(frame_ancestors: str) -> str:
    """Compose the CSP header shared by /widget/* and /staff/*.

    Both SPAs ship as a hashed ES module + a single CSS file, no inline
    scripts, no eval. ``style-src 'self' 'unsafe-inline'`` is kept
    because Tailwind v4 + Radix primitives emit inline style attributes
    at runtime (e.g., Radix focus-trap positioning); these are safe
    because no user content drives them.
    """
    return (
        "default-src 'self'; "
        "script-src 'self'; "
        "connect-src 'self' ws: wss: http: https:; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; "
        f"frame-ancestors {frame_ancestors}"
    )


class _StaticAppCSPMiddleware(BaseHTTPMiddleware):
    """Set a locked-down Content-Security-Policy on widget + staff SPAs.

    Scope: only requests whose path starts with ``/widget/`` or
    ``/staff/``. Everything else (``/api/v1/*``, webhooks, internal
    routes, `/health`) keeps whatever headers the handler set.

    Phase 8 extends this middleware (previously widget-only) to cover
    the staff dashboard at ``/staff/*``. `frame-ancestors` is enumerated
    per-surface: widget uses ``WIDGET_FRAME_ANCESTORS``, staff uses
    ``STAFF_FRAME_ANCESTORS`` — each defaults to ``'self'`` and can be
    overridden per deployment for explicit third-party embeds.

    Hardening (Phase 7.5 + 8):
    - ``script-src 'self'`` — blocks inline/eval; Vite builds have no
      inline scripts.
    - ``frame-ancestors`` enumerated per surface — third-party phishing
      sites cannot iframe either the widget or the staff dashboard.
    - ``X-Content-Type-Options: nosniff`` + ``Referrer-Policy:
      strict-origin-when-cross-origin`` as defense-in-depth.
    """

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        response = await call_next(request)
        path = request.url.path
        settings = request.app.state.settings
        frame_ancestors: str | None = None
        if path.startswith("/widget/"):
            frame_ancestors = settings.widget_frame_ancestors or "'self'"
        elif path.startswith("/staff/"):
            frame_ancestors = settings.staff_frame_ancestors or "'self'"
        if frame_ancestors is not None:
            response.headers["Content-Security-Policy"] = _build_csp(
                frame_ancestors,
            )
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["Referrer-Policy"] = (
                "strict-origin-when-cross-origin"
            )
        return response


app.add_middleware(_StaticAppCSPMiddleware)
