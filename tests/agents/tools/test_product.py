"""Tests for `app.agents.tools.product` — HTTP passthroughs."""

from __future__ import annotations

import httpx

from app.agents.tools.product import get_delivery_info, get_product_catalog
from tests.agents.tools.conftest import json_response, mock_client, tool_config


class TestGetProductCatalog:
    async def test_returns_toon_table_with_catalog_fields(self) -> None:
        payload = {
            "ok": True,
            "data": [
                {
                    "id": "P001",
                    "name": "Lettuce",
                    "unit": "head",
                    "price": "60.00",
                    "in_stock": True,
                },
                {
                    "id": "P002",
                    "name": "Spinach",
                    "unit": "bunch",
                    "price": "45.00",
                    "in_stock": False,
                },
            ],
        }

        def handler(request: httpx.Request) -> httpx.Response:
            return json_response(payload)

        async with mock_client(handler) as (client, cap):
            result = await get_product_catalog.ainvoke(
                {"in_stock_only": True}, tool_config(client),
            )

        # TOON header: name, count, field list. `id` is the first column
        # so the model can pass it verbatim to add_to_basket (strict
        # product_id lookup server-side).
        assert isinstance(result, str)
        assert result.startswith("products[2]{id,name,unit,price,in_stock}:")
        assert "P001,Lettuce,head,60.00,true" in result
        assert "P002,Spinach,bunch,45.00,false" in result

        assert len(cap.requests) == 1
        req = cap.requests[0]
        assert req.method == "GET"
        assert req.url.path == "/api/v1/catalog/products"
        assert req.url.params["in_stock_only"] == "true"
        assert req.headers["authorization"] == "Bearer test-internal-secret"

    async def test_forwards_in_stock_only_false(self) -> None:
        async with mock_client(
            lambda r: json_response({"ok": True, "data": []}),
        ) as (client, cap):
            await get_product_catalog.ainvoke(
                {"in_stock_only": False}, tool_config(client),
            )
        assert cap.requests[0].url.params["in_stock_only"] == "false"

    async def test_empty_catalog_returns_empty_toon_header(self) -> None:
        async with mock_client(
            lambda r: json_response({"ok": True, "data": []}),
        ) as (client, _):
            result = await get_product_catalog.ainvoke(
                {"in_stock_only": True}, tool_config(client),
            )
        assert result == "products[0]{id,name,unit,price,in_stock}:"

    async def test_api_error_envelope_surfaces_as_string(self) -> None:
        async with mock_client(
            lambda r: json_response({"ok": False, "error": "boom"}, status_code=200),
        ) as (client, _):
            result = await get_product_catalog.ainvoke(
                {"in_stock_only": True}, tool_config(client),
            )
        assert result == "error: boom"


class TestGetDeliveryInfo:
    async def test_forwards_get(self) -> None:
        payload = {
            "ok": True,
            "data": {
                "cutoff_ist": "20:00",
                "window_ist": "07:00-10:00",
                "no_sunday_delivery": True,
                "area": "Pune",
            },
        }
        async with mock_client(lambda r: json_response(payload)) as (client, cap):
            result = await get_delivery_info.ainvoke({}, tool_config(client))

        assert result == payload
        assert cap.requests[0].url.path == "/api/v1/catalog/delivery-info"
        assert cap.requests[0].method == "GET"
