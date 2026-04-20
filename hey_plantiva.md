# Hey, Plantiva! — Claude Code Handoff

> Complete build specification for the Plantiva conversational ordering system.
> Hand this document to Claude Code one phase at a time.

---

## About Plantiva

Plantiva is a hydroponic vegetable seller in Pune, India. Customers place orders
by 8 PM one day; delivery happens the next morning (7–10 AM). All orders are
prepaid. Current ordering flow is manual WhatsApp and phone calls.

This system — "Hey, Plantiva!" — automates ordering, payments, and customer
management through WhatsApp and a web widget, with voice and text support.

---

## Non-negotiables

These apply to every phase. No exceptions.

- Production-grade code, no patchwork or prototype shortcuts
- Pinned dependency versions, lock file committed
- Zero deprecation warnings on import or runtime
- Python 3.11 or higher
- SQLAlchemy 2.x async — never legacy sync patterns
- Pydantic v2 — never v1 compatibility mode
- FastAPI `lifespan` context manager — never deprecated `on_event`
- Alembic migrations from day one, no raw SQL in production paths
- Repository pattern — no SQLAlchemy imports outside `app/db/`
- Structured JSON logging — no `print()` in production code paths
- Secrets via environment variables only — never hardcoded, never logged
- Type hints on every function signature, `mypy --strict` clean

---

## Core technical stack

| Concern | Choice | Version pin |
|---|---|---|
| Language | Python | >=3.11 |
| Web framework | FastAPI | >=0.136,<0.137 |
| ASGI server | uvicorn | >=0.34,<0.35 |
| ORM | SQLAlchemy async | >=2.0,<2.1 |
| Migrations | Alembic | >=1.14,<2.0 |
| Config | pydantic-settings | >=2.7,<3.0 |
| Validation | Pydantic | >=2.10,<3.0 |
| HTTP client | httpx | >=0.28,<0.29 |
| Redis client | redis\[hiredis\] | >=5.2,<6.0 |
| Agent framework | langgraph | >=1.1,<2.0 |
| Agent prebuilts | langchain | >=1.0,<2.0 |
| Checkpointer | langgraph-checkpoint-redis | >=0.4.1,<0.5 |
| LLM SDK (LangChain adapter) | langchain-litellm | >=0.6.4,<0.7 |
| LLM provider SDK | litellm | >=1.83.9,<2.0 |
| Scheduler | APScheduler | >=3.11,<4.0 |

> **Supply-chain floor — `litellm>=1.83.0` is HARD.** Versions 1.82.7 and 1.82.8 were compromised with a malicious payload in March 2026 (sources: docs.litellm.ai/blog/security-update-march-2026, BerriAI/litellm#24518). Do not downgrade under any circumstance; Phase 1 `pip-audit` must enforce.

LLM model string: `groq/openai/gpt-oss-120b` (pinned exactly, no aliases in
production — the `openai/` segment is required by Groq's routing path).

---

## System architecture

Five layers, independently deployable.

```
Channels → Gateway → Intelligence → Services → Data
```

### Layer 1 — Channels

**WhatsApp via WAHA**
WAHA runs as a Docker container. Maintains the WhatsApp Web session, fires
webhooks to FastAPI on every inbound message. Only `chat` (text) and `audio`
(voice) message types are processed; everything else is ignored at the handler.

Outbound: FastAPI calls WAHA `POST /api/sendText` after agent replies.
For payment links, `sendLinkPreview` gives a richer card format.

**Web widget**
Embeddable JS widget on the Plantiva website. WebSocket connection to FastAPI
for streaming responses. Voice input via Web Audio API — records in-browser,
sends audio blob to FastAPI, transcribed server-side, enters same pipeline as
text. Stores `session_id` in `localStorage` for continuity across reloads.

### Layer 2 — Gateway (FastAPI)

Route groups:

```
POST /webhook/whatsapp           ← WAHA fires this
WS   /widget/chat                ← web widget connects here
POST /webhook/razorpay           ← Razorpay fires this on payment

GET  /staff/orders               ← tomorrow's packing list
POST /staff/orders/{id}/pack     ← mark order packed
POST /staff/orders/{id}/deliver  ← mark order delivered
GET  /staff/customers            ← CRM customer health view
GET  /staff/customers/{id}       ← individual customer profile

POST /internal/notify/reminder        ← scheduler: 7pm order reminder
POST /internal/notify/confirm         ← scheduler: 7am delivery alert
POST /internal/notify/reengagement    ← scheduler: at-risk customer re-engagement
POST /internal/crm/recompute          ← scheduler: nightly CRM stats refresh
```

Webhook routes return `200` immediately and process in `BackgroundTasks` — this
prevents WAHA timeouts when Claude inference takes 3–4 seconds.

Internal routes (`/internal/*`) are firewall-restricted to localhost and
protected by a shared secret header.

### Layer 3 — Intelligence (LangGraph)

**Graph topology:**

```
START → Supervisor → Order Agent    → END
                  → FAQ Agent      → END
                  → Payment Agent  → END
                  → END (farewell)
```

One specialist per user turn. Supervisor classifies intent via structured output
and routes with `Command(goto=...)`. Chosen specialist runs its ReAct loop
(multiple tool calls internally), then the graph terminates. Next user message
restarts at the supervisor with full history loaded from Redis.

**Supervisor** — routes with structured output. Destinations:
`order_agent | faq_agent | payment_agent | end`. Adds no messages to state —
it only decides.

**Order Agent tools:**
- `get_customer_profile` — CRM context for personalisation (returning? preferred products?)
- `get_product_catalog`
- `view_basket`, `add_to_basket`, `remove_from_basket`
- `check_order_cutoff`
- `place_order`

**FAQ Agent tools:**
- `get_product_catalog`
- `get_delivery_info`
- `get_order_status`

**Payment Agent tools:**
- `get_pending_order`
- `generate_payment_link`
- `check_payment_status`

**State (minimal — only what the graph needs):**

```
messages          — full history, add_messages reducer
customer_phone    — thread identity
channel           — "whatsapp" | "web"
```

Order data, basket data, CRM data all live in PostgreSQL. Tools read/write the
DB directly. Graph state carries conversation, not business data.

**Voice pipeline** sits before the graph. WAHA delivers audio → webhook handler
downloads file → Whisper transcribes → transcript injected as `HumanMessage` →
graph processes. Agents never know the input was voice.

**Customer identity** flows via `RunnableConfig.configurable`, not sub-agent
state. Each specialist node enriches config before invoking its sub-graph, so
every tool knows which customer it operates for without state gymnastics.

**Checkpointing:** `AsyncRedisSaver` from `langgraph-checkpoint-redis`.
`thread_id` = phone number for WhatsApp, session UUID for web. Redis Stack is
required — ships with RedisJSON and RediSearch that the checkpointer indexes
against.

**LLM provider notes**

LLM calls go through `langchain-litellm`'s `ChatLiteLLM` against Groq (`groq/openai/gpt-oss-120b`). Two non-obvious realities shape how the supervisor and specialists call the model.

*One known wrapper risk — `ChatLiteLLM.with_structured_output()` adapter.* Without an explicit `method`, the wrapper emits `tool_choice="json_tool_call"` to Groq, which Groq rejects with 400 (sources: langchain-ai/langchain#28176, openai/openai-agents-python#2140). The supervisor MUST use one of the three bypass paths below; the auto-detect path is forbidden.

*Groq mutual-exclusion rule* (console.groq.com/docs/structured-outputs): structured output, tool use, and streaming are **mutually exclusive in a single call**. No node in this graph combines them:

| Node | Structured output | Tools | Streams |
|---|---|---|---|
| Supervisor | Yes | No | No |
| `order_agent` | No | Yes | Yes (web widget) |
| `faq_agent` | No | Yes | Yes |
| `payment_agent` | No | Yes | Yes |
| `end` (farewell) | No | No | Yes |

*Bypass decision tree* — Phase 2 Deliverable 0 picks at runtime, result recorded in `docs/phase2_spike_result.md`:

1. **Primary.** `ChatLiteLLM(...).with_structured_output(RouteDecision, method="json_schema")` — forces LiteLLM to route through Groq's native `response_format={"type":"json_schema","strict":true}` instead of the broken `json_tool_call` adapter.
2. **Fallback A.** Pass `extra_body={"response_format": {"type": "json_schema", "json_schema": {...}, "strict": true}}` directly to `ChatLiteLLM.invoke()`, then `RouteDecision.model_validate_json(response.content)`.
3. **Fallback B (last resort).** Supervisor emits plain text prefixed `ROUTE: <destination>\n\n<reason>` where destination ∈ {`order_agent`, `faq_agent`, `payment_agent`, `end`}. A regex parser extracts the destination; any parse failure routes to `end`.

*Slash-prefix parse bug.* BerriAI/litellm#14807 reports that LiteLLM has historically stripped the `openai/` segment from `groq/openai/gpt-oss-120b`, producing a 404. Fix status on `litellm 1.83.9` is unverified — the capability spike (assertion (a)) is the runtime discriminator. If it surfaces, pin the workaround: `ChatLiteLLM(model="openai/gpt-oss-120b", custom_llm_provider="groq")`.

### Layer 4 — Services

**Order service** — owns the 8pm cutoff rule:
- Before 8pm IST → `delivery_date = tomorrow`
- After 8pm IST → `delivery_date = day after tomorrow`
- Friday after 8pm → `delivery_date = Monday` (no Sunday delivery)

Lives in one function. Agent calls it as `check_order_cutoff`.

**Payment service** — wraps Razorpay Payment Links API. Creates one link per
order. Razorpay payment webhook verifies HMAC, transitions
`pending_payment → confirmed`. No confirmed payment = no delivery.

**CRM service** — nightly batch job. Computes four metrics per customer:
recency, frequency, value, preferences. Assigns status:
- `new` — fewer than 3 orders
- `active` — ordered within last 14 days
- `at_risk` — was regular, no order in 15–30 days
- `churned` — no order in over 30 days

CRM maintains data; does not make decisions. Agents and notifications act on it.

**Notification service** — three types:
- 7pm reminder — customers with non-empty baskets, no placed order
- 7am delivery alert — customers with `confirmed` orders for today
- Re-engagement — customers with `at_risk` status, fires at 10am

All use WAHA `sendText`. Scheduler triggers via HTTP to internal routes.

**Scheduler** — APScheduler in the FastAPI process. Four cron jobs:

```
Cron: 19:00 IST daily  → POST /internal/notify/reminder
Cron: 07:00 IST daily  → POST /internal/notify/confirm
Cron: 10:00 IST daily  → POST /internal/notify/reengagement
Cron: 02:00 IST daily  → POST /internal/crm/recompute
```

### Layer 5 — Data

**PostgreSQL schema** — complete from Phase 1. Every CRM field included upfront.

```
customers
  id                  UUID PK default gen_random_uuid()
  phone               TEXT UNIQUE NOT NULL
  name                TEXT
  channel             TEXT NOT NULL         — whatsapp | web
  acquisition_channel TEXT                   — whatsapp | web | referral
  first_order_at      TIMESTAMPTZ
  last_order_at       TIMESTAMPTZ
  order_count         INTEGER DEFAULT 0
  lifetime_value      NUMERIC(10,2) DEFAULT 0
  preferred_products  TEXT[]                 — top 3 product IDs
  crm_status          TEXT DEFAULT 'new'     — new | active | at_risk | churned
  crm_recomputed_at   TIMESTAMPTZ
  created_at          TIMESTAMPTZ DEFAULT now()

products
  id                  TEXT PK               — 'P001', 'P002', ...
  name                TEXT NOT NULL
  unit                TEXT NOT NULL
  price               NUMERIC(8,2) NOT NULL
  in_stock            BOOLEAN DEFAULT TRUE
  updated_at          TIMESTAMPTZ DEFAULT now()

basket_items
  id                  UUID PK default gen_random_uuid()
  customer_id         UUID NOT NULL REFERENCES customers(id) ON DELETE CASCADE
  product_id          TEXT NOT NULL REFERENCES products(id)
  quantity            NUMERIC(8,3) NOT NULL
  UNIQUE(customer_id, product_id)

orders
  id                  TEXT PK               — 'PLT-00001', 'PLT-00002', ...
  customer_id         UUID NOT NULL REFERENCES customers(id)
  total               NUMERIC(10,2) NOT NULL
  status              TEXT NOT NULL         — pending_payment → confirmed → packed → delivered → cancelled
  delivery_date       DATE NOT NULL
  created_at          TIMESTAMPTZ DEFAULT now()

order_items
  id                  UUID PK default gen_random_uuid()
  order_id            TEXT NOT NULL REFERENCES orders(id)
  product_id          TEXT NOT NULL REFERENCES products(id)
  quantity            NUMERIC(8,3) NOT NULL
  price_at_order      NUMERIC(8,2) NOT NULL  — snapshot, never joins to products for billing

payments
  id                  UUID PK default gen_random_uuid()
  order_id            TEXT NOT NULL UNIQUE REFERENCES orders(id)
  razorpay_link_id    TEXT
  razorpay_payment_id TEXT
  payment_link_url    TEXT
  status              TEXT NOT NULL         — pending | completed | failed
  paid_at             TIMESTAMPTZ
  created_at          TIMESTAMPTZ DEFAULT now()
```

`price_at_order` is a deliberate denormalisation — billing reflects what the
customer saw at order time, never the current catalog price.

**Redis** — two things only:
- LangGraph conversation checkpoints (managed by `langgraph-checkpoint-redis`)
- Nothing else. Redis is not a query cache at this stage.

---

## External integrations

| Service | Purpose | Auth |
|---|---|---|
| WAHA | Inbound webhook + outbound WhatsApp send | API key header |
| Groq API (via LiteLLM) | All LLM inference (model `groq/openai/gpt-oss-120b`) | `GROQ_API_KEY` |
| Whisper (via Groq) | Voice transcription (Phase 4+, model `whisper-large-v3`) | `GROQ_API_KEY` |
| Razorpay | Payment link creation + webhook | Key ID + HMAC signature |
| MCP hosts (Claude Desktop, partners) | Read-only catalog / order / CRM tools (Phase 9) | Bearer `MCP_API_KEYS` |

---

## Security

- WAHA webhook — validate `X-WAHA-SIGNATURE` HMAC before processing
- Razorpay webhook — validate `X-Razorpay-Signature` HMAC before any status transition (critical — anyone can POST fake payment confirmations otherwise)
- Internal routes — shared secret in `Authorization` header, firewall-locked to localhost
- Staff dashboard — HTTP Basic Auth at MVP, session-based auth before multiple staff users
- MCP server (Phase 9) — Bearer-token auth; keys stored as bcrypt hashes in `MCP_API_KEYS`; failed auth logged with caller IP; tool output subject to the same structured-logging redactor as every other production path
- Secrets — `GROQ_API_KEY`, `RAZORPAY_KEY_SECRET`, `WAHA_API_KEY`, `MCP_API_KEYS`, `INTERNAL_SHARED_SECRET` never in logs or API responses

---

# Build phases

9 phases. Hand each to Claude Code as a separate task. Phases 1 and 2 are
infrastructure. Phase 3 is the first shippable milestone. Phases 4–8 are
additive customer-facing phases — each ships independently without breaking
prior work. Phase 9 is an internal/partner integration surface (additive,
non-customer-facing) that requires Phase 6 CRM data to be real.

| # | Phase | Shippable to customers? |
|---|---|---|
| 1 | Foundation | No (infra only) |
| 2 | Conversation engine | No (no channels yet) |
| 3 | WhatsApp + Payments | Yes — first milestone |
| 4 | Voice | Yes |
| 5 | Scheduler | Yes |
| 6 | CRM | Yes |
| 7 | Web widget | Yes |
| 8 | Staff dashboard | Yes |
| 9 | MCP Server (partner integrations) | No — internal / partner only |

---

## Phase 1 — Foundation

### Scope
Pure infrastructure. No business logic, no agents, no webhooks.

### Deliverables

**1. Docker Compose with four containers:**
- `postgres` — Postgres 16, named volume for persistence, healthcheck on `pg_isready`
- `redis-stack` — Redis Stack image (includes RedisJSON + RediSearch), healthcheck on `PING`
- `waha` — WhatsApp session container, webhook URL pointed at `app`
- `app` — FastAPI container, depends on postgres + redis health

**2. Project structure:**

```
plantiva/
├── app/
│   ├── core/
│   │   ├── config.py          pydantic-settings
│   │   └── logging.py         structured JSON logging
│   ├── db/
│   │   ├── connection.py      async SQLAlchemy engine + session factory
│   │   ├── models.py          ORM models mirroring every table
│   │   └── repositories/
│   │       ├── customer.py
│   │       ├── order.py
│   │       ├── product.py
│   │       └── payment.py
│   ├── api/routes/
│   │   └── health.py          GET /health
│   └── main.py                FastAPI app + lifespan
├── migrations/
│   ├── env.py
│   └── versions/0001_initial.py
├── docker-compose.yml
├── Dockerfile
├── pyproject.toml
├── alembic.ini
├── seed.py
└── .env.example
```

**3. Complete PostgreSQL schema** — see Layer 5 above. One Alembic migration (`0001_initial.py`) creates every table.

**4. Four repository classes** with these signatures:

```
CustomerRepository
  get_by_phone(phone) -> Customer | None
  upsert(phone, channel) -> Customer
  update_crm_fields(id, **fields) -> None

OrderRepository
  create(customer_id, items, total, delivery_date) -> Order
  get_by_id(order_id) -> Order | None
  update_status(order_id, status) -> None
  get_pending_for_customer(customer_id) -> Order | None
  get_confirmed_for_date(delivery_date) -> list[Order]

ProductRepository
  list_all() -> list[Product]
  get_by_id(id) -> Product | None
  upsert_many(products) -> None

PaymentRepository
  create(order_id, razorpay_link_id, payment_link_url) -> Payment
  mark_completed(order_id, razorpay_payment_id) -> None
```

**5. FastAPI app** with lifespan handler that:
- Creates async SQLAlchemy engine, attaches to `app.state`
- Enters `AsyncRedisSaver` async context, attaches checkpointer to `app.state`
- Calls `await checkpointer.asetup()` to initialise Redis indices
- Tears down cleanly on shutdown

**6. `GET /health` endpoint** returning four checks:
- Postgres connectivity (`SELECT 1`)
- Redis connectivity (`PING`)
- WAHA reachability (`GET /api/sessions/{name}`)
- App version

**7. `seed.py`** — idempotent script populating the `products` table with the
initial Plantiva catalog. Safe to re-run (upsert logic).

### Definition of done

1. `docker compose up` starts all four containers with healthy status
2. `alembic upgrade head` creates every table
3. `python seed.py` populates the catalog
4. `GET /health` returns green across all four checks
5. `docker compose restart app` tears down + reinitialises cleanly, no errors in logs

### Out of scope
No LangGraph, no Claude calls, no webhooks, no tests (tests land in Phase 3).

---

## Phase 2 — Conversation engine

### Scope
Full LangGraph graph with supervisor + three specialist agents. Tools wired to
the Phase 1 repositories. Invocable via Python — not yet exposed over HTTP.

### Deliverables

**0. Capability spike** (`scripts/llm_spike.py`) — a standalone script (≤40 LOC)
that imports `langchain_litellm.ChatLiteLLM`, instantiates it with
`model="groq/openai/gpt-oss-120b"`, reads `GROQ_API_KEY` from env, and asserts:

- **(a) Basic completion:** `.invoke("ping")` returns non-empty text. Catches the
  slash-prefix parse bug (BerriAI/litellm#14807), missing/invalid API key, and
  network reachability.
- **(b) Tool call:** `.bind_tools([trivial_tool]).invoke("call the tool with x=1")`
  produces a `tool_calls` payload with correct arguments. Catches tool-binding
  adapter regressions.
- **(c) Structured output:** `.with_structured_output(TrivialPydanticModel, method="json_schema").invoke("return {x: 1}")`
  returns a validated `TrivialPydanticModel` instance. Catches the `json_tool_call`
  adapter bug (langchain-ai/langchain#28176) and the primary structured-output path.

Run under `python -W error::DeprecationWarning` — any deprecation warning is a
hard failure (non-negotiable, `hey_plantiva.md` line 25).

On any assertion failure, activate the bypass decision tree in Layer 3 "LLM
provider notes" and record the chosen path in `docs/phase2_spike_result.md`.
Every subsequent Phase 2 commit must reference that file until the spike passes
natively.

**1. Graph state** (`app/agents/state.py`):

```
PlantivaChatState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    customer_phone: str
    channel: Literal["whatsapp", "web"]
    customer_name: NotRequired[str | None]
```

**2. System prompts** (`app/agents/prompts.py`) — one per agent:
- `SUPERVISOR_PROMPT` — routing instructions, no customer-facing output
- `ORDER_AGENT_PROMPT` — basket workflow, 8pm cutoff awareness, INR formatting
- `FAQ_AGENT_PROMPT` — product knowledge, delivery info, order status
- `PAYMENT_AGENT_PROMPT` — Razorpay link generation workflow

**3. Tools** (`app/agents/tools/`):

*Product tools:* `get_product_catalog`, `get_delivery_info`

*Order tools:* `view_basket`, `add_to_basket`, `remove_from_basket`,
`check_order_cutoff`, `place_order`, `get_order_status`, `get_pending_order`

*Payment tools:* `generate_payment_link`, `check_payment_status`

*CRM tool:* `get_customer_profile` (returns stub empty profile in Phase 2,
wired to real CRM in Phase 6)

All tools receive `customer_phone` via `RunnableConfig.configurable` injection.
All tools call Phase 1 repository methods — no direct SQLAlchemy.

**4. Nodes** (`app/agents/nodes/`):
- `supervisor_node` — structured output routing, returns `Command(goto=...)`
- `order_agent_node` — wraps `langchain.agents.create_agent` with order tools
- `faq_agent_node` — wraps `langchain.agents.create_agent` with FAQ tools
- `payment_agent_node` — wraps `langchain.agents.create_agent` with payment tools

Each specialist node enriches `RunnableConfig` with `customer_phone` before
invoking its sub-agent.

**5. Graph assembly** (`app/agents/graph.py`) — `build_graph(checkpointer)` function that:
- Creates `StateGraph(PlantivaChatState)`
- Adds supervisor + three specialist nodes
- Adds edge `START → supervisor`
- Adds static edges `order_agent → END`, `faq_agent → END`, `payment_agent → END`
- Compiles with injected checkpointer

**6. Razorpay client** (`app/services/razorpay_client.py`) — async httpx wrapper
for Payment Links API. No SDK. HMAC signature verification helper included.

### Definition of done

1. Python script can invoke the graph end-to-end against a test phone number
2. Order agent can build a basket, place an order, persist to Postgres
3. Payment agent generates a real Razorpay link against test credentials
4. FAQ agent answers product and delivery questions
5. Supervisor routes correctly across 10+ test conversations
6. Redis checkpoints persist across graph invocations (same thread_id resumes history)
7. `mypy --strict` passes on `app/agents/`
8. Capability spike (Deliverable 0) passes all three assertions under `python -W error::DeprecationWarning`, OR a bypass path from Layer 3 "LLM provider notes" is activated and documented in `docs/phase2_spike_result.md`. No node combines structured output with tool use or with streaming in a single call.

### Out of scope
No HTTP routes, no WAHA integration, no voice, no scheduled jobs.

---

## Phase 3 — WhatsApp + Payments (first shippable)

### Scope
End-to-end text ordering via WhatsApp, payment confirmation via Razorpay webhook.
Real customers can use this.

### Deliverables

**1. WAHA webhook route** (`POST /webhook/whatsapp`):
- Validate `X-WAHA-SIGNATURE` HMAC
- Filter — only process `chat` type (audio handled in Phase 4)
- Extract `from` phone and `body` text
- Return `200` immediately
- In `BackgroundTasks`: upsert customer, invoke graph with `thread_id=phone`, send reply via WAHA `sendText`

**2. Razorpay webhook route** (`POST /webhook/razorpay`):
- Validate `X-Razorpay-Signature` HMAC — this is critical security
- Handle `payment_link.paid` event
- Transition order `pending_payment → confirmed` via `PaymentRepository.mark_completed`
- Send WhatsApp confirmation message to customer

**3. WAHA client** (`app/services/waha_client.py`) — async httpx wrapper for
`sendText` and `sendLinkPreview`. API key auth, retry on transient failures.

**4. Customer onboarding** — first-time messages upsert a new `customers` row
with `channel='whatsapp'` and `acquisition_channel='whatsapp'`.

**5. Integration tests** — full happy path:
- Inbound message → customer created → agent response sent
- Order placement → Razorpay link generated → webhook received → order confirmed
- Signature validation failures rejected with 401

**6. Deployment** — production `docker-compose.prod.yml` with:
- Environment-specific `.env.prod`
- Reverse proxy (Caddy or Traefik) with HTTPS
- Persistent volumes for Postgres, Redis, WAHA sessions

### Definition of done

A real customer can:
1. Send "hi" to the WhatsApp number, get a welcome
2. Ask "what do you have?", get the catalog
3. Say "I want 2 bunches of spinach and 1 kg tomatoes", get basket confirmation
4. Say "place the order", get a Razorpay payment link
5. Complete payment → receive WhatsApp confirmation with delivery date

### Out of scope
No voice messages, no scheduled notifications, no CRM personalisation, no web widget, no staff dashboard.

---

## Phase 4 — Voice

### Scope
Voice messages on WhatsApp are transcribed and flow into the existing graph.

### Deliverables

**1. Audio handling in WAHA webhook** — detect `audio` message type, download
via WAHA `GET /api/files/{id}`.

**2. Whisper integration** (`app/services/transcription.py`):
- **Groq-hosted `whisper-large-v3`** as the transcription model — same `GROQ_API_KEY` as the LLM binding, no second provider secret. Call via Groq's OpenAI-compatible `POST /openai/v1/audio/transcriptions` endpoint through `litellm.transcription()` or a direct `httpx` wrapper. Do not introduce a second SDK client.
- Abstract interface so a self-hosted `faster-whisper` (or Groq's `whisper-large-v3-turbo` for lower latency) can swap in later without API-surface changes.
- Handle Hindi, Marathi, English (Plantiva's customer languages). `whisper-large-v3` is multilingual per Groq docs (console.groq.com/docs/speech-to-text); per-language accuracy on Plantiva's real audio must be validated in Phase 4 DoD.
- Defensive file-size guard: Groq rejects audio >25 MB (free tier) / >100 MB (dev tier). Enforce a size precheck before upload — WAHA voice notes are well under this in practice, but untrusted input must be clamped.
- Supported input formats (Groq): `flac, mp3, mp4, mpeg, mpga, m4a, ogg, wav, webm`. WAHA delivers Opus-in-OGG — compatible without transcoding.
- Minimum billed audio length is 10 s (shorter audio is billed as 10 s). Log actual vs. billed duration per call so cost accounting stays honest.

**3. Pipeline** — audio file → Whisper → transcript → inject as `HumanMessage` → graph.
Agents never know input was voice.

**4. Fallback** — if transcription fails, reply with "Sorry, I couldn't hear
that clearly. Could you type your message?"

**5. Observability** — log transcription latency and confidence per message.

### Definition of done

1. Customer sends voice note → accurate text response via WhatsApp
2. Works in Hindi, Marathi, and English (at least 90% accuracy on test set)
3. Transcription failures fall back gracefully
4. Average end-to-end latency under 6 seconds

### Out of scope
No voice output — Plantiva replies in text. No self-hosted Whisper yet.

---

## Phase 5 — Scheduler

### Scope
Three recurring WhatsApp notifications driven by APScheduler.

### Deliverables

**1. APScheduler setup** — `AsyncIOScheduler` in the FastAPI lifespan. Four cron jobs:

```
19:00 IST daily → POST /internal/notify/reminder
07:00 IST daily → POST /internal/notify/confirm
10:00 IST daily → POST /internal/notify/reengagement      (stub in Phase 5, real in Phase 6)
02:00 IST daily → POST /internal/crm/recompute            (stub in Phase 5, real in Phase 6)
```

**2. Internal routes** — shared-secret-protected, localhost-bound:
- `/internal/notify/reminder` — query customers with non-empty baskets, send WAHA reminder
- `/internal/notify/confirm` — query today's `confirmed` orders, send delivery alert

**3. Notification templates** — short, clear, friendly. No marketing fluff.

**4. Idempotency** — each notification job tracks last-sent timestamp per
customer per day to prevent duplicate sends on scheduler restart.

**5. Observability** — per-job execution logs: customers targeted, sent, failed.

### Definition of done

1. 7pm cron fires, customers with baskets receive reminder
2. 7am cron fires, today's order recipients receive delivery alert
3. Scheduler restart does not duplicate notifications already sent
4. Failed sends are retried up to 3 times with exponential backoff

### Out of scope
Re-engagement and CRM recompute endpoints exist but return stub responses until Phase 6.

---

## Phase 6 — CRM

### Scope
Nightly CRM recompute job, personalisation tool for Order Agent, re-engagement
notification targeting.

### Deliverables

**1. CRM recompute job** (`/internal/crm/recompute`):
For each customer, compute:
- `order_count` — from `orders` table
- `lifetime_value` — sum of `orders.total` where `status != 'cancelled'`
- `first_order_at`, `last_order_at` — min/max `orders.created_at`
- `preferred_products` — top 3 product IDs by order frequency
- `crm_status` — `new | active | at_risk | churned` per status rules
- `crm_recomputed_at` — now

Updates via `CustomerRepository.update_crm_fields`. Runs at 2am daily.

**2. Upgrade `get_customer_profile` tool** — returns real CRM data:

```
{
  "is_returning": true,
  "order_count": 12,
  "status": "active",
  "preferred_products": ["P001", "P006", "P002"],
  "days_since_last_order": 4
}
```

Order Agent uses this to personalise the opening ("Your usual spinach and cucumber?").

**3. Re-engagement notification** (`/internal/notify/reengagement`):
- Query customers where `crm_status = 'at_risk'`
- Send personalised message mentioning their preferred product
- Rate-limit: max 1 re-engagement message per customer per 30 days

**4. Backfill migration** — one-time script populating CRM fields for existing customers.

### Definition of done

1. Nightly recompute runs, all customers have correct CRM status
2. Returning customer greeting differs from first-time greeting
3. At-risk customers receive re-engagement at 10am
4. No customer receives more than one re-engagement per 30 days

### Out of scope
No CRM UI yet (lands in Phase 8). No predictive/ML features.

---

## Phase 7 — Web widget

### Scope
Embeddable chat + voice widget on the Plantiva website. Same agent, different
channel.

### Deliverables

**1. Widget frontend** — vanilla JS (no framework) embeddable via single
`<script>` tag. Chat panel with:
- Text input
- Voice record button (Web Audio API)
- Message history
- Session persistence via `localStorage`

**2. WebSocket route** (`WS /widget/chat`):
- Session authentication via short-lived token
- Stream agent responses token-by-token via LangGraph `astream`
- `thread_id = session UUID`, `channel = 'web'`

**3. Audio upload** (`POST /widget/audio`) — multipart upload, Whisper
transcription, returns transcript to widget which then sends via WebSocket.

**4. CORS + CSP** — locked to Plantiva's domain.

**5. Widget styling** — matches Plantiva's brand, responsive, accessible.

### Definition of done

1. Widget embeds on Plantiva website with one `<script>` line
2. Text chat works end-to-end with streaming
3. Voice input works end-to-end
4. Conversation persists across page reloads
5. Works on mobile Safari + Chrome

### Out of scope
No mobile app. No push notifications. Widget auth is basic — upgrade later if abused.

---

## Phase 8 — Staff dashboard

### Scope
Internal web UI for Plantiva staff to manage orders and view customer health.

### Deliverables

**1. Authentication** — HTTP Basic Auth at MVP; session-based before multi-user.

**2. Operations tab:**
- Today's delivery list (confirmed orders for today)
- Tomorrow's packing list (confirmed orders for tomorrow)
- Order detail view with item list, customer name, phone, total
- Pack button — transitions `confirmed → packed`
- Deliver button — transitions `packed → delivered`
- 30-second auto-refresh

**3. Customers tab (CRM):**
- Customer table — name, phone, order count, last order, LTV, CRM status
- Status filter — `all | new | active | at_risk | churned`
- Click through to customer detail — full order history, preferred products, acquisition channel
- Read-only at MVP; staff takes action via WhatsApp manually

**4. Tech choice** — server-rendered Jinja2 templates or a minimal React SPA.
Either works. No heavy frontend framework needed.

### Definition of done

1. Staff logs in, sees today's deliveries
2. Staff marks orders packed/delivered with one click
3. Staff filters customers by `at_risk`, sees list and can click through
4. Dashboard auto-refreshes without manual reload

### Out of scope
No inventory management, no supplier management, no analytics beyond CRM. Those are separate products, not part of Hey, Plantiva!

---

## Phase 9 — MCP Server (additive, non-customer-facing)

### Scope
Expose Plantiva's read-side domain tools via an MCP (Model Context
Protocol) server so external MCP hosts — Claude Desktop for
Plantiva admin use, third-party integrators, future internal agents —
can query catalog, delivery info, order status, and customer profiles
without going through the WhatsApp or web-widget channels.

**Read-only in 9a.** Write operations (`add_to_basket`, `place_order`,
`generate_payment_link`, `remove_from_basket`) are explicitly deferred
to a future Phase 9b if and when there is a proven second consumer
that justifies the additional auth / rate-limit / abuse surface.

### Prerequisites
Phase 6 must be complete (CRM recompute job + real
`get_customer_profile`). The `plantiva.get_customer_profile` MCP tool
returns stub data until CRM data is real; shipping 9a before 6 would
expose a hollow API.

### Deliverables

**1. MCP server package** (`app/mcp/`):
- `app/mcp/server.py` — MCP server using the official `mcp` Python SDK (pin and run full Dep Gate review before implementation — SDK is pre-1.0 at plan time)
- `app/mcp/tools.py` — read-only tool handlers calling Phase 1 repositories + Phase 6 CRM helpers
- `app/mcp/auth.py` — Bearer-token middleware (bcrypt-hashed keys compared in constant time)

**2. Initial tool set (read-only):**
- `plantiva.get_product_catalog` — catalog, optionally filtered by `in_stock`
- `plantiva.get_delivery_info` — cutoff rules + slot times (same content as FAQ agent's tool)
- `plantiva.get_order_status(order_id)` — order header + items + payment status
- `plantiva.get_customer_profile(phone)` — CRM view (requires Phase 6)
- `plantiva.list_today_orders` — today's `confirmed` + `packed` orders (ops use)
- `plantiva.list_at_risk_customers` — CRM-flagged at-risk customers (ops use)

**3. FastAPI integration** — MCP server mounted at `/mcp/` on the
existing FastAPI app. HTTP+SSE transport per MCP spec. Same Docker
stack, no new container.

**4. Auth** — `MCP_API_KEYS` env var holds a comma-separated list of
bcrypt hashes. Failed auth returns MCP spec-compliant error; never
reveals which keys exist or don't.

**5. Observability** — every MCP tool invocation logs a structured
JSON record (redacted per the global secret processor) with: caller
ID (derived from the matched key's hash prefix), tool name, request
payload, response size, latency, outcome.

**6. Documentation** — `docs/mcp-integration.md` with Claude Desktop
config snippet, API key provisioning runbook (generate + bcrypt +
append to `MCP_API_KEYS`), tool contracts (JSON schemas), revocation
procedure.

### Definition of done

1. MCP server binds to `/mcp/` on the running Plantiva FastAPI app
2. Claude Desktop configured per the runbook can list all 6 tools
3. `plantiva.get_product_catalog` returns the seeded catalog end-to-end through Claude Desktop
4. Invalid / missing / tampered API key returns an MCP-compliant auth error (no information leak about which keys exist)
5. `mypy --strict` passes on `app/mcp/`
6. At least 5 real tool calls from Claude Desktop succeed end-to-end
7. Every tool invocation produces a structured JSON log line with redacted bearer token (never plaintext) and hashed caller ID

### Out of scope (deferred to 9b or later)
- Write operations (`add_to_basket`, `place_order`, `generate_payment_link`, `remove_from_basket`)
- Multi-tenant API key scoping beyond a flat allow-list
- Rate limiting on MCP endpoints (add when abuse is observed, not prophylactically)
- Streaming tool responses (MCP supports; Plantiva doesn't need yet)
- Non-Bearer auth (mTLS, OAuth, short-lived tokens) — Bearer is the 9a baseline; can be upgraded without breaking the 9a contract

### Risks
- `mcp` Python SDK is pre-1.0 at plan time — Dep Gate review at
  implementation time may force transport or auth-shape changes.
- Read-only surface can still leak PII (customer phones, order
  history) if an API key is compromised — log every access with a
  caller ID; rotation procedure in the runbook.
- MCP protocol is evolving; expect minor spec changes. Pin the SDK
  minor version and re-verify on every upgrade.

---

## How to use this document with Claude Code

For each phase, create a new Claude Code session and paste this prompt:

> Build Phase N of the Hey, Plantiva! system per the attached specification.
>
> Follow the non-negotiables: production-grade, pinned versions, zero deprecation
> warnings, SQLAlchemy 2.x async, Pydantic v2, FastAPI lifespan, repository pattern.
>
> Scope: [copy from phase's "Scope" section]
>
> Deliverables: [copy from phase's "Deliverables" section]
>
> Definition of done: [copy from phase's "Definition of done" section]
>
> Out of scope: [copy from phase's "Out of scope" section]

Do not start Phase N+1 until Phase N passes its definition of done.

---

## Glossary

- **WAHA** — WhatsApp HTTP API, open-source WhatsApp Web wrapper
- **Razorpay** — Indian payment gateway; Payment Links API used here
- **LangGraph** — agent orchestration framework, state machine with LLM nodes
- **Checkpointer** — LangGraph's conversation persistence layer
- **CRM status** — computed customer health label: new, active, at_risk, churned
- **8pm cutoff** — Plantiva's hard rule for same-day-next-morning delivery