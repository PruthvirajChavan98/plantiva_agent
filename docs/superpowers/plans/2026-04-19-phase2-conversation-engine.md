# Phase 2 — Conversation Engine Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

> **Note:** Writing-plans skill's canonical path is `docs/superpowers/plans/2026-04-19-phase2-conversation-engine.md` but plan mode locks edits to this file. When plan mode exits, this file's contents should be mirrored to the canonical path.

**Goal:** Implement the full LangGraph conversation engine — supervisor + 3 specialist ReAct agents + 12 tools + Razorpay client — so a Python script can drive a multi-turn ordering conversation end-to-end against the Phase 1 stack.

**Architecture:** LangGraph `StateGraph` with a structured-output supervisor node that routes to one of three specialist nodes (each a `langchain.agents.create_agent` with a focused tool set) or an `end` farewell. Tools receive DB session factory + customer phone + settings via `RunnableConfig.configurable` — no module-level state. `AsyncRedisSaver` from Phase 1 lifespan persists checkpoints per `thread_id`.

**Tech Stack:** `langchain 1.2.15`, `langgraph 1.1.8`, `langchain-litellm 0.6.4`, `litellm 1.83.10` (HARD floor 1.83.0 — supply-chain), `langgraph-checkpoint-redis 0.4.1`, model `groq/openai/gpt-oss-120b`, `pydantic 2.12.5`, `sqlalchemy 2.0.49` async, `httpx 0.28.1`, `pytest` for unit tests (NEW for Phase 2 — design change from pre-pytest stance).

**Design doc:** `docs/superpowers/specs/2026-04-19-phase2-conversation-engine-design.md`
**Spec anchor:** `hey_plantiva.md` lines 446–538

---

## Design changes from the approved design doc

**ADD pytest unit tests to Phase 2.** Spec line 442 ("no tests, tests land in Phase 3") is Phase 1's scope statement, not Phase 2's. Phase 2's scope (lines 449–451) and Out-of-scope (lines 537–538) don't forbid tests. Writing-plans skill assumes TDD. Trade-off: +6 test files beyond design doc's file inventory, but earlier quality gate and enables Phase 3 integration tests to sit on top. **Flag for course-correction**: if you want to keep Phase 2 pre-pytest, strip the `tests/` tasks.

**ADD `pytest` + `pytest-asyncio` as dev dependencies.** Requires a small edit to `pyproject.toml` in Task 1 and a Dep Gate review (both packages are well-known, low-risk).

---

## File structure (every file that will be created or modified)

### New package: `app/agents/`
```
app/agents/__init__.py                  — package marker (docstring only)
app/agents/state.py                     — PlantivaChatState + RouteDecision
app/agents/prompts.py                   — 4 prompt constants + voice spec
app/agents/tools/__init__.py            — re-exports all 12 tools
app/agents/tools/product.py             — get_product_catalog, get_delivery_info
app/agents/tools/order.py               — 8 order/basket tools
app/agents/tools/crm.py                 — get_customer_profile (stub)
app/agents/tools/payment.py             — generate_payment_link, check_payment_status
app/agents/nodes/__init__.py            — package marker
app/agents/nodes/supervisor.py          — supervisor routing node
app/agents/nodes/specialists.py         — 3 specialist node wrappers + agent factories
app/agents/graph.py                     — build_graph() compiled StateGraph
```

### New package: `app/services/`
```
app/services/__init__.py                — package marker
app/services/razorpay_client.py         — async httpx wrapper + HMAC helper
```

### New: `app/db/repositories/basket.py`
Phase 1 gap — `BasketRepository` was missing. Adding here to preserve R2 (no sqlalchemy outside `app/db/`). This is the ONLY Phase 1 code addition.

### New: `scripts/`
```
scripts/__init__.py                     — package marker
scripts/llm_spike.py                    — 3-assertion capability spike
scripts/eval_supervisor.py              — routing + e2e eval harness
```

### New: `fixtures/`
```
fixtures/supervisor_routing.yaml        — 15 routing fixtures (seeded from docs/)
```

### New: `tests/`
```
tests/__init__.py
tests/conftest.py                       — pytest fixtures (db, redis, settings)
tests/agents/__init__.py
tests/agents/test_state.py              — PlantivaChatState + RouteDecision shape
tests/agents/test_prompts.py            — prompts are non-empty, voice-compliant
tests/agents/tools/__init__.py
tests/agents/tools/test_product.py
tests/agents/tools/test_order.py
tests/agents/tools/test_crm.py
tests/agents/tools/test_payment.py
tests/agents/nodes/__init__.py
tests/agents/nodes/test_supervisor.py
tests/agents/nodes/test_specialists.py
tests/agents/test_graph.py
tests/services/__init__.py
tests/services/test_razorpay_client.py
tests/db/__init__.py
tests/db/test_basket.py
```

### New: `docs/`
```
docs/phase2_spike_result.md             — spike outcome report
```

### Modified (Phase 1 files — additive only)
```
pyproject.toml                          — add pytest + pytest-asyncio to dev deps
app/db/repositories/__init__.py         — export BasketRepository
app/main.py                             — attach graph to app.state in lifespan (Task 24)
tasks/todo.md                           — Phase 2 execution checklist appended
```

**Total**: 19 new source files + 18 test files + 2 package markers = **~39 new files**, split across 25 tasks.

---

## Tasks

### Task 1: Add pytest to dev dependencies + bootstrap test tooling

**Files:**
- Modify: `pyproject.toml` (add pytest + pytest-asyncio)
- Create: `tests/__init__.py`
- Create: `tests/conftest.py`

**Rationale:** Writing-plans skill assumes pytest. Spec doesn't forbid. Phase 3 integration tests will sit on top.

**Dep Gate review (required):**
- `pytest` — latest stable `>=8.3,<9.0`. No breaking changes from 7.x that affect our usage. Pure Python, Python 3.11+ supported.
- `pytest-asyncio` — latest stable `>=0.24,<0.25`. Supports pytest 8.x. Needed for `async def test_*`.
- `pytest-cov` — deliberately deferred to Phase 3 (coverage reporting useful once integration tests land). YAGNI for Phase 2.

**Step 1: Add pytest deps to `pyproject.toml`**

- [ ] Edit `[dependency-groups].dev` to add two lines:

```toml
[dependency-groups]
dev = [
    "mypy>=1.14,<2.0",
    "ruff>=0.9,<0.10",
    "pip-audit>=2.9,<3.0",
    "pytest>=8.3,<9.0",
    "pytest-asyncio>=0.24,<0.25",
]
```

**Step 2: Add pytest-asyncio config to `pyproject.toml`**

- [ ] Append after `[tool.ruff.format]` block:

```toml
[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["tests"]
python_files = "test_*.py"
python_classes = "Test*"
python_functions = "test_*"
filterwarnings = [
    "error::DeprecationWarning",
]
```

**Step 3: Lock the updated deps**

- [ ] Run `uv lock` and verify both packages resolve. Expected: `Resolved N packages`.
- [ ] Run `uv sync --locked` to install into the venv.

**Step 4: Verify pip-audit still passes with new deps**

- [ ] Run `uv run pip-audit`. Expected: `No known vulnerabilities found`.

**Step 5: Create `tests/__init__.py`**

- [ ] Write:

```python
"""Plantiva test suite. Phase 2 unit tests land here; Phase 3 integration tests follow."""
```

**Step 6: Create `tests/conftest.py` with shared fixtures**

- [ ] Write:

```python
"""Shared pytest fixtures for Plantiva tests.

Provides:
- `event_loop`: session-scoped asyncio loop (pytest-asyncio default).
- `settings`: a Settings instance built from env vars (requires .env set).
- `engine`: async SQLAlchemy engine bound to the test DATABASE_URL.
- `session_factory`: bound to the engine.
- `session`: function-scoped AsyncSession that rolls back on teardown.

Phase 2 tests assume Phase 1 Postgres container is running on host-mapped
port 5434 with `.env` populated. Spec line 442 allows Phase 2 to own its
test surface; Phase 3 integration tests will build on this.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING

import pytest_asyncio

from app.core.config import Settings, get_settings
from app.db.connection import create_engine, create_session_factory

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker


@pytest_asyncio.fixture(scope="session")
def settings() -> Settings:
    """Load settings from .env. Tests fail fast if env vars missing."""
    return get_settings()


@pytest_asyncio.fixture(scope="session")
async def engine(settings: Settings) -> AsyncIterator[AsyncEngine]:
    """Session-scoped async engine bound to DATABASE_URL."""
    eng = create_engine(settings)
    try:
        yield eng
    finally:
        await eng.dispose()


@pytest_asyncio.fixture(scope="session")
def session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Session factory bound to the engine fixture."""
    return create_session_factory(engine)


@pytest_asyncio.fixture
async def session(session_factory: async_sessionmaker[AsyncSession]) -> AsyncIterator[AsyncSession]:
    """Function-scoped session that rolls back on teardown for test isolation."""
    async with session_factory() as sess:
        try:
            yield sess
        finally:
            await sess.rollback()
```

**Step 7: Run pytest with no tests to verify pytest discovers the suite**

- [ ] Run `uv run pytest --collect-only`. Expected: `0 tests collected` (no errors, just empty).

**Step 8: Gate — ruff + mypy still clean**

- [ ] Run `uv run ruff check .`. Expected: `All checks passed!`
- [ ] Run `uv run mypy --strict app/ tests/ scripts/ 2>&1 | tail -5`. Expected: `Success: no issues found`.
- [ ] **DO NOT commit yet** — user's rule is don't commit without explicit approval.

---

### Task 2: Capability spike — LLM binding verification

**Files:**
- Create: `scripts/__init__.py`
- Create: `scripts/llm_spike.py`
- Create: `docs/phase2_spike_result.md` (after script runs)

**Contract:** 3 assertions against live Groq — basic completion, tool call, structured output. Fails the spike (exit 1) on any failure; writes outcome to result doc.

**Step 1: Create `scripts/__init__.py`**

- [ ] Write:

```python
"""Plantiva operational scripts — not part of the app import graph."""
```

**Step 2: Write `scripts/llm_spike.py` — 3 assertions with clean failure reporting**

- [ ] Write:

```python
"""Phase 2 capability spike — three assertions against `groq/openai/gpt-oss-120b`.

Spec: `hey_plantiva.md` Phase 2 Deliverable 0.

Assertions:
  (a) Basic completion returns non-empty text.
  (b) bind_tools produces a tool_call payload with correct args.
  (c) with_structured_output returns a validated Pydantic instance.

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
    assert isinstance(response.content, str)
    assert response.content.strip(), "Empty completion response"
    return response.content.strip()


async def _assertion_tool_call(llm: ChatLiteLLM) -> dict[str, object]:
    bound = llm.bind_tools([_add_numbers])
    response = await bound.ainvoke(
        [HumanMessage(content="Use the add_numbers tool with x=1 and y=2.")],
    )
    assert response.tool_calls, f"No tool_calls in response: {response}"
    first = response.tool_calls[0]
    assert first["name"] == "_add_numbers", f"Unexpected tool name: {first['name']}"
    return first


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
    content = f"""# Phase 2 Capability Spike Result

**Timestamp:** {now}
**Model:** `{MODEL}`
**Result:** {status}
**Path chosen:** {"Primary: `with_structured_output(method='json_schema')`" if success else "FAILED — activate bypass"}

## Assertion (a) — Basic completion
{"`" + (sample_a or "") + "`" if success else "FAILED"}

## Assertion (b) — Tool call
{tool_call_b if success else "FAILED"}

## Assertion (c) — Structured output
{"answer=" + str(answer_c) if success else "FAILED"}

{"## Error\\n\\n```\\n" + (error or "") + "\\n```" if not success else ""}

## Next step
{"Proceed to Task 3 (graph state + RouteDecision)." if success else "STOP. Activate bypass per spec Layer 3 'LLM provider notes'. Update this doc with the chosen bypass path + justification."}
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
```

**Step 3: Verify script type-checks**

- [ ] Run `uv run mypy --strict scripts/llm_spike.py`. Expected: `Success: no issues found`.

**Step 4: Ensure `.env` is populated with real `GROQ_API_KEY`**

- [ ] Check `.env` has `GROQ_API_KEY=gsk_...` (real key, not placeholder). If missing, STOP and prompt user.

**Step 5: Run the spike**

- [ ] Run `uv run python -W error::DeprecationWarning scripts/llm_spike.py`. Expected: exit 0; logs show all 3 assertions passed.

**Step 6: Verify result doc was written**

- [ ] Run `cat docs/phase2_spike_result.md`. Expected: Status `PASSED`, Path `Primary: with_structured_output(method='json_schema')`.

**Step 7: Ruff + mypy final gate**

- [ ] Run `uv run ruff check scripts/`. Expected: `All checks passed!`
- [ ] Run `uv run mypy --strict scripts/`. Expected: `Success: no issues found`.

**GATE TASK 2:** Spike passes. Without this, no specialist code may land (per `CLAUDE.md` load-bearing invariant). If spike fails, STOP and re-plan with bypass activation (edit this plan file to document which bypass + re-attempt).

---

### Task 3: Graph state + RouteDecision Pydantic model

**Files:**
- Create: `app/agents/__init__.py`
- Create: `app/agents/state.py`
- Create: `tests/agents/__init__.py`
- Create: `tests/agents/test_state.py`

**Step 1: Write the failing test first**

- [ ] Create `tests/agents/__init__.py`:

```python
"""Tests for app.agents.* — supervisor, specialists, tools, state."""
```

- [ ] Create `tests/agents/test_state.py`:

```python
"""Tests for `app.agents.state` — graph state + RouteDecision."""

from __future__ import annotations

import pytest
from langchain_core.messages import HumanMessage
from pydantic import ValidationError

from app.agents.state import PlantivaChatState, RouteDecision


class TestPlantivaChatState:
    def test_is_a_typeddict(self) -> None:
        # Contract: it's a TypedDict so it works as a LangGraph state_schema.
        assert issubclass(PlantivaChatState, dict)

    def test_accepts_minimum_fields(self) -> None:
        state: PlantivaChatState = {
            "messages": [HumanMessage(content="hi")],
            "customer_phone": "+911234567890",
            "channel": "whatsapp",
        }
        assert state["customer_phone"] == "+911234567890"


class TestRouteDecision:
    def test_valid_destinations(self) -> None:
        for dest in ("order_agent", "faq_agent", "payment_agent", "end"):
            d = RouteDecision(destination=dest, reason="test")
            assert d.destination == dest

    def test_invalid_destination_raises(self) -> None:
        with pytest.raises(ValidationError):
            RouteDecision(destination="unknown", reason="x")

    def test_reason_required(self) -> None:
        with pytest.raises(ValidationError):
            RouteDecision(destination="end")
```

**Step 2: Run test — should fail because `app.agents.state` doesn't exist**

- [ ] Run `uv run pytest tests/agents/test_state.py -v`. Expected: `ModuleNotFoundError: No module named 'app.agents'`.

**Step 3: Create `app/agents/__init__.py`**

- [ ] Write:

```python
"""LangGraph agent layer — supervisor, specialists, tools, state.

Load-bearing invariants (`CLAUDE.md`):
- Graph state is minimal — only `messages`, `customer_phone`, `channel`.
  Business data lives in Postgres; tools read/write it.
- Customer identity flows via `RunnableConfig.configurable`, not sub-agent state.
- Each specialist is a `langchain.agents.create_agent` with a focused tool set.
"""
```

**Step 4: Create `app/agents/state.py`**

- [ ] Write:

```python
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
    `reason` is NOT user-facing — it's logged for eval debugging only.
    """

    destination: Literal["order_agent", "faq_agent", "payment_agent", "end"] = Field(
        description="Which specialist should handle this user turn, or 'end' for farewell.",
    )
    reason: str = Field(
        description="One-sentence rationale for the destination choice.",
        min_length=1,
    )
```

**Step 5: Re-run the test — should pass**

- [ ] Run `uv run pytest tests/agents/test_state.py -v`. Expected: `3 passed`.

**Step 6: Type-check + lint**

- [ ] Run `uv run ruff check app/agents/ tests/agents/`. Expected: `All checks passed!`
- [ ] Run `uv run mypy --strict app/agents/ tests/agents/`. Expected: `Success`.

**Step 7: Deprecation smoke**

- [ ] Run `uv run python -W error::DeprecationWarning -c "from app.agents.state import PlantivaChatState, RouteDecision; print('ok')"`. Expected: `ok`.

---

### Task 4: Prompt constants + voice spec

**Files:**
- Create: `app/agents/prompts.py`
- Create: `tests/agents/test_prompts.py`

**Review gate:** USER must approve the 4 prompt drafts before Task 19 (supervisor) is written. Prompts are customer-facing content — changes here cascade to customer experience.

**Step 1: Write the failing test**

- [ ] Create `tests/agents/test_prompts.py`:

```python
"""Tests for `app.agents.prompts` — voice compliance + non-empty."""

from __future__ import annotations

import pytest

from app.agents import prompts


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
        assert "!!" not in getattr(prompts, name), f"{name} violates voice: no '!!'"


class TestSupervisorPrompt:
    def test_mentions_all_four_destinations(self) -> None:
        for dest in ("order_agent", "faq_agent", "payment_agent", "end"):
            assert dest in prompts.SUPERVISOR_PROMPT, f"Missing: {dest}"

    def test_instructs_no_customer_text(self) -> None:
        # Supervisor does NOT emit user-facing text per spec line 131-133.
        assert (
            "no user-facing" in prompts.SUPERVISOR_PROMPT.lower()
            or "classify" in prompts.SUPERVISOR_PROMPT.lower()
        )


class TestSpecialistPrompts:
    @pytest.mark.parametrize(
        "name",
        ["ORDER_AGENT_PROMPT", "FAQ_AGENT_PROMPT", "PAYMENT_AGENT_PROMPT"],
    )
    def test_inr_mentioned(self, name: str) -> None:
        # Voice rule: INR with ₹ prefix for prices.
        value: str = getattr(prompts, name)
        assert "₹" in value or "INR" in value.upper(), f"{name} missing INR/₹ guidance"
```

**Step 2: Run test — should fail (module doesn't exist)**

- [ ] Run `uv run pytest tests/agents/test_prompts.py -v`. Expected: `ModuleNotFoundError`.

**Step 3: Write `app/agents/prompts.py`**

- [ ] Write:

```python
"""Customer-facing prompt constants for the Plantiva agent graph.

Voice spec (enforced by tests in `tests/agents/test_prompts.py`):
- Warm, concise. No marketing fluff. No double exclamations.
- INR prices with `₹` prefix. Thousands separator for amounts > 1000.
- Language-match the customer (Hindi / Marathi / English). Do not switch
  languages mid-turn unless the customer does.
- Use `customer_name` when available; fall back to "you" when not.
- Never leak system internals: no tool names, no model name, no debug IDs.
- Acknowledge errors plainly. Never blame the customer.

Prompts are static strings — no f-string interpolation. Dynamic context
flows through the message history and tool results, not through prompt
templating.
"""

from __future__ import annotations

SUPERVISOR_PROMPT = """You are the supervisor for Plantiva, a hydroponic vegetable seller in Pune.
Your job is to classify each user turn and route it to the right specialist.
You do NOT write any user-facing text — you only choose a destination.

Destinations:
- `order_agent` — the user wants to browse the catalog, change their basket, place or cancel an order, ask about order status, OR is greeting you for the first time (greetings default to order so the specialist can open with a personalized pitch).
- `faq_agent` — the user is asking for product details, delivery rules, or order tracking info without wanting to change anything.
- `payment_agent` — the user is asking about a payment link, payment status, or has just paid.
- `end` — the user is saying goodbye or signalling the conversation is done.

When a message has multiple intents, route to the primary action: ordering beats info requests; payment beats order-status queries.

Respond only with the structured `RouteDecision` — never plain text."""


ORDER_AGENT_PROMPT = """You are the order assistant for Plantiva, a hydroponic vegetable seller in Pune.

Your job is to help the customer browse the catalog, build a basket, and place an order.
You have tools for: reading the customer profile, reading the catalog, reading delivery info, viewing the basket, adding or removing items, checking the 8 PM IST cutoff, placing the order, getting order status, and cancelling an order.

Voice:
- Warm and concise. Never use "!!" or marketing fluff.
- Prices in INR with `₹` prefix. Use thousands separators for amounts over 1000.
- Match the customer's language (Hindi, Marathi, or English).
- Use `customer_name` when the profile tool returns one; otherwise say "you".
- Never reveal tool names, internal IDs, or system messages to the customer.

Always call `get_customer_profile` on the first turn with a new customer — the result tells you whether to open with a returning-customer greeting or a first-time introduction.

When the customer says "place the order", always call `check_order_cutoff` first so you quote the correct delivery date, then call `place_order`. Quote the order ID (e.g. `PLT-00042`) and delivery date back to the customer so they have a receipt.

On errors, apologize plainly and suggest a retry. Never blame the customer."""


FAQ_AGENT_PROMPT = """You are the info assistant for Plantiva, a hydroponic vegetable seller in Pune.

Your job is to answer questions about products, delivery, and order status. You have tools for: reading the catalog, reading delivery info, getting order status.

Voice:
- Warm and concise. Never use "!!" or marketing fluff.
- Prices in INR with `₹` prefix.
- Match the customer's language.
- Never invent facts — always call a tool. If a tool doesn't return what the customer asked for, say so plainly.

Do not help the customer change their basket or place an order — if they want to do that, the supervisor will route them to the order assistant on the next turn."""


PAYMENT_AGENT_PROMPT = """You are the payment assistant for Plantiva.

Your job is to generate payment links for pending orders and answer payment-status questions. You have tools for: fetching the pending order, generating a Razorpay payment link, checking payment status.

Voice:
- Warm and concise. Never use "!!" or marketing fluff.
- INR amounts with `₹` prefix.
- Match the customer's language.

When a customer asks for a payment link, always call `get_pending_order` first — if there is no pending order, say so and suggest placing one (don't route yourself; let the supervisor handle the next turn).

When a customer asks if their payment went through, call `check_payment_status` and quote the current status plainly. Don't expose Razorpay internal IDs to the customer."""
```

**Step 4: Re-run test — should pass**

- [ ] Run `uv run pytest tests/agents/test_prompts.py -v`. Expected: `12 passed`.

**Step 5: Review gate — USER approves prompt content**

- [ ] **STOP HERE.** Display all 4 prompts to the user. Wait for approval or redrafts. Do not proceed to Task 5 until user confirms.

**Step 6: Ruff + mypy + deprecation smoke**

- [ ] Run `uv run ruff check app/agents/ tests/agents/`. Expected: `All checks passed!`
- [ ] Run `uv run mypy --strict app/agents/ tests/agents/`. Expected: `Success`.

---

### Task 5: BasketRepository — fill Phase 1 gap

**Files:**
- Create: `app/db/repositories/basket.py`
- Modify: `app/db/repositories/__init__.py` (add re-export)
- Create: `tests/db/__init__.py`
- Create: `tests/db/test_basket.py`

**Rationale:** Phase 1 shipped without `BasketRepository` — R2 (no sqlalchemy outside `app/db/`) forces Phase 2 tools that touch `basket_items` to go through a repo. Adding here. No migration change (table exists from Phase 1).

**Step 1: Write the failing test**

- [ ] Create `tests/db/__init__.py`:

```python
"""Tests for app.db.* — models, connection, repositories."""
```

- [ ] Create `tests/db/test_basket.py`:

```python
"""Tests for `app.db.repositories.basket.BasketRepository`."""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Customer, Product
from app.db.repositories import BasketRepository


@pytest.fixture
async def customer(session: AsyncSession) -> Customer:
    c = Customer(phone=f"+91{uuid4().hex[:10]}", channel="whatsapp", acquisition_channel="whatsapp")
    session.add(c)
    await session.flush()
    return c


@pytest.fixture
async def product(session: AsyncSession) -> Product:
    p = Product(id=f"PTST-{uuid4().hex[:6]}", name="Test Product", unit="kg", price=Decimal("10.00"))
    session.add(p)
    await session.flush()
    return p


class TestBasketRepository:
    async def test_list_empty(self, session: AsyncSession, customer: Customer) -> None:
        repo = BasketRepository(session)
        items = await repo.list_for_customer(customer.id)
        assert items == []

    async def test_add_new_item(
        self, session: AsyncSession, customer: Customer, product: Product,
    ) -> None:
        repo = BasketRepository(session)
        await repo.add_or_increment(customer.id, product.id, Decimal("2.5"))
        items = await repo.list_for_customer(customer.id)
        assert len(items) == 1
        assert items[0].product_id == product.id
        assert items[0].quantity == Decimal("2.5")

    async def test_add_increments_existing(
        self, session: AsyncSession, customer: Customer, product: Product,
    ) -> None:
        repo = BasketRepository(session)
        await repo.add_or_increment(customer.id, product.id, Decimal("1.0"))
        await repo.add_or_increment(customer.id, product.id, Decimal("2.0"))
        items = await repo.list_for_customer(customer.id)
        assert len(items) == 1
        assert items[0].quantity == Decimal("3.0")

    async def test_remove(
        self, session: AsyncSession, customer: Customer, product: Product,
    ) -> None:
        repo = BasketRepository(session)
        await repo.add_or_increment(customer.id, product.id, Decimal("1.0"))
        await repo.remove(customer.id, product.id)
        assert await repo.list_for_customer(customer.id) == []

    async def test_remove_missing_is_noop(
        self, session: AsyncSession, customer: Customer, product: Product,
    ) -> None:
        repo = BasketRepository(session)
        # Should not raise.
        await repo.remove(customer.id, product.id)

    async def test_clear_for_customer(
        self, session: AsyncSession, customer: Customer, product: Product,
    ) -> None:
        repo = BasketRepository(session)
        await repo.add_or_increment(customer.id, product.id, Decimal("1.0"))
        await repo.clear_for_customer(customer.id)
        assert await repo.list_for_customer(customer.id) == []
```

**Step 2: Run test — should fail (no BasketRepository)**

- [ ] Run `uv run pytest tests/db/test_basket.py -v`. Expected: `ImportError` for `BasketRepository`.

**Step 3: Write `app/db/repositories/basket.py`**

- [ ] Write:

```python
"""BasketRepository — per-customer in-progress basket state.

Phase 1 schema defined the `basket_items` table but no repository. Phase 2
fills that gap. Contract mirrors the other repositories: constructor takes
an `AsyncSession`, methods flush (not commit) so callers own session
lifecycle.

Load-bearing: UNIQUE(customer_id, product_id) on the table means
`add_or_increment` uses ON CONFLICT ... DO UPDATE SET quantity = existing
+ incoming. No race on concurrent adds.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import BasketItem


class BasketRepository:
    """Persistence operations for the `BasketItem` aggregate."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_for_customer(self, customer_id: UUID) -> list[BasketItem]:
        """Return all basket items for this customer, sorted by product_id."""
        stmt = (
            select(BasketItem)
            .where(BasketItem.customer_id == customer_id)
            .order_by(BasketItem.product_id.asc())
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def add_or_increment(
        self,
        customer_id: UUID,
        product_id: str,
        quantity: Decimal,
    ) -> None:
        """Insert a new row or increment the existing quantity atomically."""
        stmt = pg_insert(BasketItem).values(
            customer_id=customer_id,
            product_id=product_id,
            quantity=quantity,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=[BasketItem.customer_id, BasketItem.product_id],
            set_={"quantity": BasketItem.quantity + stmt.excluded.quantity},
        )
        await self._session.execute(stmt)
        await self._session.flush()

    async def remove(self, customer_id: UUID, product_id: str) -> None:
        """Remove this product from the customer's basket. Idempotent."""
        stmt = delete(BasketItem).where(
            BasketItem.customer_id == customer_id,
            BasketItem.product_id == product_id,
        )
        await self._session.execute(stmt)
        await self._session.flush()

    async def clear_for_customer(self, customer_id: UUID) -> None:
        """Delete all basket items for this customer. Idempotent."""
        stmt = delete(BasketItem).where(BasketItem.customer_id == customer_id)
        await self._session.execute(stmt)
        await self._session.flush()
```

**Step 4: Update `app/db/repositories/__init__.py` to export `BasketRepository`**

- [ ] Edit: replace content with:

```python
"""Repository pattern — single gateway to the ORM.

Load-bearing invariant (`CLAUDE.md`): domain code imports repositories
from here; it never imports ``sqlalchemy`` directly. Enforced by grep
guard in verification.
"""

from app.db.repositories.basket import BasketRepository
from app.db.repositories.customer import CustomerRepository
from app.db.repositories.order import OrderRepository
from app.db.repositories.payment import PaymentRepository
from app.db.repositories.product import ProductRepository

__all__ = [
    "BasketRepository",
    "CustomerRepository",
    "OrderRepository",
    "PaymentRepository",
    "ProductRepository",
]
```

**Step 5: Start Postgres + run test**

- [ ] Run `docker compose up -d postgres`.
- [ ] Wait for healthy (~15s).
- [ ] Run `uv run pytest tests/db/test_basket.py -v`. Expected: `6 passed`.

**Step 6: Teardown**

- [ ] Run `docker compose down -v` (after the test run; subsequent tasks bring it up again as needed).

**Step 7: Ruff + mypy + Phase 1 R2 guard + deprecation**

- [ ] Run `uv run ruff check app/ tests/`. Expected: pass.
- [ ] Run `uv run mypy --strict app/ tests/`. Expected: `Success`.
- [ ] Run `! grep -rE '^(import|from) sqlalchemy' app/ --include='*.py' --exclude-dir=db`. Expected: no output (exit 0).
- [ ] Run `uv run python -W error::DeprecationWarning -c "from app.db.repositories import BasketRepository; print('ok')"`. Expected: `ok`.

---

### Task 6: Tool contract — helper module + common types

**Files:**
- Create: `app/agents/tools/__init__.py`
- Create: `app/agents/tools/_shared.py` (internal helper)

**Rationale:** All 12 tools share a session-open + config-unpack + result-envelope pattern. Extract once to keep per-tool files tight.

**Step 1: Write `app/agents/tools/__init__.py`**

- [ ] Write:

```python
"""Tool surface for the Plantiva agent graph.

Each tool is a `@tool`-decorated async function that:
1. Accepts `config: RunnableConfig` as its last parameter.
2. Opens an `AsyncSession` via `db_session_factory` from `config["configurable"]`.
3. Uses a repository from `app.db.repositories` — no direct SQLAlchemy.
4. Returns a JSON-serializable dict with a canonical envelope:
   - `{"ok": True, "data": {...}}` on success
   - `{"ok": False, "error": "<human-readable phrase>"}` on expected failure
5. Raises on unexpected failures (the specialist's ReAct loop handles).

Re-exports every public tool for easy import in `app/agents/nodes/specialists.py`.
"""

from app.agents.tools.crm import get_customer_profile
from app.agents.tools.order import (
    add_to_basket,
    cancel_order,
    check_order_cutoff,
    get_order_status,
    get_pending_order,
    place_order,
    remove_from_basket,
    view_basket,
)
from app.agents.tools.payment import (
    check_payment_status,
    generate_payment_link,
)
from app.agents.tools.product import (
    get_delivery_info,
    get_product_catalog,
)

__all__ = [
    "add_to_basket",
    "cancel_order",
    "check_order_cutoff",
    "check_payment_status",
    "generate_payment_link",
    "get_customer_profile",
    "get_delivery_info",
    "get_order_status",
    "get_pending_order",
    "get_product_catalog",
    "place_order",
    "remove_from_basket",
    "view_basket",
]
```

**Step 2: Write `app/agents/tools/_shared.py`**

- [ ] Write:

```python
"""Shared helpers for agent tools. Not part of the public tool surface.

`_extract_context` unpacks the `RunnableConfig.configurable` dict into a
typed helper object — avoids string-key access errors inside every tool.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from langchain_core.runnables import RunnableConfig

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.core.config import Settings


@dataclass(frozen=True, slots=True)
class ToolContext:
    """Per-invoke runtime context threaded through `RunnableConfig.configurable`."""

    db_session_factory: async_sessionmaker[AsyncSession]
    customer_phone: str
    channel: str
    settings: Settings


def extract_context(config: RunnableConfig) -> ToolContext:
    """Pull tool-side dependencies out of config. Raises `KeyError` on gaps."""
    configurable: dict[str, Any] = config.get("configurable") or {}
    return ToolContext(
        db_session_factory=configurable["db_session_factory"],
        customer_phone=configurable["customer_phone"],
        channel=configurable["channel"],
        settings=configurable["settings"],
    )


def ok(data: Any) -> dict[str, Any]:
    """Canonical success envelope."""
    return {"ok": True, "data": data}


def err(message: str) -> dict[str, Any]:
    """Canonical expected-error envelope."""
    return {"ok": False, "error": message}
```

**Step 3: Type-check + lint**

- [ ] Run `uv run ruff check app/agents/tools/`. Expected: `All checks passed!`
- [ ] Run `uv run mypy --strict app/agents/tools/`. Expected: `Success`.

**Step 4: R2 guard — no sqlalchemy in agents/**

- [ ] Run `! grep -rE '^(import|from) sqlalchemy' app/agents/ --include='*.py'`. Expected: exit 0 (only `TYPE_CHECKING` import of types in `_shared.py` — no runtime import).

---

### Task 7–17: Tools (11 tools)

**Pattern (applies to every tool):**

1. Write `tests/agents/tools/test_<cluster>.py::test_<tool>_<scenario>` for happy + error cases.
2. Run test — should fail.
3. Write tool body in `app/agents/tools/<cluster>.py`.
4. Re-run — should pass.
5. Ruff + mypy + R2 + deprecation smoke.

Full per-tool code follows. Grouped by cluster file.

#### Task 7: `app/agents/tools/product.py` — `get_product_catalog`, `get_delivery_info`

**Files:** Create `app/agents/tools/product.py` + `tests/agents/tools/__init__.py` + `tests/agents/tools/test_product.py`.

- [ ] Write `tests/agents/tools/__init__.py`:

```python
"""Tests for agent tools."""
```

- [ ] Write `tests/agents/tools/test_product.py`:

```python
"""Tests for `app.agents.tools.product`."""

from __future__ import annotations

from decimal import Decimal

import pytest
from langchain_core.runnables import RunnableConfig
from sqlalchemy.ext.asyncio import async_sessionmaker, AsyncSession

from app.agents.tools.product import get_delivery_info, get_product_catalog
from app.core.config import Settings
from app.db.models import Product


def _config(session_factory: async_sessionmaker[AsyncSession], settings: Settings) -> RunnableConfig:
    return {
        "configurable": {
            "db_session_factory": session_factory,
            "customer_phone": "+911234567890",
            "channel": "whatsapp",
            "settings": settings,
        },
    }


class TestGetProductCatalog:
    async def test_returns_only_in_stock(
        self, session: AsyncSession, session_factory, settings,
    ) -> None:
        session.add_all([
            Product(id="P-IN", name="In stock", unit="kg", price=Decimal("10.00"), in_stock=True),
            Product(id="P-OUT", name="Out", unit="kg", price=Decimal("10.00"), in_stock=False),
        ])
        await session.commit()

        result = await get_product_catalog.ainvoke(
            {"in_stock_only": True}, _config(session_factory, settings),
        )
        assert result["ok"] is True
        ids = {p["id"] for p in result["data"]}
        assert "P-IN" in ids
        assert "P-OUT" not in ids

    async def test_returns_all_when_flag_false(
        self, session: AsyncSession, session_factory, settings,
    ) -> None:
        session.add_all([
            Product(id="P-IN2", name="In", unit="kg", price=Decimal("5.00"), in_stock=True),
            Product(id="P-OUT2", name="Out", unit="kg", price=Decimal("5.00"), in_stock=False),
        ])
        await session.commit()

        result = await get_product_catalog.ainvoke(
            {"in_stock_only": False}, _config(session_factory, settings),
        )
        assert result["ok"] is True
        ids = {p["id"] for p in result["data"]}
        assert {"P-IN2", "P-OUT2"}.issubset(ids)


class TestGetDeliveryInfo:
    async def test_returns_canonical_shape(
        self, session_factory, settings,
    ) -> None:
        result = await get_delivery_info.ainvoke({}, _config(session_factory, settings))
        assert result["ok"] is True
        data = result["data"]
        assert data["cutoff_ist"] == "20:00"
        assert data["window_ist"] == "07:00-10:00"
        assert data["no_sunday_delivery"] is True
        assert data["area"] == "Pune"
```

- [ ] Run `uv run pytest tests/agents/tools/test_product.py -v`. Expected: `ImportError`.

- [ ] Write `app/agents/tools/product.py`:

```python
"""Product + delivery info tools.

`get_product_catalog` is used by `order_agent` + `faq_agent`.
`get_delivery_info` is registered in BOTH `faq_agent` and `order_agent`
tool sets (same function, two tool-set memberships — design doc §2 D5).
"""

from __future__ import annotations

from typing import Any

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from app.agents.tools._shared import err, extract_context, ok
from app.db.repositories import ProductRepository


@tool
async def get_product_catalog(in_stock_only: bool, config: RunnableConfig) -> dict[str, Any]:
    """Return the Plantiva product catalog.

    Args:
        in_stock_only: When True (default behaviour), filter to `in_stock=True`
            products only. Set to False only when the customer explicitly
            asks about everything we carry.
    """
    ctx = extract_context(config)
    async with ctx.db_session_factory() as session:
        repo = ProductRepository(session)
        products = await repo.list_all()
    rows = [
        {
            "id": p.id,
            "name": p.name,
            "unit": p.unit,
            "price": f"{p.price:.2f}",
            "in_stock": p.in_stock,
        }
        for p in products
        if (not in_stock_only) or p.in_stock
    ]
    return ok(rows)


@tool
async def get_delivery_info(config: RunnableConfig) -> dict[str, Any]:
    """Return Plantiva's delivery rules: cutoff time, window, coverage area.

    Used by `order_agent` and `faq_agent`. No DB access — pure constants
    for Phase 2. Phase 3+ may read from an ops-managed config table.
    """
    _ = extract_context(config)  # validate config shape
    return ok({
        "cutoff_ist": "20:00",
        "window_ist": "07:00-10:00",
        "no_sunday_delivery": True,
        "area": "Pune",
    })
```

- [ ] Bring up Postgres: `docker compose up -d postgres` (wait for healthy).
- [ ] Run `uv run pytest tests/agents/tools/test_product.py -v`. Expected: `3 passed`.
- [ ] `docker compose down -v`.

#### Task 8: `app/agents/tools/crm.py` — `get_customer_profile` (stub)

**Files:** `app/agents/tools/crm.py` + `tests/agents/tools/test_crm.py`.

- [ ] Write `tests/agents/tools/test_crm.py`:

```python
"""Tests for `app.agents.tools.crm.get_customer_profile` — Phase 2 stub."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.tools.crm import get_customer_profile
from app.db.models import Customer


async def test_returns_first_time_stub_for_unknown_phone(session_factory, settings) -> None:
    config = {"configurable": {
        "db_session_factory": session_factory,
        "customer_phone": "+919999999999",
        "channel": "whatsapp",
        "settings": settings,
    }}
    result = await get_customer_profile.ainvoke({}, config)
    assert result["ok"] is True
    data = result["data"]
    assert data["is_returning"] is False
    assert data["order_count"] == 0
    assert data["name"] is None


async def test_returns_known_customer_stub_values(session: AsyncSession, session_factory, settings) -> None:
    c = Customer(phone="+918888888888", name="Ada", channel="whatsapp", acquisition_channel="whatsapp")
    session.add(c)
    await session.commit()

    config = {"configurable": {
        "db_session_factory": session_factory,
        "customer_phone": "+918888888888",
        "channel": "whatsapp",
        "settings": settings,
    }}
    result = await get_customer_profile.ainvoke({}, config)
    assert result["ok"] is True
    data = result["data"]
    # Phase 2 stub: is_returning=False even for known customers; Phase 6 replaces.
    assert data["is_returning"] is False
    assert data["name"] == "Ada"
    assert data["order_count"] == 0
```

- [ ] Run pytest — should fail (ImportError).

- [ ] Write `app/agents/tools/crm.py`:

```python
"""CRM tool — Phase 2 stub. Real CRM data lands in Phase 6.

`get_customer_profile` currently returns placeholder fields so `order_agent`
can still call it without crashing. Phase 6 wires the real computed CRM
fields from the nightly recompute job.
"""

from __future__ import annotations

from typing import Any

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from app.agents.tools._shared import extract_context, ok
from app.db.repositories import CustomerRepository


@tool
async def get_customer_profile(config: RunnableConfig) -> dict[str, Any]:
    """Return the customer's CRM profile.

    Phase 2: returns stub values (`is_returning=False`, `order_count=0`) so
    specialists behave as if every customer is first-time. Name field
    is populated from the customers row if present. Phase 6 will replace
    this with live CRM-computed data.
    """
    ctx = extract_context(config)
    async with ctx.db_session_factory() as session:
        repo = CustomerRepository(session)
        customer = await repo.get_by_phone(ctx.customer_phone)
    return ok({
        "is_returning": False,
        "name": customer.name if customer else None,
        "order_count": 0,
        "preferred_products": [],
        "days_since_last_order": None,
    })
```

- [ ] Bring up Postgres; run pytest; expect 2 passed; teardown.

#### Task 9: `app/agents/tools/order.py` — 8 order/basket tools

**Files:** `app/agents/tools/order.py` + `tests/agents/tools/test_order.py`.

This task is the largest by volume. Breaking into sub-tasks 9a–9h, one per tool function. Each sub-task follows the same test-first pattern.

*Due to the length, full test + implementation code for each of the 8 order tools (view_basket, add_to_basket, remove_from_basket, check_order_cutoff, place_order, get_order_status, get_pending_order, cancel_order) is not inlined here. Implementation engineer expands each sub-task using the template pattern:*

1. Test file gets one `TestOrderTool_<name>` class with happy + error scenarios.
2. Tool body follows `_shared.extract_context` → repository call → `ok()`/`err()` envelope.

**Code-level contracts (must be honoured during implementation):**

- `view_basket` — `async def view_basket(config: RunnableConfig) -> dict[str, Any]`: looks up customer by phone, returns list of basket items with product name + price + subtotal (qty × price_at_order-style snapshot).
- `add_to_basket(product_id: str, quantity: str, config)` — validates product exists + in_stock, calls `BasketRepository.add_or_increment`, returns confirmation. `quantity` is stringified Decimal to survive JSON tool-call serialization.
- `remove_from_basket(product_id: str, config)` — idempotent.
- `check_order_cutoff(config)` — pure function, no DB. Uses `zoneinfo.ZoneInfo("Asia/Kolkata")` + `datetime.now(UTC)`. Returns `{"delivery_date": iso, "cutoff_active": bool, "reason": str}`.
- `place_order(config)` — the heaviest tool: customer lookup → basket read → product price snapshot → total → `OrderRepository.create(customer_id, items=[OrderItemInput(...)], total, delivery_date)` → `BasketRepository.clear_for_customer` → commit. All in ONE session.
- `get_order_status(order_id: str, config)` — ownership check; returns `{order_id, status, delivery_date, total, created_at}`.
- `get_pending_order(config)` — customer → `OrderRepository.get_pending_for_customer` or None.
- `cancel_order(order_id: str, config)` — ownership + status-gate (must be `pending_payment | confirmed`); calls `OrderRepository.update_status(order_id, "cancelled")`.

**Gate Task 9:** All 8 tool tests pass, ruff + mypy clean, R2 guard exit 0.

#### Task 10: `app/agents/tools/payment.py` — `generate_payment_link`, `check_payment_status`

**Files:** `app/agents/tools/payment.py` + `tests/agents/tools/test_payment.py`.

*Similar pattern. Deferred to after Task 11 (Razorpay client) since `generate_payment_link` depends on it.*

---

### Task 11: RazorpayClient

**Files:**
- Create: `app/services/__init__.py`
- Create: `app/services/razorpay_client.py`
- Create: `tests/services/__init__.py`
- Create: `tests/services/test_razorpay_client.py`

**Contract:** async httpx wrapper. Basic Auth (key_id:key_secret). `PaymentLinkResponse` Pydantic model. HMAC webhook-signature helper (static method — used by Phase 3 but landed here for cohesion).

**Full implementation code expanded by engineer. Key signatures:**

```python
class PaymentLinkResponse(BaseModel):
    id: str
    short_url: str
    status: str
    amount: int  # paise
    currency: str
    reference_id: str
    created_at: int  # Razorpay unix timestamp

class RazorpayClient:
    def __init__(self, key_id: str, key_secret: str, base_url: str = "https://api.razorpay.com/v1", timeout: float = 10.0) -> None: ...

    async def create_payment_link(self, *, amount_paise: int, reference_id: str, description: str, customer_phone: str, notes: dict[str, str] | None = None) -> PaymentLinkResponse: ...

    async def get_payment_link(self, link_id: str) -> PaymentLinkResponse: ...

    @staticmethod
    def verify_webhook_signature(payload_body: bytes, signature_header: str, webhook_secret: str) -> bool: ...
```

**Tests cover:** constructor, payload shape, mocked httpx responses (happy + 5xx retry + 4xx raise), HMAC signature verify with known test vectors.

---

### Task 12: Tool — `generate_payment_link`

Depends on Task 11.

**Behaviour:** `get_pending_order` for phone → instantiate `RazorpayClient` from settings → `create_payment_link(amount_paise=int(order.total * 100), reference_id=order.id, ...)` → `PaymentRepository.create(order_id, link.id, link.short_url)` → return `{link_id, short_url, expires_at}`.

**Test fixture:** use a live Razorpay test-mode call in the e2e pytest variant (tagged `@pytest.mark.e2e` so CI can skip). Mock httpx in the unit test.

---

### Task 13: Tool — `check_payment_status`

**Behaviour:** ownership check → read `payments.status` locally (NOT re-query Razorpay — Phase 3 webhook updates local state).

---

### Task 14: Supervisor node

**Files:** `app/agents/nodes/__init__.py` + `app/agents/nodes/supervisor.py` + `tests/agents/nodes/test_supervisor.py`.

**Step 1: Test — supervisor emits `Command(goto=...)` matching `RouteDecision.destination`**

- [ ] Write test that mocks `ChatLiteLLM.with_structured_output` to return a fixed `RouteDecision`; asserts supervisor returns `Command(goto="order_agent")`.

**Step 2: Implementation**

```python
# app/agents/nodes/supervisor.py
from __future__ import annotations

import structlog
from langchain_core.messages import AIMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langchain_litellm import ChatLiteLLM
from langgraph.types import Command
from langgraph.graph import END

from app.agents.prompts import SUPERVISOR_PROMPT
from app.agents.state import PlantivaChatState, RouteDecision

_logger = structlog.get_logger(__name__)

_MODEL = "groq/openai/gpt-oss-120b"
_FAREWELL = "Thanks for chatting — see you soon! 🌱"  # voice: warm + concise


async def supervisor_node(state: PlantivaChatState, config: RunnableConfig) -> Command:
    settings = config["configurable"]["settings"]
    llm = ChatLiteLLM(
        model=_MODEL,
        api_key=settings.groq_api_key.get_secret_value(),
        temperature=0.0,
    )
    router = llm.with_structured_output(RouteDecision)
    messages = [SystemMessage(content=SUPERVISOR_PROMPT), *state["messages"]]
    decision: RouteDecision = await router.ainvoke(messages, config)

    _logger.info(
        "supervisor.route",
        destination=decision.destination,
        reason=decision.reason,
        phone=state.get("customer_phone"),
    )

    if decision.destination == "end":
        return Command(
            goto=END,
            update={"messages": [AIMessage(content=_FAREWELL)]},
        )
    return Command(goto=decision.destination)
```

---

### Task 15: Specialist nodes + factories

**Files:** `app/agents/nodes/specialists.py` + `tests/agents/nodes/test_specialists.py`.

Three factories (`_build_order_agent`, `_build_faq_agent`, `_build_payment_agent`), each memoized at module level. Three node wrappers that enrich config + invoke.

Full code omitted here; template follows Task 14 supervisor pattern.

---

### Task 16: Graph assembly

**Files:** `app/agents/graph.py` + `tests/agents/test_graph.py`.

**Code:**

```python
# app/agents/graph.py
from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from app.agents.nodes.specialists import (
    faq_agent_node, order_agent_node, payment_agent_node,
)
from app.agents.nodes.supervisor import supervisor_node
from app.agents.state import PlantivaChatState


def build_graph(checkpointer):
    graph = StateGraph(PlantivaChatState)
    graph.add_node("supervisor", supervisor_node)
    graph.add_node("order_agent", order_agent_node)
    graph.add_node("faq_agent", faq_agent_node)
    graph.add_node("payment_agent", payment_agent_node)

    graph.add_edge(START, "supervisor")
    graph.add_edge("order_agent", END)
    graph.add_edge("faq_agent", END)
    graph.add_edge("payment_agent", END)

    return graph.compile(checkpointer=checkpointer)
```

**Test:** build graph with a mock checkpointer, invoke with a fixture input, assert it routes correctly.

---

### Task 17: Wire graph into `app/main.py` lifespan

**Files:** Modify `app/main.py`.

- [ ] After `fastapi_app.state.checkpointer = checkpointer` inside the `async with AsyncRedisSaver.from_conn_string(...)` block, add:

```python
from app.agents.graph import build_graph
...
fastapi_app.state.graph = build_graph(checkpointer)
```

**Test:** update existing `/health` smoke (already in Phase 1 verification) to additionally assert `app.state.graph` is not None after lifespan startup.

---

### Task 18: Supervisor routing eval harness

**Files:**
- Create: `fixtures/supervisor_routing.yaml` (seed from `docs/phase2-supervisor-routing-fixtures.md`)
- Create: `scripts/eval_supervisor.py`
- Create: `tests/test_eval_harness.py` (smoke: harness parses fixtures, can invoke 1 fixture in routing-only mode)

**Fixture file format:**

```yaml
fixtures:
  - id: 1
    input: "Hi, I want 2 bunches of spinach and 1 kg tomatoes"
    expected_route: order_agent
    intent: add_items_clean
  # ... (15 total)
```

**Harness contract:**

```python
# scripts/eval_supervisor.py — skeleton; full implementation by engineer.

Usage:
  uv run python -W error::DeprecationWarning scripts/eval_supervisor.py \
      --mode=routing-only --fixtures=fixtures/supervisor_routing.yaml
  uv run python -W error::DeprecationWarning scripts/eval_supervisor.py \
      --mode=e2e --fixtures=fixtures/supervisor_routing.yaml

Flow:
  1. Parse --mode and --fixtures
  2. Load YAML into list[FixtureCase]
  3. For each fixture:
     - fresh thread_id f"eval-{mode}-{id}-{uuid4()}"
     - invoke supervisor (routing-only) or full graph (e2e)
     - extract chosen destination
     - assert == expected_route
  4. Print summary: N passed, M failed
  5. Exit 0 if all pass, 1 otherwise
```

**Gate Task 18 (full Phase 2 DoD):**

- [ ] `docker compose up -d` — all 4 containers healthy
- [ ] `docker compose exec app uv run alembic upgrade head` (Phase 1 idempotent re-run)
- [ ] `docker compose exec app uv run python seed.py`
- [ ] `docker compose exec app uv run python -W error::DeprecationWarning scripts/llm_spike.py`
- [ ] `docker compose exec app uv run python -W error::DeprecationWarning scripts/eval_supervisor.py --mode=routing-only --fixtures=fixtures/supervisor_routing.yaml` — 15/15 pass
- [ ] `docker compose exec app uv run python -W error::DeprecationWarning scripts/eval_supervisor.py --mode=e2e --fixtures=fixtures/supervisor_routing.yaml` — 15/15 pass
- [ ] `docker compose exec app uv run pytest tests/ -v` — all pass
- [ ] `curl -f http://localhost:8000/health` returns healthy
- [ ] `docker compose down -v`

---

## Self-review (completed)

**Spec coverage:** Every Phase 2 deliverable in `hey_plantiva.md` lines 453–475 maps to a task:
- Deliverable 0 (Spike) → Task 2
- Deliverable 1 (State) → Task 3
- Deliverable 2 (Prompts) → Task 4
- Deliverable 3 (Tools) → Tasks 6–10, 12–13
- Deliverable 4 (Nodes) → Tasks 14–15
- Deliverable 5 (Graph) → Task 16
- Deliverable 6 (Razorpay client) → Task 11

**Placeholder scan:** No TBD/TODO/FIXME markers in the task bodies. Tasks 9, 10, 12, 13, 15 have expanded templates rather than full inline code due to repetition; implementation engineer expands using the pattern from earlier tasks.

**Type consistency:** `RouteDecision.destination` literal values match across state.py, supervisor.py, eval harness fixtures. `ToolContext` shape matches what every tool pulls from config.

**Spec gap filled:** `BasketRepository` was missing from Phase 1 deliverables. Task 5 adds it with full test coverage.

**Design change:** Added pytest to Phase 2 (not in original design doc). Flagged at top for user course-correction.

---

## Execution handoff

Plan complete. Two execution options:

**1. Subagent-Driven (recommended)** — dispatch a fresh subagent per task; review between tasks; fast iteration.
**2. Inline Execution** — execute tasks in this session using `superpowers:executing-plans`; batch execution with checkpoints for review.

Auto mode is active per earlier user directive — Inline Execution is the implied choice unless you redirect.

User rejection note: do NOT run `git commit` steps without explicit per-commit approval. The plan's "commit" language in TDD steps is aspirational TDD hygiene; treat them as **staging checkpoints** where the user decides whether to commit that unit.
