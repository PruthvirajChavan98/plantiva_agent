"""GET /health — four probes with a JSON envelope.

Severity ladder (spec DoD item 4 + plan R6):

- Postgres OR Redis unreachable → top-level ``status="unhealthy"``,
  HTTP 503. These are hard dependencies; without them the app cannot
  serve traffic.
- WAHA unreachable → ``status="degraded"``, HTTP 200. WAHA takes
  20–60 s to boot its WhatsApp session on first start; the app is
  still functional for everything except outbound WAHA sends.
- All probes green → ``status="healthy"``, HTTP 200.

Probes run concurrently via `asyncio.gather` to keep the endpoint
under ~500 ms even if one backend is slow.
"""

from __future__ import annotations

import asyncio
from typing import Any, Literal

import httpx
import redis.asyncio as redis_async
import structlog
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.db.connection import check_postgres_health

router = APIRouter()

_logger = structlog.get_logger(__name__)

# Seconds before a single probe is declared unhealthy. Keep tight —
# /health must not hang container orchestration on a slow backend.
_PROBE_TIMEOUT_SECONDS: float = 2.0


class HealthChecks(BaseModel):
    """Per-subsystem status. `version` echoes `APP_VERSION`."""

    postgres: Literal["healthy", "unhealthy"]
    redis: Literal["healthy", "unhealthy"]
    waha: Literal["healthy", "unhealthy"]
    version: str


class HealthResponse(BaseModel):
    """Envelope returned by GET /health."""

    status: Literal["healthy", "degraded", "unhealthy"]
    checks: HealthChecks


async def _check_redis(redis_url: str) -> bool:
    """PING Redis. True on PONG, False on any failure."""
    # redis.asyncio.from_url lacks type annotations upstream; narrow
    # ignore keeps mypy --strict happy without masking real issues.
    client = redis_async.from_url(redis_url)  # type: ignore[no-untyped-call]
    try:
        async with asyncio.timeout(_PROBE_TIMEOUT_SECONDS):
            return bool(await client.ping())
    except Exception:  # noqa: BLE001
        return False
    finally:
        await client.aclose()


async def _check_waha(base_url: str, api_key: str, session_name: str) -> bool:
    """Hit WAHA's /api/sessions/{name} endpoint. True on HTTP 200."""
    headers = {"X-Api-Key": api_key} if api_key else {}
    url = f"{base_url.rstrip('/')}/api/sessions/{session_name}"
    try:
        async with httpx.AsyncClient(timeout=_PROBE_TIMEOUT_SECONDS) as client:
            response = await client.get(url, headers=headers)
            return response.status_code == 200
    except Exception:  # noqa: BLE001
        return False


@router.get(
    "/health",
    response_model=HealthResponse,
    responses={
        200: {"description": "healthy or degraded"},
        503: {"description": "unhealthy — hard dependency down"},
    },
)
async def health(request: Request) -> JSONResponse:
    """Run four probes concurrently and return a tiered envelope."""
    settings: Any = request.app.state.settings
    engine: Any = request.app.state.db_engine

    pg_ok, redis_ok, waha_ok = await asyncio.gather(
        check_postgres_health(engine),
        _check_redis(settings.redis_url.get_secret_value()),
        _check_waha(
            settings.waha_base_url,
            settings.waha_api_key.get_secret_value(),
            settings.waha_session_name,
        ),
    )

    checks = HealthChecks(
        postgres="healthy" if pg_ok else "unhealthy",
        redis="healthy" if redis_ok else "unhealthy",
        waha="healthy" if waha_ok else "unhealthy",
        version=settings.app_version,
    )

    status: Literal["healthy", "degraded", "unhealthy"]
    http_status: int
    if not pg_ok or not redis_ok:
        status = "unhealthy"
        http_status = 503
    elif not waha_ok:
        status = "degraded"
        http_status = 200
    else:
        status = "healthy"
        http_status = 200

    payload = HealthResponse(status=status, checks=checks)
    if status != "healthy":
        _logger.warning(
            "health.non-green",
            status=status,
            postgres=checks.postgres,
            redis=checks.redis,
            waha=checks.waha,
        )
    return JSONResponse(status_code=http_status, content=payload.model_dump())
