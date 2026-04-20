"""Basket API schemas."""

from __future__ import annotations

from pydantic import BaseModel, Field


class BasketItemDTO(BaseModel):
    """One line in a customer's basket — product metadata + subtotal."""

    product_id: str
    product_name: str
    unit: str
    quantity: str
    unit_price: str
    subtotal: str


class BasketViewDTO(BaseModel):
    """Customer's basket view — items + running total."""

    items: list[BasketItemDTO]
    total: str


class AddBasketRequest(BaseModel):
    """Body for POST /api/v1/basket/{phone}/items."""

    product_id: str
    quantity: str = Field(description="Decimal-encoded quantity, e.g. '2.5'")
    channel: str


class AddedItemDTO(BaseModel):
    """Response data for a successful POST /api/v1/basket/{phone}/items."""

    product_id: str
    product_name: str
    added_quantity: str
    unit: str


class RemovedItemDTO(BaseModel):
    """Response data for DELETE /api/v1/basket/{phone}/items/{product_id}."""

    product_id: str
    removed: bool


class ClearedBasketDTO(BaseModel):
    """Response data for DELETE /api/v1/basket/{phone}."""

    cleared: bool
