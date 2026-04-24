"""Widget WebSocket envelope schemas (Phase 7).

Wire protocol is JSON-per-frame. Every inbound frame has a ``type``
tag; the handler dispatches on that. Outbound frames use the same
shape with different type tags.

Inbound frame types:
- ``chat``        — user typed a text message.
- ``identify``    — user submits a phone for CRM attribution + thread
                    migration.
- ``audio_transcript`` — user recorded audio; the client already POSTed
                    it to ``/widget/audio`` and received a transcript,
                    which it now sends as a normal chat turn.

Outbound frame types:
- ``ready``       — initial handshake, carries the server-assigned
                    session UUID. Client persists it to ``localStorage``
                    so reloads resume.
- ``reply``       — agent response text.
- ``ack``         — acknowledges non-chat commands (identify).
- ``error``       — structured error the client can surface.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field

# ---------- inbound ----------


class ChatInbound(BaseModel):
    type: Literal["chat"] = "chat"
    text: Annotated[str, Field(min_length=1, max_length=4000)]


class IdentifyInbound(BaseModel):
    type: Literal["identify"] = "identify"
    phone: Annotated[str, Field(min_length=6, max_length=32)]


class AudioTranscriptInbound(BaseModel):
    type: Literal["audio_transcript"] = "audio_transcript"
    text: Annotated[str, Field(min_length=1, max_length=4000)]
    language: str | None = None


WidgetInbound = ChatInbound | IdentifyInbound | AudioTranscriptInbound


# ---------- outbound ----------


class ReadyOutbound(BaseModel):
    type: Literal["ready"] = "ready"
    session_uuid: str


class ReplyOutbound(BaseModel):
    type: Literal["reply"] = "reply"
    text: str


class AckOutbound(BaseModel):
    type: Literal["ack"] = "ack"
    action: str
    detail: str | None = None


class ErrorOutbound(BaseModel):
    type: Literal["error"] = "error"
    code: str
    text: str


WidgetOutbound = ReadyOutbound | ReplyOutbound | AckOutbound | ErrorOutbound
