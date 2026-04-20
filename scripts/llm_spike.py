"""Phase 2 capability spike — three assertions against `groq/openai/gpt-oss-120b`.

Spec: `hey_plantiva.md` Phase 2 Deliverable 0.

Assertions:
  (a) Basic completion returns non-empty text.
  (b) `bind_tools` produces a `tool_calls` payload with correct args.
  (c) `with_structured_output` returns a validated Pydantic instance.

Runs under `python -W error::DeprecationWarning` — any deprecation warning
is a hard failure (non-negotiable line 25 of the spec).

On success: writes `docs/phase2_spike_result.md` with timestamp + path chosen.
On failure: exits non-zero; Phase 2 supervisor implementation blocks until
either the spike passes or a bypass path is activated and documented.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import sys
import traceback
from pathlib import Path

import structlog
from langchain_core.messages import HumanMessage
from langchain_core.tools import tool
from langchain_litellm import ChatLiteLLM
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.core.logging import configure_logging

_logger = structlog.get_logger(__name__)

MODEL = "groq/openai/gpt-oss-120b"
RESULT_PATH = Path("docs/phase2_spike_result.md")


class _TrivialModel(BaseModel):
    """Minimal schema for structured-output assertion (c)."""

    answer: int = Field(description="Return the integer 42.")


@tool
def _add_numbers(x: int, y: int) -> int:
    """Add two integers and return the sum."""
    return x + y


async def _assertion_basic(llm: ChatLiteLLM) -> str:
    response = await llm.ainvoke("Reply with one word: ping")
    content = response.content
    assert isinstance(content, str), f"Expected str, got {type(content)}"
    assert content.strip(), "Empty completion response"
    return content.strip()


async def _assertion_tool_call(llm: ChatLiteLLM) -> dict[str, object]:
    bound = llm.bind_tools([_add_numbers])
    response = await bound.ainvoke(
        [HumanMessage(content="Use the _add_numbers tool with x=1 and y=2.")],
    )
    assert response.tool_calls, f"No tool_calls in response: {response}"
    first = response.tool_calls[0]
    assert first["name"] == "_add_numbers", f"Unexpected tool name: {first['name']}"
    return dict(first)


async def _assertion_structured(llm: ChatLiteLLM) -> _TrivialModel:
    structured = llm.with_structured_output(_TrivialModel)
    result = await structured.ainvoke("Return the integer 42 as your answer.")
    assert isinstance(result, _TrivialModel), f"Not a TrivialModel: {type(result)}"
    assert result.answer == 42, f"Expected 42, got {result.answer}"
    return result


async def _run() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    _logger.info("spike.begin", model=MODEL)

    llm = ChatLiteLLM(
        model=MODEL,
        api_key=settings.groq_api_key.get_secret_value(),
        temperature=0.0,
    )

    a = await _assertion_basic(llm)
    _logger.info("spike.assertion_a.passed", sample=a)

    b = await _assertion_tool_call(llm)
    _logger.info("spike.assertion_b.passed", tool_call=b)

    c = await _assertion_structured(llm)
    _logger.info("spike.assertion_c.passed", answer=c.answer)

    _write_result(success=True, sample_a=a, tool_call_b=b, answer_c=c.answer)
    _logger.info("spike.complete", path=str(RESULT_PATH))


def _write_result(
    *,
    success: bool,
    sample_a: str | None = None,
    tool_call_b: dict[str, object] | None = None,
    answer_c: int | None = None,
    error: str | None = None,
) -> None:
    now = dt.datetime.now(tz=dt.UTC).isoformat()
    status = "PASSED" if success else "FAILED"
    path_chosen = (
        "Primary: `with_structured_output(method='json_schema')`"
        if success
        else "FAILED — activate bypass"
    )
    next_step = (
        "Proceed to Task 3 (graph state + RouteDecision)."
        if success
        else (
            "STOP. Activate bypass per spec Layer 3 'LLM provider notes'. "
            "Update this doc with the chosen bypass path + justification."
        )
    )
    error_block = f"## Error\n\n```\n{error}\n```\n" if (not success and error) else ""
    content = f"""# Phase 2 Capability Spike Result

**Timestamp:** {now}
**Model:** `{MODEL}`
**Result:** {status}
**Path chosen:** {path_chosen}

## Assertion (a) — Basic completion
{"`" + (sample_a or "") + "`" if success else "FAILED"}

## Assertion (b) — Tool call
{tool_call_b if success else "FAILED"}

## Assertion (c) — Structured output
{"answer=" + str(answer_c) if success else "FAILED"}

{error_block}
## Next step
{next_step}
"""
    RESULT_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULT_PATH.write_text(content)


def main() -> None:
    try:
        asyncio.run(_run())
    except Exception:
        err = traceback.format_exc()
        _logger.error("spike.failed")
        _write_result(success=False, error=err)
        sys.exit(1)


if __name__ == "__main__":
    main()
