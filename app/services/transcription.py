"""Whisper transcription service — Phase 4.

Wraps ``litellm.atranscription`` against Groq's ``whisper-large-v3``
model so inbound WhatsApp voice notes can be turned into text and fed
into the same LangGraph pipeline as typed messages. The agent never
learns that the input was voice — all normalization happens here.

Design notes:

- ``Transcriber`` is a ``typing.Protocol`` so tests (and Phase 7's web
  widget if we later swap to self-hosted Whisper) can substitute a
  stub without inheriting.
- ``GroqWhisperTranscriber`` is the single production implementation.
  No second SDK is added — ``litellm`` is already in the pinned stack
  and its ``atranscription`` helper resolves the provider from the
  ``groq/…`` prefix.
- Size cap (``MAX_AUDIO_BYTES`` = 25 MiB) mirrors Whisper's published
  upload limit. We enforce it on the caller side (via
  ``WAHAClient.download_media``) and defensively inside ``transcribe``
  so a mis-wired caller can't slip through.
- ``response_format="verbose_json"`` gives us language + per-segment
  timestamps; we record the detected language in logs so Pune's
  multilingual customer mix is observable.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Protocol

import structlog

MAX_AUDIO_BYTES = 25 * 1024 * 1024  # Whisper's documented per-request cap.
_MODEL = "groq/whisper-large-v3"
# Groq bills Whisper in 10-second increments with a 10-second floor.
_WHISPER_BILLING_FLOOR_SECONDS = 10.0

_logger = structlog.get_logger(__name__)


class TranscriptionError(Exception):
    """Raised when transcription fails. Wraps any upstream ``litellm`` error."""


class WAHAMediaTooLarge(Exception):
    """Raised by ``WAHAClient.download_media`` + defensively here."""


@dataclass(frozen=True, slots=True)
class TranscriptionResult:
    """Normalised transcription output.

    ``actual_seconds`` is the detected audio length (from Whisper's
    verbose JSON ``duration`` field, clamped to 0). ``billed_seconds``
    applies Groq's 10-second billing floor so log-derived cost figures
    match the bill. ``latency_ms`` is wall-clock from the first byte
    sent to the last byte received.
    """

    text: str
    language: str
    actual_seconds: float
    billed_seconds: float
    latency_ms: int


class Transcriber(Protocol):
    """Structural type every transcription implementation conforms to."""

    async def transcribe(
        self,
        audio_bytes: bytes,
        mimetype: str,
        *,
        language_hint: str | None = None,
        filename: str = "audio.ogg",
    ) -> TranscriptionResult: ...


class GroqWhisperTranscriber:
    """Production transcriber — Groq ``whisper-large-v3`` via ``litellm``."""

    def __init__(self, api_key: str) -> None:
        self._api_key = api_key

    async def transcribe(
        self,
        audio_bytes: bytes,
        mimetype: str,
        *,
        language_hint: str | None = None,
        filename: str = "audio.ogg",
    ) -> TranscriptionResult:
        if len(audio_bytes) > MAX_AUDIO_BYTES:
            msg = (
                f"audio size {len(audio_bytes)} bytes exceeds "
                f"Whisper cap {MAX_AUDIO_BYTES}"
            )
            raise WAHAMediaTooLarge(msg)

        # Lazy import — `litellm` initialises heavy global state on
        # import. Keeping it lazy avoids paying the cost in processes
        # that never transcribe (e.g., eval scripts).
        from litellm import atranscription  # noqa: PLC0415

        kwargs: dict[str, Any] = {
            "model": _MODEL,
            "file": (filename, audio_bytes, mimetype),
            "response_format": "verbose_json",
            "api_key": self._api_key,
            "temperature": 0.0,
        }
        if language_hint:
            kwargs["language"] = language_hint

        started = time.perf_counter()
        try:
            response = await atranscription(**kwargs)
        except Exception as exc:  # noqa: BLE001 — wrap every upstream failure
            latency_ms = int((time.perf_counter() - started) * 1000)
            _logger.warning(
                "transcription.failed",
                error_type=type(exc).__name__,
                latency_ms=latency_ms,
                audio_bytes=len(audio_bytes),
                mimetype=mimetype,
            )
            raise TranscriptionError(str(exc)) from exc

        latency_ms = int((time.perf_counter() - started) * 1000)

        text = _extract_text(response)
        language = _extract_language(response) or (language_hint or "unknown")
        actual_seconds = max(_extract_duration(response), 0.0)
        billed_seconds = max(actual_seconds, _WHISPER_BILLING_FLOOR_SECONDS)

        _logger.info(
            "transcription.completed",
            language=language,
            actual_seconds=round(actual_seconds, 2),
            billed_seconds=round(billed_seconds, 2),
            latency_ms=latency_ms,
            transcript_chars=len(text),
            audio_bytes=len(audio_bytes),
            mimetype=mimetype,
        )

        return TranscriptionResult(
            text=text,
            language=language,
            actual_seconds=actual_seconds,
            billed_seconds=billed_seconds,
            latency_ms=latency_ms,
        )


def _extract_text(response: Any) -> str:
    # LiteLLM returns either a Pydantic-like object with `.text` or a
    # dict-like wrapper. Handle both without a hard dependency on a
    # specific wrapper version.
    text = getattr(response, "text", None)
    if text is None and isinstance(response, dict):
        text = response.get("text")
    return (text or "").strip()


def _extract_language(response: Any) -> str | None:
    lang = getattr(response, "language", None)
    if lang is None and isinstance(response, dict):
        lang = response.get("language")
    return lang if isinstance(lang, str) else None


def _extract_duration(response: Any) -> float:
    duration = getattr(response, "duration", None)
    if duration is None and isinstance(response, dict):
        duration = response.get("duration")
    try:
        return float(duration) if duration is not None else 0.0
    except (TypeError, ValueError):
        return 0.0
