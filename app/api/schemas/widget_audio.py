"""Response DTO for ``POST /widget/audio`` (Phase 7)."""

from __future__ import annotations

import uuid

from pydantic import BaseModel, Field


class WidgetAudioResponse(BaseModel):
    """Transcription result the widget sends back to the user as text."""

    upload_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    transcript: str
    language: str
    actual_seconds: float
    billed_seconds: float
    latency_ms: int
