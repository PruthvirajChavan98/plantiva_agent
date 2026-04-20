# Phase 2 — Conversation Engine — Design Spec

**Date:** 2026-04-19
**Status:** Approved for implementation planning
**Supersedes:** None (first design doc for Phase 2)
**Anchors:** `hey_plantiva.md` lines 446–538 (Phase 2 scope + DoD); `hey_plantiva.md` lines 115–199 (Layer 3 Intelligence including the post-LLM-swap "LLM provider notes" subsection); `AGENTS.md` Mechanical Overrides (plan/verify discipline); `CLAUDE.md` load-bearing invariants.

## 1. Purpose

Phase 2 delivers the full LangGraph conversation engine: supervisor + three specialist ReAct agents + tools wired to Phase 1 repositories + a Razorpay client, all Python-invocable. No HTTP routes yet (those are Phase 3). A successful Phase 2 means a Python script can drive a multi-turn ordering conversation end-to-end against the Phase 1 Postgres + Redis stack.

## 2. Locked decisions

These 8 decisions were made during brainstorming (2026-04-19). Any change requires a new brainstorm pass.

### D1 — Execution order: spike first

Sub-phase 2a runs `scripts/llm_spike.py` against live Groq with the pinned `langchain-litellm 0.6.4` + `litellm 1.83.10` + `groq/openai/gpt-oss-120b` stack. Three assertions (basic completion, tool call, structured output with `method="json_schema"`). Outcome drives supervisor implementation choice. No specialist node is written until the spike's result is recorded in `docs/phase2_spike_result.md`.

### D2 — Tool → DB session DI: `RunnableConfig.configurable`

Each specialist node wrapper enriches `RunnableConfig.configurable` with `db_session_factory`, `customer_phone`, and `settings` before invoking its `create_agent`. Tools pull these from config via `RunnableConfig` parameter. No module-level state. No closures over globals. This matches how `customer_phone` already flows per `hey_plantiva.md` line 167.

### D3 — Supervisor routing path: primary `with_structured_output(method="json_schema")`

Supervisor uses `ChatLiteLLM(...).with_structured_output(RouteDecision, method="json_schema")` to emit a `RouteDecision` Pydantic model with a `destination: Literal["order_agent", "faq_agent", "payment_agent", "end"]` field. Routes with `Command(goto=destination)`.

Failure escalation (picked at runtime by sub-phase 2a spike):
1. **Primary** (default): `method="json_schema"` — Groq's native `response_format={"type":"json_schema","strict":true}` via LiteLLM
2. **Fallback A**: raw `response_format` passed via `extra_body` to `ChatLiteLLM.invoke()` + `RouteDecision.model_validate_json(response.content)`
3. **Fallback B** (last resort): supervisor emits plain text `ROUTE: <destination>\n\n<reason>`. Regex extracts destination. Parse failure → `destination="end"`

Chosen path is recorded in `docs/phase2_spike_result.md` and referenced by `CLAUDE.md` load-bearing invariant.

### D4 — Cancellation: `cancel_order` tool added to order_agent

Adds to `order_agent`'s tool set: `cancel_order(order_id: str) -> dict`. Valid transitions: `pending_payment → cancelled`, `confirmed → cancelled`. Raises `ValueError` if attempted on `packed` or `delivered`. Raises `LookupError` if order not found or not owned by the current `customer_phone`.

### D5 — Greeting + multi-intent routing

- **Bare greetings** ("Hi", "Hello", "नमस्कार", etc.) → supervisor routes to `order_agent`. Order agent opens with a personalized pitch using `get_customer_profile` (returning-customer greeting differs from first-timer).
- **Multi-intent** messages (e.g., "Add spinach and tell me delivery time") → supervisor routes to the **primary action** (order wins over info, payment wins over order status).
- To make multi-intent usable, the single `get_delivery_info` function is registered in both `faq_agent`'s and `order_agent`'s tool sets. Same Python function, two tool-set memberships — not a copy.

### D6 — Prompt authoring + voice

All four prompts (`SUPERVISOR_PROMPT`, `ORDER_AGENT_PROMPT`, `FAQ_AGENT_PROMPT`, `PAYMENT_AGENT_PROMPT`) are drafted during Phase 2 execution by the implementing engineer (Claude Code). Voice spec:

- Warm, concise. No marketing fluff. No exclamations ("!!").
- INR with `₹` prefix for every price. Numbers with thousands separators if > 1000.
- Language-match the customer's input (Hindi/Marathi/English). Never switch languages mid-turn unless the customer does.
- Use `customer_name` when available. Fall back to "you" / equivalent when not.
- Never leak system internals: no tool names, no model names, no debug IDs, no internal status codes. Customer-facing status is always a human phrase ("your order is being packed").
- Acknowledge errors plainly. "Sorry, I couldn't process that — could you try again?" No blame-the-user phrasing.

Prompts are reviewed at Phase 2 Deliverable 2 verification gate before any specialist node is written against them.

### D7 — Eval harness: `scripts/eval_supervisor.py` with two modes

- `--mode=routing-only` — mocks specialist nodes. Tests supervisor classification in isolation. Fastest, runs without Phase 1 stack.
- `--mode=e2e` — full graph against Phase 1 Postgres + Redis. Each fixture gets a fresh `thread_id`.

Fixtures live in `fixtures/supervisor_routing.yaml`, seeded from `docs/phase2-supervisor-routing-fixtures.md` (15 entries). Fail-fast on first mismatch. Exit 0 ⇒ Phase 2 DoD item 5 passes. Summary report at end with per-fixture pass/fail.

Not a pytest. Standalone validator, runnable from host or `docker compose exec app uv run python scripts/eval_supervisor.py --mode=e2e`.

### D8 — Sub-phase boundaries

Phase 2 splits into 6 sub-phases, each ≤5 files, each with a verification gate per `AGENTS.md` Mechanical Override #2:

| Sub-phase | Purpose | Files |
|---|---|---|
| 2a | Capability spike | `scripts/llm_spike.py`, `docs/phase2_spike_result.md`, `.env.example` update for any new var the spike needs (probably none) |
| 2b | State + prompts | `app/agents/__init__.py`, `app/agents/state.py`, `app/agents/prompts.py` |
| 2c | Tools — domain cluster 1 | `app/agents/tools/__init__.py`, `app/agents/tools/product.py`, `app/agents/tools/order.py`, `app/agents/tools/crm.py` |
| 2d | Tools — cluster 2 + Razorpay | `app/agents/tools/payment.py`, `app/services/__init__.py`, `app/services/razorpay_client.py` |
| 2e | Nodes + graph | `app/agents/nodes/__init__.py`, `app/agents/nodes/supervisor.py`, `app/agents/nodes/specialists.py`, `app/agents/graph.py` |
| 2f | Eval harness | `scripts/eval_supervisor.py`, `fixtures/supervisor_routing.yaml` |

All four specialist nodes (supervisor + order + faq + payment) share `specialists.py` to keep sub-phase 2e under the cap. Internal class structure: one `_build_<role>_agent(settings, ...)` factory per specialist, plus a common `_enrich_config(state, base_config)` helper.

## 3. Architecture

```
User message (text from Phase 3 webhook OR direct Python invoke in Phase 2)
   │
   ▼
PlantivaChatState:
   messages: [HumanMessage, AIMessage, ...]
   customer_phone: "+91..."
   channel: "whatsapp" | "web"
   customer_name?: str | None
   │
   ▼
START ──► Supervisor node
              │
              │ RouteDecision{destination="order_agent"}
              │ Command(goto="order_agent")
              ▼
         order_agent node ──► (ReAct loop with tool calls) ──► END
         faq_agent node   ──► (ReAct loop with tool calls) ──► END
         payment_agent node ──► (ReAct loop with tool calls) ──► END
         end (farewell)   ──► END

Graph terminates after ONE specialist per user turn. Next turn restarts
at Supervisor with full message history loaded from Redis via
AsyncRedisSaver.
```

### thread_id semantics

- WhatsApp (Phase 3+): `thread_id = customer_phone` (E.164 normalized)
- Web widget (Phase 7+): `thread_id = session_uuid`
- Phase 2 direct Python invoke: caller chooses; eval harness uses `f"eval-{fixture_id}-{uuid4()}"` for isolation

### Specialist node wrapper pattern

```
async def order_agent_node(state: PlantivaChatState, config: RunnableConfig) -> Command:
    enriched_config = _enrich_config(state, config)
    agent = _build_order_agent()  # memoized per process
    result = await agent.ainvoke({"messages": state["messages"]}, enriched_config)
    return Command(goto=END, update={"messages": result["messages"]})
```

`_enrich_config` inserts `db_session_factory`, `settings`, `customer_phone`, `channel` into `config["configurable"]`. Tools receive this via their `config: RunnableConfig` parameter.

### Tool contract

Every tool:
- Accepts `config: RunnableConfig` as its last parameter
- Opens an `AsyncSession` via `db_session_factory` from config (one session per tool call; session scope is the tool)
- Uses repositories from `app.db.repositories` — no direct SQLAlchemy imports
- Returns a serializable dict (Pydantic model dumped or plain dict) with a canonical shape: `{"ok": True, "data": {...}}` on success or `{"ok": False, "error": "<human phrase>"}` on expected failure
- Raises (not returns) on unexpected failures; the specialist's ReAct loop catches exceptions via LangChain's tool-error handling and surfaces a generic phrase

### `Supervisor` decision schema

```python
class RouteDecision(BaseModel):
    destination: Literal["order_agent", "faq_agent", "payment_agent", "end"]
    reason: str  # short free-form; not user-facing; logged for eval debugging
```

Supervisor prompt constrains the LLM to emit only valid destinations. Structured-output contract enforces it at the schema level.

## 4. Data flow — one turn end-to-end

1. `graph.ainvoke({"messages": [HumanMessage(content=user_text)], "customer_phone": "+91...", "channel": "whatsapp"}, config={"configurable": {"thread_id": "+91..."}})`.
2. `AsyncRedisSaver` loads prior checkpoint for `thread_id`; messages list now contains full history.
3. Supervisor node executes. Calls `ChatLiteLLM.with_structured_output(RouteDecision, method="json_schema").ainvoke(messages, config)`. Emits `Command(goto=destination)`.
4. Selected specialist node wrapper runs. Enriches config. Invokes `create_agent` instance.
5. `create_agent`'s ReAct loop: LLM emits tool call(s) → each tool opens its own session, executes repository operations, returns dict → LLM reads tool result(s), optionally makes more tool calls, eventually emits a final `AIMessage`.
6. Wrapper returns `Command(goto=END, update={"messages": updated_list})`.
7. `AsyncRedisSaver` persists new checkpoint. Graph ends.
8. Return final AIMessage to caller.

## 5. Error handling

### Tool-level failures

- `LookupError` (order not found, customer not found) → tool catches, returns `{"ok": False, "error": "<phrase>"}`. LLM reads, generates human response.
- `ValueError` (invalid state transition, invalid quantity) → same pattern.
- `IntegrityError` (FK violation, unique conflict) → tool returns generic error; logs the technical detail at WARNING. Customer sees "Sorry, something went wrong with that — could you try again?"
- Unexpected exceptions → propagate out of tool. `create_agent`'s default error handler catches, feeds back to LLM as a tool-error message. LLM generates generic recovery.

### LLM-level failures

- Groq 429 (rate limit) → `ChatLiteLLM` retries 2× with exponential backoff built-in. If all retries fail, raise; caller (Phase 3 webhook handler) translates to a retry message.
- Groq 5xx → same retry pattern.
- Timeout (>30s per call) → raise. Phase 3 handler sends WhatsApp reply "Still thinking..." then retries once.

### Checkpoint failures

- Redis unreachable → fail the turn; log at ERROR. Customer retries manually. No partial state.
- Serialization failure (rare) → log, abort turn, return generic error.

### Parse failures on Fallback B (plain-text ROUTE)

- Regex match fails → `destination = "end"`. Log at WARNING with the full LLM output. Supervisor returns to END with a farewell message.

## 6. Testing (Phase 2 is pre-pytest per spec line 442)

| Gate | Command | Pass criterion |
|---|---|---|
| Static lint | `uv run ruff check .` | Exit 0 |
| Static types | `uv run mypy --strict app/ scripts/` | Exit 0 |
| Supply chain | `uv run pip-audit` | Exit 0 |
| Deprecation-free imports | `uv run python -W error::DeprecationWarning -c 'import app.agents.graph'` | Exit 0 |
| Capability spike | `uv run python -W error::DeprecationWarning scripts/llm_spike.py` | All 3 assertions pass (or bypass activated + documented) |
| Routing eval | `uv run python scripts/eval_supervisor.py --mode=routing-only` | 15/15 fixtures match expected destinations |
| E2E eval | `docker compose exec app uv run python scripts/eval_supervisor.py --mode=e2e` | 15/15 fixtures; order_agent successfully places an order (persisted to Postgres); payment_agent generates a real Razorpay test-mode link |
| Checkpoint persistence | Manual Python script: invoke graph twice with same `thread_id`; second invocation sees first turn's messages | Messages list carries over |

## 7. Phase 2 DoD (from `hey_plantiva.md` lines 528–535, reproduced here)

1. Python script can invoke the graph end-to-end against a test phone number
2. Order agent can build a basket, place an order, persist to Postgres
3. Payment agent generates a real Razorpay link against test credentials
4. FAQ agent answers product and delivery questions
5. Supervisor routes correctly across 10+ test conversations
6. Redis checkpoints persist across graph invocations (same thread_id resumes history)
7. `mypy --strict` passes on `app/agents/`
8. Capability spike (Deliverable 0) passes all three assertions under `python -W error::DeprecationWarning`, OR a bypass path from Layer 3 "LLM provider notes" is activated and documented in `docs/phase2_spike_result.md`. No node combines structured output with tool use or with streaming in a single call.

## 8. Risks + mitigations

| # | Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|---|
| R1 | Spike finds all 3 paths broken | Low | Critical | Escalate; fourth path = direct `httpx` against Groq OpenAI-compatible endpoint (bypasses LiteLLM). Re-plan Phase 2 from that point. |
| R2 | `langchain.agents.create_agent` API differs from spec expectation (e.g., tool binding signature) | Medium | High | Sub-phase 2e spot-test before writing all three specialists. Fall back to hand-rolled ReAct loop if `create_agent` has a blocking gap. |
| R3 | Multi-intent fixture #14 or greeting fixture #15 routes incorrectly | Medium | Low | Not a DoD blocker — DoD item 5 is "10+", we have 15; accepting 2 mismatches leaves 13/15 which passes. Document as known limitation. |
| R4 | Prompt drafts don't match brand voice | Medium | Medium | Explicit review gate at Phase 2 Deliverable 2. User reviews `SUPERVISOR_PROMPT`, `ORDER_AGENT_PROMPT`, etc. Re-draft on request. No specialist node lands until prompts approved. |
| R5 | `order_id` needs to pass from `place_order` tool output → next LLM turn's `generate_payment_link` tool input | Low | Medium | `place_order` returns `{"order_id": "PLT-00042", "total": "380.00", "delivery_date": "2026-04-20"}`. Specialist's LLM carries it in message context. Prompt explicitly instructs the specialist to quote the order ID in its reply and use it in follow-up tool calls. |
| R6 | Basket lifecycle on order placement | Low | High (billing correctness) | `place_order` tool DRAINS the customer's basket (delete basket_items for that customer) atomically with order creation. Same session. If order creation fails, basket is preserved. Contract documented in tool docstring + tested in e2e fixture. |
| R7 | Phone normalization inconsistency — E.164 from WAHA vs raw from eval harness | Low | Medium | Phase 2 trusts whatever the caller passes as `thread_id`. Phase 3 WAHA webhook handler normalizes to E.164 before invoke. Eval harness passes test strings. Not a Phase 2 correctness issue. |
| R8 | Razorpay Payment Links API call fails or returns unexpected shape | Medium | Medium | `razorpay_client.py` has a `PaymentLinkResponse` Pydantic model that validates the response. Failure → raise, specialist's LLM generates "Sorry, payment link could not be created right now." Real Razorpay test mode used in e2e eval so this is caught early. |
| R9 | `get_customer_profile` stub misleads Phase 2 agent behavior | Low | Low | Stub explicitly returns `{"is_returning": False, "order_count": 0}` so agents behave as first-time-customer. Phase 6 replaces with real CRM. Phase 2 prompt handles both cases (tests #15 greeting fixture validates). |
| R10 | LangGraph checkpointer indices drift between Phase 1 `asetup()` and Phase 2 actual use | Low | High | Spike run in sub-phase 2a also exercises a trivial checkpointer cycle (write + read back same state). Catches schema drift before specialist code is written. |

## 9. Out of scope (explicit)

- HTTP surfaces (webhook, websocket) — Phase 3+
- Voice transcription pipeline — Phase 4
- APScheduler cron jobs — Phase 5
- Real CRM recompute — Phase 6
- Web widget — Phase 7
- Staff dashboard — Phase 8
- MCP server — Phase 9
- Pytest suite — Phase 3 (per spec line 442)
- Production deployment config — Phase 3 Deliverable 6
- Customer-initiated cancellation UX polish (basic tool works; flow-level UX lands in Phase 3 as customers actually exercise it)

## 10. Dependencies on prior phases

- Phase 1 (Foundation) — MUST be complete. Phase 2 uses `AsyncRedisSaver` from Phase 1 lifespan, all four repositories from Phase 1, `app.core.config.Settings`, `app.core.logging.configure_logging`, `app.db.connection.create_engine` + `create_session_factory`.
- Phase 1 `/health` endpoint serves as the smoke test for Phase 2 e2e eval readiness (confirms Postgres + Redis are up).

## 11. Consumers / downstream phases

- Phase 3 (WhatsApp + Payments) consumes the Phase 2 graph via the WAHA webhook handler. `POST /webhook/whatsapp` invokes `graph.ainvoke`.
- Phase 4 (Voice) injects transcribed audio as `HumanMessage` into the same graph.
- Phase 6 (CRM) replaces the `get_customer_profile` stub with a real implementation — tool signature unchanged.
- Phase 7 (Web widget) uses the same graph with `thread_id = session_uuid`.
- Phase 9 (MCP) does NOT use the graph; it exposes repository-layer tools directly.

## 12. References

- `hey_plantiva.md` Phase 2 scope: lines 446–538
- `hey_plantiva.md` Layer 3 including LLM provider notes: lines 115–199
- `hey_plantiva.md` Phase 2 DoD: lines 528–535
- `AGENTS.md` Mechanical Overrides: full file
- `CLAUDE.md` non-negotiables + load-bearing invariants
- `docs/phase2-supervisor-routing-fixtures.md` — 15 routing fixtures (seeds `fixtures/supervisor_routing.yaml`)
- `tasks/todo.md` Phase 1 execution log (for gate-pattern reference)
- `memory/project_plantiva.md` — Phase 2 capability-spike gate, Groq mutual-exclusion rule

## 13. Open items

None at design time. Every decision listed in §2 is locked.

Implementation-time open items (not design gaps — expected discovery):
- Exact `langchain.agents.create_agent` signature confirmation (sub-phase 2e will verify)
- Tool-call-error handling shape in `create_agent` (may need custom error handler per specialist)
- Exact prompt wording (iterative during sub-phase 2b)
- Concrete fixture YAML format (Python-dict-of-dicts vs. YAML with `|` multiline strings)

These are working questions for the implementation plan, not gaps in this design.

## 14. Approval

Approved 2026-04-19 after brainstorming session. Proceed to `writing-plans` skill for implementation plan generation.
