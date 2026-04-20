"""Catalog API routes — products + delivery info.

- `GET /api/v1/catalog/products?in_stock_only=true` — list catalog,
  filtered by in-stock when the flag is true (default).
- `GET /api/v1/catalog/delivery-info` — static delivery rules for Phase 2.

Both routes consume the shared `require_internal_auth` dependency via
the router-level dependency in `app/main.py`. Price serialization: the
`ProductDTO.price` field is a pre-formatted 2-decimal string. Models
hold `Numeric(8, 2)` in the DB; this handler formats once here to keep
wire format stable across consumers.
"""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.api.schemas.catalog import DeliveryInfoDTO, ProductDTO
from app.api.schemas.envelope import OkEnvelope
from app.db.repositories import ProductRepository

router = APIRouter()

_DELIVERY_INFO = DeliveryInfoDTO(
    cutoff_ist="20:00",
    window_ist="07:00-10:00",
    no_sunday_delivery=True,
    area="Pune",
)


@router.get(
    "/catalog/products",
    response_model=OkEnvelope[list[ProductDTO]],
)
async def list_products(
    request: Request,
    in_stock_only: bool = True,
) -> OkEnvelope[list[ProductDTO]]:
    session_factory = request.app.state.db_session_factory
    async with session_factory() as session:
        repo = ProductRepository(session)
        products = await repo.list_all()
    rows = [
        ProductDTO(
            id=p.id,
            name=p.name,
            unit=p.unit,
            price=f"{p.price:.2f}",
            in_stock=p.in_stock,
        )
        for p in products
        if (not in_stock_only) or p.in_stock
    ]
    return OkEnvelope(data=rows)


@router.get(
    "/catalog/delivery-info",
    response_model=OkEnvelope[DeliveryInfoDTO],
)
async def get_delivery_info() -> OkEnvelope[DeliveryInfoDTO]:
    return OkEnvelope(data=_DELIVERY_INFO)
