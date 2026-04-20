"""Catalog API schemas."""

from __future__ import annotations

from pydantic import BaseModel, Field


class ProductDTO(BaseModel):
    """A catalog product, price pre-formatted as 2-decimal string."""

    id: str
    name: str
    unit: str
    price: str = Field(description='INR price, pre-formatted as "10.50"')
    in_stock: bool


class DeliveryInfoDTO(BaseModel):
    """Plantiva delivery rules — static for Phase 2."""

    cutoff_ist: str
    window_ist: str
    no_sunday_delivery: bool
    area: str
