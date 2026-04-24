"""Tests for `app.agents.tools.order` — HTTP passthroughs.

Cutoff-logic tests moved to `tests/core/test_cutoff.py` when the helper
relocated to `app.core.cutoff` in Phase 2.5.
"""

from __future__ import annotations

from app.agents.tools.order import (
    add_to_basket,
    cancel_order,
    check_order_cutoff,
    get_order_status,
    get_pending_order,
    place_order,
    remove_from_basket,
    view_basket,
)
from tests.agents.tools.conftest import json_response, mock_client, tool_config

_PHONE = "+911234567890"
# httpx decodes percent-encoded path segments in `request.url.path` —
# we assert against the decoded form. On the wire the tool sends `%2B`.
_DECODED = _PHONE


class TestViewBasket:
    async def test_forwards_get_with_phone(self) -> None:
        payload = {"ok": True, "data": {"items": [], "total": "0.00"}}
        async with mock_client(lambda r: json_response(payload)) as (client, cap):
            result = await view_basket.ainvoke({}, tool_config(client, phone=_PHONE))

        assert result == payload
        req = cap.requests[0]
        assert req.method == "GET"
        assert req.url.path == f"/api/v1/basket/{_DECODED}"


class TestAddToBasket:
    async def test_posts_with_body(self) -> None:
        payload = {
            "ok": True,
            "data": {
                "product_id": "P001",
                "product_name": "Lettuce",
                "added_quantity": "2",
                "unit": "head",
            },
        }
        async with mock_client(lambda r: json_response(payload)) as (client, cap):
            result = await add_to_basket.ainvoke(
                {"product_id": "P001", "quantity": "2"},
                tool_config(client, phone=_PHONE),
            )

        assert result == payload
        req = cap.requests[0]
        assert req.method == "POST"
        assert req.url.path == f"/api/v1/basket/{_DECODED}/items"
        body = req.read().decode()
        assert '"product_id":"P001"' in body
        assert '"quantity":"2"' in body
        assert '"channel":"whatsapp"' in body

    async def test_returns_api_error_envelope(self) -> None:
        async with mock_client(
            lambda r: json_response({"ok": False, "error": "out of stock"}),
        ) as (client, _):
            result = await add_to_basket.ainvoke(
                {"product_id": "P001", "quantity": "1"}, tool_config(client),
            )
        assert result == {"ok": False, "error": "out of stock"}


class TestRemoveFromBasket:
    async def test_deletes_with_path_param(self) -> None:
        payload = {"ok": True, "data": {"product_id": "P001", "removed": True}}
        async with mock_client(lambda r: json_response(payload)) as (client, cap):
            result = await remove_from_basket.ainvoke(
                {"product_id": "P001"}, tool_config(client, phone=_PHONE),
            )
        assert result == payload
        req = cap.requests[0]
        assert req.method == "DELETE"
        assert req.url.path == f"/api/v1/basket/{_DECODED}/items/P001"


class TestCheckOrderCutoff:
    async def test_forwards_get(self) -> None:
        payload = {
            "ok": True,
            "data": {
                "delivery_date": "2026-04-20",
                "cutoff_active": False,
                "cutoff_ist": "20:00",
            },
        }
        async with mock_client(lambda r: json_response(payload)) as (client, cap):
            result = await check_order_cutoff.ainvoke({}, tool_config(client))

        assert result == payload
        assert cap.requests[0].url.path == "/api/v1/orders/cutoff"


class TestPlaceOrder:
    async def test_posts_with_phone_and_channel(self) -> None:
        payload = {
            "ok": True,
            "data": {
                "order_id": "PLT-00042",
                "total": "80.00",
                "delivery_date": "2026-04-20",
                "item_count": 1,
            },
        }
        address = "Flat 302, Siddhivinayak Heights, Baner, Pune 411045"
        async with mock_client(lambda r: json_response(payload)) as (client, cap):
            result = await place_order.ainvoke(
                {"delivery_address": address},
                tool_config(client, phone=_PHONE),
            )

        assert result == payload
        req = cap.requests[0]
        assert req.method == "POST"
        assert req.url.path == "/api/v1/orders"
        body = req.read().decode()
        assert f'"phone":"{_PHONE}"' in body
        assert '"channel":"whatsapp"' in body
        assert f'"delivery_address":"{address}"' in body

    async def test_empty_basket_error_pass_through(self) -> None:
        async with mock_client(
            lambda r: json_response({"ok": False, "error": "Your basket is empty"}),
        ) as (client, _):
            result = await place_order.ainvoke(
                {"delivery_address": "Flat 302, Baner, Pune"},
                tool_config(client, phone=_PHONE),
            )
        assert result == {"ok": False, "error": "Your basket is empty"}


class TestGetOrderStatus:
    async def test_forwards_with_query_phone(self) -> None:
        payload = {
            "ok": True,
            "data": {
                "order_id": "PLT-00042",
                "status": "pending_payment",
                "delivery_date": "2026-04-20",
                "total": "80.00",
                "created_at": "2026-04-19T15:00:00+00:00",
            },
        }
        async with mock_client(lambda r: json_response(payload)) as (client, cap):
            result = await get_order_status.ainvoke(
                {"order_id": "PLT-00042"}, tool_config(client, phone=_PHONE),
            )
        assert result == payload
        req = cap.requests[0]
        assert req.method == "GET"
        assert req.url.path == "/api/v1/orders/PLT-00042"
        assert req.url.params["phone"] == _PHONE

    async def test_not_found_pass_through(self) -> None:
        async with mock_client(
            lambda r: json_response({"ok": False, "error": "Order not found"}),
        ) as (client, _):
            result = await get_order_status.ainvoke(
                {"order_id": "PLT-99999"}, tool_config(client, phone=_PHONE),
            )
        assert result == {"ok": False, "error": "Order not found"}


class TestGetPendingOrder:
    async def test_forwards_with_query_phone(self) -> None:
        payload = {"ok": True, "data": None}
        async with mock_client(lambda r: json_response(payload)) as (client, cap):
            result = await get_pending_order.ainvoke({}, tool_config(client, phone=_PHONE))
        assert result == payload
        req = cap.requests[0]
        assert req.url.path == "/api/v1/orders/pending"
        assert req.url.params["phone"] == _PHONE


class TestCancelOrder:
    async def test_patches_with_cancelled_status(self) -> None:
        payload = {"ok": True, "data": {"order_id": "PLT-00042", "status": "cancelled"}}
        async with mock_client(lambda r: json_response(payload)) as (client, cap):
            result = await cancel_order.ainvoke(
                {"order_id": "PLT-00042"}, tool_config(client, phone=_PHONE),
            )
        assert result == payload
        req = cap.requests[0]
        assert req.method == "PATCH"
        assert req.url.path == "/api/v1/orders/PLT-00042/status"
        body = req.read().decode()
        assert '"phone":"+911234567890"' in body
        assert '"status":"cancelled"' in body

    async def test_rejects_non_cancellable_pass_through(self) -> None:
        async with mock_client(
            lambda r: json_response({"ok": False, "error": "Cannot cancel delivered order"}),
        ) as (client, _):
            result = await cancel_order.ainvoke(
                {"order_id": "PLT-00042"}, tool_config(client, phone=_PHONE),
            )
        assert result == {"ok": False, "error": "Cannot cancel delivered order"}
