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
    media: dict[str, Any] | None = None,
    location: dict[str, Any] | None = None,
    top_level_location: dict[str, Any] | None = None,
) -> bytes:
    message: dict[str, Any] = {
        "id": message_id or f"wamid.{uuid.uuid4()}",
        "from": f"{phone_digits}@c.us",
        "body": body,
        "type": message_type,
    }
    if media is not None:
        message["media"] = media
    if location is not None:
        message["location"] = location
    # Helper for tests that want to exercise the top-level coordinate
    # shape (WAHA sometimes puts latitude/longitude directly on the
    # message instead of nesting them under `location`).
    if top_level_location is not None:
        message.update(top_level_location)
    payload: dict[str, Any] = {
        "event": "message",
        "data": {"message": message},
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
    async def test_audio_routes_to_transcriber(
        self,
        api_client_unauthed: httpx.AsyncClient,
        app_under_test: FastAPI,
        with_graph: _CapturingGraph,
    ) -> None:
        from app.services.transcription import TranscriptionResult  # noqa: PLC0415

        transcriber = app_under_test.state.transcriber
        transcriber.default_result = TranscriptionResult(
            text="हिंदी में आर्डर",
            language="hi",
            actual_seconds=4.5,
            billed_seconds=10.0,
            latency_ms=800,
        )

        api_key = app_under_test.state.settings.waha_api_key.get_secret_value()
        body = _waha_message(
            message_type="audio",
            phone_digits="919444444444",
            media={"url": "http://waha:3000/api/files/abc", "mimetype": "audio/ogg"},
        )
        pre_sends = len(app_under_test.state.waha_client.sent)

        response = await api_client_unauthed.post(
            "/webhook/whatsapp",
            content=body,
            headers={"X-Webhook-Hmac": _hmac_hex(body, api_key)},
        )
        assert response.status_code == 200

        # Graph got the transcript, not the original (empty) body.
        assert len(with_graph.invocations) == 1
        state, _config = with_graph.invocations[0]
        assert state["messages"][0].content == "हिंदी में आर्डर"

        # Outbound reply fired against the voice chat id.
        sent = app_under_test.state.waha_client.sent
        assert len(sent) == pre_sends + 1
        chat_id, _ = sent[-1]
        assert chat_id == "919444444444@c.us"

    async def test_voice_type_alias_routes_to_transcriber(
        self,
        api_client_unauthed: httpx.AsyncClient,
        app_under_test: FastAPI,
        with_graph: _CapturingGraph,
    ) -> None:
        """``voice`` and ``ptt`` are WAHA's push-to-talk aliases for audio."""
        api_key = app_under_test.state.settings.waha_api_key.get_secret_value()
        body = _waha_message(
            message_type="ptt",
            media={"url": "/api/files/ptt", "mimetype": "audio/ogg"},
        )
        response = await api_client_unauthed.post(
            "/webhook/whatsapp",
            content=body,
            headers={"X-Webhook-Hmac": _hmac_hex(body, api_key)},
        )
        assert response.status_code == 200
        assert len(with_graph.invocations) == 1

    async def test_audio_no_media_url_falls_back(
        self,
        api_client_unauthed: httpx.AsyncClient,
        app_under_test: FastAPI,
        with_graph: _CapturingGraph,
    ) -> None:
        api_key = app_under_test.state.settings.waha_api_key.get_secret_value()
        body = _waha_message(
            message_type="audio",
            phone_digits="919555555555",
            media={"mimetype": "audio/ogg"},  # url missing
        )
        response = await api_client_unauthed.post(
            "/webhook/whatsapp",
            content=body,
            headers={"X-Webhook-Hmac": _hmac_hex(body, api_key)},
        )
        assert response.status_code == 200
        assert with_graph.invocations == []

        sent = app_under_test.state.waha_client.sent
        _, last_text = sent[-1]
        assert "couldn't hear" in last_text.lower()

    async def test_transcription_failure_sends_fallback(
        self,
        api_client_unauthed: httpx.AsyncClient,
        app_under_test: FastAPI,
        with_graph: _CapturingGraph,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from app.services.transcription import TranscriptionError  # noqa: PLC0415

        class _BustedTranscriber:
            async def transcribe(
                self, *_a: Any, **_k: Any,
            ) -> Any:
                raise TranscriptionError("whisper exploded")

        monkeypatch.setattr(
            app_under_test.state, "transcriber", _BustedTranscriber(), raising=False,
        )

        api_key = app_under_test.state.settings.waha_api_key.get_secret_value()
        body = _waha_message(
            message_type="audio",
            phone_digits="919666666666",
            media={"url": "/api/files/x", "mimetype": "audio/ogg"},
        )
        response = await api_client_unauthed.post(
            "/webhook/whatsapp",
            content=body,
            headers={"X-Webhook-Hmac": _hmac_hex(body, api_key)},
        )
        assert response.status_code == 200
        assert with_graph.invocations == []

        sent = app_under_test.state.waha_client.sent
        _, last_text = sent[-1]
        assert "couldn't hear" in last_text.lower()

    async def test_unknown_type_still_dropped(
        self,
        api_client_unauthed: httpx.AsyncClient,
        app_under_test: FastAPI,
        with_graph: _CapturingGraph,
    ) -> None:
        api_key = app_under_test.state.settings.waha_api_key.get_secret_value()
        body = _waha_message(message_type="image")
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


class TestLocationMessage:
    """Plan Addendum 5 Phase G1 — WhatsApp native Share Location pins
    arrive as `type="location"`. The webhook formats them as text (coords
    + Google Maps URL + optional name/address) and routes through the
    same inbound-chat path so the agent treats them as a delivery
    address.
    """

    async def test_location_with_nested_coords_and_name(
        self,
        api_client_unauthed: httpx.AsyncClient,
        app_under_test: FastAPI,
        with_graph: _CapturingGraph,
    ) -> None:
        api_key = app_under_test.state.settings.waha_api_key.get_secret_value()
        body = _waha_message(
            message_type="location",
            body="",
            location={
                "latitude": 18.5234,
                "longitude": 73.8567,
                "name": "Siddhivinayak Heights",
                "address": "Baner Rd, Pune",
            },
        )
        response = await api_client_unauthed.post(
            "/webhook/whatsapp",
            content=body,
            headers={"X-Webhook-Hmac": _hmac_hex(body, api_key)},
        )
        assert response.status_code == 200
        assert len(with_graph.invocations) == 1
        messages = with_graph.invocations[0][0]["messages"]
        text = messages[-1].content
        assert "[shared location pin]" in text
        assert "18.523400, 73.856700" in text
        assert "https://maps.google.com/?q=18.523400,73.856700" in text
        assert "Siddhivinayak Heights" in text
        assert "Baner Rd, Pune" in text

    async def test_location_with_top_level_coords(
        self,
        api_client_unauthed: httpx.AsyncClient,
        app_under_test: FastAPI,
        with_graph: _CapturingGraph,
    ) -> None:
        """Some WAHA editions put coords at the message top-level instead
        of nesting them under `location`. Validator coerces both.
        """
        api_key = app_under_test.state.settings.waha_api_key.get_secret_value()
        body = _waha_message(
            message_type="location",
            body="",
            top_level_location={"latitude": 18.52, "longitude": 73.85},
        )
        response = await api_client_unauthed.post(
            "/webhook/whatsapp",
            content=body,
            headers={"X-Webhook-Hmac": _hmac_hex(body, api_key)},
        )
        assert response.status_code == 200
        assert len(with_graph.invocations) == 1
        text = with_graph.invocations[0][0]["messages"][-1].content
        assert "[shared location pin]" in text
        assert "18.520000, 73.850000" in text

    async def test_location_with_string_coords_is_coerced(
        self,
        api_client_unauthed: httpx.AsyncClient,
        app_under_test: FastAPI,
        with_graph: _CapturingGraph,
    ) -> None:
        """WAHA community edition occasionally ships coords as strings.
        Validator float-coerces before raising.
        """
        api_key = app_under_test.state.settings.waha_api_key.get_secret_value()
        body = _waha_message(
            message_type="location",
            body="",
            top_level_location={"latitude": "18.52", "longitude": "73.85"},
        )
        response = await api_client_unauthed.post(
            "/webhook/whatsapp",
            content=body,
            headers={"X-Webhook-Hmac": _hmac_hex(body, api_key)},
        )
        assert response.status_code == 200
        assert len(with_graph.invocations) == 1

    async def test_location_without_coords_is_dropped(
        self,
        api_client_unauthed: httpx.AsyncClient,
        app_under_test: FastAPI,
        with_graph: _CapturingGraph,
    ) -> None:
        """A location event with no coordinates at all is dropped with a
        warn log — never crashes the worker, never reaches the graph.
        """
        api_key = app_under_test.state.settings.waha_api_key.get_secret_value()
        body = _waha_message(message_type="location", body="")
        response = await api_client_unauthed.post(
            "/webhook/whatsapp",
            content=body,
            headers={"X-Webhook-Hmac": _hmac_hex(body, api_key)},
        )
        assert response.status_code == 200
        assert with_graph.invocations == []

    async def test_location_inside_pune_bbox_is_dispatched(
        self,
        api_client_unauthed: httpx.AsyncClient,
        app_under_test: FastAPI,
        with_graph: _CapturingGraph,
    ) -> None:
        """Regression guard for plan Addendum 6: a pin INSIDE the Pune
        bbox must still reach the graph unchanged.
        """
        api_key = app_under_test.state.settings.waha_api_key.get_secret_value()
        body = _waha_message(
            message_type="location",
            body="",
            location={"latitude": 18.5204, "longitude": 73.8567},  # Shivajinagar
        )
        pre_sends = len(app_under_test.state.waha_client.sent)
        response = await api_client_unauthed.post(
            "/webhook/whatsapp",
            content=body,
            headers={"X-Webhook-Hmac": _hmac_hex(body, api_key)},
        )
        assert response.status_code == 200
        # Graph ran. No rejection reply was pushed by the webhook.
        assert len(with_graph.invocations) == 1
        assert len(app_under_test.state.waha_client.sent) == pre_sends + 1
        # The single send is the AI reply — not the out-of-area copy.
        _, last_text = app_under_test.state.waha_client.sent[-1]
        assert "outside our Pune delivery area" not in last_text

    async def test_location_outside_pune_bbox_is_rejected(
        self,
        api_client_unauthed: httpx.AsyncClient,
        app_under_test: FastAPI,
        with_graph: _CapturingGraph,
    ) -> None:
        """The exact incident: pin at Wathar (17.58, 74.20, Satara
        district) is ~100 km south of Pune. Webhook must send an
        out-of-area reply directly and NOT invoke the graph.
        """
        api_key = app_under_test.state.settings.waha_api_key.get_secret_value()
        body = _waha_message(
            message_type="location",
            body="",
            location={"latitude": 17.581133, "longitude": 74.199432},
        )
        pre_sends = len(app_under_test.state.waha_client.sent)
        response = await api_client_unauthed.post(
            "/webhook/whatsapp",
            content=body,
            headers={"X-Webhook-Hmac": _hmac_hex(body, api_key)},
        )
        assert response.status_code == 200
        # Graph NOT invoked.
        assert with_graph.invocations == []
        # Exactly one WAHA send — the out-of-area rejection.
        assert len(app_under_test.state.waha_client.sent) == pre_sends + 1
        _, last_text = app_under_test.state.waha_client.sent[-1]
        assert "outside our Pune delivery area" in last_text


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
                    "rate limited", model="deepinfra/openai/gpt-oss-120b", llm_provider="deepinfra",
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
