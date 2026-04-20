"""Graph state + routing schema for the Plantiva conversation engine.

Spec: `hey_plantiva.md` Phase 2 Deliverable 1 + design doc §3.
"""

from __future__ import annotations

from typing import Annotated, Literal, NotRequired, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages
from pydantic import BaseModel, Field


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
    """

    destination: Literal["order_agent", "faq_agent", "payment_agent", "end"] = Field(
        description="Which specialist should handle this user turn, or 'end' for farewell.",
    )
    reason: str = Field(
        description="One-sentence rationale for the destination choice.",
        min_length=1,
    )
