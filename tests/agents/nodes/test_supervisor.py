"""Tests for `app.agents.nodes.supervisor.supervisor_node`.

The live `ChatLiteLLM` call is mocked — we don't hit Groq in unit
tests. The capability spike (Task 2) exercises the real binding; here
we verify the node's own logic (classification → `Command`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph import END

from app.agents.nodes import supervisor as supervisor_mod
from app.agents.state import PlantivaChatState, RouteDecision

if TYPE_CHECKING:
    from langchain_core.runnables import RunnableConfig


class _FakeSettings:
    """Minimal stand-in for `Settings` — just the one field the node reads."""

    def __init__(self, key: str = "fake-groq-key") -> None:
        self.groq_api_key = _FakeSecret(key)


class _FakeSecret:
    def __init__(self, value: str) -> None:
        self._value = value

    def get_secret_value(self) -> str:
        return self._value


def _config() -> RunnableConfig:
    return {"configurable": {"settings": _FakeSettings()}}


def _state(user_text: str) -> PlantivaChatState:
    return {
        "messages": [HumanMessage(content=user_text)],
        "customer_phone": "+911234567890",
        "channel": "whatsapp",
    }


def _install_router(
    monkeypatch: pytest.MonkeyPatch, decision: RouteDecision,
) -> AsyncMock:
    """Patch `_build_router` to return a runnable whose `ainvoke` yields `decision`."""
    fake_runnable = AsyncMock()
    fake_runnable.ainvoke = AsyncMock(return_value=decision)

    def _fake_build_router(_settings: Any) -> Any:
        return fake_runnable

    monkeypatch.setattr(supervisor_mod, "_build_router", _fake_build_router)
    return fake_runnable


class TestSupervisorNode:
    @pytest.mark.parametrize(
        "destination", ["order_agent", "faq_agent", "payment_agent"],
    )
    async def test_routes_to_specialist(
        self, monkeypatch: pytest.MonkeyPatch, destination: str,
    ) -> None:
        _install_router(
            monkeypatch,
            RouteDecision.model_validate(
                {"destination": destination, "reason": "test"},
            ),
        )
        result = await supervisor_mod.supervisor_node(
            _state("hi"), _config(),
        )
        assert result.goto == destination
        # Specialist destinations: no message update from supervisor itself.
        assert not result.update

    async def test_end_destination_emits_farewell(
        self, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _install_router(
            monkeypatch,
            RouteDecision(destination="end", reason="goodbye"),
        )
        result = await supervisor_mod.supervisor_node(
            _state("thanks, bye"), _config(),
        )
        assert result.goto == END
        messages = result.update["messages"]  # type: ignore[index]
        assert len(messages) == 1
        assert isinstance(messages[0], AIMessage)
        content = messages[0].content
        assert isinstance(content, str)
        assert "thanks" in content.lower() or "see you" in content.lower()

    async def test_passes_system_prompt_and_history(
        self, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        fake_runnable = _install_router(
            monkeypatch,
            RouteDecision(destination="order_agent", reason="test"),
        )
        await supervisor_mod.supervisor_node(
            _state("I want spinach"), _config(),
        )
        # Check the messages passed to ainvoke include a SystemMessage prefix.
        call_args = fake_runnable.ainvoke.call_args
        messages = call_args.args[0]
        assert len(messages) == 2
        assert messages[0].type == "system"
        assert "supervisor" in messages[0].content.lower()
        assert messages[1].type == "human"
