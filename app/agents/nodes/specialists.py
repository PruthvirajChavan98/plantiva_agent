"""Specialist node wrappers + `create_agent` factories.

Three specialists — order / faq / payment — each a
`langchain.agents.create_agent` instance with its tool set + prompt.
Factories are memoized per-process (first call builds; subsequent
calls reuse the same compiled graph).

Node wrappers:
1. Pull `settings`, `http_client`, `internal_secret` from the incoming
   `RunnableConfig.configurable` (graph invoker populates these from
   `app.state`).
2. Enrich `configurable` with per-turn `customer_phone` + `channel`
   from state.
3. Invoke the compiled sub-agent.
4. Return `Command(goto=END, update={"messages": new_messages})` —
   new_messages is the sub-agent output MINUS the input history, so
   `add_messages` reducer doesn't double-count.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from langchain.agents import create_agent
from langchain_core.runnables import RunnableConfig
from langchain_litellm import ChatLiteLLM
from langgraph.graph import END
from langgraph.types import Command

from app.agents.prompts import (
    FAQ_AGENT_PROMPT,
    ORDER_AGENT_PROMPT,
    PAYMENT_AGENT_PROMPT,
)
from app.agents.state import PlantivaChatState
from app.agents.tools import (
    add_to_basket,
    cancel_order,
    check_order_cutoff,
    check_payment_status,
    generate_payment_link,
    get_customer_profile,
    get_delivery_info,
    get_order_status,
    get_pending_order,
    get_product_catalog,
    place_order,
    remove_from_basket,
    view_basket,
)

if TYPE_CHECKING:
    from langgraph.graph.state import CompiledStateGraph

_MODEL = "groq/openai/gpt-oss-120b"

_ORDER_AGENT: CompiledStateGraph[Any, Any, Any, Any] | None = None
_FAQ_AGENT: CompiledStateGraph[Any, Any, Any, Any] | None = None
_PAYMENT_AGENT: CompiledStateGraph[Any, Any, Any, Any] | None = None


def _build_llm(settings: Any) -> ChatLiteLLM:
    return ChatLiteLLM(
        model=_MODEL,
        api_key=settings.groq_api_key.get_secret_value(),
        temperature=0.3,  # small variance is fine for customer-facing replies
    )


def _build_order_agent(settings: Any) -> CompiledStateGraph[Any, Any, Any, Any]:
    global _ORDER_AGENT  # noqa: PLW0603
    if _ORDER_AGENT is None:
        _ORDER_AGENT = create_agent(
            model=_build_llm(settings),
            tools=[
                get_customer_profile,
                get_product_catalog,
                get_delivery_info,  # shared with faq_agent
                view_basket,
                add_to_basket,
                remove_from_basket,
                check_order_cutoff,
                place_order,
                get_order_status,
                cancel_order,
            ],
            system_prompt=ORDER_AGENT_PROMPT,
        )
    return _ORDER_AGENT


def _build_faq_agent(settings: Any) -> CompiledStateGraph[Any, Any, Any, Any]:
    global _FAQ_AGENT  # noqa: PLW0603
    if _FAQ_AGENT is None:
        _FAQ_AGENT = create_agent(
            model=_build_llm(settings),
            tools=[
                get_product_catalog,
                get_delivery_info,
                get_order_status,
            ],
            system_prompt=FAQ_AGENT_PROMPT,
        )
    return _FAQ_AGENT


def _build_payment_agent(settings: Any) -> CompiledStateGraph[Any, Any, Any, Any]:
    global _PAYMENT_AGENT  # noqa: PLW0603
    if _PAYMENT_AGENT is None:
        _PAYMENT_AGENT = create_agent(
            model=_build_llm(settings),
            tools=[
                get_pending_order,
                generate_payment_link,
                check_payment_status,
            ],
            system_prompt=PAYMENT_AGENT_PROMPT,
        )
    return _PAYMENT_AGENT


def _enrich_config(
    state: PlantivaChatState, base: RunnableConfig,
) -> RunnableConfig:
    """Copy base config, overlay per-turn `customer_phone` + `channel` from state."""
    configurable: dict[str, Any] = {**(base.get("configurable") or {})}
    configurable["customer_phone"] = state["customer_phone"]
    configurable["channel"] = state["channel"]
    enriched: RunnableConfig = {**base, "configurable": configurable}
    return enriched


async def _invoke_specialist(
    agent: CompiledStateGraph[Any, Any, Any, Any],
    state: PlantivaChatState,
    config: RunnableConfig,
) -> Command[str]:
    enriched = _enrich_config(state, config)
    result = await agent.ainvoke({"messages": state["messages"]}, enriched)
    # `add_messages` reducer appends; trim the input-history overlap so
    # only the sub-agent's new messages flow upward.
    input_count = len(state["messages"])
    new_messages = result["messages"][input_count:]
    return Command(goto=END, update={"messages": new_messages})


async def order_agent_node(
    state: PlantivaChatState, config: RunnableConfig,
) -> Command[str]:
    configurable = config.get("configurable") or {}
    agent = _build_order_agent(configurable["settings"])
    return await _invoke_specialist(agent, state, config)


async def faq_agent_node(
    state: PlantivaChatState, config: RunnableConfig,
) -> Command[str]:
    configurable = config.get("configurable") or {}
    agent = _build_faq_agent(configurable["settings"])
    return await _invoke_specialist(agent, state, config)


async def payment_agent_node(
    state: PlantivaChatState, config: RunnableConfig,
) -> Command[str]:
    configurable = config.get("configurable") or {}
    agent = _build_payment_agent(configurable["settings"])
    return await _invoke_specialist(agent, state, config)


def _reset_memoized_agents_for_tests() -> None:
    """Test hook: drop memoized agents so each test builds fresh ones."""
    global _ORDER_AGENT, _FAQ_AGENT, _PAYMENT_AGENT  # noqa: PLW0603
    _ORDER_AGENT = None
    _FAQ_AGENT = None
    _PAYMENT_AGENT = None


# unused import silencer — `cast` kept for future narrowing.
_ = cast
