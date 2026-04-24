"""Fixtures for API route tests.

`api_client` uses `httpx.ASGITransport(app=app)` — no network, no uvicorn.
Headers pre-populated with a valid Bearer token so individual tests
don't repeat the auth setup.

`api_client_unauthed` is the same client without the Authorization header,
for testing auth rejections.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import TYPE_CHECKING

import httpx
import pytest_asyncio
from fastapi import FastAPI
from redis.asyncio import from_url as redis_from_url

from app.main import app as _app
from app.services.dedup import RedisDedupStore
from app.services.transcription import TranscriptionResult

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

    from app.core.config import Settings


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def app_under_test(
    settings: Settings,
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[FastAPI]:
    """Return the FastAPI app with `app.state` pre-populated.

    We don't run the real lifespan — the engine + session factory from
    the session-scoped test fixtures are attached directly. This avoids
    starting AsyncRedisSaver (not needed for route tests).

    Phase 3: dedup store + a stub WAHA client are attached so webhook
    routes don't crash looking up `app.state.dedup` / `app.state.waha_client`.
    Tests that need to assert outbound sends override `waha_client` in
    the specific test.
    """
    _app.state.settings = settings
    _app.state.db_engine = engine
    _app.state.db_session_factory = session_factory

    # Stub http_client so webhook routes that enrich `RunnableConfig`
    # don't crash. Real API-tool tests still build their own clients.
    _app.state.http_client = httpx.AsyncClient(base_url="http://test-unused")

    dedup_redis = redis_from_url(  # type: ignore[no-untyped-call]
        settings.redis_url.get_secret_value(), decode_responses=False,
    )
    _app.state.dedup = RedisDedupStore(redis=dedup_redis, ttl_seconds=60)

    # Default WAHA client is a captured-sends stub; individual tests can
    # monkeypatch it. We don't import WAHAClient here to keep the import
    # graph lean — tests that want a real-shaped client construct one.
    class _StubWAHA:
        def __init__(self) -> None:
            self.sent: list[tuple[str, str]] = []
            # (url, returned_bytes, returned_mimetype) — overridable per test
            # by mutating .next_media. Defaults to a small valid OGG payload.
            self.next_media: tuple[bytes, str] = (b"fake-audio", "audio/ogg")

        async def send_text(self, chat_id: str, text: str) -> None:
            self.sent.append((chat_id, text))

        async def send_link_preview(
            self, chat_id: str, url: str, title: str,
        ) -> None:
            self.sent.append((chat_id, f"{title}|{url}"))

        async def download_media(self, url: str) -> tuple[bytes, str]:
            _ = url
            return self.next_media

        async def aclose(self) -> None:
            pass

    _app.state.waha_client = _StubWAHA()

    # Phase 4: default stub transcriber. Individual tests can monkeypatch
    # `_app.state.transcriber` to return different results (or raise).
    class _StubTranscriber:
        def __init__(self) -> None:
            self.default_result = TranscriptionResult(
                text="hello transcribed",
                language="en",
                actual_seconds=2.0,
                billed_seconds=10.0,
                latency_ms=10,
            )

        async def transcribe(
            self,
            audio_bytes: bytes,
            mimetype: str,
            *,
            language_hint: str | None = None,
            filename: str = "audio.ogg",
        ) -> TranscriptionResult:
            _ = audio_bytes, mimetype, language_hint, filename
            return self.default_result

    _app.state.transcriber = _StubTranscriber()

    try:
        yield _app
    finally:
        await _app.state.http_client.aclose()
        await dedup_redis.aclose()


@pytest_asyncio.fixture(loop_scope="session")
async def api_client(app_under_test: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    """Authed HTTP client against the ASGI app (no network)."""
    transport = httpx.ASGITransport(app=app_under_test)
    secret = app_under_test.state.settings.internal_shared_secret.get_secret_value()
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
        headers={"Authorization": f"Bearer {secret}"},
    ) as client:
        yield client


@pytest_asyncio.fixture(loop_scope="session")
async def api_client_unauthed(app_under_test: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    """Unauthed HTTP client — for testing auth rejections."""
    transport = httpx.ASGITransport(app=app_under_test)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
