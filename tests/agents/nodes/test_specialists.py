"""Tests for `app.agents.nodes.specialists` — wrappers + factories.

Factories are mocked: we don't spin up real `create_agent` instances or
hit DeepInfra. Each test patches the relevant `_build_*_agent` to return
a fake runnable that echoes a canned response.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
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
        self.deepinfra_api_key = _FakeSecret("fake")
        self.llm_request_timeout_seconds = 20.0
        self.llm_max_retries = 3


def _state(
    *, channel: Literal["whatsapp", "web"] = "whatsapp",
) -> PlantivaChatState:
    return {
        "messages": [HumanMessage(content="Hi, I want 2 spinach")],
        "customer_phone": "+911234567890",
        "channel": channel,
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
        result = await specialists_mod.order_agent_node(state, _config())

        messages = result.update["messages"]  # type: ignore[index]
        # WhatsApp channel prepends the format-hint SystemMessage, so the
        # fake agent receives 2 input messages (hint + human) and echoes
        # back 3 (hint + human + new AI). Wrapper slices off the input
        # overlap → 1 new AI message bubbles up. The hint never reaches
        # the customer.
        assert len(messages) == 1
        assert messages[0].content == "got it"


class TestChannelFormatHint:
    """The WhatsApp format hint must be prepended on whatsapp turns and
    omitted on web turns. Regression guard for the 2026-04-23 19:27 IST
    incident where a real customer received a markdown-pipe table.
    """

    @pytest.mark.parametrize(
        ("factory_name", "node"),
        [
            ("_build_order_agent", specialists_mod.order_agent_node),
            ("_build_faq_agent", specialists_mod.faq_agent_node),
            ("_build_payment_agent", specialists_mod.payment_agent_node),
        ],
    )
    async def test_whatsapp_channel_prepends_format_hint(
        self,
        monkeypatch: pytest.MonkeyPatch,
        factory_name: str,
        node: Any,
    ) -> None:
        fake = _install_fake_agent(monkeypatch, factory_name, "ok")
        await node(_state(channel="whatsapp"), _config())

        sent_messages = fake.ainvoke.call_args.args[0]["messages"]
        assert isinstance(sent_messages[0], SystemMessage)
        assert "whatsapp" in str(sent_messages[0].content).lower()

    @pytest.mark.parametrize(
        ("factory_name", "node"),
        [
            ("_build_order_agent", specialists_mod.order_agent_node),
            ("_build_faq_agent", specialists_mod.faq_agent_node),
            ("_build_payment_agent", specialists_mod.payment_agent_node),
        ],
    )
    async def test_web_channel_omits_format_hint(
        self,
        monkeypatch: pytest.MonkeyPatch,
        factory_name: str,
        node: Any,
    ) -> None:
        fake = _install_fake_agent(monkeypatch, factory_name, "ok")
        await node(_state(channel="web"), _config())

        sent_messages = fake.ainvoke.call_args.args[0]["messages"]
        assert all(not isinstance(m, SystemMessage) for m in sent_messages)
