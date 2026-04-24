# Plantiva — resume blurbs

Two variants. Pick whichever length fits the target resume section.

---

## Tight (4-bullet, ~120 words)

**Plantiva — Conversational ordering system for a hydroponic vegetable seller, Pune** — *Python / FastAPI / LangGraph / PostgreSQL / Redis / Docker*

- Designed and built an end-to-end WhatsApp + voice ordering stack: a LangGraph supervisor routes each turn to one of three specialist ReAct agents (order, FAQ, payment) invoking 13 async tools that call an internal `/api/v1/*` API, enforcing a ≤1-HTTP-call-per-tool invariant for server-side atomicity.
- Shipped the first customer-facing milestone with HMAC-verified `/webhook/whatsapp` + `/webhook/razorpay` handlers, Redis SET-NX dedup against retry storms, and `BackgroundTasks` keeping p50 webhook latency <100 ms.
- Added multilingual voice (Hindi / Marathi / English) via Groq Whisper — transcripts feed the same graph as typed turns; agents remain modality-blind.
- Delivered APScheduler-driven evening reminder + morning confirmation jobs in the same process with per-customer-per-day idempotency.
- Production bar: `mypy --strict` across 104 files, zero `DeprecationWarning`, 234 tests green, Caddy reverse proxy with explicit allow-list for `/webhook/*` + `/health`, no host ports on Postgres/Redis/WAHA.

---

## Expanded (2 short paragraphs, ~180 words)

**Plantiva — Conversational ordering system, Pune hydroponic farm**
*Python 3.11 · FastAPI · LangGraph · SQLAlchemy 2 async · PostgreSQL · Redis Stack · APScheduler · Groq (LLM + Whisper) · Razorpay · WAHA · Caddy · Docker*

Architected and built a production-grade system that replaced manual WhatsApp/phone ordering with a conversational AI that takes orders, issues Razorpay payment links, and confirms deliveries end-to-end. A LangGraph supervisor uses structured-output routing (ChatLiteLLM + `groq/openai/gpt-oss-120b`) to dispatch each customer turn to one of three specialist ReAct agents; specialists invoke 13 async tools that are strict HTTP passthroughs to an internal `/api/v1/*` layer, preserving atomic multi-step workflows server-side.

Shipped voice-note support (Groq Whisper via LiteLLM, modality-blind agent contract, 25 MiB cap, codec-tolerant MIME handling), HMAC-verified inbound webhooks with Redis SET-NX idempotency, and an in-process APScheduler running IST cron jobs for 19:00 reminders and 07:00 confirmations. Every change passes `ruff`, `mypy --strict`, a 234-test suite under `-W error::DeprecationWarning`, a repository-isolation grep (`no sqlalchemy outside app/db/`), and a live-app auth smoke (401 unauth / 200 signed). Production deployment via `docker-compose.prod.yml` + Caddy reverse proxy restricts the public surface to `/webhook/*` + `/health`; Postgres and Redis carry no host ports.

---

## One-liner (for tight sections / header summaries)

Built a production-grade Python/FastAPI conversational ordering stack on LangGraph — WhatsApp + voice (Hindi/Marathi/English) + Razorpay payments + APScheduler cron, `mypy --strict` clean with 234 tests and zero deprecation warnings across 5 shipped phases.
