"""Tests for ``POST /webhook/whatsapp`` — HMAC, dedup, background graph."""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from typing import TYPE_CHECKING, Any

import pytest
from langchain_core.messages import AIMessage

from app.api.routes import webhooks as webhooks_mod

if TYPE_CHECKING:
    import httpx
    from fastapi import FastAPI


def _waha_message(
    *, phone_digits: str = "919876543210", body: str = "hi",
    message_type: str = "chat", message_id: str | None = None,
) -> bytes:
    payload: dict[str, Any] = {
        "event": "message",
        "data": {
            "message": {
                "id": message_id or f"wamid.{uuid.uuid4()}",
                "from": f"{phone_digits}@c.us",
                "body": body,
                "type": message_type,
            },
        },
    }
    return json.dumps(payload).encode()


def _hmac_hex(body: bytes, key: str) -> str:
    return hmac.new(key.encode(), body, hashlib.sha256).hexdigest()


class _CapturingGraph:
    """Stand-in for ``app.state.graph`` that records invocations."""

    def __init__(self, reply: str = "hello from test") -> None:
        self.invocations: list[tuple[dict[str, Any], dict[str, Any]]] = []
        self._reply = reply

    async def ainvoke(
        self, state: dict[str, Any], config: dict[str, Any],
    ) -> dict[str, Any]:
        self.invocations.append((state, config))
        return {
            "messages": [*state["messages"], AIMessage(content=self._reply)],
            "customer_phone": state["customer_phone"],
            "channel": state["channel"],
        }


@pytest.fixture
def with_graph(
    app_under_test: FastAPI, monkeypatch: pytest.MonkeyPatch,
) -> _CapturingGraph:
    graph = _CapturingGraph()
    # Ensure app.state has the attribute set for the test run.
    monkeypatch.setattr(app_under_test.state, "graph", graph, raising=False)
    return graph


class TestSignature:
    async def test_missing_auth_returns_401(
        self, api_client_unauthed: httpx.AsyncClient,
    ) -> None:
        response = await api_client_unauthed.post(
            "/webhook/whatsapp", content=_waha_message(),
        )
        assert response.status_code == 401

    async def test_wrong_hmac_returns_401(
        self,
        api_client_unauthed: httpx.AsyncClient,
        app_under_test: FastAPI,  # noqa: ARG002 — fixture side-effect
    ) -> None:
        response = await api_client_unauthed.post(
            "/webhook/whatsapp",
            content=_waha_message(),
            headers={"X-Webhook-Hmac": "bogus"},
        )
        assert response.status_code == 401

    async def test_valid_hmac_passes(
        self,
        api_client_unauthed: httpx.AsyncClient,
        app_under_test: FastAPI,
        with_graph: _CapturingGraph,  # noqa: ARG002
    ) -> None:
        api_key = app_under_test.state.settings.waha_api_key.get_secret_value()
        body = _waha_message()
        response = await api_client_unauthed.post(
            "/webhook/whatsapp",
            content=body,
            headers={"X-Webhook-Hmac": _hmac_hex(body, api_key)},
        )
        assert response.status_code == 200

    async def test_x_api_key_fallback_passes(
        self,
        api_client_unauthed: httpx.AsyncClient,
        app_under_test: FastAPI,
        with_graph: _CapturingGraph,  # noqa: ARG002
    ) -> None:
        api_key = app_under_test.state.settings.waha_api_key.get_secret_value()
        response = await api_client_unauthed.post(
            "/webhook/whatsapp",
            content=_waha_message(),
            headers={"X-Api-Key": api_key},
        )
        assert response.status_code == 200


class TestEventRouting:
    async def test_audio_type_is_dropped(
        self,
        api_client_unauthed: httpx.AsyncClient,
        app_under_test: FastAPI,
        with_graph: _CapturingGraph,
    ) -> None:
        api_key = app_under_test.state.settings.waha_api_key.get_secret_value()
        body = _waha_message(message_type="audio")
        response = await api_client_unauthed.post(
            "/webhook/whatsapp",
            content=body,
            headers={"X-Webhook-Hmac": _hmac_hex(body, api_key)},
        )
        assert response.status_code == 200
        assert with_graph.invocations == []

    async def test_duplicate_message_id_is_noop(
        self,
        api_client_unauthed: httpx.AsyncClient,
        app_under_test: FastAPI,
        with_graph: _CapturingGraph,
    ) -> None:
        api_key = app_under_test.state.settings.waha_api_key.get_secret_value()
        msg_id = f"wamid.dup-{uuid.uuid4()}"
        body = _waha_message(message_id=msg_id)
        headers = {"X-Webhook-Hmac": _hmac_hex(body, api_key)}

        first = await api_client_unauthed.post(
            "/webhook/whatsapp", content=body, headers=headers,
        )
        assert first.status_code == 200
        second = await api_client_unauthed.post(
            "/webhook/whatsapp", content=body, headers=headers,
        )
        assert second.status_code == 200
        assert len(with_graph.invocations) == 1


class TestGraphInvocation:
    async def test_graph_receives_enriched_config(
        self,
        api_client_unauthed: httpx.AsyncClient,
        app_under_test: FastAPI,
        with_graph: _CapturingGraph,
    ) -> None:
        api_key = app_under_test.state.settings.waha_api_key.get_secret_value()
        body = _waha_message(phone_digits="919876543210", body="2 spinach please")
        response = await api_client_unauthed.post(
            "/webhook/whatsapp",
            content=body,
            headers={"X-Webhook-Hmac": _hmac_hex(body, api_key)},
        )
        assert response.status_code == 200

        assert len(with_graph.invocations) == 1
        state, config = with_graph.invocations[0]
        assert state["customer_phone"] == "+919876543210"
        assert state["channel"] == "whatsapp"
        conf = config["configurable"]
        assert conf["thread_id"] == "+919876543210"
        assert conf["customer_phone"] == "+919876543210"
        assert "internal_secret" in conf
        assert conf["channel"] == "whatsapp"

    async def test_reply_is_sent_to_customer(
        self,
        api_client_unauthed: httpx.AsyncClient,
        app_under_test: FastAPI,
        with_graph: _CapturingGraph,  # noqa: ARG002
    ) -> None:
        api_key = app_under_test.state.settings.waha_api_key.get_secret_value()
        body = _waha_message(phone_digits="919876543210", body="hi")
        pre_count = len(app_under_test.state.waha_client.sent)
        response = await api_client_unauthed.post(
            "/webhook/whatsapp",
            content=body,
            headers={"X-Webhook-Hmac": _hmac_hex(body, api_key)},
        )
        assert response.status_code == 200

        sent = app_under_test.state.waha_client.sent
        assert len(sent) == pre_count + 1
        chat_id, text = sent[-1]
        assert chat_id == "919876543210@c.us"
        assert text == "hello from test"


class TestErrorFallbacks:
    async def test_graph_exception_sends_generic_reply(
        self,
        api_client_unauthed: httpx.AsyncClient,
        app_under_test: FastAPI,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        class _Boom:
            async def ainvoke(self, *_a: Any, **_k: Any) -> dict[str, Any]:
                raise RuntimeError("upstream boom")

        monkeypatch.setattr(app_under_test.state, "graph", _Boom(), raising=False)
        api_key = app_under_test.state.settings.waha_api_key.get_secret_value()
        body = _waha_message(phone_digits="919111111111")
        response = await api_client_unauthed.post(
            "/webhook/whatsapp",
            content=body,
            headers={"X-Webhook-Hmac": _hmac_hex(body, api_key)},
        )
        assert response.status_code == 200

        sent = app_under_test.state.waha_client.sent
        last_chat_id, last_text = sent[-1]
        assert last_chat_id == "919111111111@c.us"
        assert "something went wrong" in last_text.lower()

    async def test_rate_limit_sends_busy_reply(
        self,
        api_client_unauthed: httpx.AsyncClient,
        app_under_test: FastAPI,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from litellm.exceptions import RateLimitError  # noqa: PLC0415

        class _Limited:
            async def ainvoke(self, *_a: Any, **_k: Any) -> dict[str, Any]:
                raise RateLimitError(
                    "rate limited", model="groq/openai/gpt-oss-120b", llm_provider="groq",
                )

        monkeypatch.setattr(app_under_test.state, "graph", _Limited(), raising=False)
        api_key = app_under_test.state.settings.waha_api_key.get_secret_value()
        body = _waha_message(phone_digits="919222222222")
        response = await api_client_unauthed.post(
            "/webhook/whatsapp",
            content=body,
            headers={"X-Webhook-Hmac": _hmac_hex(body, api_key)},
        )
        assert response.status_code == 200

        sent = app_under_test.state.waha_client.sent
        _, last_text = sent[-1]
        assert "one moment" in last_text.lower()


class TestCustomerUpsert:
    async def test_first_inbound_creates_customer(
        self,
        api_client_unauthed: httpx.AsyncClient,
        app_under_test: FastAPI,
        with_graph: _CapturingGraph,  # noqa: ARG002
        session: Any,
    ) -> None:
        from app.db.repositories import CustomerRepository  # noqa: PLC0415

        digits = f"9198{uuid.uuid4().int % 10**8:08d}"
        phone = f"+{digits}"
        assert await CustomerRepository(session).get_by_phone(phone) is None

        api_key = app_under_test.state.settings.waha_api_key.get_secret_value()
        body = _waha_message(phone_digits=digits)
        response = await api_client_unauthed.post(
            "/webhook/whatsapp",
            content=body,
            headers={"X-Webhook-Hmac": _hmac_hex(body, api_key)},
        )
        assert response.status_code == 200

        customer = await CustomerRepository(session).get_by_phone(phone)
        assert customer is not None
        assert customer.channel == "whatsapp"
        assert customer.acquisition_channel == "whatsapp"


def test_webhooks_module_imports_cleanly() -> None:
    """Smoke — protects against circular imports between tools + webhooks."""
    assert hasattr(webhooks_mod, "whatsapp_webhook")
    assert hasattr(webhooks_mod, "razorpay_webhook")
