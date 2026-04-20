"""Tests for `app.agents.nodes.specialists` — wrappers + factories.

Factories are mocked: we don't spin up real `create_agent` instances or
hit Groq. Each test patches the relevant `_build_*_agent` to return a
fake runnable that echoes a canned response.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph import END

from app.agents.nodes import specialists as specialists_mod
from app.agents.state import PlantivaChatState

if TYPE_CHECKING:
    from langchain_core.runnables import RunnableConfig


class _FakeSecret:
    def __init__(self, value: str) -> None:
        self._value = value

    def get_secret_value(self) -> str:
        return self._value


class _FakeSettings:
    def __init__(self) -> None:
        self.groq_api_key = _FakeSecret("fake")


def _state() -> PlantivaChatState:
    return {
        "messages": [HumanMessage(content="Hi, I want 2 spinach")],
        "customer_phone": "+911234567890",
        "channel": "whatsapp",
    }


def _config() -> RunnableConfig:
    return {
        "configurable": {
            "settings": _FakeSettings(),
            "http_client": object(),
            "internal_secret": "test-secret",
        },
    }


def _install_fake_agent(
    monkeypatch: pytest.MonkeyPatch,
    factory_name: str,
    reply_text: str,
) -> AsyncMock:
    """Patch a `_build_*_agent` factory so the specialist uses a fake runnable."""

    async def _fake_ainvoke(inputs: Any, _config: Any) -> dict[str, Any]:
        input_messages = inputs["messages"]
        return {"messages": [*input_messages, AIMessage(content=reply_text)]}

    fake_agent = AsyncMock()
    fake_agent.ainvoke = AsyncMock(side_effect=_fake_ainvoke)
    monkeypatch.setattr(specialists_mod, factory_name, lambda _settings: fake_agent)
    return fake_agent


class TestOrderAgentNode:
    async def test_enriches_config_and_terminates(
        self, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        fake = _install_fake_agent(
            monkeypatch, "_build_order_agent", "your basket has 2 spinach",
        )
        result = await specialists_mod.order_agent_node(_state(), _config())

        assert result.goto == END
        messages = result.update["messages"]  # type: ignore[index]
        assert len(messages) == 1  # only NEW messages bubble up
        assert isinstance(messages[0], AIMessage)
        content = messages[0].content
        assert isinstance(content, str)
        assert "spinach" in content.lower()

        # Confirm enriched config carried customer_phone + channel.
        call_config = fake.ainvoke.call_args.args[1]
        assert call_config["configurable"]["customer_phone"] == "+911234567890"
        assert call_config["configurable"]["channel"] == "whatsapp"
        # Base config values survive.
        assert call_config["configurable"]["internal_secret"] == "test-secret"


class TestFaqAgentNode:
    async def test_invokes_faq_factory(
        self, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _install_fake_agent(
            monkeypatch, "_build_faq_agent", "delivery between 7 and 10 am",
        )
        result = await specialists_mod.faq_agent_node(_state(), _config())
        assert result.goto == END
        content = result.update["messages"][0].content  # type: ignore[index]
        assert isinstance(content, str)
        assert "delivery" in content.lower()


class TestPaymentAgentNode:
    async def test_invokes_payment_factory(
        self, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _install_fake_agent(
            monkeypatch, "_build_payment_agent", "here is your payment link",
        )
        result = await specialists_mod.payment_agent_node(_state(), _config())
        assert result.goto == END
        content = result.update["messages"][0].content  # type: ignore[index]
        assert isinstance(content, str)
        assert "payment" in content.lower()


class TestNewMessageSlicing:
    async def test_only_new_messages_returned(
        self, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Sub-agent returns input+new; wrapper must return only the new portion."""
        _install_fake_agent(
            monkeypatch, "_build_order_agent", "got it",
        )
        state = _state()
        input_count = len(state["messages"])
        result = await specialists_mod.order_agent_node(state, _config())

        messages = result.update["messages"]  # type: ignore[index]
        # Fake agent echoes 1 input + 1 new AI message = 2 total.
        # Wrapper slices [input_count:] so only the 1 new message bubbles.
        assert len(messages) == 1
        assert messages[0].content == "got it"
        assert input_count == 1
