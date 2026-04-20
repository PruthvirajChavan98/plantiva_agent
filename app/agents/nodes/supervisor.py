"""Supervisor node — classifies one user turn into a destination.

Uses `ChatLiteLLM.with_structured_output(RouteDecision)` — Phase 2
capability spike validated the primary path (`method='json_schema'`)
works cleanly against `groq/openai/gpt-oss-120b`.

The supervisor emits NO user-facing text (spec line 131-133). It only
routes. The farewell message for `destination="end"` is a short canned
string; specialists own customer-facing language.
"""

from __future__ import annotations

from typing import cast

import structlog
from langchain_core.messages import AIMessage, AnyMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langchain_litellm import ChatLiteLLM
from langgraph.graph import END
from langgraph.types import Command

from app.agents.prompts import SUPERVISOR_PROMPT
from app.agents.state import PlantivaChatState, RouteDecision

_logger = structlog.get_logger(__name__)

_MODEL = "groq/openai/gpt-oss-120b"
_FAREWELL_TEXT = "Thanks for chatting — see you soon. 🌱"


def _build_router(settings: object) -> object:
    """Build the structured-output runnable for one turn.

    Accepts ``settings: object`` to avoid a module-level import from
    `app.core.config` that would force every importer of this module to
    have env vars populated. The caller (``supervisor_node``) passes
    ``config["configurable"]["settings"]`` or unwraps it from app.state.
    """
    # Narrow the type locally — settings is the `Settings` instance
    # attached to app.state by the lifespan.
    api_key = settings.groq_api_key.get_secret_value()  # type: ignore[attr-defined]
    llm = ChatLiteLLM(
        model=_MODEL,
        api_key=api_key,
        temperature=0.0,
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
        *state["messages"],
    ]
    decision = cast(
        RouteDecision,
        await router.ainvoke(history, config),  # type: ignore[attr-defined]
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
