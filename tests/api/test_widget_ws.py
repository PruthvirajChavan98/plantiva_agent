"""Tests for ``/widget/ws`` — WebSocket chat + identify + rate limit + origin gate.

Uses starlette's synchronous ``TestClient.websocket_connect`` against
the same session-scoped ``app_under_test`` fixture as the other API
tests. The graph is stubbed with a capturing replacement that records
every `invoke_graph` call so we can assert identity + thread-id flow
without running the real LangGraph.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any

import pytest
from fastapi.testclient import TestClient

if TYPE_CHECKING:
    from fastapi import FastAPI


class _CapturingGraphInvoker:
    def __init__(self, reply: str = "hello from widget") -> None:
        self.calls: list[dict[str, Any]] = []
        self._reply = reply

    async def __call__(
        self,
        fastapi_app: Any,
        *,
        thread_id: str,
        customer_phone: str | None,
        channel: str,
        text: str,
    ) -> str:
        self.calls.append({
            "thread_id": thread_id,
            "customer_phone": customer_phone,
            "channel": channel,
            "text": text,
        })
        return self._reply


@pytest.fixture
def with_graph_invoker(
    monkeypatch: pytest.MonkeyPatch,
) -> _CapturingGraphInvoker:
    invoker = _CapturingGraphInvoker()
    monkeypatch.setattr(
        "app.api.routes.widget.invoke_graph", invoker,
    )
    return invoker


@pytest.fixture
def with_rate_limiter(
    app_under_test: FastAPI, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Attach a permissive in-memory rate limiter so tests don't need Redis mocking."""

    class _PermissiveLimiter:
        def __init__(self) -> None:
            self.registered: set[str] = set()
            self.costs: list[tuple[str, int]] = []
            self.reject_next = False

        async def register_session(self, session_uuid: str) -> None:
            self.registered.add(session_uuid)

        async def is_session_valid(self, session_uuid: str) -> bool:
            return session_uuid in self.registered

        async def check_and_consume(
            self, session_uuid: str, *, cost: int = 1,
        ) -> bool:
            _ = session_uuid
            self.costs.append((session_uuid, cost))
            if self.reject_next:
                self.reject_next = False
                return False
            return True

    limiter = _PermissiveLimiter()
    monkeypatch.setattr(
        app_under_test.state, "widget_rate_limiter", limiter, raising=False,
    )
    return limiter  # type: ignore[return-value]


@pytest.fixture
def ws_client(app_under_test: FastAPI) -> TestClient:
    return TestClient(app_under_test)


class TestOriginGate:
    def test_no_origin_header_passes(
        self,
        ws_client: TestClient,
        with_rate_limiter: Any,  # noqa: ARG002 — fixture side-effect
        with_graph_invoker: _CapturingGraphInvoker,  # noqa: ARG002
    ) -> None:
        # Default TestClient send no Origin — treated as operator/bot and allowed.
        with ws_client.websocket_connect("/widget/ws") as ws:
            hello = ws.receive_json()
            assert hello["type"] == "ready"
            assert "session_uuid" in hello

    def test_same_host_origin_passes(
        self,
        ws_client: TestClient,
        with_rate_limiter: Any,  # noqa: ARG002
        with_graph_invoker: _CapturingGraphInvoker,  # noqa: ARG002
    ) -> None:
        with ws_client.websocket_connect(
            "/widget/ws",
            headers={"origin": "http://testserver", "host": "testserver"},
        ) as ws:
            assert ws.receive_json()["type"] == "ready"

    def test_foreign_origin_rejected_with_empty_allowlist(
        self,
        ws_client: TestClient,
        with_rate_limiter: Any,  # noqa: ARG002
        with_graph_invoker: _CapturingGraphInvoker,  # noqa: ARG002
    ) -> None:
        from starlette.websockets import WebSocketDisconnect  # noqa: PLC0415

        with (
            pytest.raises(WebSocketDisconnect),
            ws_client.websocket_connect(
                "/widget/ws",
                headers={"origin": "https://evil.example.com"},
            ) as ws,
        ):
            ws.receive_json()  # should not reach here

    def test_foreign_origin_passes_when_allowlisted(
        self,
        app_under_test: FastAPI,
        ws_client: TestClient,
        with_rate_limiter: Any,  # noqa: ARG002
        with_graph_invoker: _CapturingGraphInvoker,  # noqa: ARG002
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(
            app_under_test.state.settings, "widget_allowed_origins",
            "https://plantiva.com,https://shop.plantiva.com",
        )
        with ws_client.websocket_connect(
            "/widget/ws",
            headers={"origin": "https://plantiva.com"},
        ) as ws:
            assert ws.receive_json()["type"] == "ready"


class TestChatTurn:
    def test_chat_invokes_graph_and_returns_reply(
        self,
        ws_client: TestClient,
        with_rate_limiter: Any,  # noqa: ARG002
        with_graph_invoker: _CapturingGraphInvoker,
    ) -> None:
        with ws_client.websocket_connect("/widget/ws") as ws:
            ready = ws.receive_json()
            session_uuid = ready["session_uuid"]

            ws.send_json({"type": "chat", "text": "hi"})
            reply = ws.receive_json()
            assert reply == {"type": "reply", "text": "hello from widget"}

        assert len(with_graph_invoker.calls) == 1
        call = with_graph_invoker.calls[0]
        assert call["thread_id"] == f"web:{session_uuid}"
        assert call["customer_phone"] is None
        assert call["channel"] == "web"
        assert call["text"] == "hi"

    def test_audio_transcript_is_routed_like_chat(
        self,
        ws_client: TestClient,
        with_rate_limiter: Any,  # noqa: ARG002
        with_graph_invoker: _CapturingGraphInvoker,
    ) -> None:
        with ws_client.websocket_connect("/widget/ws") as ws:
            ws.receive_json()
            ws.send_json({
                "type": "audio_transcript",
                "text": "मुझे पालक चाहिए",
                "language": "hi",
            })
            reply = ws.receive_json()
            assert reply["type"] == "reply"

        assert with_graph_invoker.calls[0]["text"] == "मुझे पालक चाहिए"

    def test_bad_frame_returns_error(
        self,
        ws_client: TestClient,
        with_rate_limiter: Any,  # noqa: ARG002
        with_graph_invoker: _CapturingGraphInvoker,  # noqa: ARG002
    ) -> None:
        with ws_client.websocket_connect("/widget/ws") as ws:
            ws.receive_json()
            ws.send_json({"type": "chat"})  # missing text
            err = ws.receive_json()
            assert err["type"] == "error"
            assert err["code"] == "bad_frame"


class TestIdentify:
    def test_identify_migrates_thread_id_to_phone(
        self,
        ws_client: TestClient,
        with_rate_limiter: Any,  # noqa: ARG002
        with_graph_invoker: _CapturingGraphInvoker,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        phone_digits = f"9198{uuid.uuid4().int % 10**8:08d}"

        # `TestClient` runs on its own event loop; the session-scoped
        # async engine's asyncpg connections bound to the pytest loop
        # blow up when handed to `TestClient`'s loop. Stub the upsert
        # to bypass the DB write — the route's behaviour we care about
        # (thread_id rebind + subsequent graph invocation) is preserved.
        async def fake_upsert(
            self: Any, phone: str, channel: str,
        ) -> Any:
            _ = self, phone, channel
            return None

        monkeypatch.setattr(
            "app.api.routes.widget.CustomerRepository.upsert", fake_upsert,
        )

        with ws_client.websocket_connect("/widget/ws") as ws:
            ws.receive_json()
            ws.send_json({
                "type": "identify",
                "phone": f"+{phone_digits}",
            })
            ack = ws.receive_json()
            assert ack == {
                "type": "ack",
                "action": "identify",
                "detail": "thread_migrated",
            }

            ws.send_json({"type": "chat", "text": "what's in my basket"})
            ws.receive_json()  # reply

        # After identify, the graph sees thread_id = phone (same key as
        # WhatsApp), customer_phone populated, channel = "web".
        assert len(with_graph_invoker.calls) == 1
        call = with_graph_invoker.calls[0]
        assert call["thread_id"] == f"+{phone_digits}"
        assert call["customer_phone"] == f"+{phone_digits}"
        assert call["channel"] == "web"

    def test_bad_phone_is_rejected(
        self,
        ws_client: TestClient,
        with_rate_limiter: Any,  # noqa: ARG002
        with_graph_invoker: _CapturingGraphInvoker,  # noqa: ARG002
    ) -> None:
        with ws_client.websocket_connect("/widget/ws") as ws:
            ws.receive_json()
            ws.send_json({"type": "identify", "phone": "not-a-phone-at-all"})
            err = ws.receive_json()
            assert err["type"] == "error"
            assert err["code"] == "bad_phone"


class TestRateLimit:
    def test_rate_limit_returns_error_but_keeps_socket_open(
        self,
        ws_client: TestClient,
        with_rate_limiter: Any,
        with_graph_invoker: _CapturingGraphInvoker,  # noqa: ARG002
    ) -> None:
        with ws_client.websocket_connect("/widget/ws") as ws:
            ws.receive_json()
            with_rate_limiter.reject_next = True

            ws.send_json({"type": "chat", "text": "hello"})
            err = ws.receive_json()
            assert err["type"] == "error"
            assert err["code"] == "rate_limited"

            # Subsequent chat still works — socket wasn't closed.
            ws.send_json({"type": "chat", "text": "again"})
            reply = ws.receive_json()
            assert reply["type"] == "reply"


class TestGraphError:
    def test_graph_exception_returns_generic_fallback(
        self,
        ws_client: TestClient,
        with_rate_limiter: Any,  # noqa: ARG002
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        async def boom(*_a: Any, **_k: Any) -> str:
            raise RuntimeError("upstream failure")

        monkeypatch.setattr("app.api.routes.widget.invoke_graph", boom)
        with ws_client.websocket_connect("/widget/ws") as ws:
            ws.receive_json()
            ws.send_json({"type": "chat", "text": "trigger"})
            reply = ws.receive_json()
            assert reply["type"] == "reply"
            assert "something went wrong" in reply["text"].lower()
