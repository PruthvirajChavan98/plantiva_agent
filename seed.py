"""Idempotent catalog seed — populate `products` with the initial SKUs.

Re-running this script changes nothing but updated_at (ON CONFLICT DO
UPDATE SET ... + updated_at=now()).

SKUs below are placeholder hydroponic items; edit before shipping
Phase 3 with Plantiva's real catalog.

Usage:
    uv run python seed.py                                 # from host
    docker compose exec app uv run python seed.py         # from container
"""

from __future__ import annotations

import asyncio
from decimal import Decimal

import structlog

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.connection import create_engine, create_session_factory
from app.db.repositories import ProductRepository
from app.db.repositories.product import ProductSeed

_logger = structlog.get_logger(__name__)

def _sku(id_: str, name: str, unit: str, price: str) -> ProductSeed:
    return {"id": id_, "name": name, "unit": unit, "price": Decimal(price), "in_stock": True}


_CATALOG: list[ProductSeed] = [
    _sku("P001", "Lettuce (Butterhead)", "head", "60.00"),
    _sku("P002", "Basil", "bunch", "40.00"),
    _sku("P003", "Spinach", "bunch", "35.00"),
    _sku("P004", "Cherry Tomatoes", "250g pack", "80.00"),
    _sku("P005", "Cucumber", "kg", "50.00"),
    _sku("P006", "Mint", "bunch", "25.00"),
    _sku("P007", "Kale", "bunch", "70.00"),
    _sku("P008", "Bell Pepper (Red)", "kg", "120.00"),
    _sku("P009", "Pak Choi", "bunch", "55.00"),
    _sku("P010", "Rocket (Arugula)", "bunch", "45.00"),
]


async def _run() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    engine = create_engine(settings)
    session_factory = create_session_factory(engine)
    try:
        async with session_factory() as session:
            repo = ProductRepository(session)
            await repo.upsert_many(_CATALOG)
            await session.commit()
        _logger.info("seed.complete", sku_count=len(_CATALOG))
    finally:
        await engine.dispose()


def main() -> None:
    asyncio.run(_run())


if __name__ == "__main__":
    main()
