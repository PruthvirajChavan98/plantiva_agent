"""Tests for `app.agents.tools.payment` — HTTP passthroughs."""

from __future__ import annotations

from app.agents.tools.payment import check_payment_status, generate_payment_link
from tests.agents.tools.conftest import json_response, mock_client, tool_config

_PHONE = "+911234567890"


class TestGeneratePaymentLink:
    async def test_forwards_post_with_phone_body(self) -> None:
        payload = {
            "ok": True,
            "data": {
                "link_id": "plink_TEST",
                "short_url": "https://rzp.io/l/TEST",
                "order_id": "PLT-00042",
                "amount_paise": 7000,
            },
        }
        async with mock_client(lambda r: json_response(payload)) as (client, cap):
            result = await generate_payment_link.ainvoke(
                {}, tool_config(client, phone=_PHONE),
            )
        assert result == payload
        req = cap.requests[0]
        assert req.method == "POST"
        assert req.url.path == "/api/v1/payments/links"
        body = req.read().decode()
        assert f'"phone":"{_PHONE}"' in body

    async def test_no_pending_order_pass_through(self) -> None:
        async with mock_client(
            lambda r: json_response({"ok": False, "error": "No pending order"}),
        ) as (client, _):
            result = await generate_payment_link.ainvoke(
                {}, tool_config(client, phone=_PHONE),
            )
        assert result == {"ok": False, "error": "No pending order"}


class TestCheckPaymentStatus:
    async def test_forwards_get_with_query_phone(self) -> None:
        payload = {
            "ok": True,
            "data": {
                "order_id": "PLT-00042",
                "status": "pending",
                "razorpay_payment_id": None,
                "paid_at": None,
            },
        }
        async with mock_client(lambda r: json_response(payload)) as (client, cap):
            result = await check_payment_status.ainvoke(
                {"order_id": "PLT-00042"}, tool_config(client, phone=_PHONE),
            )
        assert result == payload
        req = cap.requests[0]
        assert req.method == "GET"
        assert req.url.path == "/api/v1/payments/PLT-00042/status"
        assert req.url.params["phone"] == _PHONE

    async def test_payment_not_found_pass_through(self) -> None:
        async with mock_client(
            lambda r: json_response({"ok": False, "error": "Payment not found"}),
        ) as (client, _):
            result = await check_payment_status.ainvoke(
                {"order_id": "PLT-99999"}, tool_config(client, phone=_PHONE),
            )
        assert result == {"ok": False, "error": "Payment not found"}
