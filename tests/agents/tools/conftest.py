"""Fixtures for rewritten Phase 2.5 tool tests — MockTransport + tool_config.

Each test builds its own `httpx.AsyncClient` with an `httpx.MockTransport`
handler that returns a canned response. Requests are captured in a list
the test can assert against (method, URL, headers, body).

`tool_config()` returns a `RunnableConfig` shaped for `extract_context`:
`http_client`, `internal_secret`, `customer_phone`, `channel`.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

import httpx
from langchain_core.runnables import RunnableConfig

_TEST_SECRET = "test-internal-secret"


class CapturingTransport:
    """Records every outbound request and dispatches via the provided handler."""

    def __init__(self, handler: Callable[[httpx.Request], httpx.Response]) -> None:
        self._handler = handler
        self.requests: list[httpx.Request] = []

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self._handler(request)


@asynccontextmanager
async def mock_client(
    handler: Callable[[httpx.Request], httpx.Response],
) -> AsyncIterator[tuple[httpx.AsyncClient, CapturingTransport]]:
    """Async context manager yielding (client, capture) for a mocked backend."""
    capture = CapturingTransport(handler)
    transport = httpx.MockTransport(capture)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client, capture


def tool_config(
    client: httpx.AsyncClient,
    *,
    phone: str = "+911234567890",
    channel: str = "whatsapp",
    secret: str = _TEST_SECRET,
) -> RunnableConfig:
    """Build a `RunnableConfig.configurable` matching `extract_context` expectations."""
    return {
        "configurable": {
            "http_client": client,
            "internal_secret": secret,
            "customer_phone": phone,
            "channel": channel,
        },
    }


def json_response(body: dict[str, Any], status_code: int = 200) -> httpx.Response:
    """Shorthand for the canonical success/error envelope response."""
    return httpx.Response(status_code=status_code, json=body)
