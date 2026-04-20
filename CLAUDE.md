# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Repository state

**This is a greenfield repo.** As of this CLAUDE.md, only two documents exist:
- `hey_plantiva.md` — the full build specification (8 phases, architecture, schema, tools, prompts).
- `AGENTS.md` — workflow and verification contract. Its "Mechanical Overrides" section is binding.

No `app/`, `pyproject.toml`, `compose.yml`, or migrations exist yet. Every phase will be written from scratch against the spec — do not invent structure that contradicts `hey_plantiva.md`. When starting a new phase, re-read the relevant section of the spec before writing code.

## What is being built

"Hey, Plantiva!" — a conversational ordering system for a hydroponic vegetable seller in Pune. Customers order by 8 PM IST via WhatsApp or a web widget; delivery is next morning. All orders are prepaid via Razorpay. The system replaces a manual WhatsApp/phone flow.

## Architecture (5 layers)

```
Channels → Gateway → Intelligence → Services → Data
```

- **Channels** — WAHA (WhatsApp HTTP API, Docker) and an embeddable web widget (WebSocket). Both feed the same graph; agents never know which channel the input came from.
- **Gateway** — FastAPI. Webhook routes (`/webhook/whatsapp`, `/webhook/razorpay`) return `200` immediately and process in `BackgroundTasks` to avoid WAHA timeouts during 3–4 s Claude inference. `/internal/*` routes are shared-secret + localhost-firewalled.
- **Intelligence** — LangGraph with a supervisor routing one user turn to exactly one specialist (`order_agent | faq_agent | payment_agent | end`) via structured output + `Command(goto=...)`. Each specialist is a `langchain.agents.create_agent` with a focused tool set; graph terminates after one specialist run. Next user turn restarts at supervisor with history from Redis.
- **Services** — `order` (owns the 8 PM IST cutoff rule, incl. no-Sunday-delivery), `payment` (Razorpay Payment Links + HMAC verification), `CRM` (nightly batch, computes `new|active|at_risk|churned`), `notification` (reminder/confirm/reengagement via WAHA `sendText`), `scheduler` (APScheduler in the FastAPI process, 4 cron jobs).
- **Data** — PostgreSQL (full schema from Phase 1; `price_at_order` is a deliberate denormalization so billing reflects what the customer saw). Redis Stack (RedisJSON + RediSearch required — the LangGraph `AsyncRedisSaver` checkpointer indexes against them). Redis holds **only** conversation checkpoints; it is not a query cache.

### Load-bearing architectural invariants

These are easy to violate accidentally — be explicit about them when editing:

- **Graph state is minimal.** `messages`, `customer_phone`, `channel` only. Order/basket/CRM data lives in Postgres; tools read/write it. Do not stuff business data into state.
- **Customer identity flows via `RunnableConfig.configurable`, not state.** Each specialist node enriches config with `customer_phone` before invoking its sub-graph. Tools pull it from config.
- **`thread_id` = phone number for WhatsApp, session UUID for web.** This is how the checkpointer resumes history.
- **Repository pattern is hard.** No SQLAlchemy imports outside `app/db/`. All tools call repositories.
- **Razorpay webhook HMAC verification is security-critical.** Skipping it lets anyone POST fake payment confirmations and transition orders to `confirmed`. Verify `X-Razorpay-Signature` before any state transition.
- **Phase 2 Deliverable 0 capability spike is a hard gate.** No specialist node may be written against the LLM binding until `scripts/llm_spike.py` passes all three assertions (basic completion, tool call, structured output) under `python -W error::DeprecationWarning` — or a documented bypass is active.
- **If the spike fails any assertion, the Layer 3 "LLM provider notes" bypass decision tree activates — no silent patches.** The chosen bypass path is recorded in `docs/phase2_spike_result.md` and referenced from the Phase 2 DoD checklist on every subsequent commit until the spike passes natively.

## Non-negotiables (from `hey_plantiva.md`)

Every phase must satisfy these — they are not suggestions:

- Python ≥3.11, `mypy --strict` clean, type hints on every function signature.
- Pinned dependency versions, lockfile committed. Pins live in the spec's "Core technical stack" table — use them verbatim unless the dependency-intelligence gate in `AGENTS.md` justifies a change.
- **Zero deprecation warnings** on import or runtime. This is enforced.
- SQLAlchemy 2.x **async only** — no legacy sync patterns.
- Pydantic v2 only — no v1 compatibility mode.
- FastAPI `lifespan` context manager — never the deprecated `on_event`.
- Alembic migrations from day one. No raw SQL in production paths.
- Structured JSON logging. No `print()` in production code paths.
- Secrets via env vars only; never hardcoded, never logged (`GROQ_API_KEY`, `RAZORPAY_KEY_SECRET`, `WAHA_API_KEY`).
- LLM binding: `langchain-litellm>=0.6.4,<0.7` + `litellm>=1.83.9,<2.0` (HARD floor `>=1.83.0` — March 2026 supply-chain incident, see `hey_plantiva.md` Core stack footnote). Model string `groq/openai/gpt-oss-120b`, pinned exactly, no aliases in production.

## Phase gating

The spec defines 8 phases. **Do not start phase N+1 until phase N passes its "Definition of done."**

| # | Phase | Shippable |
|---|---|---|
| 1 | Foundation (Docker Compose, schema, repos, `/health`, seed) | No |
| 2 | Conversation engine (graph, tools, prompts — Python-invocable only) | No |
| 3 | WhatsApp + Payments (first real milestone) | Yes |
| 4 | Voice (Whisper transcription, Hindi/Marathi/English) | Yes |
| 5 | Scheduler (APScheduler, 3 notifications) | Yes |
| 6 | CRM (nightly recompute, real `get_customer_profile`, re-engagement) | Yes |
| 7 | Web widget (WebSocket, voice via Web Audio API) | Yes |
| 8 | Staff dashboard (HTTP Basic, ops + CRM tabs) | Yes |
| 9 | MCP Server (read-only tools for Claude Desktop + partners, requires Phase 6) | No — internal / partner only |

## Verification commands

**The repo does not yet have a build system.** Once Phase 1 lands, verification will be project-native. The spec and `AGENTS.md` anchor to this shape — update this section when Phase 1 pins the exact commands:

```bash
# Expected after Phase 1 (run from repo root, or backend/ if split):
uv run ruff check .
uv run mypy --strict app/
uv run alembic upgrade head
uv run python -m pytest tests/ -v

# Health check once services are up:
docker compose up -d
curl -f http://localhost:8000/health   # returns green on postgres, redis, waha, version
```

**Mandatory behavior (from `AGENTS.md`):**
- Never report success based only on file edits. Run the verification commands and paste the actual output.
- If full test execution is too expensive for a targeted change, run the narrowest valid verification and state explicitly what was not run.
- Run verification for each affected scope when a change crosses services/runtimes.
- If a verifier is not configured for the current phase, state that explicitly — do not silently skip.

## Working with `AGENTS.md`

`AGENTS.md` extends default behavior with binding rules. The ones most likely to bite:

- **Plan mode default** — enter plan mode for any non-trivial task (3+ steps, architectural decisions, multi-file edits, refactors, dependency changes, security/auth/data work). Use the plan sections listed in `AGENTS.md` ("Plan output format").
- **Dependency intelligence gate** — every new/upgraded/replaced package requires the full "Dependency review" block (see `AGENTS.md`) before implementation. `Latest-version validation: verified` or `blocked` must be stated. No `latest`, no floating majors. Do not add a dependency when the existing stack solves the problem.
- **Phase all non-trivial work** — max 5 files per phase, finish one, verify, wait for approval before the next.
- **Re-read before editing** — after 10+ messages or any long gap, re-read the file immediately before editing. Never edit from memory.
- **File read limits** — chunk reads of files >500 LOC; each read <2000 lines.
- **No semantic assumptions** — for any rename/signature change, search separately for direct calls, type references, barrel files, re-exports, tests, mocks, fixtures, docs. One grep is never enough.
- **Cleanup before refactor** — on files >300 LOC, first commit removing unused imports, dead exports, debug logs, unreachable code, before the structural change.

## Task management

Per `AGENTS.md`:
- Plans live in `tasks/todo.md` (create it when you start work) with checkable items.
- Corrections from the user get distilled into `tasks/lessons.md` as rules-for-self.
- Large/cross-cutting work uses `PLANS.md` as a living execution document.

## Delivery footer (MANDATORY)

Every substantive response MUST end with this exact footer — both the `/init` args and `AGENTS.md` require it. The `/init` args take precedence (they extend the `AGENTS.md` version):

```
Is it patch work: yes / no
Did you use skills: Yes (which skill) / no (Why?)
Did you write test cases and run them: Yes / no (if no, why?)
Did you document changes: Yes / no (if no, why?)
Sequential-thinking: used / blocked / not required
Web search: used / blocked / not required
Validation run: yes / no (if no, why?)
Blockers: <explicit list or `none`>
Residual risks: <explicit list or `none`>
```

Rules:
- `Is it patch work` is `no` by default for code tasks. A `yes` response must be reworked before delivery.
- `Skills` — check and load before any code task. Claiming `no` requires an explicit reason (no matching skill, or purely conceptual).
- `Test cases` — written AND executed for every code change. "Not asked" is not an acceptable reason.
- `Documentation` — covers every public interface, config change, and non-obvious decision.
- `Web search` — `used` is required for dependency selection, version pinning, framework behavior, changelogs, deprecation status. `not required` is never valid for version-sensitive work.
- `Validation run` — `yes` only if tests/lint/type-checks/build/runtime verification actually executed and passed.
- `Blockers` — concrete and specific. "Environment unknown" is not acceptable; name what exactly is unknown and what would resolve it.
- `Residual risks` — `none` only when every path has been verified end-to-end.
- No field may be left blank. No substantive response may omit the footer.

## External integrations

| Service | Purpose | Auth |
|---|---|---|
| WAHA | Inbound webhook + outbound WhatsApp send | API key header |
| Groq API (via LiteLLM) | LLM inference (model `groq/openai/gpt-oss-120b`) | `GROQ_API_KEY` |
| Whisper (via Groq) | Voice transcription (Phase 4+, model `whisper-large-v3`) | `GROQ_API_KEY` |
| Razorpay | Payment Links API + webhook | Key ID + HMAC signature |
| MCP hosts (Claude Desktop, partners) | Read-only catalog/order/CRM tools (Phase 9) | Bearer `MCP_API_KEYS` |

## Source-of-truth order

When in doubt about what to build:
1. `hey_plantiva.md` — architecture, schema, tools, prompts, phase scope.
2. `AGENTS.md` — workflow, verification, dependency gate, footer.
3. This `CLAUDE.md` — synthesis and navigation hints.

If any of the three conflict, `hey_plantiva.md` wins on what; `AGENTS.md` wins on how.
