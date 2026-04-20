"""Tests for `app.agents.state` — graph state + RouteDecision."""

from __future__ import annotations

import pytest
from langchain_core.messages import HumanMessage
from pydantic import ValidationError

from app.agents.state import PlantivaChatState, RouteDecision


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

    def test_reason_required(self) -> None:
        with pytest.raises(ValidationError):
            RouteDecision.model_validate({"destination": "end"})

    def test_reason_min_length(self) -> None:
        with pytest.raises(ValidationError):
            RouteDecision(destination="end", reason="")
