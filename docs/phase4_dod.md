# Phase 4 — Definition of Done gate

Executed 2026-04-20 against branch `phase-2-conversation-engine` (Phase 4 work on the same branch; squash at merge).

## Spec DoD checklist (`hey_plantiva.md` lines 599–633)

| # | Item | Status | Evidence |
|---|---|---|---|
| 1 | Customer sends WhatsApp voice note → transcript → agent reply | ✓ (wiring) | `tests/integration/test_full_voice_flow.py` — signed audio webhook → stub transcriber returns Hindi transcript → real compiled graph → `WAHAClient.send_text` fires against the voice chat id. |
| 2 | Hindi / Marathi / English voice flows through the same graph | ✓ (wiring) | Graph is modality-blind — voice path funnels through `_invoke_graph_for_inbound` unchanged. `language_hint` is an optional kwarg, not required (Whisper autodetects). `transcription.completed` log captures detected `language`. |
| 3 | `type="audio"`, `"voice"`, `"ptt"` all dispatch to transcriber | ✓ | `_VOICE_MESSAGE_TYPES = {"audio", "voice", "ptt"}` + `tests/api/test_webhooks_whatsapp.py::TestEventRouting::test_voice_type_alias_routes_to_transcriber`. |
| 4 | Transcription failure → spec-mandated fallback reply | ✓ | `_process_inbound_voice` catches `TranscriptionError` and any `Exception` from `download_media` / `transcriber.transcribe`; sends `_VOICE_FALLBACK_REPLY = "Sorry, I couldn't hear that clearly. Could you type your message?"`. Tested by `test_transcription_failure_sends_fallback`. |
| 5 | Non-voice / non-chat types still dropped | ✓ | `test_unknown_type_still_dropped` — `type="image"` → 200 no-op. |
| 6 | Agents never learn the input was voice | ✓ | `_process_inbound_voice` passes only `transcript.text` to `_invoke_graph_for_inbound` — the same code path typed messages use. No modality field on `PlantivaChatState`. |

## Revision-plan additions (from ultraplan)

| # | Item | Status | Evidence |
|---|---|---|---|
| 7 | `litellm.atranscription` kwargs match Groq spec | ✓ | `test_transcription.py::TestHappyPath::test_sends_expected_kwargs` asserts `model="groq/whisper-large-v3"`, `response_format="verbose_json"`, `file=(filename, bytes, mimetype)`, `temperature=0.0`, `api_key` passed explicitly. |
| 8 | 25 MiB audio cap enforced on both fetch + transcribe | ✓ | `MAX_AUDIO_BYTES = 25 * 1024 * 1024`. `WAHAClient.download_media` streams + raises `WAHAMediaTooLarge` on overflow; `GroqWhisperTranscriber.transcribe` rejects the same on input. |
| 9 | Any `litellm` exception → `TranscriptionError` | ✓ | `test_transcription.py::TestErrorWrapping` — `RuntimeError` raised inside `atranscription` surfaces as `TranscriptionError`. |
| 10 | Billing floor 10 s applied to logged cost | ✓ | `TranscriptionResult.billed_seconds = max(actual, 10.0)`; covered by `TestBillingFloor` (3 cases: above floor, below floor, missing duration). |
| 11 | Foreign media host rejected | ✓ | `test_waha_media.py::test_absolute_foreign_host_rejected` — `http://evil.example.com/file` → `ValueError`. Defence-in-depth against a compromised/poisoned webhook body. |
| 12 | Transcript body NEVER logged | ✓ | `transcription.completed` log fields: `language`, `actual_seconds`, `billed_seconds`, `latency_ms`, `transcript_chars`, `audio_bytes`, `mimetype`. No `text` field. |
| 13 | Dedup covers voice webhooks | ✓ | `_process_inbound_voice` reuses the same `waha:msg:<id>` dedup key set earlier in `whatsapp_webhook` — no voice-specific plumbing. |
| 14 | First-touch voice still creates customer row | ✓ | `_process_inbound_voice` calls `CustomerRepository.upsert(phone, "whatsapp")` before invoking graph, mirroring the text path. Covered by the integration test. |
| 15 | Lifespan teardown unchanged (transcriber owns no resources) | ✓ | `GroqWhisperTranscriber` holds only the API key; `litellm.atranscription` spawns per-call httpx clients internally. No `aclose()` hook needed. |

## Gate run summary

```
ruff                     clean
mypy --strict            96 files, 0 errors
pytest                   204 passed in 10.82s (21 new Phase 4 tests)
tool-HTTP invariant      13 tools scanned, all ≤1 HTTP call
spike                    3/3 assertions passed
R2 invariant             clean
live audio webhook       200 (voice branch dispatched; fallback fired because dev WAHA absent — expected)
secret-leak scan (5 min) 0 hits
```

Live audio smoke log excerpt (dev stack, WAHA omitted):

```
webhook.whatsapp.received  message_type=audio  phone=+919111111111
webhook.voice.download_error                    (expected: dev WAHA not running)
webhook.whatsapp.send_error                     (expected: fallback send to same absent WAHA)
```

Webhook returned 200 in every case — background-task errors stay in logs and do not leak to the upstream.

## Residual risks

1. **Groq free-tier ASR rate limit.** Whisper requests count against the same Groq token bucket as chat completions. A spike of voice notes under the 8K TPM cap can trip `RateLimitError`, which becomes a `TranscriptionError` → fallback reply. Upgrade to Groq Dev tier before live-customer rollout.
2. **WAHA media endpoint auth shape unverified.** `download_media` uses the same `X-Api-Key` header as outbound sends — matches the documented WAHA pattern, but the deployed community edition may require a different header name on `/api/files/*`. First production deploy operator confirms and tightens.
3. **WhatsApp voice mimetype drift.** WAHA community edition historically emits `audio/ogg; codecs=opus`; our code strips the codec parameter. Phones using `audio/mp4` or `audio/m4a` (AAC) are accepted by Whisper but not unit-tested against a real file — live smoke needed.
4. **No transcription cost accounting surfaced outside logs.** `billed_seconds` per-call is logged but not aggregated. Phase 5+ should roll it into an ops dashboard.

## Supersessions activated

- `hey_plantiva.md` line 608 — "audio messages are transcribed and flow into the existing graph" → implemented via `_process_inbound_voice` + `GroqWhisperTranscriber`.
- `hey_plantiva.md` line 633 — "no voice replies" → confirmed; all replies go out via `WAHAClient.send_text` in plain text.

## Files of record

- Created: 5
  - `app/services/transcription.py`
  - `tests/services/test_transcription.py`
  - `tests/services/test_waha_media.py`
  - `tests/integration/test_full_voice_flow.py`
  - `docs/phase4_dod.md` (this file)
- Modified: 5
  - `app/api/schemas/webhooks.py` (added `WAHAMedia` + `media` field)
  - `app/services/waha_client.py` (added `download_media` + `_normalize_media_url`)
  - `app/main.py` (attached `app.state.transcriber` in lifespan)
  - `app/api/routes/webhooks.py` (audio dispatch + `_process_inbound_voice` + `_safe_send`)
  - `tests/api/test_webhooks_whatsapp.py` + `tests/api/conftest.py` (voice coverage + stub transcriber)
- Deleted: 0
- New Python runtime deps: **0** (uses already-pinned `litellm.atranscription`)
