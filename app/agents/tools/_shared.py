"""Shared helpers for agent tools. Not part of the public tool surface.

Phase 2.5 revision: tools call internal HTTP APIs, not repositories.
`ToolContext` now holds an `httpx.AsyncClient` (pre-configured with
base URL via lifespan), the `INTERNAL_SHARED_SECRET` for Bearer auth,
and per-invoke `customer_phone` + `channel`.

Each tool body:
1. `ctx = extract_context(config)`
2. Build a relative URL like ``f"/api/v1/basket/{quote(ctx.customer_phone, safe='')}"``.
3. Make EXACTLY ONE HTTP call via ``ctx.http_client.<method>(url, headers=...)``.
4. Return the response JSON directly — it's already the envelope shape.

Invariant: ≤ 1 HTTP call per `@tool` function (enforced by
`scripts/check_tool_http_calls.py` in verification).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx
from langchain_core.runnables import RunnableConfig


@dataclass(frozen=True, slots=True)
class ToolContext:
    """Per-invoke runtime context threaded through `RunnableConfig.configurable`."""

    http_client: httpx.AsyncClient
    internal_secret: str
    customer_phone: str
    channel: str


def extract_context(config: RunnableConfig) -> ToolContext:
    """Unpack tool-side dependencies from config. Raises ``KeyError`` on gaps."""
    configurable: dict[str, Any] = config.get("configurable") or {}
    return ToolContext(
        http_client=configurable["http_client"],
        internal_secret=configurable["internal_secret"],
        customer_phone=configurable["customer_phone"],
        channel=configurable["channel"],
    )


def auth_headers(ctx: ToolContext) -> dict[str, str]:
    """Canonical Bearer header used by every tool's HTTP call."""
    return {"Authorization": f"Bearer {ctx.internal_secret}"}


def envelope_from(response: httpx.Response) -> dict[str, Any]:
    """Translate an HTTP response into a tool-return envelope.

    - 5xx: raise (let ReAct loop surface as tool error).
    - 401/403: return `err("Internal auth error")` (log in caller).
    - 404: return `err("Not found")`.
    - 2xx or 422: return the JSON body verbatim (already `{ok, data/error}` shape).
    """
    if response.status_code >= 500:
        response.raise_for_status()
    if response.status_code in (401, 403):
        return {"ok": False, "error": "Internal auth error"}
    if response.status_code == 404:
        return {"ok": False, "error": "Not found"}
    body: dict[str, Any] = response.json()
    return body


def ok(data: Any) -> dict[str, Any]:
    """Canonical success envelope — LLM sees ``{"ok": True, "data": ...}``."""
    return {"ok": True, "data": data}


def err(message: str) -> dict[str, Any]:
    """Canonical expected-error envelope — human-readable ``message``."""
    return {"ok": False, "error": message}
