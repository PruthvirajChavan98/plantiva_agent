"""Product + delivery info tools — HTTP passthroughs to /api/v1/catalog/*.

Each tool makes exactly ONE HTTP call (enforced by
`scripts/check_tool_http_calls.py`). Response envelope is returned
verbatim — the API already emits the `{ok, data/error}` shape.

`get_delivery_info` is registered in BOTH `faq_agent` and `order_agent`
tool sets (same function, two memberships — design §D5).
"""

from __future__ import annotations

from typing import Any

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from app.agents.tools._shared import auth_headers, envelope_from, extract_context


@tool
async def get_product_catalog(in_stock_only: bool, config: RunnableConfig) -> dict[str, Any]:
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
    return envelope_from(response)


@tool
async def get_delivery_info(config: RunnableConfig) -> dict[str, Any]:
    """Return Plantiva's delivery rules: cutoff, window, coverage area."""
    ctx = extract_context(config)
    response = await ctx.http_client.get(
        "/api/v1/catalog/delivery-info",
        headers=auth_headers(ctx),
    )
    return envelope_from(response)
