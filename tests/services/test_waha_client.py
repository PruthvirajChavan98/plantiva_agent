"""Tests for `app.services.waha_client` — outbound HTTP + phone helpers.

Tests inject an `httpx.MockTransport`-backed `AsyncClient` via the
`client=` kwarg — no real WAHA needed.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from app.services.waha_client import (
    WAHAClient,
    normalize_phone,
    to_waha_chat_id,
)


def _client_with_handler(
    handler: Any, *, base_url: str = "http://waha:3000",
) -> WAHAClient:
    transport = httpx.MockTransport(handler)
    async_client = httpx.AsyncClient(
        transport=transport,
        base_url=base_url,
        headers={"X-Api-Key": "test-key"},
    )
    return WAHAClient(
        base_url=base_url,
        api_key="test-key",
        session_name="default",
        client=async_client,
        retry_delay=0.0,  # keep tests fast
    )


class TestNormalizePhone:
    @pytest.mark.parametrize(
        ("chat_id", "expected"),
        [
            ("919876543210@c.us", "+919876543210"),
            ("+919876543210", "+919876543210"),
            ("919876543210", "+919876543210"),
            ("14155551234@c.us", "+14155551234"),   # US sample
            ("447911123456@c.us", "+447911123456"),  # UK sample
            ("+91 98765 43210", "+919876543210"),   # stray whitespace
        ],
    )
    def test_various_inputs(self, chat_id: str, expected: str) -> None:
        assert normalize_phone(chat_id) == expected

    @pytest.mark.parametrize("bad", ["", "@c.us", "+", "abc"])
    def test_raises_on_no_digits(self, bad: str) -> None:
        with pytest.raises(ValueError, match="cannot normalize phone"):
            normalize_phone(bad)


class TestToWAHAChatId:
    def test_roundtrips_e164(self) -> None:
        assert to_waha_chat_id("+919876543210") == "919876543210@c.us"

    def test_strips_spaces_and_plus(self) -> None:
        assert to_waha_chat_id("+91 98765 43210") == "919876543210@c.us"

    def test_raises_on_no_digits(self) -> None:
        with pytest.raises(ValueError, match="cannot convert phone"):
            to_waha_chat_id("+")


class TestSendText:
    async def test_sends_expected_payload(self) -> None:
        captured: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            captured.append(request)
            return httpx.Response(200, json={"id": "wamid.abc"})

        client = _client_with_handler(handler)
        await client.send_text("919876543210@c.us", "hello")

        assert len(captured) == 1
        assert captured[0].method == "POST"
        assert captured[0].url.path == "/api/sendText"
        body = json.loads(captured[0].read().decode())
        assert body == {
            "chatId": "919876543210@c.us",
            "text": "hello",
            "session": "default",
        }
        assert captured[0].headers.get("x-api-key") == "test-key"

    async def test_retries_once_on_5xx_then_succeeds(self) -> None:
        attempts = [0]

        def handler(_request: httpx.Request) -> httpx.Response:
            attempts[0] += 1
            if attempts[0] == 1:
                return httpx.Response(503, text="upstream down")
            return httpx.Response(200, json={"id": "wamid.ok"})

        client = _client_with_handler(handler)
        await client.send_text("919876543210@c.us", "retry me")
        assert attempts[0] == 2

    async def test_raises_on_4xx(self) -> None:
        client = _client_with_handler(
            lambda _r: httpx.Response(400, text="bad chat_id"),
        )
        with pytest.raises(httpx.HTTPStatusError):
            await client.send_text("bad@c.us", "hi")

    async def test_raises_on_repeated_5xx(self) -> None:
        attempts = [0]

        def handler(_request: httpx.Request) -> httpx.Response:
            attempts[0] += 1
            return httpx.Response(500, text="nope")

        client = _client_with_handler(handler)
        with pytest.raises(httpx.HTTPStatusError):
            await client.send_text("919876543210@c.us", "hi")
        assert attempts[0] == 2  # initial + 1 retry


class TestSendLinkPreview:
    async def test_sends_expected_payload(self) -> None:
        captured: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            captured.append(request)
            return httpx.Response(200, json={"id": "wamid.link"})

        client = _client_with_handler(handler)
        await client.send_link_preview(
            "919876543210@c.us",
            "https://rzp.io/l/XYZ",
            "Pay ₹80 for your order",
        )

        assert len(captured) == 1
        assert captured[0].url.path == "/api/sendLinkPreview"
        body = json.loads(captured[0].read().decode())
        assert body["url"] == "https://rzp.io/l/XYZ"
        assert body["title"] == "Pay ₹80 for your order"
        assert body["session"] == "default"


class TestHealthcheck:
    async def test_returns_true_on_2xx(self) -> None:
        client = _client_with_handler(
            lambda _r: httpx.Response(200, json=[]),
        )
        assert await client.healthcheck() is True

    async def test_returns_true_on_4xx(self) -> None:
        """4xx (e.g., unauthorized) still means WAHA is reachable."""
        client = _client_with_handler(
            lambda _r: httpx.Response(401, json={"error": "unauthorized"}),
        )
        assert await client.healthcheck() is True

    async def test_returns_false_on_5xx(self) -> None:
        client = _client_with_handler(
            lambda _r: httpx.Response(503, text="down"),
        )
        assert await client.healthcheck() is False

    async def test_returns_false_on_transport_error(self) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("refused")

        client = _client_with_handler(handler)
        assert await client.healthcheck() is False
