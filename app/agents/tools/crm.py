"""CRM tool — HTTP passthrough to /api/v1/customers/{phone}/profile.

Phase 2: API returns stub data (`is_returning=False`, `order_count=0`).
Phase 6 replaces the API handler body; this tool + its envelope stay stable.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from app.agents.tools._shared import auth_headers, envelope_from, extract_context


@tool
async def get_customer_profile(config: RunnableConfig) -> dict[str, Any]:
    """Return the customer's CRM profile (Phase 2 stub until CRM lands in Phase 6)."""
    ctx = extract_context(config)
    response = await ctx.http_client.get(
        f"/api/v1/customers/{quote(ctx.customer_phone, safe='')}/profile",
        headers=auth_headers(ctx),
    )
    return envelope_from(response)
