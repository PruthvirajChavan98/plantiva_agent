"""Plantiva conversation graph — supervisor + 3 specialists + END edges.

One user turn runs: supervisor → (order|faq|payment) → END. Next turn
restarts at supervisor with history resumed from the checkpointer.
`thread_id` = phone number (WhatsApp) or session UUID (web).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from langgraph.graph import END, START, StateGraph

from app.agents.nodes.specialists import (
    faq_agent_node,
    order_agent_node,
    payment_agent_node,
)
from app.agents.nodes.supervisor import supervisor_node
from app.agents.state import PlantivaChatState

if TYPE_CHECKING:
    from langgraph.checkpoint.base import BaseCheckpointSaver
    from langgraph.graph.state import CompiledStateGraph


def build_graph(
    checkpointer: BaseCheckpointSaver[Any] | None = None,
) -> CompiledStateGraph[Any, Any, Any, Any]:
    """Compile the Plantiva chat graph.

    `checkpointer` is optional so tests can compile the graph without a
    Redis dependency. Production passes the `AsyncRedisSaver` attached to
    `app.state.checkpointer` by the FastAPI lifespan.
    """
    graph: StateGraph[PlantivaChatState, Any, Any, Any] = StateGraph(PlantivaChatState)

    graph.add_node("supervisor", supervisor_node)
    graph.add_node("order_agent", order_agent_node)
    graph.add_node("faq_agent", faq_agent_node)
    graph.add_node("payment_agent", payment_agent_node)

    graph.add_edge(START, "supervisor")
    # supervisor returns Command(goto=...) — no static edge needed.
    graph.add_edge("order_agent", END)
    graph.add_edge("faq_agent", END)
    graph.add_edge("payment_agent", END)

    return graph.compile(checkpointer=checkpointer)
