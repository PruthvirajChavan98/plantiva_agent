"""Shared graph-invocation helper for webhooks + the web widget.

Both the WhatsApp webhook handler (``app.api.routes.webhooks``) and
the Phase 7 widget WebSocket handler (``app.api.routes.widget``) funnel
user turns into the same LangGraph via this one entry. Agents stay
modality-blind — the graph never knows whether the turn arrived via
WhatsApp text, WhatsApp voice, web text, or web voice.

The only difference between channels is the set of config values the
graph sees:

- ``thread_id`` — phone for WhatsApp, ``web:<uuid>`` for anonymous web,
  phone for identified web (so history unifies across channels).
- ``customer_phone`` — always set for WhatsApp; ``None`` for anonymous
  web. Tools that require a phone (e.g., ``get_customer_profile``) must
  handle the ``None`` case gracefully.
- ``channel`` — ``"whatsapp"`` or ``"web"``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from langchain_core.messages import AIMessage, HumanMessage

if TYPE_CHECKING:
    from fastapi import FastAPI


async def invoke_graph(
    fastapi_app: FastAPI,
    *,
    thread_id: str,
    customer_phone: str | None,
    channel: str,
    text: str,
) -> str:
    """Run one graph turn and return the reply text (empty if none)."""
    settings = fastapi_app.state.settings
    configurable: dict[str, Any] = {
        "thread_id": thread_id,
        "settings": settings,
        "http_client": fastapi_app.state.http_client,
        "base_url": "http://localhost:8000",
        "internal_secret": settings.internal_shared_secret.get_secret_value(),
        "customer_phone": customer_phone,
        "channel": channel,
    }
    state: dict[str, Any] = {
        "messages": [HumanMessage(content=text)],
        "customer_phone": customer_phone or "",
        "channel": channel,
    }
    result = await fastapi_app.state.graph.ainvoke(
        state, {"configurable": configurable},
    )
    messages = result.get("messages", [])
    for msg in reversed(messages):
        if (
            isinstance(msg, AIMessage)
            and isinstance(msg.content, str)
            and msg.content.strip()
        ):
            return msg.content.strip()
    return ""
