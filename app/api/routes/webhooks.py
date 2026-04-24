"""Webhook routes — inbound from WhatsApp (WAHA) and Razorpay.

Both endpoints:
1. Read raw body bytes before parsing — HMAC is over the raw body.
2. Verify the upstream signature BEFORE touching any state or parsing.
3. Return 200 immediately; defer graph / DB work to ``BackgroundTasks``
   so WAHA / Razorpay never time out waiting for our inference.
4. Dedup on the upstream's event id (Redis SET-NX + TTL) so retries
   never double-invoke the graph or double-confirm an order.

No ``require_internal_auth`` dependency — HMAC is the auth boundary.
"""

from __future__ import annotations

import hashlib
import hmac
from typing import TYPE_CHECKING, Any

import structlog
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request

from app.api.schemas.webhooks import (
    RazorpayPaymentLinkEvent,
    WAHAMessageEvent,
    WebhookAck,
)
from app.db.repositories import (
    CustomerRepository,
    OrderRepository,
    PaymentRepository,
)
from app.services.graph_invoker import invoke_graph
from app.services.razorpay_client import RazorpayClient
from app.services.reply_errors import (
    GRAPH_EMPTY_REPLY,
    classify_error_reply,
)
from app.services.service_area import is_in_pune_service_area
from app.services.waha_client import normalize_phone, to_waha_chat_id

if TYPE_CHECKING:
    from fastapi import FastAPI

router = APIRouter()
_logger = structlog.get_logger(__name__)

_CONFIRMATION_TEMPLATE = (
    "Payment received ✓ Your order {order_id} is confirmed for delivery on {delivery}. "
    "We'll send another note once it's out for delivery. Thank you!"
)

_VOICE_FALLBACK_REPLY = (
    "Sorry, I couldn't hear that clearly. Could you type your message?"
)
_VOICE_MESSAGE_TYPES = frozenset({"audio", "voice", "ptt"})
_LOCATION_MESSAGE_TYPE = "location"

# Rejection text when a shared pin falls outside the Pune service-area
# bbox. Kept at module scope so the webhook tests can assert on it
# verbatim, and so ops / translators see the exact copy in one place.
_OUT_OF_AREA_REPLY = (
    "Thanks for the pin, but that location is outside our Pune delivery "
    "area. Plantiva delivers within Pune only. Please share a pin within "
    "Pune, or type a Pune address like \"Flat 3B, Oakwood Society, Baner\"."
)


def _format_location_pin(
    *,
    latitude: float,
    longitude: float,
    name: str | None,
    address: str | None,
) -> str:
    """Render a WhatsApp location-share as a text block the agent treats
    as a delivery address.

    Format is deliberately fixed — golden-eval asserts on it, and the
    order_agent prompt tells the model to pass this whole block verbatim
    as the ``delivery_address`` when calling ``place_order``. Ops opens
    the Google Maps URL at packing time.
    """
    lines = [
        "[shared location pin]",
        f"Coordinates: {latitude:.6f}, {longitude:.6f}",
        f"https://maps.google.com/?q={latitude:.6f},{longitude:.6f}",
    ]
    if name:
        lines.append(f"Name: {name}")
    if address:
        lines.append(f"Address: {address}")
    return "\n".join(lines)


# ------------------------- Razorpay webhook -------------------------


@router.post("/webhook/razorpay", response_model=WebhookAck)
async def razorpay_webhook(
    request: Request,
    background: BackgroundTasks,
) -> WebhookAck:
    body = await request.body()
    signature = request.headers.get("X-Razorpay-Signature", "")
    webhook_secret = request.app.state.settings.razorpay_webhook_secret.get_secret_value()
    if not RazorpayClient.verify_webhook_signature(body, signature, webhook_secret):
        _logger.warning("webhook.razorpay.invalid_signature")
        raise HTTPException(status_code=401, detail="invalid signature")

    try:
        event = RazorpayPaymentLinkEvent.model_validate_json(body)
    except ValueError:
        _logger.warning("webhook.razorpay.malformed_body")
        # Verified sender sent us junk — 200 so Razorpay doesn't retry
        # forever on a shape we can't parse.
        return WebhookAck()

    _logger.info(
        "webhook.razorpay.received",
        event_id=event.id,
        event_type=event.event,
    )

    if event.event != "payment_link.paid":
        return WebhookAck()  # Not subscribed to other events.

    dedup = request.app.state.dedup
    if not await dedup.mark_seen(f"razorpay:event:{event.id}"):
        _logger.info("webhook.razorpay.duplicate", event_id=event.id)
        return WebhookAck()

    background.add_task(
        _process_razorpay_paid,
        fastapi_app=request.app,
        event_id=event.id,
        order_id=event.payment_link.reference_id,
        razorpay_payment_id=event.payment.id,
    )
    return WebhookAck()


async def _process_razorpay_paid(
    fastapi_app: FastAPI,
    event_id: str,
    order_id: str,
    razorpay_payment_id: str,
) -> None:
    """Background-task body: mark payment + confirm order + notify customer."""
    session_factory = fastapi_app.state.db_session_factory
    customer_phone: str | None = None
    delivery_date_iso: str = "soon"
    try:
        async with session_factory() as session:
            payment_repo = PaymentRepository(session)
            order_repo = OrderRepository(session)
            customer_repo = CustomerRepository(session)

            payment_changed = await payment_repo.mark_completed(
                order_id, razorpay_payment_id,
            )
            order = await order_repo.transition_to_confirmed(order_id)
            if order is None:
                # Already-confirmed order; re-fetch for customer lookup.
                order = await order_repo.get_by_id(order_id)
            await session.commit()

            if order is not None:
                customer = await customer_repo.get_by_id(order.customer_id)
                if customer is not None:
                    customer_phone = customer.phone
                delivery_date_iso = order.delivery_date.isoformat()

        _logger.info(
            "webhook.razorpay.confirmed",
            event_id=event_id,
            order_id=order_id,
            payment_changed=payment_changed,
        )

        if customer_phone is None:
            _logger.warning(
                "webhook.razorpay.no_customer_phone", order_id=order_id,
            )
            return

        # Only send the confirmation on a real state change — avoids
        # spamming the customer on Razorpay's aggressive retries.
        if payment_changed:
            await fastapi_app.state.waha_client.send_text(
                to_waha_chat_id(customer_phone),
                _CONFIRMATION_TEMPLATE.format(
                    order_id=order_id, delivery=delivery_date_iso,
                ),
            )
    except Exception:
        _logger.exception(
            "webhook.razorpay.error",
            event_id=event_id,
            order_id=order_id,
        )


# -------------------------- WhatsApp webhook --------------------------


# WAHA Core advertises the HMAC algorithm via X-Webhook-Hmac-Algorithm;
# default (when header absent) is SHA-512 per WAHA docs. We also accept
# SHA-256 so older WAHA releases / custom deployments keep working.
_WAHA_HMAC_ALGORITHMS: dict[str, Any] = {
    "sha512": hashlib.sha512,
    "sha256": hashlib.sha256,
}


def _verify_waha_signature(headers: Any, body: bytes, api_key: str) -> bool:
    """Verify inbound WAHA webhook authenticity.

    WAHA's HMAC behaviour varies by engine + edition. This helper
    accepts three valid auth proofs, any one of which satisfies the
    route:

    1. ``X-Webhook-Hmac`` header whose value is
       HMAC-<algo>(api_key, raw_body) as a hex digest, where ``<algo>``
       is dictated by ``X-Webhook-Hmac-Algorithm`` (``sha512`` is
       WAHA Core's default when the header is absent).
    2. ``X-Waha-Signature`` header with the same HMAC shape (legacy
       header name preserved from older WAHA editions).
    3. ``X-Api-Key`` header that matches ``api_key`` exactly
       (constant-time compare).

    All comparisons use ``hmac.compare_digest``. A missing + mismatched
    combination returns False. See ``docs/phase3_webhook_auth.md`` for
    the fallback-order rationale.
    """
    algo_name = headers.get("X-Webhook-Hmac-Algorithm", "").lower() or "sha512"
    hmac_algo = _WAHA_HMAC_ALGORITHMS.get(algo_name)
    candidate_hmacs = [
        headers.get("X-Webhook-Hmac", ""),
        headers.get("X-Waha-Signature", ""),
    ]
    if hmac_algo is not None:
        expected_hmac = hmac.new(
            api_key.encode("utf-8"), body, hmac_algo,
        ).hexdigest()
        for candidate in candidate_hmacs:
            if candidate and hmac.compare_digest(expected_hmac, candidate):
                return True
        # Belt-and-braces: if a caller advertised `sha512` but actually
        # used sha256 (seen on some older mirrors), try sha256 too.
        if algo_name != "sha256":
            fallback = hmac.new(
                api_key.encode("utf-8"), body, hashlib.sha256,
            ).hexdigest()
            for candidate in candidate_hmacs:
                if candidate and hmac.compare_digest(fallback, candidate):
                    return True
    api_key_header = headers.get("X-Api-Key", "")
    return bool(api_key_header) and hmac.compare_digest(api_key, api_key_header)


@router.post("/webhook/whatsapp", response_model=WebhookAck)
async def whatsapp_webhook(
    request: Request,
    background: BackgroundTasks,
) -> WebhookAck:
    body = await request.body()
    api_key = request.app.state.settings.waha_api_key.get_secret_value()
    if not _verify_waha_signature(request.headers, body, api_key):
        _logger.warning("webhook.whatsapp.invalid_auth")
        raise HTTPException(status_code=401, detail="invalid signature")

    try:
        event = WAHAMessageEvent.model_validate_json(body)
    except ValueError:
        _logger.warning("webhook.whatsapp.malformed_body")
        return WebhookAck()

    message = event.data.message
    if (
        message.type != "chat"
        and message.type not in _VOICE_MESSAGE_TYPES
        and message.type != _LOCATION_MESSAGE_TYPE
    ):
        # Phase 4 handles voice/audio/ptt; G1 (plan Addendum 5) handles
        # location. Other types (image, document, …) are intentionally
        # dropped until a future phase.
        _logger.info(
            "webhook.whatsapp.skipped_type",
            message_type=message.type, message_id=message.id,
        )
        return WebhookAck()

    dedup = request.app.state.dedup
    if not await dedup.mark_seen(f"waha:msg:{message.id}"):
        _logger.info("webhook.whatsapp.duplicate", message_id=message.id)
        return WebhookAck()

    try:
        phone = normalize_phone(message.sender)
    except ValueError:
        _logger.warning(
            "webhook.whatsapp.unparseable_sender", sender=message.sender,
        )
        return WebhookAck()

    _logger.info(
        "webhook.whatsapp.received",
        message_id=message.id,
        phone=phone,
        message_type=message.type,
    )

    if message.type in _VOICE_MESSAGE_TYPES:
        media_url = message.media.url if message.media is not None else None
        mimetype = (
            message.media.mimetype if message.media is not None else None
        ) or "audio/ogg"
        background.add_task(
            _process_inbound_voice,
            fastapi_app=request.app,
            phone=phone,
            chat_id=message.sender,
            media_url=media_url,
            mimetype=mimetype,
            message_id=message.id,
        )
        return WebhookAck()

    if message.type == _LOCATION_MESSAGE_TYPE:
        if message.location is None:
            # Validator couldn't coerce coords — WAHA shape we don't know.
            # Drop gracefully and let the customer re-share as text.
            _logger.warning(
                "webhook.whatsapp.location_malformed",
                message_id=message.id,
                phone=phone,
            )
            return WebhookAck()
        if not is_in_pune_service_area(
            message.location.latitude, message.location.longitude,
        ):
            # Pin is outside Pune — reject with a direct WAHA reply so
            # the customer sees immediate feedback. No graph invocation,
            # no order created, no tokens spent. See plan Addendum 6.
            _logger.warning(
                "webhook.whatsapp.location_out_of_area",
                message_id=message.id,
                phone=phone,
                latitude=message.location.latitude,
                longitude=message.location.longitude,
            )
            try:
                await request.app.state.waha_client.send_text(
                    message.sender, _OUT_OF_AREA_REPLY,
                )
            except Exception:  # noqa: BLE001 — never crash the handler on send failure
                _logger.exception(
                    "webhook.whatsapp.out_of_area_reply_failed",
                    message_id=message.id, phone=phone,
                )
            return WebhookAck()
        text = _format_location_pin(
            latitude=message.location.latitude,
            longitude=message.location.longitude,
            name=message.location.name,
            address=message.location.address,
        )
        background.add_task(
            _process_inbound_whatsapp,
            fastapi_app=request.app,
            phone=phone,
            chat_id=message.sender,
            text=text,
            message_id=message.id,
        )
        return WebhookAck()

    background.add_task(
        _process_inbound_whatsapp,
        fastapi_app=request.app,
        phone=phone,
        chat_id=message.sender,
        text=message.body,
        message_id=message.id,
    )
    return WebhookAck()


async def _process_inbound_whatsapp(
    fastapi_app: FastAPI,
    phone: str,
    chat_id: str,
    text: str,
    message_id: str,
) -> None:
    """Background-task body: upsert customer → graph → WAHA sendText."""
    try:
        async with fastapi_app.state.db_session_factory() as session:
            await CustomerRepository(session).upsert(phone, "whatsapp")
            await session.commit()

        reply = await invoke_graph(
            fastapi_app,
            thread_id=phone,
            customer_phone=phone,
            channel="whatsapp",
            text=text,
        )
    except Exception as exc:  # noqa: BLE001 — never crash the background worker
        reply = classify_error_reply(exc)
        _logger.exception(
            "webhook.whatsapp.graph_error",
            message_id=message_id, phone=phone,
        )

    if not reply:
        reply = GRAPH_EMPTY_REPLY

    try:
        await fastapi_app.state.waha_client.send_text(chat_id, reply)
    except Exception:
        _logger.exception(
            "webhook.whatsapp.send_error",
            message_id=message_id, phone=phone,
        )


async def _process_inbound_voice(
    fastapi_app: FastAPI,
    phone: str,
    chat_id: str,
    media_url: str | None,
    mimetype: str,
    message_id: str,
) -> None:
    """Voice-note counterpart to ``_process_inbound_whatsapp``.

    Download → transcribe → feed transcript into the same graph entry
    point as typed messages. On any failure in the voice-only leg
    (missing URL, download failure, transcription failure), reply with
    a spec-mandated fallback asking the customer to type instead. The
    graph leg reuses ``_classify_error_reply`` so Groq rate limits and
    generic errors look the same to the customer regardless of input
    modality.
    """
    if not media_url:
        _logger.warning(
            "webhook.voice.missing_media_url", message_id=message_id, phone=phone,
        )
        await _safe_send(fastapi_app, chat_id, _VOICE_FALLBACK_REPLY, message_id, phone)
        return

    try:
        audio_bytes, detected_mimetype = (
            await fastapi_app.state.waha_client.download_media(media_url)
        )
    except Exception:
        _logger.exception(
            "webhook.voice.download_error",
            message_id=message_id, phone=phone, media_url=media_url,
        )
        await _safe_send(fastapi_app, chat_id, _VOICE_FALLBACK_REPLY, message_id, phone)
        return

    # WAHA headers win over the webhook-declared mimetype — the body is
    # what the transcriber actually sees. Fall back to the webhook
    # value only when the download didn't surface a usable type.
    effective_mimetype = (
        detected_mimetype
        if detected_mimetype and detected_mimetype != "application/octet-stream"
        else mimetype
    )

    # Upsert customer FIRST so a voice-only first-touch still creates
    # the row (same behaviour as typed first-touch).
    try:
        async with fastapi_app.state.db_session_factory() as session:
            await CustomerRepository(session).upsert(phone, "whatsapp")
            await session.commit()
    except Exception:
        _logger.exception(
            "webhook.voice.upsert_error", message_id=message_id, phone=phone,
        )
        await _safe_send(fastapi_app, chat_id, _VOICE_FALLBACK_REPLY, message_id, phone)
        return

    try:
        transcript = await fastapi_app.state.transcriber.transcribe(
            audio_bytes, effective_mimetype,
        )
    except Exception:
        _logger.exception(
            "webhook.voice.transcription_error",
            message_id=message_id, phone=phone, audio_bytes=len(audio_bytes),
        )
        await _safe_send(fastapi_app, chat_id, _VOICE_FALLBACK_REPLY, message_id, phone)
        return

    if not transcript.text.strip():
        _logger.info(
            "webhook.voice.empty_transcript",
            message_id=message_id, phone=phone,
            language=transcript.language,
            actual_seconds=transcript.actual_seconds,
        )
        await _safe_send(fastapi_app, chat_id, _VOICE_FALLBACK_REPLY, message_id, phone)
        return

    _logger.info(
        "webhook.voice.transcribed",
        message_id=message_id, phone=phone,
        language=transcript.language,
        actual_seconds=transcript.actual_seconds,
        billed_seconds=transcript.billed_seconds,
        latency_ms=transcript.latency_ms,
        transcript_chars=len(transcript.text),
    )

    try:
        reply = await invoke_graph(
            fastapi_app,
            thread_id=phone,
            customer_phone=phone,
            channel="whatsapp",
            text=transcript.text,
        )
    except Exception as exc:  # noqa: BLE001
        reply = classify_error_reply(exc)
        _logger.exception(
            "webhook.voice.graph_error", message_id=message_id, phone=phone,
        )

    if not reply:
        reply = GRAPH_EMPTY_REPLY
    await _safe_send(fastapi_app, chat_id, reply, message_id, phone)


async def _safe_send(
    fastapi_app: FastAPI,
    chat_id: str,
    text: str,
    message_id: str,
    phone: str,
) -> None:
    """Send a WhatsApp reply; swallow and log failures (never crash the worker)."""
    try:
        await fastapi_app.state.waha_client.send_text(chat_id, text)
    except Exception:
        _logger.exception(
            "webhook.whatsapp.send_error",
            message_id=message_id, phone=phone,
        )


