"""Tests for ``POST /widget/audio`` — session auth + size cap + mimetype gate."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any

import httpx
import pytest

from app.services.transcription import (
    MAX_AUDIO_BYTES,
    TranscriptionError,
    TranscriptionResult,
)

if TYPE_CHECKING:
    from fastapi import FastAPI


class _SessionAwareLimiter:
    """Stub that registers + validates the session UUID but never rate-limits."""

    def __init__(self) -> None:
        self.registered: set[str] = set()
        self.reject_next = False

    async def register_session(self, session_uuid: str) -> None:
        self.registered.add(session_uuid)

    async def is_session_valid(self, session_uuid: str) -> bool:
        return session_uuid in self.registered

    async def check_and_consume(
        self, session_uuid: str, *, cost: int = 1,
    ) -> bool:
        _ = session_uuid, cost
        if self.reject_next:
            self.reject_next = False
            return False
        return True


@pytest.fixture
def with_audio_limiter(
    app_under_test: FastAPI, monkeypatch: pytest.MonkeyPatch,
) -> _SessionAwareLimiter:
    limiter = _SessionAwareLimiter()
    monkeypatch.setattr(
        app_under_test.state, "widget_rate_limiter", limiter, raising=False,
    )
    return limiter


@pytest.fixture
def with_transcriber(
    app_under_test: FastAPI, monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _Stub:
        default_result = TranscriptionResult(
            text="hello from widget audio",
            language="en",
            actual_seconds=2.0,
            billed_seconds=10.0,
            latency_ms=12,
        )
        raise_on_call: Exception | None = None

        async def transcribe(
            self,
            audio_bytes: bytes,
            mimetype: str,
            *,
            language_hint: str | None = None,
            filename: str = "audio.ogg",
        ) -> TranscriptionResult:
            _ = audio_bytes, mimetype, language_hint, filename
            if self.raise_on_call is not None:
                raise self.raise_on_call
            return self.default_result

    stub = _Stub()
    monkeypatch.setattr(
        app_under_test.state, "transcriber", stub, raising=False,
    )
    return stub  # type: ignore[return-value]


class TestAuth:
    async def test_missing_session_header_is_401(
        self,
        api_client_unauthed: httpx.AsyncClient,
        with_audio_limiter: _SessionAwareLimiter,  # noqa: ARG002
    ) -> None:
        response = await api_client_unauthed.post(
            "/widget/audio",
            files={"audio": ("voice.ogg", b"\x00" * 100, "audio/ogg")},
        )
        assert response.status_code == 401

    async def test_unknown_session_is_401(
        self,
        api_client_unauthed: httpx.AsyncClient,
        with_audio_limiter: _SessionAwareLimiter,  # noqa: ARG002
    ) -> None:
        response = await api_client_unauthed.post(
            "/widget/audio",
            headers={"X-Widget-Session": str(uuid.uuid4())},
            files={"audio": ("voice.ogg", b"\x00" * 100, "audio/ogg")},
        )
        assert response.status_code == 401


class TestHappyPath:
    async def test_valid_upload_returns_transcript(
        self,
        api_client_unauthed: httpx.AsyncClient,
        with_audio_limiter: _SessionAwareLimiter,
        with_transcriber: Any,  # noqa: ARG002
    ) -> None:
        session_uuid = str(uuid.uuid4())
        await with_audio_limiter.register_session(session_uuid)

        response = await api_client_unauthed.post(
            "/widget/audio",
            headers={"X-Widget-Session": session_uuid},
            files={"audio": ("voice.ogg", b"\x00" * 500, "audio/ogg")},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["transcript"] == "hello from widget audio"
        assert data["language"] == "en"
        assert data["billed_seconds"] == 10.0
        assert "upload_id" in data


class TestBodyCap:
    async def test_oversize_body_returns_413(
        self,
        api_client_unauthed: httpx.AsyncClient,
        with_audio_limiter: _SessionAwareLimiter,
        with_transcriber: Any,  # noqa: ARG002
    ) -> None:
        session_uuid = str(uuid.uuid4())
        await with_audio_limiter.register_session(session_uuid)

        response = await api_client_unauthed.post(
            "/widget/audio",
            headers={"X-Widget-Session": session_uuid},
            files={"audio": (
                "big.ogg",
                b"\x00" * (MAX_AUDIO_BYTES + 100),
                "audio/ogg",
            )},
        )
        assert response.status_code == 413


class TestMimetype:
    async def test_bad_mimetype_returns_415(
        self,
        api_client_unauthed: httpx.AsyncClient,
        with_audio_limiter: _SessionAwareLimiter,
        with_transcriber: Any,  # noqa: ARG002
    ) -> None:
        session_uuid = str(uuid.uuid4())
        await with_audio_limiter.register_session(session_uuid)

        response = await api_client_unauthed.post(
            "/widget/audio",
            headers={"X-Widget-Session": session_uuid},
            files={"audio": ("evil.exe", b"\x00" * 100, "application/x-msdownload")},
        )
        assert response.status_code == 415


class TestRateLimit:
    async def test_rate_limit_returns_429(
        self,
        api_client_unauthed: httpx.AsyncClient,
        with_audio_limiter: _SessionAwareLimiter,
        with_transcriber: Any,  # noqa: ARG002
    ) -> None:
        session_uuid = str(uuid.uuid4())
        await with_audio_limiter.register_session(session_uuid)
        with_audio_limiter.reject_next = True

        response = await api_client_unauthed.post(
            "/widget/audio",
            headers={"X-Widget-Session": session_uuid},
            files={"audio": ("voice.ogg", b"\x00" * 100, "audio/ogg")},
        )
        assert response.status_code == 429


class TestTranscriberError:
    async def test_transcription_failure_returns_502(
        self,
        api_client_unauthed: httpx.AsyncClient,
        app_under_test: FastAPI,
        with_audio_limiter: _SessionAwareLimiter,
        with_transcriber: Any,
    ) -> None:
        session_uuid = str(uuid.uuid4())
        await with_audio_limiter.register_session(session_uuid)
        app_under_test.state.transcriber.raise_on_call = TranscriptionError(
            "groq down",
        )

        response = await api_client_unauthed.post(
            "/widget/audio",
            headers={"X-Widget-Session": session_uuid},
            files={"audio": ("voice.ogg", b"\x00" * 100, "audio/ogg")},
        )
        assert response.status_code == 502
