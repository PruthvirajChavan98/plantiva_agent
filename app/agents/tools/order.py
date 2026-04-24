"""Order + basket + cutoff tools — HTTP passthroughs to /api/v1/*.

Eight tools, each making exactly ONE HTTP call:
- `view_basket`             GET    /api/v1/basket/{phone}
- `add_to_basket`           POST   /api/v1/basket/{phone}/items
- `remove_from_basket`      DELETE /api/v1/basket/{phone}/items/{product_id}
- `check_order_cutoff`      GET    /api/v1/orders/cutoff
- `place_order`             POST   /api/v1/orders               (atomic server-side)
- `get_order_status`        GET    /api/v1/orders/{id}?phone=...
- `get_pending_order`       GET    /api/v1/orders/pending?phone=...
- `cancel_order`            PATCH  /api/v1/orders/{id}/status

Delivery-date logic (`compute_delivery_date`) lives in `app.core.cutoff`,
shared by the orders route handler. Tools don't compute it — they call
`GET /orders/cutoff` when the agent explicitly asks.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from app.agents.tools._shared import auth_headers, envelope_from, extract_context


def _basket_url(phone: str) -> str:
    return f"/api/v1/basket/{quote(phone, safe='')}"


@tool
async def view_basket(config: RunnableConfig) -> dict[str, Any]:
    """Return the current customer's basket with product names + prices."""
    ctx = extract_context(config)
    response = await ctx.http_client.get(
        _basket_url(ctx.customer_phone),
        headers=auth_headers(ctx),
    )
    return envelope_from(response)


@tool
async def add_to_basket(
    product_id: str,
    quantity: str,
    config: RunnableConfig,
) -> dict[str, Any]:
    """Add a quantity of a product to the customer's basket.

    Args:
        product_id: Catalog product id (e.g. ``"P001"``).
        quantity: String-encoded Decimal (e.g. ``"2.5"``); strings survive
            JSON tool-call serialization better than floats.
    """
    ctx = extract_context(config)
    response = await ctx.http_client.post(
        f"{_basket_url(ctx.customer_phone)}/items",
        json={"product_id": product_id, "quantity": quantity, "channel": ctx.channel},
        headers=auth_headers(ctx),
    )
    return envelope_from(response)


@tool
async def remove_from_basket(product_id: str, config: RunnableConfig) -> dict[str, Any]:
    """Remove a product from the customer's basket. Idempotent."""
    ctx = extract_context(config)
    response = await ctx.http_client.delete(
        f"{_basket_url(ctx.customer_phone)}/items/{quote(product_id, safe='')}",
        headers=auth_headers(ctx),
    )
    return envelope_from(response)


@tool
async def check_order_cutoff(config: RunnableConfig) -> dict[str, Any]:
    """Return delivery date + whether the 8 PM IST cutoff has passed."""
    ctx = extract_context(config)
    response = await ctx.http_client.get(
        "/api/v1/orders/cutoff",
        headers=auth_headers(ctx),
    )
    return envelope_from(response)


@tool
async def place_order(
    delivery_address: str,
    config: RunnableConfig,
    is_gift_order: bool = False,
    recipient_name: str | None = None,
    recipient_phone: str | None = None,
) -> dict[str, Any]:
    """Place an order from the customer's current basket.

    Args:
        delivery_address: Within-Pune delivery address (freeform, e.g.
            "Flat 302, Siddhivinayak Heights, Baner, Pune 411045", or a
            location-pin text block starting with "[shared location
            pin]"). Required — never call this tool until the customer
            has confirmed an address for this order.
        is_gift_order: Set True when the customer told you this order
            is for someone else. When True, `recipient_name` is required.
            Server skips updating the ordering customer's saved address
            in this case.
        recipient_name: The recipient's name — only when is_gift_order=True.
        recipient_phone: Optional recipient phone number (any format).

    Server handler (`POST /api/v1/orders`) performs the basket-clear +
    order-create atomically in a single session. For self-orders the
    customer's saved `delivery_address` is updated for future prefill;
    for gift orders it is NOT updated. Returns the new order id
    (``PLT-xxxxx``), total, delivery_date, delivery_location, and the
    three gift fields echoed verbatim.
    """
    ctx = extract_context(config)
    body: dict[str, Any] = {
        "phone": ctx.customer_phone,
        "channel": ctx.channel,
        "delivery_address": delivery_address,
        "is_gift_order": is_gift_order,
    }
    if recipient_name is not None:
        body["recipient_name"] = recipient_name
    if recipient_phone is not None:
        body["recipient_phone"] = recipient_phone
    response = await ctx.http_client.post(
        "/api/v1/orders",
        json=body,
        headers=auth_headers(ctx),
    )
    return envelope_from(response)


@tool
async def get_order_status(order_id: str, config: RunnableConfig) -> dict[str, Any]:
    """Return the status of an order the current customer placed."""
    ctx = extract_context(config)
    response = await ctx.http_client.get(
        f"/api/v1/orders/{quote(order_id, safe='')}",
        params={"phone": ctx.customer_phone},
        headers=auth_headers(ctx),
    )
    return envelope_from(response)


@tool
async def get_pending_order(config: RunnableConfig) -> dict[str, Any]:
    """Return the customer's latest pending-payment order, or None."""
    ctx = extract_context(config)
    response = await ctx.http_client.get(
        "/api/v1/orders/pending",
        params={"phone": ctx.customer_phone},
        headers=auth_headers(ctx),
    )
    return envelope_from(response)


@tool
async def cancel_order(order_id: str, config: RunnableConfig) -> dict[str, Any]:
    """Cancel an order the current customer placed.

    Allowed transitions: ``pending_payment | confirmed → cancelled``.
    Server rejects ``packed``, ``delivered``, or already-``cancelled``.
    """
    ctx = extract_context(config)
    response = await ctx.http_client.patch(
        f"/api/v1/orders/{quote(order_id, safe='')}/status",
        json={"phone": ctx.customer_phone, "status": "cancelled"},
        headers=auth_headers(ctx),
    )
    return envelope_from(response)
