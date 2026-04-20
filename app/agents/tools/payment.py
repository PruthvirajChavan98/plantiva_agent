"""Payment tools — HTTP passthroughs to /api/v1/payments/*.

Two tools, each one HTTP call:
- `generate_payment_link()`         POST /api/v1/payments/links
- `check_payment_status(order_id)`  GET  /api/v1/payments/{order_id}/status?phone=...

Server handles all Razorpay interaction inside the route — tools are
thin passthroughs. Phase 3 webhook handler updates local payment status
asynchronously; `check_payment_status` returns the local state.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from app.agents.tools._shared import auth_headers, envelope_from, extract_context


@tool
async def generate_payment_link(config: RunnableConfig) -> dict[str, Any]:
    """Create a Razorpay payment link for the customer's pending order.

    Server resolves the pending order for the phone and creates the link
    atomically — if no pending order exists, returns ``ok=false``.
    """
    ctx = extract_context(config)
    response = await ctx.http_client.post(
        "/api/v1/payments/links",
        json={"phone": ctx.customer_phone},
        headers=auth_headers(ctx),
    )
    return envelope_from(response)


@tool
async def check_payment_status(order_id: str, config: RunnableConfig) -> dict[str, Any]:
    """Return the current payment status for ``order_id`` (local DB state)."""
    ctx = extract_context(config)
    response = await ctx.http_client.get(
        f"/api/v1/payments/{quote(order_id, safe='')}/status",
        params={"phone": ctx.customer_phone},
        headers=auth_headers(ctx),
    )
    return envelope_from(response)
