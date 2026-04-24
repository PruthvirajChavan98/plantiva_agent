"""Widget WebSocket route — Phase 7.

The first unauthenticated public surface beyond HMAC-verified
webhooks. Security-critical; every defense is explicit:

1. Pre-``accept()`` origin check against ``Settings.widget_allowed_origins``
   (fail-closed on empty). Same-origin requests pass because the
   ``Origin`` header matches the server's own host.
2. Per-session Redis token bucket (30 msgs / 60 s default) gates every
   chat + audio-transcript turn. Audio costs 5× a chat turn.
3. Session UUID generated server-side on ``accept()``; client receives
   it in the ``ready`` frame and persists to localStorage. Same UUID
   is required for ``/widget/audio`` POSTs (registered via
   ``WidgetRateLimiter.register_session``).
4. Anonymous sessions run with ``customer_phone=None``, ``thread_id =
   "web:<uuid>"``. After ``identify``, the server normalises the phone
   and rebinds ``thread_id = phone`` so history unifies with WhatsApp.
5. Graph errors become a short customer-facing reply via
   ``classify_error_reply`` — same copy as the WhatsApp webhook.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import structlog
from fastapi import APIRouter, WebSocket, status
from pydantic import TypeAdapter, ValidationError

from app.api.schemas.widget import (
    AckOutbound,
    AudioTranscriptInbound,
    ChatInbound,
    ErrorOutbound,
    IdentifyInbound,
    ReadyOutbound,
    ReplyOutbound,
    WidgetInbound,
    WidgetOutbound,
)
from app.db.repositories import CustomerRepository
from app.services.graph_invoker import invoke_graph
from app.services.reply_errors import (
    GRAPH_EMPTY_REPLY,
    classify_error_reply,
)
from app.services.waha_client import normalize_phone
from app.services.widget_rate_limit import COST_AUDIO, COST_CHAT

if TYPE_CHECKING:
    from app.services.widget_rate_limit import WidgetRateLimiter

router = APIRouter()
_logger = structlog.get_logger(__name__)
_inbound_adapter: TypeAdapter[WidgetInbound] = TypeAdapter(WidgetInbound)


class _SessionState:
    """Per-socket mutable state. Small enough to live in memory for one turn."""

    __slots__ = ("channel", "customer_phone", "identified", "session_uuid", "thread_id")

    def __init__(self, session_uuid: str) -> None:
        self.session_uuid = session_uuid
        self.thread_id = f"web:{session_uuid}"
        self.customer_phone: str | None = None
        self.identified: bool = False
        self.channel = "web"


def _origin_allowed(origin: str | None, allowed_csv: str, self_host: str) -> bool:
    """Fail-closed origin gate.

    - Same-origin requests (Origin header matches server's own host +
      scheme) always pass — the widget is allowed to load itself.
    - Cross-origin requests must match one entry in the CSV allow-list.
    - Empty allow-list + cross-origin → reject.
    - No Origin header (non-browser clients like ``websockets.connect``)
      → allowed, so tests and operators can connect without forging
      headers. Production traffic always carries Origin from browsers.
    """
    if origin is None:
        return True
    try:
        origin_parts = urlsplit(origin)
    except ValueError:
        return False
    if origin_parts.netloc == self_host:
        return True
    if not allowed_csv.strip():
        return False
    allowed = {o.strip().rstrip("/") for o in allowed_csv.split(",") if o.strip()}
    return origin.rstrip("/") in allowed


@router.websocket("/widget/ws")
async def widget_ws(websocket: WebSocket) -> None:
    settings = websocket.app.state.settings
    limiter: WidgetRateLimiter = websocket.app.state.widget_rate_limiter

    origin = websocket.headers.get("origin")
    self_host = websocket.headers.get("host", "")
    if not _origin_allowed(
        origin, settings.widget_allowed_origins, self_host,
    ):
        _logger.warning("widget.ws.origin_rejected", origin=origin)
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    await websocket.accept()
    state = _SessionState(session_uuid=str(uuid.uuid4()))
    await limiter.register_session(state.session_uuid)
    await _send(websocket, ReadyOutbound(session_uuid=state.session_uuid))
    _logger.info("widget.ws.connected", session_uuid=state.session_uuid)

    try:
        while True:
            raw = await websocket.receive_json()
            await _handle_frame(websocket, state, raw, limiter)
    except Exception:
        # Client disconnect or transport error — log once, let the socket
        # close naturally. Never let a bad frame crash the process.
        _logger.info(
            "widget.ws.disconnected", session_uuid=state.session_uuid,
        )


async def _handle_frame(
    websocket: WebSocket,
    state: _SessionState,
    raw: object,
    limiter: WidgetRateLimiter,
) -> None:
    try:
        frame: WidgetInbound = _inbound_adapter.validate_python(raw)
    except ValidationError as exc:
        await _send(
            websocket,
            ErrorOutbound(code="bad_frame", text=str(exc.errors()[:1])),
        )
        return

    if isinstance(frame, IdentifyInbound):
        await _handle_identify(websocket, state, frame)
        return

    cost = COST_AUDIO if isinstance(frame, AudioTranscriptInbound) else COST_CHAT
    if not await limiter.check_and_consume(state.session_uuid, cost=cost):
        await _send(
            websocket,
            ErrorOutbound(
                code="rate_limited",
                text="Too many messages. Please wait a minute.",
            ),
        )
        return

    if isinstance(frame, ChatInbound | AudioTranscriptInbound):
        await _handle_turn(websocket, state, frame.text)


async def _handle_identify(
    websocket: WebSocket,
    state: _SessionState,
    frame: IdentifyInbound,
) -> None:
    try:
        phone = normalize_phone(frame.phone)
    except ValueError:
        await _send(
            websocket,
            ErrorOutbound(code="bad_phone", text="That phone number looks wrong."),
        )
        return

    try:
        async with websocket.app.state.db_session_factory() as session:
            await CustomerRepository(session).upsert(phone, "web")
            await session.commit()
    except Exception:
        _logger.exception(
            "widget.ws.identify_error", session_uuid=state.session_uuid, phone=phone,
        )
        await _send(
            websocket,
            ErrorOutbound(code="identify_failed", text="Could not save your details."),
        )
        return

    state.customer_phone = phone
    state.identified = True
    # Unify thread with WhatsApp history for the same phone.
    state.thread_id = phone
    _logger.info(
        "widget.ws.identified", session_uuid=state.session_uuid, phone=phone,
    )
    await _send(
        websocket,
        AckOutbound(action="identify", detail="thread_migrated"),
    )


async def _handle_turn(
    websocket: WebSocket, state: _SessionState, text: str,
) -> None:
    try:
        reply = await invoke_graph(
            websocket.app,
            thread_id=state.thread_id,
            customer_phone=state.customer_phone,
            channel=state.channel,
            text=text,
        )
    except Exception as exc:  # noqa: BLE001 — never crash the socket
        reply = classify_error_reply(exc)
        _logger.exception(
            "widget.ws.graph_error", session_uuid=state.session_uuid,
        )
    if not reply:
        reply = GRAPH_EMPTY_REPLY
    await _send(websocket, ReplyOutbound(text=reply))


async def _send(websocket: WebSocket, frame: WidgetOutbound) -> None:
    await websocket.send_json(frame.model_dump())
