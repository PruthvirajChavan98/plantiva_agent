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
    """Minimal stand-in for `Settings` — fields the supervisor node reads."""

    def __init__(self, key: str = "fake-deepinfra-key") -> None:
        self.deepinfra_api_key = _FakeSecret(key)
        self.groq_api_key = _FakeSecret("fake")
        self.llm_request_timeout_seconds = 20.0
        self.llm_max_retries = 3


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


class TestBareDestinationSalvage:
    """Regression guard for 2026-04-23 22:16 IST incident — DeepInfra's
    `gpt-oss-120b` occasionally returns a bare destination string instead
    of the `json_schema`-contracted `{"destination": ..., "reason": ...}`.
    `_salvage_bare_destination` recovers the route; truly malformed output
    still raises so the webhook's generic-error fallback fires.
    """

    def _install_raising_router(
        self,
        monkeypatch: pytest.MonkeyPatch,
        llm_output: str,
    ) -> None:
        from langchain_core.exceptions import OutputParserException  # noqa: PLC0415

        async def _raise(*_a: Any, **_k: Any) -> None:
            raise OutputParserException(
                f"Invalid json output: {llm_output}",
                llm_output=llm_output,
            )

        fake_runnable = AsyncMock()
        fake_runnable.ainvoke = _raise
        monkeypatch.setattr(
            supervisor_mod, "_build_router",
            lambda _s: fake_runnable,
        )

    @pytest.mark.parametrize(
        "raw_output", ["order_agent", "faq_agent", "payment_agent", "end"],
    )
    async def test_bare_valid_destination_is_salvaged(
        self, monkeypatch: pytest.MonkeyPatch, raw_output: str,
    ) -> None:
        self._install_raising_router(monkeypatch, raw_output)
        result = await supervisor_mod.supervisor_node(
            _state("i want spinach"), _config(),
        )
        expected_goto = END if raw_output == "end" else raw_output
        assert result.goto == expected_goto

    @pytest.mark.parametrize(
        "raw_output", [" order_agent ", '"faq_agent"', "'end'"],
    )
    async def test_bare_destination_is_trimmed_before_salvage(
        self, monkeypatch: pytest.MonkeyPatch, raw_output: str,
    ) -> None:
        self._install_raising_router(monkeypatch, raw_output)
        result = await supervisor_mod.supervisor_node(
            _state("i want spinach"), _config(),
        )
        assert result.goto in {
            "order_agent", "faq_agent", "payment_agent", END,
        }

    async def test_truly_malformed_output_still_raises(
        self, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from langchain_core.exceptions import OutputParserException  # noqa: PLC0415

        self._install_raising_router(
            monkeypatch, "some garbage that isn't a destination",
        )
        # Webhook layer catches this and produces GENERIC_ERROR_REPLY.
        with pytest.raises(OutputParserException):
            await supervisor_mod.supervisor_node(
                _state("i want spinach"), _config(),
            )
