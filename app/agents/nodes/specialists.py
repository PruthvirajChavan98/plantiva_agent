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

import structlog
from langchain.agents import create_agent
from langchain_core.messages import SystemMessage
from langchain_core.runnables import RunnableConfig
from langchain_litellm import ChatLiteLLM
from langgraph.graph import END
from langgraph.types import Command

from app.agents import _litellm_compat  # noqa: F401 — import-time monkeypatch
from app.agents.prompts import (
    FAQ_AGENT_PROMPT,
    ORDER_AGENT_PROMPT,
    PAYMENT_AGENT_PROMPT,
)
from app.agents.state import PlantivaChatState, trim_history_for_llm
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
from app.observability import token_counter

if TYPE_CHECKING:
    from langgraph.graph.state import CompiledStateGraph

_logger = structlog.get_logger(__name__)

_MODEL = "deepinfra/openai/gpt-oss-120b"

# Per-channel output formatting hint, prepended to the specialist's input
# messages on WhatsApp turns only. WhatsApp doesn't render markdown tables,
# headers (#), or [text](url) link syntax — a real customer once received a
# pipe-delimited table that displayed as raw `|---|---|---|` characters
# (2026-04-23 19:27 IST). The web widget is unconstrained for now; if its
# UX surfaces a need, add a corresponding `_WEB_FORMAT_HINT` here.
_WHATSAPP_FORMAT_HINT = (
    "Format your reply for WhatsApp. WhatsApp does not render markdown "
    "tables, headers (#), or [text](url) link syntax. Use *bold* for "
    "emphasis, simple bullet lines starting with '- ' or '• ', plain "
    "URLs, and keep replies short."
)

_ORDER_AGENT: CompiledStateGraph[Any, Any, Any, Any] | None = None
_FAQ_AGENT: CompiledStateGraph[Any, Any, Any, Any] | None = None
_PAYMENT_AGENT: CompiledStateGraph[Any, Any, Any, Any] | None = None


def _build_llm(settings: Any) -> ChatLiteLLM:
    return ChatLiteLLM(
        model=_MODEL,
        api_key=settings.deepinfra_api_key.get_secret_value(),
        temperature=0.3,  # small variance is fine for customer-facing replies
        # Cap BOTH output budgets that Groq charges to the per-minute
        # TPM bucket:
        # - max_tokens (OpenAI-style, what LiteLLM translates from)
        # - max_completion_tokens (Groq-native field that the
        #   gpt-oss-120b endpoint actually consumes for bucket accounting)
        # Without either, Groq reserves the full 32K reasoning/output
        # budget for gpt-oss-120b, which alone busts the 8K TPM cap on
        # free tier ("Requested 45xxx").
        # reasoning_effort="medium" balances chain-of-thought depth
        # against the reserved reasoning-token budget. Raised from "low"
        # on 2026-04-23 after the DeepInfra swap — the larger TPM
        # headroom on DeepInfra's endpoint makes the extra reasoning
        # affordable, and tool-call accuracy improves meaningfully
        # between low→medium on the gpt-oss-120b family.
        max_tokens=1024,
        streaming=False,
        # Resilience — see supervisor.py + app/core/config.py for
        # rationale. Retry inside LiteLLM, not around invoke_graph, so
        # LangGraph's Redis checkpointer doesn't record duplicate
        # HumanMessage turns on retry. Memoized agents inherit one
        # retry policy per process (see `_build_*_agent` factories).
        request_timeout=settings.llm_request_timeout_seconds,
        max_retries=settings.llm_max_retries,
        model_kwargs={
            "max_completion_tokens": 1024,
            "reasoning_effort": "medium",
            # LiteLLM's DeepInfra adapter does not whitelist
            # `reasoning_effort` — it's a valid OpenAI-compat param for
            # gpt-oss-120b at the wire level, but LiteLLM would otherwise
            # reject it client-side. `allowed_openai_params` tells LiteLLM
            # to pass it through untouched.
            "allowed_openai_params": ["reasoning_effort"],
        },
    )


def _log_baseline_tokens(
    *, agent_name: str, system_prompt: str, tools: list[Any],
) -> None:
    """Emit per-agent baseline token count once, when the factory first builds.

    Phase 1 of the token-budget plan — ops reads this to see the per-agent
    floor (system + tool schemas, history excluded) against Groq's 8k TPM
    bucket. A single log line per process is enough; budgets don't drift.
    """
    system_tokens = token_counter.count_text(system_prompt)
    tool_tokens = token_counter.count_tools(tools)
    _logger.info(
        "agent.build.tokens",
        agent=agent_name,
        system_tokens=system_tokens,
        tool_tokens=tool_tokens,
        baseline_tokens=system_tokens + tool_tokens,
        tool_count=len(tools),
    )


def _build_order_agent(settings: Any) -> CompiledStateGraph[Any, Any, Any, Any]:
    global _ORDER_AGENT  # noqa: PLW0603
    if _ORDER_AGENT is None:
        tools: list[Any] = [
            get_customer_profile,
            get_product_catalog,
            get_delivery_info,  # shared with faq_agent
            view_basket,
            add_to_basket,
            remove_from_basket,
            check_order_cutoff,
            place_order,
            # `generate_payment_link` lives in order_agent's toolset (not
            # just payment_agent) so the happy-path "yes place it" turn
            # can place + link + reply in a single ReAct loop — customer
            # gets the Razorpay URL in the same message that confirms
            # the order, no second round-trip. See
            # app/agents/prompts/order_agent.yaml placement-behavior rules.
            generate_payment_link,
            get_order_status,
            cancel_order,
        ]
        _log_baseline_tokens(
            agent_name="order", system_prompt=ORDER_AGENT_PROMPT, tools=tools,
        )
        _ORDER_AGENT = create_agent(
            model=_build_llm(settings),
            tools=tools,
            system_prompt=ORDER_AGENT_PROMPT,
        )
    return _ORDER_AGENT


def _build_faq_agent(settings: Any) -> CompiledStateGraph[Any, Any, Any, Any]:
    global _FAQ_AGENT  # noqa: PLW0603
    if _FAQ_AGENT is None:
        tools: list[Any] = [
            get_product_catalog,
            get_delivery_info,
            get_order_status,
        ]
        _log_baseline_tokens(
            agent_name="faq", system_prompt=FAQ_AGENT_PROMPT, tools=tools,
        )
        _FAQ_AGENT = create_agent(
            model=_build_llm(settings),
            tools=tools,
            system_prompt=FAQ_AGENT_PROMPT,
        )
    return _FAQ_AGENT


def _build_payment_agent(settings: Any) -> CompiledStateGraph[Any, Any, Any, Any]:
    global _PAYMENT_AGENT  # noqa: PLW0603
    if _PAYMENT_AGENT is None:
        tools: list[Any] = [
            get_pending_order,
            generate_payment_link,
            check_payment_status,
        ]
        _log_baseline_tokens(
            agent_name="payment", system_prompt=PAYMENT_AGENT_PROMPT, tools=tools,
        )
        _PAYMENT_AGENT = create_agent(
            model=_build_llm(settings),
            tools=tools,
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
    *,
    agent_name: str,
) -> Command[str]:
    enriched = _enrich_config(state, config)
    # Cap the history sent to the LLM at MAX_HISTORY_MESSAGES so the
    # prompt (tool schemas + system + history) stays under Groq's
    # free-tier 8K TPM cap. Full state history is still persisted in
    # the Redis checkpointer for audit; only the LLM view is trimmed.
    trimmed = trim_history_for_llm(state["messages"])
    # Channel-aware output formatting. WhatsApp gets a per-turn hint
    # prepended so the model emits *bold* + bullet lines instead of
    # markdown tables (which WhatsApp renders as raw `|---|---|---|`
    # text). Web channel keeps the model's default markdown — Phase 7's
    # widget UI can render whatever the model emits.
    if state["channel"] == "whatsapp":
        input_messages: list[Any] = [
            SystemMessage(content=_WHATSAPP_FORMAT_HINT),
            *trimmed,
        ]
    else:
        input_messages = list(trimmed)
    # Observability — per-turn history contribution. Baseline (system +
    # tools) is logged once at build time; add this to reconstruct the
    # pre-request total. See app/observability/token_counter.py for the
    # provider-counter delta caveat.
    _logger.info(
        "agent.invocation.tokens",
        agent=agent_name,
        history_tokens=token_counter.count_messages(trimmed),
        history_count=len(trimmed),
        phone=state.get("customer_phone"),
    )
    result = await agent.ainvoke({"messages": input_messages}, enriched)
    # `add_messages` reducer appends; trim the input overlap so only the
    # sub-agent's new messages flow upward. Overlap is the input count —
    # includes the WhatsApp hint when present, so the customer never sees
    # the formatting directive in their message history.
    input_count = len(input_messages)
    new_messages = result["messages"][input_count:]
    return Command(goto=END, update={"messages": new_messages})


async def order_agent_node(
    state: PlantivaChatState, config: RunnableConfig,
) -> Command[str]:
    configurable = config.get("configurable") or {}
    agent = _build_order_agent(configurable["settings"])
    return await _invoke_specialist(agent, state, config, agent_name="order")


async def faq_agent_node(
    state: PlantivaChatState, config: RunnableConfig,
) -> Command[str]:
    configurable = config.get("configurable") or {}
    agent = _build_faq_agent(configurable["settings"])
    return await _invoke_specialist(agent, state, config, agent_name="faq")


async def payment_agent_node(
    state: PlantivaChatState, config: RunnableConfig,
) -> Command[str]:
    configurable = config.get("configurable") or {}
    agent = _build_payment_agent(configurable["settings"])
    return await _invoke_specialist(agent, state, config, agent_name="payment")


def _reset_memoized_agents_for_tests() -> None:
    """Test hook: drop memoized agents so each test builds fresh ones."""
    global _ORDER_AGENT, _FAQ_AGENT, _PAYMENT_AGENT  # noqa: PLW0603
    _ORDER_AGENT = None
    _FAQ_AGENT = None
    _PAYMENT_AGENT = None


# unused import silencer — `cast` kept for future narrowing.
_ = cast
