"""Module-import-time compat patches for `langchain-litellm`.

### Why this exists

`langchain-litellm==0.6.4` unconditionally wraps any reasoning/chain-of-thought
content returned by the LLM into an assistant-message content part of the form
``{"type": "thinking", "thinking": "..."}`` before persisting the message.
That's invisible at message-construction time, but on the *next* ReAct-loop
turn the same message is sent back as history — and providers that enforce
the strict OpenAI chat-completion schema (notably DeepInfra's
`/v1/openai` endpoint) 422 on the `thinking` content-part type.

### What we do

Replace `langchain_litellm.chat_models.litellm._inject_reasoning_content_into_content`
with a passthrough. The visible assistant text + tool_calls are preserved;
the reasoning transcript is dropped from history (it was never load-bearing
for correctness — it's an opaque chain-of-thought artefact). Every
`ChatLiteLLM` instance built after this module imports inherits the patch.

### Scope

- Only affects in-process behavior; no upstream fork.
- Fully reversible (import this module again after monkeypatching back the
  original if needed).
- Keep this file tiny and dependency-free so the import order stays
  deterministic and early.
"""

from __future__ import annotations

from typing import Any

from langchain_litellm.chat_models import litellm as _ll_mod

_original_inject = _ll_mod._inject_reasoning_content_into_content


def _passthrough_inject(content: Any, reasoning_content: str) -> Any:  # noqa: ARG001
    """Drop-in replacement that returns `content` unchanged.

    Reasoning content is intentionally discarded. The LLM's `content` field
    (either a string or a well-formed list of OpenAI content parts) is what
    DeepInfra + OpenAI + Groq all accept on the next turn; the thinking
    block is not.
    """
    return content


_ll_mod._inject_reasoning_content_into_content = _passthrough_inject
