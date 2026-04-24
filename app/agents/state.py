"""Graph state + routing schema for the Plantiva conversation engine.

Spec: `hey_plantiva.md` Phase 2 Deliverable 1 + design doc §3.
"""

from __future__ import annotations

from typing import Annotated, Literal, NotRequired, TypedDict, cast

from langchain_core.messages import AnyMessage, trim_messages
from langgraph.graph.message import add_messages
from pydantic import BaseModel, Field

# Conversation history cap applied at every LLM boundary. Chosen so
# `N × ~1 KB-per-message ≤ 8 KB`, fitting inside Groq free-tier's
# 8 000 TPM-per-request cap with room for the tool schemas and system
# prompt. Trimming uses `strategy="last"` so we always keep the most
# recent turns — older context is lost at the LLM layer but still
# persisted in the checkpointer for audit/debug.
MAX_HISTORY_MESSAGES: int = 40
# Originally 12 — chosen against Groq free-tier's 8k TPM cap. Raised to 40
# on 2026-04-23 after a production incident: customer built a basket (2
# items → 20+ tool_call/ToolMessage pairs in history), then said
# "proceed". With MAX=12 and `start_on="human"`, the last-12-message
# window held no HumanMessage prefix, so `trim_messages` sliced down to
# just `[HumanMessage("proceed")]`. The order_agent saw no basket
# context and fell back to the greeting script. 40 comfortably absorbs
# a multi-item basket turn; DeepInfra's TPM is no longer the constraint
# it was on Groq.


def trim_history_for_llm(messages: list[AnyMessage]) -> list[AnyMessage]:
    """Return the last N messages, preserving tool-call / tool-result pairs.

    `trim_messages` from `langchain_core` is idempotent and aware of
    AIMessage→ToolMessage ordering, so it will never return a
    ToolMessage whose parent AIMessage was dropped — that would cause
    the LLM to 400 on a dangling tool reference.

    ``include_system=False``: the supervisor + each specialist inject
    their own ``SystemMessage`` before invoking the LLM, so history
    itself should not carry one.
    """
    if len(messages) <= MAX_HISTORY_MESSAGES:
        return messages
    trimmed = trim_messages(
        messages,
        max_tokens=MAX_HISTORY_MESSAGES,
        strategy="last",
        token_counter=len,
        start_on="human",
        end_on=("human", "tool", "ai"),
        include_system=False,
        allow_partial=False,
    )
    return cast(list[AnyMessage], trimmed)


class PlantivaChatState(TypedDict):
    """Minimal state the graph carries between turns.

    Order/basket/CRM data lives in Postgres — DO NOT add business fields here.
    """

    messages: Annotated[list[AnyMessage], add_messages]
    customer_phone: str
    channel: Literal["whatsapp", "web"]
    customer_name: NotRequired[str | None]


class RouteDecision(BaseModel):
    """Supervisor's classification output.

    Structured-output target for `ChatLiteLLM.with_structured_output`.
    `reason` is NOT user-facing — it is logged for eval debugging only.
    Marked optional so a model that emits only `destination` (e.g.,
    DeepInfra's gpt-oss-120b sometimes does, observed 2026-04-23 19:22 IST)
    routes correctly instead of raising `OutputParserException` and
    surfacing the generic-error fallback to the customer.
    """

    destination: Literal["order_agent", "faq_agent", "payment_agent", "end"] = Field(
        description="Which specialist should handle this user turn, or 'end' for farewell.",
    )
    reason: str = Field(
        default="",
        description="One-sentence rationale for the destination choice.",
    )
