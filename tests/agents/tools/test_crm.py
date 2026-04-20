"""Tests for `app.agents.tools.crm.get_customer_profile` — HTTP passthrough."""

from __future__ import annotations

from app.agents.tools.crm import get_customer_profile
from tests.agents.tools.conftest import json_response, mock_client, tool_config


async def test_forwards_get_with_phone_in_path() -> None:
    phone = "+911234567890"
    payload = {
        "ok": True,
        "data": {
            "is_returning": False,
            "name": None,
            "order_count": 0,
            "preferred_products": [],
            "days_since_last_order": None,
        },
    }

    async with mock_client(lambda r: json_response(payload)) as (client, cap):
        result = await get_customer_profile.ainvoke({}, tool_config(client, phone=phone))

    assert result == payload
    req = cap.requests[0]
    assert req.method == "GET"
    # httpx decodes percent-encoded path segments on read; on the wire
    # the `+` is sent as `%2B` (tool uses `quote(..., safe='')`).
    assert req.url.path == f"/api/v1/customers/{phone}/profile"


async def test_passes_through_name_in_response() -> None:
    payload = {
        "ok": True,
        "data": {
            "is_returning": False,
            "name": "Ada Lovelace",
            "order_count": 0,
            "preferred_products": [],
            "days_since_last_order": None,
        },
    }
    async with mock_client(lambda r: json_response(payload)) as (client, _):
        result = await get_customer_profile.ainvoke({}, tool_config(client))
    assert result["data"]["name"] == "Ada Lovelace"
