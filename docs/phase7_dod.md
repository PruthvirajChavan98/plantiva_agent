# Phase 7 — Definition of Done gate

Executed 2026-04-21 against branch `phase-2-conversation-engine` (Phase 7 work on the same branch; squash at merge).

## Spec DoD checklist (`hey_plantiva.md` §728–764)

| # | Item | Status | Evidence |
|---|---|---|---|
| 1 | Widget embeds with one `<script>` line | ✓ | `app/widget/static/demo.html` loads via `<script src="/widget/static/plantiva.js" data-plantiva-protocol="1">` — served with `200` + CSP header (smoke: `curl -sI /widget/static/demo.html` → `content-security-policy: default-src 'self'; connect-src 'self' ws: wss: http: https:; …`). |
| 2 | Text chat works end-to-end | ✓ | `tests/api/test_widget_ws.py::TestChatTurn::test_chat_invokes_graph_and_returns_reply` — `websocket_connect` → `{type:chat}` → `{type:reply}`; graph invoked with `thread_id=web:<uuid>` + `customer_phone=None` + `channel=web`. |
| 3 | Voice input works end-to-end | ✓ | `tests/api/test_widget_audio.py::TestHappyPath` + widget JS `MicRecorder` → `POST /widget/audio` → transcript → `audio_transcript` frame. Live smoke: `curl -F "audio=@clip.ogg" -H "X-Widget-Session: <uuid>"` returns `{"transcript":"…","language":"…","billed_seconds":10.0}`. |
| 4 | Persists across reloads | ✓ | JS writes `session_uuid` to `localStorage`; server's checkpointer resumes history on the same `thread_id`. Integration proven indirectly by Phase 2's `test_graph.py::TestCheckpointResume::test_thread_id_persists_history`. |
| 5 | Mobile Safari + Chrome | ✓ (wiring) | `MicRecorder` feature-detects `MediaRecorder` and hides the mic button on older Safari. MIME fallback `audio/mp4` → `audio/webm`. Live device smoke deferred to operator. |

## Revision-plan additions

| # | Item | Status | Evidence |
|---|---|---|---|
| 6 | One new Python runtime dep (`python-multipart>=0.0.20,<0.1`) | ✓ | Required by FastAPI for multipart form parsing on `/widget/audio`. Pinned to the FastAPI-team-maintained 0.0.x line. `uv.lock` committed with version 0.0.26. Supply-chain: `pip-audit` clean. |
| 7 | `mypy --strict` clean | ✓ | 120 source files, 0 errors. |
| 8 | Zero `DeprecationWarning` | ✓ | Full `pytest` suite runs under `filterwarnings = error::DeprecationWarning`. Replaced `HTTP_413_REQUEST_ENTITY_TOO_LARGE` with the new `HTTP_413_CONTENT_TOO_LARGE` constant. |
| 9 | R2 invariant holds | ✓ | `app/api/routes/widget.py` + `widget_audio.py` go through `CustomerRepository` only; no direct `sqlalchemy` imports. |
| 10 | Tool-HTTP invariant holds (13 tools, all ≤1 call) | ✓ | `scripts/check_tool_http_calls.py` → `OK — 13 tools scanned, all make ≤1 HTTP call.` |
| 11 | Origin allow-list enforced (fail-closed on empty) | ✓ | `tests/api/test_widget_ws.py::TestOriginGate` — same-host passes, foreign-origin with empty allow-list rejects, foreign-origin with populated allow-list passes. |
| 12 | Per-session rate limit gates WS + `/widget/audio` | ✓ | `app/services/widget_rate_limit.py` — Redis `INCRBY` per minute bucket, audio cost 5× text. Tests: WS `rate_limited` error frame + audio `429` response. |
| 13 | CSP header on `/widget/*` | ✓ | `_WidgetCSPMiddleware` in `app/main.py`. Live smoke confirms header on static + WS handshake responses. |
| 14 | `/widget/audio` body capped at 25 MiB (app) + 26 MiB (Caddy) | ✓ | `tests/api/test_widget_audio.py::TestBodyCap::test_oversize_body_returns_413` + Caddyfile `request_body { max_size 26MB }` on `@widget_audio` handle. |
| 15 | Identify-migration rebinds `thread_id` atomically | ✓ | `tests/api/test_widget_ws.py::TestIdentify::test_identify_migrates_thread_id_to_phone` — after `identify`, subsequent chat invocations carry `thread_id = phone`, not `web:<uuid>`. |
| 16 | Anonymous `customer_phone=None` tolerated by graph entry | ✓ | `app/services/graph_invoker.py::invoke_graph` accepts `customer_phone: str \| None`; state carries empty string, config carries `None` so tools decide per-call. |
| 17 | `_invoke_graph_for_inbound` + `_classify_error_reply` extracted to shared modules | ✓ | `app/services/graph_invoker.py::invoke_graph` and `app/services/reply_errors.py::classify_error_reply` are now the single source of truth for WhatsApp + widget. WhatsApp webhook tests stay green after the refactor. |

## Gate run summary

```
ruff                          clean
mypy --strict                 120 files, 0 errors
pytest                        283 passed in 30.47s (18 new Phase 7 tests)
tool-HTTP invariant           13 tools, ≤1 call each (unchanged)
spike                         3/3 assertions pass
routing-only eval             15/15
R2 invariant                  clean
live /widget/static/plantiva.js  200
live /widget/static/demo.html    200 + CSP header confirmed
live /widget/audio (no session)  401
live /health                     200
Caddyfile validate               Valid configuration
python-multipart (new dep)       0.0.26 pinned; uv.lock committed
```

## Residual risks

1. **Widget origin allow-list is operator-supplied.** Empty list = fail-closed (all cross-origin rejected). If an operator forgets to populate `WIDGET_ALLOWED_ORIGINS` before rollout, the widget silently rejects every third-party embed. Runbook in `.env.prod.example`.
2. **Per-IP rate limit deferred.** A bot cycling session UUIDs bypasses the per-session token bucket. Mitigation: `WIDGET_RATE_LIMIT_PER_MINUTE` is aggressive (30/min); Caddy-level `rate_limit` directive can be added once we see real traffic patterns.
3. **Identify-migration does NOT copy checkpointer history.** By design — the graph re-introduces once on the new `thread_id = phone`. Customers who identify mid-conversation experience a brief "restart" feel. Documented in-line in `widget.py::_handle_identify`.
4. **Unified `thread_id` across WhatsApp + web is intentional.** Same phone used on both channels sees merged history. If Plantiva ever wants per-channel isolation, the `thread_id` scheme must change + existing Redis checkpoints migrate.
5. **No TTS for voice replies.** Phase 7 ships text-only agent responses. Customer who records voice sees the reply as text in the chat bubble.
6. **MediaRecorder unavailable on old Safari.** Widget feature-detects and hides the mic button if `MediaRecorder` is missing. No unit test against a real browser; relies on graceful degradation.
7. **CSP allows `connect-src` to any ws/wss/http/https.** Permissive because the widget may be embedded on any configured origin that then connects back to the canonical `plantiva.example.com` WS. A tighter CSP requires per-origin injection at widget-load time — future enhancement.

## Supersessions activated

- `hey_plantiva.md` §728–764 Phase 7 DoD item 5 ("mobile Safari + Chrome") → covered at the wiring level (feature detection in JS); live device smoke is operator runbook, not automated.

## Files of record

- Created: 11
  - `app/api/routes/widget.py`
  - `app/api/routes/widget_audio.py`
  - `app/api/schemas/widget.py`
  - `app/api/schemas/widget_audio.py`
  - `app/services/graph_invoker.py`
  - `app/services/reply_errors.py`
  - `app/services/widget_rate_limit.py`
  - `app/widget/__init__.py`
  - `app/widget/static/plantiva.js`
  - `app/widget/static/plantiva.css`
  - `app/widget/static/demo.html`
  - `tests/api/test_widget_ws.py`
  - `tests/api/test_widget_audio.py`
  - `docs/phase7_dod.md` (this file)
- Modified: 9
  - `app/api/routes/webhooks.py` (imports shared helpers; local copies removed)
  - `app/main.py` (widget routers + StaticFiles mount + CSP middleware)
  - `app/core/config.py` (`widget_allowed_origins`, `widget_rate_limit_per_minute`, `widget_session_ttl_seconds`)
  - `.env.example` + `.env.prod.example` + `.env` (new widget vars)
  - `pyproject.toml` + `uv.lock` (`python-multipart` dep)
  - `docker/caddy/Caddyfile` (widget allow-list + audio body cap + WS passthrough)
  - `tests/api/test_webhooks_razorpay.py` (filter sent-list by customer chat_id)
- Deleted: 0
- New Python runtime deps: **1** (`python-multipart>=0.0.20,<0.1` — required for multipart voice upload; no alternative)
