"""End-to-end WhatsApp: inbound webhook → real graph → outbound send.

LLM is stubbed at ``ChatLiteLLM``; tools do not run (supervisor routes
to ``end`` which short-circuits the graph). The test verifies the
plumbing: webhook-auth → dedup → customer-upsert → graph-ainvoke →
WAHAClient.send_text.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from typing import TYPE_CHECKING, Any

import pytest_asyncio

if TYPE_CHECKING:
    import httpx
    from fastapi import FastAPI
    from sqlalchemy.ext.asyncio import AsyncSession


def _hmac_hex(body: bytes, key: str) -> str:
    return hmac.new(key.encode(), body, hashlib.sha256).hexdigest()


def _waha_body(*, phone_digits: str, text: str) -> bytes:
    payload: dict[str, Any] = {
        "event": "message",
        "data": {
            "message": {
                "id": f"wamid.int-{uuid.uuid4()}",
                "from": f"{phone_digits}@c.us",
                "body": text,
                "type": "chat",
            },
        },
    }
    return json.dumps(payload).encode()


@pytest_asyncio.fixture(loop_scope="session")
async def _stub_llm(monkeypatch_session: Any) -> None:
    from langchain_core.messages import AIMessage  # noqa: PLC0415
    from langchain_litellm import ChatLiteLLM  # noqa: PLC0415

    from app.agents.state import RouteDecision  # noqa: PLC0415

    class _FakeStructured:
        async def ainvoke(self, *_a: Any, **_k: Any) -> RouteDecision:
            return RouteDecision(destination="end", reason="farewell")

    def patched(
        self: ChatLiteLLM, schema: Any, **_k: Any,  # noqa: ARG001
    ) -> _FakeStructured:
        return _FakeStructured()

    async def patched_ainvoke(
        self: ChatLiteLLM, *_a: Any, **_k: Any,
    ) -> AIMessage:
        return AIMessage(content="stub")

    monkeypatch_session.setattr(
        ChatLiteLLM, "with_structured_output", patched,
    )
    monkeypatch_session.setattr(ChatLiteLLM, "ainvoke", patched_ainvoke)


async def test_inbound_whatsapp_runs_real_graph_and_replies(
    integration_app: FastAPI,
    api_client_unauthed: httpx.AsyncClient,
    session: AsyncSession,
    _stub_llm: None,  # noqa: PT019 — fixture registration
) -> None:
    phone_digits = f"9198{uuid.uuid4().int % 10**8:08d}"
    phone = f"+{phone_digits}"

    api_key = integration_app.state.settings.waha_api_key.get_secret_value()
    body = _waha_body(phone_digits=phone_digits, text="thanks, bye!")
    pre_sends = len(integration_app.state.waha_client.sent)

    response = await api_client_unauthed.post(
        "/webhook/whatsapp",
        content=body,
        headers={"X-Webhook-Hmac": _hmac_hex(body, api_key)},
    )
    assert response.status_code == 200

    # Customer row created by the background task.
    from app.db.repositories import CustomerRepository  # noqa: PLC0415

    customer = await CustomerRepository(session).get_by_phone(phone)
    assert customer is not None
    assert customer.channel == "whatsapp"

    # Outbound send fired — farewell text from supervisor goes back to user.
    sent = integration_app.state.waha_client.sent
    assert len(sent) == pre_sends + 1
    chat_id, text = sent[-1]
    assert chat_id == f"{phone_digits}@c.us"
    assert text  # the canned farewell is non-empty
