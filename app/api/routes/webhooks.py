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
from langchain_core.messages import AIMessage, HumanMessage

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
from app.services.razorpay_client import RazorpayClient
from app.services.waha_client import normalize_phone, to_waha_chat_id

if TYPE_CHECKING:
    from fastapi import FastAPI

router = APIRouter()
_logger = structlog.get_logger(__name__)

_CONFIRMATION_TEMPLATE = (
    "Payment received ✓ Your order {order_id} is confirmed for delivery on {delivery}. "
    "We'll send another note once it's out for delivery. Thank you!"
)

_RATE_LIMIT_REPLY = (
    "One moment please — we're a bit busy right now. Could you try again in a few seconds?"
)
_GENERIC_ERROR_REPLY = (
    "Sorry, something went wrong on our side. Please try again in a moment — "
    "our team has been notified."
)
_GRAPH_EMPTY_REPLY = (
    "I'm not sure how to help with that yet. Could you rephrase?"
)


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


def _verify_waha_signature(headers: Any, body: bytes, api_key: str) -> bool:
    """Verify inbound WAHA webhook authenticity.

    WAHA's HMAC behaviour varies by engine + edition. This helper
    accepts three valid auth proofs, any one of which satisfies the
    route:

    1. ``X-Webhook-Hmac`` / ``X-Waha-Signature`` header whose value is
       HMAC-SHA256(api_key, raw_body) as a hex digest.
    2. ``X-Api-Key`` header that matches ``api_key`` exactly
       (constant-time compare).

    All comparisons use ``hmac.compare_digest``. A missing + mismatched
    combination returns False. See ``docs/phase3_webhook_auth.md`` for
    the fallback-order rationale.
    """
    expected_hmac = hmac.new(
        api_key.encode("utf-8"), body, hashlib.sha256,
    ).hexdigest()
    candidate_hmacs = [
        headers.get("X-Webhook-Hmac", ""),
        headers.get("X-Waha-Signature", ""),
    ]
    for candidate in candidate_hmacs:
        if candidate and hmac.compare_digest(expected_hmac, candidate):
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
    if message.type != "chat":
        # Phase 4 handles audio; other types intentionally dropped.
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
    )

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

        reply = await _invoke_graph_for_inbound(fastapi_app, phone, text)
    except Exception as exc:  # noqa: BLE001 — never crash the background worker
        reply = _classify_error_reply(exc)
        _logger.exception(
            "webhook.whatsapp.graph_error",
            message_id=message_id, phone=phone,
        )

    if not reply:
        reply = _GRAPH_EMPTY_REPLY

    try:
        await fastapi_app.state.waha_client.send_text(chat_id, reply)
    except Exception:
        _logger.exception(
            "webhook.whatsapp.send_error",
            message_id=message_id, phone=phone,
        )


async def _invoke_graph_for_inbound(
    fastapi_app: FastAPI, phone: str, text: str,
) -> str:
    """Run one graph turn for ``phone`` and return the reply text."""
    settings = fastapi_app.state.settings
    config: dict[str, Any] = {
        "configurable": {
            "thread_id": phone,
            "settings": settings,
            "http_client": fastapi_app.state.http_client,
            "base_url": "http://localhost:8000",
            "internal_secret": settings.internal_shared_secret.get_secret_value(),
            "customer_phone": phone,
            "channel": "whatsapp",
        },
    }
    state: dict[str, Any] = {
        "messages": [HumanMessage(content=text)],
        "customer_phone": phone,
        "channel": "whatsapp",
    }
    result = await fastapi_app.state.graph.ainvoke(state, config)
    messages = result.get("messages", [])
    # Walk backwards; first AIMessage with string content is the reply.
    for msg in reversed(messages):
        if isinstance(msg, AIMessage) and isinstance(msg.content, str) and msg.content.strip():
            return msg.content.strip()
    return ""


def _classify_error_reply(exc: Exception) -> str:
    """Pick a short customer-facing reply based on the exception class."""
    # Lazy import — litellm is a heavy transitive; keep it off the hot
    # request path by only importing when an exception fires.
    try:
        from litellm.exceptions import RateLimitError  # noqa: PLC0415
    except ImportError:
        RateLimitError = None  # type: ignore[assignment,misc]
    if RateLimitError is not None and isinstance(exc, RateLimitError):
        return _RATE_LIMIT_REPLY
    return _GENERIC_ERROR_REPLY
