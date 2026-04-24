"""Tests for `app.agents.state` — graph state + RouteDecision + trimmer."""

from __future__ import annotations

import pytest
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage
from pydantic import ValidationError

from app.agents.state import (
    MAX_HISTORY_MESSAGES,
    PlantivaChatState,
    RouteDecision,
    trim_history_for_llm,
)


class TestPlantivaChatState:
    def test_accepts_minimum_fields(self) -> None:
        state: PlantivaChatState = {
            "messages": [HumanMessage(content="hi")],
            "customer_phone": "+911234567890",
            "channel": "whatsapp",
        }
        assert state["customer_phone"] == "+911234567890"
        assert state["channel"] == "whatsapp"
        assert len(state["messages"]) == 1


class TestRouteDecision:
    @pytest.mark.parametrize(
        "dest", ["order_agent", "faq_agent", "payment_agent", "end"],
    )
    def test_valid_destinations(self, dest: str) -> None:
        d = RouteDecision(destination=dest, reason="test rationale")
        assert d.destination == dest

    def test_invalid_destination_rejected(self) -> None:
        with pytest.raises(ValidationError):
            RouteDecision.model_validate({"destination": "unknown", "reason": "x"})

    def test_reason_optional_for_provider_quirks(self) -> None:
        """`reason` defaults to '' so a model that emits only `destination`
        (observed on DeepInfra's gpt-oss-120b) routes correctly instead
        of triggering OutputParserException → generic-error fallback.
        """
        d = RouteDecision.model_validate({"destination": "end"})
        assert d.destination == "end"
        assert d.reason == ""

    def test_explicit_empty_reason_accepted(self) -> None:
        d = RouteDecision(destination="end", reason="")
        assert d.reason == ""


class TestTrimHistoryForLLM:
    """The trimmer caps LLM-visible history so prompts fit under the 8K
    Groq free-tier TPM cap. Full state history is still persisted by
    the checkpointer — only the LLM view shrinks.
    """

    def test_short_history_unchanged(self) -> None:
        msgs = [HumanMessage(content="hi"), AIMessage(content="hello")]
        assert trim_history_for_llm(msgs) == msgs

    def test_long_history_capped_to_last_n(self) -> None:
        msgs = [
            HumanMessage(content=f"turn {i}") if i % 2 == 0
            else AIMessage(content=f"reply {i}")
            for i in range(MAX_HISTORY_MESSAGES * 3)
        ]
        trimmed = trim_history_for_llm(msgs)
        assert len(trimmed) <= MAX_HISTORY_MESSAGES
        # "strategy=last" keeps the most recent turns — the last
        # message in the full history must survive trimming.
        assert trimmed[-1].content == msgs[-1].content

    def test_preserves_tool_call_pairing(self) -> None:
        """A ToolMessage is meaningless without its parent AIMessage.

        The trimmer must never return a dangling ToolMessage — that
        would cause the LLM to reject the prompt with a 400 on a
        missing tool_call_id reference.
        """
        ai_with_tool = AIMessage(
            content="",
            tool_calls=[{"id": "call_1", "name": "get_delivery_info", "args": {}}],
        )
        tool_result = ToolMessage(content="pune slots", tool_call_id="call_1")
        # Build a long history so trimming kicks in, ending with the
        # AI/Tool pair we want to preserve.
        padding = [
            HumanMessage(content=f"q{i}") if i % 2 == 0
            else AIMessage(content=f"a{i}")
            for i in range(MAX_HISTORY_MESSAGES * 2)
        ]
        msgs = [
            *padding,
            HumanMessage(content="tell me about slots"),
            ai_with_tool,
            tool_result,
        ]
        trimmed = trim_history_for_llm(msgs)
        # The final ToolMessage should never appear orphaned (without
        # its parent AIMessage) in the trimmed window.
        for i, m in enumerate(trimmed):
            if isinstance(m, ToolMessage):
                assert i > 0
                prev = trimmed[i - 1]
                assert isinstance(prev, AIMessage)

    def test_tool_heavy_turn_preserves_prior_human_context(self) -> None:
        """Regression guard for 2026-04-23 19:44 IST incident.

        Customer built a basket via one user turn that spawned 20+
        AI/ToolMessage pairs, then sent "proceed". With
        MAX_HISTORY_MESSAGES=12 and `start_on="human"` the trimmer
        collapsed to just [HumanMessage("proceed")] — the order_agent
        lost basket context and fell back to the greeting script. Ensure
        a multi-item basket turn leaves the preceding HumanMessage in
        the trimmed window.
        """
        # Simulate: lettuce + cucumber basket-build turn → ~23 tool-heavy
        # messages between the original intent and the current turn.
        basket_intent = HumanMessage(content="i need 1 lettuce and 1/2 kg cucumber")
        tool_chatter: list[AnyMessage] = []
        for i in range(11):  # 11 AI/Tool pairs = 22 messages
            tool_chatter.append(AIMessage(
                content="",
                tool_calls=[{"id": f"c{i}", "name": "add_to_basket", "args": {}}],
            ))
            tool_chatter.append(ToolMessage(content="ok", tool_call_id=f"c{i}"))
        basket_reply = AIMessage(content="Your basket now has: Lettuce + Cucumber. Total ₹85.")
        current_turn = HumanMessage(content="proceed")

        msgs: list[AnyMessage] = [
            HumanMessage(content="hi"),
            AIMessage(content="Welcome to Plantiva."),
            basket_intent,
            *tool_chatter,
            basket_reply,
            current_turn,
        ]
        trimmed = trim_history_for_llm(msgs)

        # The basket-intent HumanMessage MUST appear in the trimmed
        # window so the LLM can interpret "proceed" in its context.
        intent_contents = [
            str(m.content) for m in trimmed if isinstance(m, HumanMessage)
        ]
        assert any("1 lettuce" in c for c in intent_contents), (
            f"trimmed window lost the basket-intent Human turn; "
            f"human contents were: {intent_contents}"
        )
        # And the current "proceed" turn must be the last one.
        assert isinstance(trimmed[-1], HumanMessage)
        assert "proceed" in str(trimmed[-1].content)
