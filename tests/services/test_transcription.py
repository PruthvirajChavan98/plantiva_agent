"""Tests for ``app.services.transcription.GroqWhisperTranscriber``.

``litellm.atranscription`` is monkey-patched at the module level so no
network traffic or Groq credentials are required.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from app.services import transcription as transcription_mod
from app.services.transcription import (
    MAX_AUDIO_BYTES,
    GroqWhisperTranscriber,
    TranscriptionError,
    TranscriptionResult,
    WAHAMediaTooLarge,
)


def _fake_response(
    text: str = "hello from whisper",
    language: str = "en",
    duration: float = 2.5,
) -> SimpleNamespace:
    return SimpleNamespace(text=text, language=language, duration=duration)


@pytest.fixture
def capture_litellm(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Monkeypatch ``litellm.atranscription`` to record kwargs + return ``captured['response']``."""
    captured: dict[str, Any] = {"calls": [], "response": _fake_response()}

    async def fake_atranscription(**kwargs: Any) -> Any:
        captured["calls"].append(kwargs)
        if isinstance(captured.get("raise"), Exception):
            raise captured["raise"]
        return captured["response"]

    import litellm  # noqa: PLC0415

    monkeypatch.setattr(litellm, "atranscription", fake_atranscription)
    return captured


class TestHappyPath:
    async def test_sends_expected_kwargs(
        self, capture_litellm: dict[str, Any],
    ) -> None:
        transcriber = GroqWhisperTranscriber(api_key="test-key")
        result = await transcriber.transcribe(
            b"fake-audio-bytes", "audio/ogg",
        )

        assert isinstance(result, TranscriptionResult)
        assert result.text == "hello from whisper"
        assert result.language == "en"
        assert result.actual_seconds == pytest.approx(2.5)
        assert result.billed_seconds == pytest.approx(10.0)  # floor applied
        assert result.latency_ms >= 0

        assert len(capture_litellm["calls"]) == 1
        call = capture_litellm["calls"][0]
        assert call["model"] == "groq/whisper-large-v3"
        assert call["response_format"] == "verbose_json"
        assert call["api_key"] == "test-key"
        assert call["temperature"] == 0.0
        filename, audio, mimetype = call["file"]
        assert filename == "audio.ogg"
        assert audio == b"fake-audio-bytes"
        assert mimetype == "audio/ogg"

    async def test_language_hint_passes_through(
        self, capture_litellm: dict[str, Any],
    ) -> None:
        transcriber = GroqWhisperTranscriber(api_key="k")
        await transcriber.transcribe(
            b"bytes", "audio/ogg", language_hint="hi",
        )
        assert capture_litellm["calls"][0]["language"] == "hi"

    async def test_filename_override_propagates(
        self, capture_litellm: dict[str, Any],
    ) -> None:
        transcriber = GroqWhisperTranscriber(api_key="k")
        await transcriber.transcribe(
            b"bytes", "audio/mp4", filename="voice.m4a",
        )
        filename, _, _ = capture_litellm["calls"][0]["file"]
        assert filename == "voice.m4a"


class TestBillingFloor:
    async def test_actual_above_floor_billed_as_actual(
        self, capture_litellm: dict[str, Any],
    ) -> None:
        capture_litellm["response"] = _fake_response(duration=30.0)
        transcriber = GroqWhisperTranscriber(api_key="k")
        result = await transcriber.transcribe(b"bytes", "audio/ogg")
        assert result.actual_seconds == pytest.approx(30.0)
        assert result.billed_seconds == pytest.approx(30.0)

    async def test_actual_below_floor_billed_as_floor(
        self, capture_litellm: dict[str, Any],
    ) -> None:
        capture_litellm["response"] = _fake_response(duration=3.1)
        transcriber = GroqWhisperTranscriber(api_key="k")
        result = await transcriber.transcribe(b"bytes", "audio/ogg")
        assert result.actual_seconds == pytest.approx(3.1)
        assert result.billed_seconds == pytest.approx(10.0)

    async def test_missing_duration_defaults_to_zero(
        self, capture_litellm: dict[str, Any],
    ) -> None:
        capture_litellm["response"] = SimpleNamespace(
            text="hi", language="en",  # no `duration`
        )
        transcriber = GroqWhisperTranscriber(api_key="k")
        result = await transcriber.transcribe(b"bytes", "audio/ogg")
        assert result.actual_seconds == 0.0
        assert result.billed_seconds == pytest.approx(10.0)


class TestSizeGuard:
    async def test_rejects_oversize_audio(self) -> None:
        transcriber = GroqWhisperTranscriber(api_key="k")
        too_big = b"x" * (MAX_AUDIO_BYTES + 1)
        with pytest.raises(WAHAMediaTooLarge):
            await transcriber.transcribe(too_big, "audio/ogg")


class TestErrorWrapping:
    async def test_any_upstream_exception_becomes_transcription_error(
        self, capture_litellm: dict[str, Any],
    ) -> None:
        capture_litellm["raise"] = RuntimeError("groq exploded")
        transcriber = GroqWhisperTranscriber(api_key="k")
        with pytest.raises(TranscriptionError, match="groq exploded"):
            await transcriber.transcribe(b"bytes", "audio/ogg")


class TestResponseShapeFlexibility:
    async def test_handles_dict_response(
        self, capture_litellm: dict[str, Any],
    ) -> None:
        capture_litellm["response"] = {
            "text": "dict form",
            "language": "mr",
            "duration": 1.2,
        }
        transcriber = GroqWhisperTranscriber(api_key="k")
        result = await transcriber.transcribe(b"bytes", "audio/ogg")
        assert result.text == "dict form"
        assert result.language == "mr"


def test_module_exports_expected_symbols() -> None:
    for name in (
        "MAX_AUDIO_BYTES", "GroqWhisperTranscriber",
        "Transcriber", "TranscriptionError", "TranscriptionResult",
        "WAHAMediaTooLarge",
    ):
        assert hasattr(transcription_mod, name)
