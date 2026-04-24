"""Product + delivery info tools — HTTP passthroughs to /api/v1/catalog/*.

Each tool makes exactly ONE HTTP call (enforced by
`scripts/check_tool_http_calls.py`). The API emits `{ok, data/error}` —
tools transform the happy-path payload into a form the LLM can reason
over cheaply.

`get_product_catalog` renders its payload as TOON instead of raw JSON,
collapsing repeated field names into a single header. `id` is included
as the first column — `add_to_basket` requires the exact `product_id`
(e.g. `P001`), and without it here the model would guess names that
don't match any row. See `app/agents/tools/_toon.py` for the format.

`get_delivery_info` returns a single small object, so plain JSON is fine —
TOON only pays off for uniform arrays.

`get_delivery_info` is registered in BOTH `faq_agent` and `order_agent`
tool sets (same function, two memberships — design §D5).
"""

from __future__ import annotations

from typing import Any

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from app.agents.tools._shared import auth_headers, envelope_from, extract_context
from app.agents.tools._toon import to_toon_table

_CATALOG_FIELDS = ("id", "name", "unit", "price", "in_stock")


@tool
async def get_product_catalog(in_stock_only: bool, config: RunnableConfig) -> str:
    """Return the Plantiva product catalog.

    Args:
        in_stock_only: When True, filter to `in_stock=True` products. Set
            False only when the customer explicitly asks about everything
            we carry (including out-of-stock items).
    """
    ctx = extract_context(config)
    response = await ctx.http_client.get(
        "/api/v1/catalog/products",
        params={"in_stock_only": "true" if in_stock_only else "false"},
        headers=auth_headers(ctx),
    )
    envelope = envelope_from(response)
    if not envelope.get("ok"):
        # Bubble the error string straight up — the LLM handles it as tool
        # output the same way it handles any other short string.
        error = envelope.get("error", "catalog unavailable")
        return f"error: {error}"
    products = envelope.get("data") or []
    return to_toon_table(products, name="products", fields=_CATALOG_FIELDS)


@tool
async def get_delivery_info(config: RunnableConfig) -> dict[str, Any]:
    """Return Plantiva's delivery rules: cutoff, window, coverage area."""
    ctx = extract_context(config)
    response = await ctx.http_client.get(
        "/api/v1/catalog/delivery-info",
        headers=auth_headers(ctx),
    )
    return envelope_from(response)
