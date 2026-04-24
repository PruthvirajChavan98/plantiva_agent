"""Supervisor node — classifies one user turn into a destination.

Uses `ChatLiteLLM.with_structured_output(RouteDecision)` — Phase 2
capability spike validated the primary path (`method='json_schema'`)
against `openai/gpt-oss-120b`. LLM host moved from Groq → DeepInfra on
2026-04-23 after Groq free-tier TPM accounting was confirmed to reserve
the full reasoning budget (~54k tokens) regardless of `reasoning_effort`.

The supervisor emits NO user-facing text (spec line 131-133). It only
routes. The farewell message for `destination="end"` is a short canned
string; specialists own customer-facing language.
"""

from __future__ import annotations

from typing import cast

import structlog
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import AIMessage, AnyMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langchain_litellm import ChatLiteLLM
from langgraph.graph import END
from langgraph.types import Command

from app.agents import _litellm_compat  # noqa: F401 — import-time monkeypatch
from app.agents.prompts import SUPERVISOR_PROMPT
from app.agents.state import (
    PlantivaChatState,
    RouteDecision,
    trim_history_for_llm,
)
from app.observability import token_counter

_logger = structlog.get_logger(__name__)

_MODEL = "deepinfra/openai/gpt-oss-120b"
_FAREWELL_TEXT = "Thanks for chatting — see you soon. 🌱"
_VALID_DESTINATIONS = frozenset({"order_agent", "faq_agent", "payment_agent", "end"})


def _salvage_bare_destination(exc: OutputParserException) -> RouteDecision | None:
    """Recover a route when the model emits a bare destination string.

    `gpt-oss-120b` on DeepInfra is inconsistent about the `json_schema`
    contract — it occasionally returns the raw string ``order_agent``
    instead of ``{"destination":"order_agent","reason":...}`` (observed
    2026-04-23 22:16 IST, `webhook.whatsapp.graph_error` trace). When that
    happens we accept the bare string as long as it names one of the four
    valid destinations; any other output re-raises so the webhook's
    generic-error fallback still fires on truly malformed output.

    This is the narrow fix. The durable fix is switching the router to
    provider-level tool/function calling — separate plan.
    """
    raw = getattr(exc, "llm_output", None)
    if not isinstance(raw, str):
        return None
    candidate = raw.strip().strip('"').strip("'").strip()
    if candidate in _VALID_DESTINATIONS:
        return RouteDecision.model_validate(
            {"destination": candidate, "reason": ""},
        )
    return None


def _build_router(settings: object) -> object:
    """Build the structured-output runnable for one turn.

    Accepts ``settings: object`` to avoid a module-level import from
    `app.core.config` that would force every importer of this module to
    have env vars populated. The caller (``supervisor_node``) passes
    ``config["configurable"]["settings"]`` or unwraps it from app.state.
    """
    # Narrow the type locally — settings is the `Settings` instance
    # attached to app.state by the lifespan.
    api_key = settings.deepinfra_api_key.get_secret_value()  # type: ignore[attr-defined]
    llm = ChatLiteLLM(
        model=_MODEL,
        api_key=api_key,
        temperature=0.0,
        # Cap both output budgets Groq charges to its TPM bucket; see
        # specialists.py `_build_llm` for the full rationale. The
        # supervisor only emits a tiny `RouteDecision` JSON so we can
        # go tighter on the caps.
        max_tokens=256,
        streaming=False,
        # Resilience — absorb transient Groq 429s/timeouts below the
        # LangGraph layer so retries don't duplicate the user's message
        # into the Redis checkpointer. See app/core/config.py for the
        # rationale on the chosen defaults.
        request_timeout=settings.llm_request_timeout_seconds,  # type: ignore[attr-defined]
        max_retries=settings.llm_max_retries,  # type: ignore[attr-defined]
        model_kwargs={
            "max_completion_tokens": 256,
            "reasoning_effort": "medium",
            # LiteLLM's DeepInfra adapter does not whitelist
            # `reasoning_effort` — it's a valid OpenAI-compat param for
            # gpt-oss-120b at the wire level, but LiteLLM would otherwise
            # reject it client-side. `allowed_openai_params` tells LiteLLM
            # to pass it through untouched.
            "allowed_openai_params": ["reasoning_effort"],
        },
    )
    return llm.with_structured_output(RouteDecision)


async def supervisor_node(
    state: PlantivaChatState,
    config: RunnableConfig,
) -> Command[str]:
    """Route one user turn to a specialist, or terminate with a farewell."""
    configurable = config.get("configurable") or {}
    settings = configurable["settings"]
    router = _build_router(settings)

    history: list[AnyMessage] = [
        SystemMessage(content=SUPERVISOR_PROMPT),
        *trim_history_for_llm(state["messages"]),
    ]
    # Observability — measure the router's pre-request footprint. No tools
    # are attached at this layer, so the count is system + history only.
    _logger.info(
        "supervisor.invocation.tokens",
        system_tokens=token_counter.count_text(SUPERVISOR_PROMPT),
        total_tokens=token_counter.count_messages(history),
        message_count=len(history),
        phone=state.get("customer_phone"),
    )
    try:
        decision = cast(
            RouteDecision,
            await router.ainvoke(history, config),  # type: ignore[attr-defined]
        )
    except OutputParserException as exc:
        salvaged = _salvage_bare_destination(exc)
        if salvaged is None:
            raise
        decision = salvaged
        _logger.warning(
            "supervisor.parse.salvaged_bare_destination",
            destination=decision.destination,
            raw_llm_output=(getattr(exc, "llm_output", "") or "")[:200],
            phone=state.get("customer_phone"),
        )

    _logger.info(
        "supervisor.route",
        destination=decision.destination,
        reason=decision.reason,
        phone=state.get("customer_phone"),
    )

    if decision.destination == "end":
        return Command(
            goto=END,
            update={"messages": [AIMessage(content=_FAREWELL_TEXT)]},
        )
    return Command(goto=decision.destination)
