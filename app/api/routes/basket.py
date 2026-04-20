"""Basket API routes — per-customer basket CRUD.

- `GET    /api/v1/basket/{phone}`                         — view basket
- `POST   /api/v1/basket/{phone}/items`                   — add or increment
- `DELETE /api/v1/basket/{phone}/items/{product_id}`      — remove (idempotent)
- `DELETE /api/v1/basket/{phone}`                         — clear (idempotent;
  used server-side by POST /orders, also callable by ops)

`POST /items` upserts the customer on the fly (first basket add also
creates the customers row with `acquisition_channel=channel`). This
mirrors the old direct-repo `add_to_basket` tool behaviour.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated
from urllib.parse import unquote

from fastapi import APIRouter, Path, Request

from app.api.schemas.basket import (
    AddBasketRequest,
    AddedItemDTO,
    BasketItemDTO,
    BasketViewDTO,
    ClearedBasketDTO,
    RemovedItemDTO,
)
from app.api.schemas.envelope import ErrEnvelope, OkEnvelope
from app.db.repositories import BasketRepository, CustomerRepository, ProductRepository

router = APIRouter()

_PhonePath = Annotated[str, Path(description="Customer E.164 phone (URL-encoded)")]


def _decode(phone: str) -> str:
    """Path params arrive already URL-decoded by Starlette; guard anyway."""
    return unquote(phone)


@router.get(
    "/basket/{phone}",
    response_model=OkEnvelope[BasketViewDTO],
)
async def view_basket(phone: _PhonePath, request: Request) -> OkEnvelope[BasketViewDTO]:
    session_factory = request.app.state.db_session_factory
    decoded_phone = _decode(phone)
    async with session_factory() as session:
        customer = await CustomerRepository(session).get_by_phone(decoded_phone)
        if customer is None:
            return OkEnvelope(data=BasketViewDTO(items=[], total="0.00"))
        basket_repo = BasketRepository(session)
        product_repo = ProductRepository(session)
        items = await basket_repo.list_for_customer(customer.id)
        rows: list[BasketItemDTO] = []
        total = Decimal("0")
        for item in items:
            product = await product_repo.get_by_id(item.product_id)
            if product is None:
                continue
            subtotal = item.quantity * product.price
            total += subtotal
            rows.append(
                BasketItemDTO(
                    product_id=item.product_id,
                    product_name=product.name,
                    unit=product.unit,
                    quantity=str(item.quantity),
                    unit_price=f"{product.price:.2f}",
                    subtotal=f"{subtotal:.2f}",
                ),
            )
    return OkEnvelope(data=BasketViewDTO(items=rows, total=f"{total:.2f}"))


@router.post(
    "/basket/{phone}/items",
    response_model=OkEnvelope[AddedItemDTO] | ErrEnvelope,
)
async def add_basket_item(
    phone: _PhonePath,
    payload: AddBasketRequest,
    request: Request,
) -> OkEnvelope[AddedItemDTO] | ErrEnvelope:
    decoded_phone = _decode(phone)
    try:
        qty = Decimal(payload.quantity)
    except (ValueError, ArithmeticError):
        return ErrEnvelope(error=f"Invalid quantity: {payload.quantity!r}")
    if qty <= 0:
        return ErrEnvelope(error="Quantity must be positive")

    session_factory = request.app.state.db_session_factory
    async with session_factory() as session:
        product = await ProductRepository(session).get_by_id(payload.product_id)
        if product is None:
            return ErrEnvelope(error=f"Product not found: {payload.product_id}")
        if not product.in_stock:
            return ErrEnvelope(error=f"{product.name} is currently out of stock")
        customer = await CustomerRepository(session).upsert(decoded_phone, payload.channel)
        await BasketRepository(session).add_or_increment(customer.id, payload.product_id, qty)
        await session.commit()
    return OkEnvelope(
        data=AddedItemDTO(
            product_id=payload.product_id,
            product_name=product.name,
            added_quantity=str(qty),
            unit=product.unit,
        ),
    )


@router.delete(
    "/basket/{phone}/items/{product_id}",
    response_model=OkEnvelope[RemovedItemDTO],
)
async def remove_basket_item(
    phone: _PhonePath,
    product_id: str,
    request: Request,
) -> OkEnvelope[RemovedItemDTO]:
    decoded_phone = _decode(phone)
    session_factory = request.app.state.db_session_factory
    async with session_factory() as session:
        customer = await CustomerRepository(session).get_by_phone(decoded_phone)
        if customer is None:
            return OkEnvelope(data=RemovedItemDTO(product_id=product_id, removed=False))
        await BasketRepository(session).remove(customer.id, product_id)
        await session.commit()
    return OkEnvelope(data=RemovedItemDTO(product_id=product_id, removed=True))


@router.delete(
    "/basket/{phone}",
    response_model=OkEnvelope[ClearedBasketDTO],
)
async def clear_basket(phone: _PhonePath, request: Request) -> OkEnvelope[ClearedBasketDTO]:
    decoded_phone = _decode(phone)
    session_factory = request.app.state.db_session_factory
    async with session_factory() as session:
        customer = await CustomerRepository(session).get_by_phone(decoded_phone)
        if customer is None:
            return OkEnvelope(data=ClearedBasketDTO(cleared=False))
        await BasketRepository(session).clear_for_customer(customer.id)
        await session.commit()
    return OkEnvelope(data=ClearedBasketDTO(cleared=True))
