"""Tests for `app.agents.prompts` — YAML + Jinja loader + voice compliance."""

from __future__ import annotations

import pytest

from app.agents import prompts


class TestLoader:
    @pytest.mark.parametrize(
        "name", ["supervisor", "order_agent", "faq_agent", "payment_agent"],
    )
    def test_get_returns_rendered_string(self, name: str) -> None:
        result = prompts.get(name)
        assert isinstance(result, str)
        assert len(result) >= 50, f"{name} rendered too short: {len(result)} chars"

    def test_get_unknown_raises_file_not_found(self) -> None:
        with pytest.raises(FileNotFoundError):
            prompts.get("nonexistent_prompt_name")

    @pytest.mark.parametrize(
        "name", ["supervisor", "order_agent", "faq_agent", "payment_agent"],
    )
    def test_metadata_has_required_keys(self, name: str) -> None:
        md = prompts.metadata(name)
        assert md["name"] == name
        assert "version" in md
        assert "description" in md
        assert "template" not in md  # excluded from metadata view

    def test_jinja_include_resolves(self) -> None:
        """Specialists that `{% include %}` `_partials/voice_base.j2` should see that text."""
        for name in ("order_agent", "faq_agent", "payment_agent"):
            rendered = prompts.get(name)
            assert "Warm and concise" in rendered, f"{name} missing voice include"
            assert "Match the customer's language" in rendered, f"{name} missing language guidance"


@pytest.mark.parametrize(
    "name",
    ["SUPERVISOR_PROMPT", "ORDER_AGENT_PROMPT", "FAQ_AGENT_PROMPT", "PAYMENT_AGENT_PROMPT"],
)
class TestPromptBasics:
    def test_exists_and_non_empty(self, name: str) -> None:
        value = getattr(prompts, name)
        assert isinstance(value, str)
        assert len(value) >= 50, f"{name} is too short to be a real prompt"

    def test_no_placeholder_text(self, name: str) -> None:
        value: str = getattr(prompts, name)
        for forbidden in ("TODO", "TBD", "FIXME", "[placeholder]"):
            assert forbidden not in value, f"{name} contains placeholder: {forbidden}"

    def test_no_double_exclamations(self, name: str) -> None:
        # Voice rule: no "!!" (marketing fluff).
        assert "!!" not in getattr(prompts, name), f"{name} violates voice rule: no '!!'"


class TestSupervisorPrompt:
    def test_mentions_all_four_destinations(self) -> None:
        for dest in ("order_agent", "faq_agent", "payment_agent", "end"):
            assert dest in prompts.SUPERVISOR_PROMPT, f"Missing destination: {dest}"

    def test_instructs_classification_only(self) -> None:
        lower = prompts.SUPERVISOR_PROMPT.lower()
        assert "classify" in lower or "route" in lower or "destination" in lower


class TestSpecialistPrompts:
    @pytest.mark.parametrize(
        "name", ["ORDER_AGENT_PROMPT", "FAQ_AGENT_PROMPT", "PAYMENT_AGENT_PROMPT"],
    )
    def test_inr_mentioned(self, name: str) -> None:
        value: str = getattr(prompts, name)
        assert "₹" in value or "INR" in value.upper(), f"{name} missing INR/₹ guidance"

    @pytest.mark.parametrize(
        "name", ["ORDER_AGENT_PROMPT", "FAQ_AGENT_PROMPT", "PAYMENT_AGENT_PROMPT"],
    )
    def test_language_match_guidance(self, name: str) -> None:
        value: str = getattr(prompts, name).lower()
        assert "language" in value or "hindi" in value or "marathi" in value, (
            f"{name} missing language-match guidance"
        )
