"""``POST /widget/audio`` — browser voice upload → Whisper transcript.

Phase 7 voice path. The widget records a blob via ``MediaRecorder``
and POSTs it here; the server transcribes via the existing
``GroqWhisperTranscriber`` and returns the text. The widget then
sends a normal ``{"type":"audio_transcript", text}`` frame on the
WebSocket — we deliberately decouple transcription from the graph
invocation so a slow Whisper call doesn't block the WS event loop.

Auth model: no bearer, no cookie. The client sends its
``X-Widget-Session`` header carrying the session UUID it received
from the WS ``ready`` frame. The server validates the UUID against
the Redis session set the WS handler populated (TTL =
``widget_session_ttl_seconds``). An unknown or expired UUID → 401.

Body cap: 25 MiB (shared ``MAX_AUDIO_BYTES``) — enforced at Caddy
(``request_body max_size``) and again here. A streaming read avoids
buffering the whole payload before the cap check.

Rate limiting: same per-session token bucket as the WS, with a 5-token
cost per audio upload (5× a chat turn) so voice abuse hits the cap
before chat spam does.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated

import structlog
from fastapi import APIRouter, File, Header, HTTPException, Request, UploadFile, status

from app.api.schemas.widget_audio import WidgetAudioResponse
from app.services.transcription import (
    MAX_AUDIO_BYTES,
    TranscriptionError,
    WAHAMediaTooLarge,
)
from app.services.widget_rate_limit import COST_AUDIO

if TYPE_CHECKING:
    from app.services.transcription import Transcriber
    from app.services.widget_rate_limit import WidgetRateLimiter

router = APIRouter()
_logger = structlog.get_logger(__name__)

_ALLOWED_MIMETYPES = frozenset({
    "audio/ogg", "audio/mpeg", "audio/mp4", "audio/wav", "audio/webm",
    "audio/x-m4a", "audio/m4a", "audio/aac",
})


@router.post("/widget/audio", response_model=WidgetAudioResponse)
async def widget_audio(
    request: Request,
    audio: Annotated[
        UploadFile, File(description="Recorded audio blob (<25 MiB)"),
    ],
    x_widget_session: Annotated[
        str | None, Header(alias="X-Widget-Session"),
    ] = None,
) -> WidgetAudioResponse:
    if not x_widget_session:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="missing X-Widget-Session header",
        )

    limiter: WidgetRateLimiter = request.app.state.widget_rate_limiter
    if not await limiter.is_session_valid(x_widget_session):
        _logger.warning(
            "widget.audio.unknown_session",
            session_uuid_prefix=x_widget_session[:8],
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="unknown or expired widget session",
        )

    if not await limiter.check_and_consume(x_widget_session, cost=COST_AUDIO):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="rate limit exceeded",
        )

    mimetype = (audio.content_type or "application/octet-stream").split(";", 1)[0].strip()
    if mimetype not in _ALLOWED_MIMETYPES:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"mimetype {mimetype!r} not supported",
        )

    # Stream-read up to MAX_AUDIO_BYTES + 1; bail out on overflow.
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await audio.read(64 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > MAX_AUDIO_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=f"audio exceeds {MAX_AUDIO_BYTES} bytes",
            )
        chunks.append(chunk)
    body = b"".join(chunks)

    transcriber: Transcriber = request.app.state.transcriber
    filename = audio.filename or "voice.ogg"
    try:
        result = await transcriber.transcribe(
            body, mimetype, filename=filename,
        )
    except WAHAMediaTooLarge as exc:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=str(exc),
        ) from exc
    except TranscriptionError as exc:
        _logger.exception(
            "widget.audio.transcription_error",
            session_uuid_prefix=x_widget_session[:8],
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="transcription failed",
        ) from exc

    return WidgetAudioResponse(
        transcript=result.text,
        language=result.language,
        actual_seconds=result.actual_seconds,
        billed_seconds=result.billed_seconds,
        latency_ms=result.latency_ms,
    )
