"""LLM-layer resilience — bounded retry + request timeout on `ChatLiteLLM`.

Added 2026-04-22 after a production incident where a single transient
Groq 429 on a "what vegetables?" turn surfaced as the customer-visible
"One moment please..." fallback copy (see `docs/residual_risks.md`,
Groq free-tier TPM cap entry).

These tests pin two invariants:

1. **Wiring**: both the supervisor router and the specialist LLM factory
   construct `ChatLiteLLM` with `request_timeout` and `max_retries` from
   `Settings`. Regression here = silently falling back to the
   single-attempt default (`max_retries=1`) which caused the incident.

2. **Runtime retry**: transient `RateLimitError` / `Timeout` from Groq is
   absorbed below the LangGraph layer. Retries exhaust only when the
   upstream is sustained-unavailable, at which point the existing
   `classify_error_reply` path sends the canned fallback copy — contract
   preserved by `tests/api/test_webhooks_whatsapp.py::TestGraphErrors`.

Production backoff is `wait_exponential(min=4, max=10)`; tests swap in a
no-wait tenacity decorator so the suite stays sub-second.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

import litellm
import pytest
from langchain_core.messages import AIMessage
from langchain_litellm.chat_models import litellm as llitellm_mod
from litellm.exceptions import RateLimitError, Timeout
from tenacity import retry, retry_if_exception_type, stop_after_attempt
from tenacity.retry import retry_base

from app.agents.nodes import specialists as specialists_mod
from app.agents.nodes import supervisor as supervisor_mod

if TYPE_CHECKING:
    from collections.abc import Callable


class _FakeSecret:
    def __init__(self, value: str) -> None:
        self._value = value

    def get_secret_value(self) -> str:
        return self._value


class _FakeSettings:
    """Minimal settings stand-in for the fields the factories read."""

    def __init__(
        self,
        *,
        deepinfra_api_key: str = "fake-deepinfra-key",
        llm_request_timeout_seconds: float = 20.0,
        llm_max_retries: int = 3,
    ) -> None:
        # `groq_api_key` stays populated because the Settings class still
        # declares it (Whisper + lifespan still need it). The LLM factories
        # read `deepinfra_api_key` after 2026-04-23.
        self.groq_api_key = _FakeSecret("fake-groq-key")
        self.deepinfra_api_key = _FakeSecret(deepinfra_api_key)
        self.llm_request_timeout_seconds = llm_request_timeout_seconds
        self.llm_max_retries = llm_max_retries


def _install_no_wait_retry_decorator(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Swap langchain-litellm's retry decorator for a zero-wait equivalent.

    The real `create_base_retry_decorator` uses `wait_exponential(min=4,
    max=10)` — three attempts take ~12 s wall-clock. The substitute
    retries on the same LiteLLM error set (Timeout | APIError |
    APIConnectionError | RateLimitError) but waits 0 s between attempts.
    """
    def _fast(
        error_types: list[type[BaseException]],
        max_retries: int = 1,
        run_manager: Any = None,  # noqa: ARG001
    ) -> Callable[[Any], Any]:
        pred: retry_base = retry_if_exception_type(error_types[0])
        for err in error_types[1:]:
            pred |= retry_if_exception_type(err)
        return retry(
            reraise=True,
            stop=stop_after_attempt(max_retries),
            retry=pred,
        )

    monkeypatch.setattr(llitellm_mod, "create_base_retry_decorator", _fast)


def _fake_groq_response(content: str = "ok") -> dict[str, Any]:
    """Minimal LiteLLM response shape the langchain-litellm parser accepts."""
    return {
        "choices": [
            {
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            },
        ],
        "usage": {
            "prompt_tokens": 1,
            "completion_tokens": 1,
            "total_tokens": 2,
        },
    }


def _rate_limit_error() -> RateLimitError:
    return RateLimitError(
        message="mock 429 from provider",
        llm_provider="deepinfra",
        model="deepinfra/openai/gpt-oss-120b",
    )


def _timeout_error() -> Timeout:
    return Timeout(
        message="mock request timeout",
        model="deepinfra/openai/gpt-oss-120b",
        llm_provider="deepinfra",
    )


class TestResilienceKwargs:
    """Constructor wiring — regression guard for the incident root cause."""

    def test_specialist_llm_carries_timeout_and_retries(self) -> None:
        settings = _FakeSettings(
            llm_request_timeout_seconds=12.5, llm_max_retries=4,
        )
        llm = specialists_mod._build_llm(settings)
        assert llm.request_timeout == pytest.approx(12.5)
        assert llm.max_retries == 4

    def test_supervisor_router_carries_timeout_and_retries(
        self, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Spy on `ChatLiteLLM(...)` inside `_build_router`.

        The router is wrapped in `with_structured_output(...)`, so we
        can't read the kwargs off the returned runnable directly.
        """
        captured: dict[str, Any] = {}

        class _Spy:
            def __init__(self, **kwargs: Any) -> None:
                captured.update(kwargs)

            def with_structured_output(
                self, _schema: Any,
            ) -> _Spy:
                return self

        monkeypatch.setattr(supervisor_mod, "ChatLiteLLM", _Spy)
        supervisor_mod._build_router(
            _FakeSettings(llm_request_timeout_seconds=7.5, llm_max_retries=2),
        )
        assert captured["request_timeout"] == pytest.approx(7.5)
        assert captured["max_retries"] == 2


class TestRetryBehavior:
    """Runtime retry — tenacity decorator must retry transient LiteLLM errors."""

    async def test_rate_limit_transient_retries_succeed(
        self, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _install_no_wait_retry_decorator(monkeypatch)
        call_count = {"n": 0}

        async def fake_acompletion(**_kwargs: Any) -> dict[str, Any]:
            call_count["n"] += 1
            if call_count["n"] < 3:
                raise _rate_limit_error()
            return _fake_groq_response("spinach, kale, lettuce")

        monkeypatch.setattr(litellm, "acompletion", fake_acompletion)

        llm = specialists_mod._build_llm(_FakeSettings(llm_max_retries=3))
        result = await llm.ainvoke("what vegetables?")

        assert call_count["n"] == 3
        assert isinstance(result, AIMessage)
        assert "spinach" in cast(str, result.content)

    async def test_rate_limit_exhausted_propagates(
        self, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """After all retries fail, RateLimitError must escape so the
        webhook's `classify_error_reply` can send the fallback copy.
        Regression-preserving twin of `test_rate_limit_sends_busy_reply`
        in `tests/api/test_webhooks_whatsapp.py`.
        """
        _install_no_wait_retry_decorator(monkeypatch)
        call_count = {"n": 0}

        async def always_rate_limit(**_kwargs: Any) -> dict[str, Any]:
            call_count["n"] += 1
            raise _rate_limit_error()

        monkeypatch.setattr(litellm, "acompletion", always_rate_limit)

        llm = specialists_mod._build_llm(_FakeSettings(llm_max_retries=3))
        with pytest.raises(RateLimitError):
            await llm.ainvoke("what vegetables?")
        assert call_count["n"] == 3

    async def test_timeout_counts_against_retry_budget(
        self, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _install_no_wait_retry_decorator(monkeypatch)
        call_count = {"n": 0}

        async def flaky(**_kwargs: Any) -> dict[str, Any]:
            call_count["n"] += 1
            if call_count["n"] < 3:
                raise _timeout_error()
            return _fake_groq_response("recovered")

        monkeypatch.setattr(litellm, "acompletion", flaky)

        llm = specialists_mod._build_llm(_FakeSettings(llm_max_retries=3))
        result = await llm.ainvoke("slow question")

        assert call_count["n"] == 3
        assert isinstance(result, AIMessage)
        assert cast(str, result.content) == "recovered"
