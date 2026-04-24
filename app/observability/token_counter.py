"""Model-aware token counting for budget enforcement + per-turn telemetry.

Thin wrapper over `litellm.token_counter` so the agent graph measures its own
token footprint without coupling to a specific tokenizer. The underlying
counter inspects the model string and picks the right encoding — for
`deepinfra/openai/gpt-oss-120b` (and its `groq/...` sibling) that's the
OpenAI `o200k_base` tokenizer.

**Ground-truth delta.** Groq's returned `usage.prompt_tokens` is the billing
source of truth; LiteLLM's pre-flight count can diverge by ~5–10 % on the
gpt-oss family because LangChain's system-prompt + tool-schema serialization
may differ from what Groq's server-side serializer produces. Phase 1 of the
Token Budget plan calibrates this delta against at least five live turns
(see `docs/residual_risks.md#groq-free-tier-tpm-cap`, 2026-04-22 entry).
Treat counts from this module as upper-bounded estimates for observability,
not as billing audit.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from functools import lru_cache
from typing import Any

import litellm
from langchain_core.messages import BaseMessage
from langchain_core.utils.function_calling import convert_to_openai_tool

DEFAULT_MODEL = "deepinfra/openai/gpt-oss-120b"


def count_text(text: str, *, model: str = DEFAULT_MODEL) -> int:
    """Count tokens in a plain text block (e.g., a system prompt).

    Cached because system prompts are module-level constants — we don't need
    to re-tokenize them on every request.
    """
    return _count_text_cached(text, model)


@lru_cache(maxsize=128)
def _count_text_cached(text: str, model: str) -> int:
    return int(litellm.token_counter(model=model, text=text))


def count_messages(
    messages: Sequence[BaseMessage | Mapping[str, Any]],
    *,
    model: str = DEFAULT_MODEL,
) -> int:
    """Count tokens in a message list as LiteLLM serializes it for completion."""
    if not messages:
        return 0
    dicts = [_as_openai_dict(m) for m in messages]
    return int(litellm.token_counter(model=model, messages=dicts))


def count_tools(tools: Sequence[Any], *, model: str = DEFAULT_MODEL) -> int:
    """Count tokens inlined by tool schemas on every completion request.

    Expects LangChain `BaseTool` instances (or anything `convert_to_openai_tool`
    accepts). `litellm.token_counter` requires a text/messages anchor before
    it will add a tool budget, so we diff a minimal one-message payload with
    and without tools — that yields the pure per-tool overhead LiteLLM will
    add on top of the prompt tokens on every completion.
    """
    if not tools:
        return 0
    openai_tools = [convert_to_openai_tool(t) for t in tools]
    anchor: list[dict[str, Any]] = [{"role": "user", "content": ""}]
    with_tools = int(
        litellm.token_counter(model=model, messages=anchor, tools=openai_tools),
    )
    without_tools = int(litellm.token_counter(model=model, messages=anchor))
    return max(0, with_tools - without_tools)


def _as_openai_dict(
    message: BaseMessage | Mapping[str, Any],
) -> dict[str, Any]:
    """Coerce a LangChain message (or a raw dict) into the OpenAI wire shape."""
    if isinstance(message, Mapping):
        return dict(message)
    role_map = {
        "human": "user",
        "ai": "assistant",
        "system": "system",
        "tool": "tool",
    }
    content = message.content
    if not isinstance(content, str):
        content = str(content)
    return {"role": role_map.get(message.type, message.type), "content": content}
