"""Payments API routes — Razorpay link generation + local status read.

- `POST /api/v1/payments/links` — for a customer's pending order, create
  a Razorpay Payment Link, persist it via `PaymentRepository`, return
  short URL to the caller. Single transaction.

- `GET /api/v1/payments/{order_id}/status?phone={phone}` — return the
  local `payments` table status (NOT a Razorpay API call). Phase 3
  webhook updates local state; in Phase 2 status is always `pending`.
"""

from __future__ import annotations

from urllib.parse import unquote

from fastapi import APIRouter, Request

from app.api.schemas.envelope import ErrEnvelope, OkEnvelope
from app.api.schemas.payments import (
    CreateLinkRequest,
    PaymentLinkDTO,
    PaymentStatusDTO,
)
from app.db.repositories import (
    CustomerRepository,
    OrderRepository,
    PaymentRepository,
)
from app.services.razorpay_client import RazorpayClient

router = APIRouter()


@router.post(
    "/payments/links",
    response_model=OkEnvelope[PaymentLinkDTO] | ErrEnvelope,
)
async def create_payment_link(
    payload: CreateLinkRequest,
    request: Request,
) -> OkEnvelope[PaymentLinkDTO] | ErrEnvelope:
    settings = request.app.state.settings
    session_factory = request.app.state.db_session_factory
    async with session_factory() as session:
        customer = await CustomerRepository(session).get_by_phone(payload.phone)
        if customer is None:
            return ErrEnvelope(error="No pending order")
        order = await OrderRepository(session).get_pending_for_customer(customer.id)
        if order is None:
            return ErrEnvelope(error="No pending order")
        client = RazorpayClient(
            key_id=settings.razorpay_key_id.get_secret_value(),
            key_secret=settings.razorpay_key_secret.get_secret_value(),
        )
        amount_paise = int(order.total * 100)
        link = await client.create_payment_link(
            amount_paise=amount_paise,
            reference_id=order.id,
            description=f"Plantiva order {order.id}",
            customer_phone=payload.phone,
        )
        await PaymentRepository(session).create(
            order_id=order.id,
            razorpay_link_id=link.id,
            payment_link_url=link.short_url,
        )
        await session.commit()
    return OkEnvelope(
        data=PaymentLinkDTO(
            link_id=link.id,
            short_url=link.short_url,
            order_id=order.id,
            amount_paise=amount_paise,
        ),
    )


@router.get(
    "/payments/{order_id}/status",
    response_model=OkEnvelope[PaymentStatusDTO] | ErrEnvelope,
)
async def get_payment_status(
    order_id: str,
    phone: str,
    request: Request,
) -> OkEnvelope[PaymentStatusDTO] | ErrEnvelope:
    decoded_phone = unquote(phone)
    session_factory = request.app.state.db_session_factory
    async with session_factory() as session:
        customer = await CustomerRepository(session).get_by_phone(decoded_phone)
        if customer is None:
            return ErrEnvelope(error="Payment not found")
        order = await OrderRepository(session).get_by_id(order_id)
        if order is None or order.customer_id != customer.id:
            return ErrEnvelope(error="Payment not found")
        payment = await PaymentRepository(session).get_by_order_id(order_id)
    if payment is None:
        return ErrEnvelope(error="Payment not found")
    return OkEnvelope(
        data=PaymentStatusDTO(
            order_id=payment.order_id,
            status=payment.status,
            razorpay_payment_id=payment.razorpay_payment_id,
            paid_at=payment.paid_at.isoformat() if payment.paid_at else None,
        ),
    )
