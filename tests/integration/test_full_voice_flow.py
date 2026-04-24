"""End-to-end voice: inbound webhook → transcribe → real graph → outbound send.

Mirrors ``test_full_whatsapp_flow.py`` but routes through the voice
branch: media download is mocked, Whisper is mocked (we would burn
Groq tokens otherwise), the graph is compiled for real, and the
supervisor's LLM is stubbed to return ``end`` so we don't need a real
Groq call on the graph leg either.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from typing import TYPE_CHECKING, Any

import pytest_asyncio

from app.services.transcription import TranscriptionResult

if TYPE_CHECKING:
    import httpx
    from fastapi import FastAPI
    from sqlalchemy.ext.asyncio import AsyncSession


def _hmac_hex(body: bytes, key: str) -> str:
    return hmac.new(key.encode(), body, hashlib.sha256).hexdigest()


def _voice_webhook_body(*, phone_digits: str, media_url: str) -> bytes:
    payload: dict[str, Any] = {
        "event": "message",
        "data": {
            "message": {
                "id": f"wamid.voice-{uuid.uuid4()}",
                "from": f"{phone_digits}@c.us",
                "body": "",
                "type": "audio",
                "media": {"url": media_url, "mimetype": "audio/ogg"},
            },
        },
    }
    return json.dumps(payload).encode()


@pytest_asyncio.fixture(loop_scope="session")
async def _stub_llm(monkeypatch_session: Any) -> None:
    """Stub ChatLiteLLM so the compiled graph terminates at ``end`` without Groq."""
    from langchain_core.messages import AIMessage  # noqa: PLC0415
    from langchain_litellm import ChatLiteLLM  # noqa: PLC0415

    from app.agents.state import RouteDecision  # noqa: PLC0415

    class _FakeStructured:
        async def ainvoke(self, *_a: Any, **_k: Any) -> RouteDecision:
            return RouteDecision(destination="end", reason="voice farewell")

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


async def test_inbound_voice_transcribes_and_replies(
    integration_app: FastAPI,
    api_client_unauthed: httpx.AsyncClient,
    session: AsyncSession,
    _stub_llm: None,  # noqa: PT019 — fixture registration side-effect
) -> None:
    phone_digits = f"9198{uuid.uuid4().int % 10**8:08d}"
    phone = f"+{phone_digits}"

    # Override the stub transcriber's canned output to simulate Hindi.
    integration_app.state.transcriber.default_result = TranscriptionResult(
        text="मुझे 2 पालक चाहिए",
        language="hi",
        actual_seconds=3.0,
        billed_seconds=10.0,
        latency_ms=650,
    )

    api_key = integration_app.state.settings.waha_api_key.get_secret_value()
    body = _voice_webhook_body(
        phone_digits=phone_digits,
        media_url="http://waha:3000/api/files/voice-note-xyz",
    )
    pre_sends = len(integration_app.state.waha_client.sent)

    response = await api_client_unauthed.post(
        "/webhook/whatsapp",
        content=body,
        headers={"X-Webhook-Hmac": _hmac_hex(body, api_key)},
    )
    assert response.status_code == 200

    # Customer row created on first voice touch.
    from app.db.repositories import CustomerRepository  # noqa: PLC0415

    customer = await CustomerRepository(session).get_by_phone(phone)
    assert customer is not None
    assert customer.channel == "whatsapp"

    # Outbound send fired — graph reached `end` and farewell went back.
    sent = integration_app.state.waha_client.sent
    assert len(sent) == pre_sends + 1
    chat_id, text = sent[-1]
    assert chat_id == f"{phone_digits}@c.us"
    assert text
