"""Tests for `app.agents.graph` — assembly, routing, termination.

We stub the supervisor + specialist nodes so we don't need a live LLM
or a real checkpointer. The tests verify the edge topology and that
`Command(goto=...)` routing actually lands on the named specialist.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END
from langgraph.types import Command

from app.agents import graph as graph_mod

if TYPE_CHECKING:
    from langchain_core.runnables import RunnableConfig

    from app.agents.state import PlantivaChatState


def _fake_supervisor_routes_to(destination: str) -> object:
    async def _node(
        state: PlantivaChatState, config: RunnableConfig,
    ) -> Command[str]:
        _ = state, config
        if destination == "end":
            return Command(
                goto=END,
                update={"messages": [AIMessage(content="bye")]},
            )
        return Command(goto=destination)

    return _node


def _fake_specialist(label: str) -> object:
    async def _node(
        state: PlantivaChatState, config: RunnableConfig,
    ) -> Command[str]:
        _ = state, config
        return Command(
            goto=END,
            update={"messages": [AIMessage(content=f"handled by {label}")]},
        )

    return _node


def _state() -> PlantivaChatState:
    return {
        "messages": [HumanMessage(content="hi")],
        "customer_phone": "+911111111111",
        "channel": "whatsapp",
    }


class TestBuildGraph:
    def test_compiles_without_checkpointer(self) -> None:
        compiled = graph_mod.build_graph()
        assert compiled is not None

    def test_compiles_with_checkpointer(self) -> None:
        compiled = graph_mod.build_graph(checkpointer=InMemorySaver())
        assert compiled is not None

    def test_node_set(self) -> None:
        compiled = graph_mod.build_graph()
        node_names = set(compiled.nodes.keys())
        for expected in ("supervisor", "order_agent", "faq_agent", "payment_agent"):
            assert expected in node_names


class TestRouting:
    @pytest.mark.parametrize(
        "destination",
        ["order_agent", "faq_agent", "payment_agent"],
    )
    async def test_routes_supervisor_decision_to_specialist(
        self, monkeypatch: pytest.MonkeyPatch, destination: str,
    ) -> None:
        monkeypatch.setattr(
            graph_mod, "supervisor_node",
            _fake_supervisor_routes_to(destination),
        )
        monkeypatch.setattr(
            graph_mod, "order_agent_node", _fake_specialist("order"),
        )
        monkeypatch.setattr(
            graph_mod, "faq_agent_node", _fake_specialist("faq"),
        )
        monkeypatch.setattr(
            graph_mod, "payment_agent_node", _fake_specialist("payment"),
        )
        compiled = graph_mod.build_graph()

        result = await compiled.ainvoke(
            _state(),
            config={"configurable": {"thread_id": "test"}},
        )
        last = result["messages"][-1]
        expected_label = destination.removesuffix("_agent")
        assert isinstance(last, AIMessage)
        assert f"handled by {expected_label}" in str(last.content)

    async def test_supervisor_end_short_circuits(
        self, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(
            graph_mod, "supervisor_node", _fake_supervisor_routes_to("end"),
        )
        compiled = graph_mod.build_graph()
        result = await compiled.ainvoke(
            _state(),
            config={"configurable": {"thread_id": "test"}},
        )
        last = result["messages"][-1]
        assert isinstance(last, AIMessage)
        assert str(last.content) == "bye"


class TestCheckpointResume:
    async def test_thread_id_persists_history(
        self, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Second invoke on the same thread_id resumes prior messages."""
        monkeypatch.setattr(
            graph_mod, "supervisor_node", _fake_supervisor_routes_to("faq_agent"),
        )
        monkeypatch.setattr(
            graph_mod, "faq_agent_node", _fake_specialist("faq"),
        )
        compiled = graph_mod.build_graph(checkpointer=InMemorySaver())
        cfg: RunnableConfig = {"configurable": {"thread_id": "plantiva-test"}}

        first = await compiled.ainvoke(_state(), config=cfg)
        assert len(first["messages"]) == 2  # human + ai

        second = await compiled.ainvoke(
            {
                "messages": [HumanMessage(content="again")],
                "customer_phone": "+911111111111",
                "channel": "whatsapp",
            },
            config=cfg,
        )
        # Prior turn's 2 messages + new human + new AI = 4
        assert len(second["messages"]) == 4
