# Kaam — Architecture & Product Decisions

Format: **Decision** · **Alternative(s)** · **Why** · **Status**

---

## D01 — Plain Python + FastAPI + SQLite + HTML/CSS/JS (No Agent Framework)
- **Decision:** Build Kaam with Python 3.12, FastAPI, SQLite (WAL mode), and plain HTML/CSS/JS. Zero LangGraph / LangChain / CrewAI / MCP dependencies.
- **Alternative:** Reuse ARYA's LangGraph + Postgres/pgvector + MCP server architecture.
- **Why:** Submission closes 30 December 2026 (5 days) for a solo developer. ARYA's multi-process stack (Core + Voice + Device + Google MCP + Postgres + Langfuse) carries massive setup and debugging overhead with zero benefit for a 4-action single-turn task app. The state machine is ~100 lines of pure Python and directly testable without framework magic.
- **Status:** Fixed decision (accepted).

## D02 — Strict Model-Proposes / Code-Decides Pipeline
- **Decision:** `Saaras (STT) → Planner (sarvam-105b) → Validator (code) → Approval (user) → Executor (code) → Verifier (code) → Bulbul (TTS)`.
- **Alternative:** Tool-calling agent loop where the LLM invokes executors directly and writes the final completion message.
- **Why:** Guarantees zero unapproved execution, eliminates hallucinated "Done!" claims, prevents prompt-injection privilege escalation (no `approve`/`status` field in the JSON schema), and makes every stage independently unit-testable with mocked HTTP responses.
- **Status:** Fixed decision (accepted).

## D03 — `json_object` + `reasoning_effort=none` + Pydantic Validation (Fail Closed)
- **Decision:** Call `POST /v2/chat/completions` on `sarvam-105b` with `reasoning_effort=none` (`null` in JSON payload), `temperature=0`, explicit `max_tokens: 2048`, and `response_format: { type: "json_object" }` with a compact example shape in the system prompt. **Every response is validated by Pydantic (`PlannerOutput`, `extra="forbid"`).** Invalid JSON or validation failure triggers **one repair retry** with the validation error, then **fails closed** (zero tasks created).
- **Alternative:** (a) `reasoning_effort: "low"` + `strict: true` `json_schema`; (b) `reasoning_effort: null` + `strict: true` `json_schema`; (c) OpenAI-style tool calling.
- **Why:** Verified live in `T1` (`scripts/sarvam_smoke.py`, 25 Dec 2026): `low` + `json_schema` emitted 878 lines of trailing whitespace to `finish=length` (`4618 ms`, `JSONDecodeError`); `null` + `json_schema` worked (`1025 ms`) but spuriously populated `"now"` and a timestamp on a note; `null` + `json_object` returned clean JSON with proper `null` time fields in **`415 ms`** (and **`364 ms`** live in the browser).
- **Status:** Verified live & accepted (25 Dec 2026). Re-benchmark on all 32 eval cases on 28 Dec.

## D04 — REST STT Capped at 28 Seconds (Safety Margin Under 30 s Limit)
- **Decision:** Use Sarvam REST `POST /speech-to-text` (`saaras:v4`, `mode=codemix`, `language_code=unknown`) with a **28 s client recording cap** + countdown timer and a **≤30 s server duration guard**.
- **Alternative:** (a) Reuse ARYA's 8 s cap; (b) integrate Sarvam Batch API or WebSocket streaming for >30 s notes.
- **Why:** Sarvam docs specify a hard **30 s REST limit**. ARYA's 8 s cap cuts off natural multi-task voice notes mid-sentence, while Batch API adds async polling/job state and WebSocket streaming adds socket lifecycle complexity — unnecessary for short hackathon voice notes. (*Principle: subtract before you add.*)
- **Status:** Accepted — flags a concrete gap not in the original fixed list (ARYA's 8 s / Sarvam's 30 s limit).

## D05 — Code-Assembled IST Timestamps (`date_ist` + `time_ist` → `+05:30`)
- **Decision:** The Planner outputs `date_ist` (`YYYY-MM-DD`), `time_ist` (`HH:MM` 24h), and `time_confidence`. Deterministic Python code (`kaam/time_ist.py`) assembles the ISO-8601 `+05:30` timestamp, checks past-time and bare-hour ambiguity rules, and converts to UTC `Z` only when writing `.ics` files.
- **Alternative:** Ask the LLM to emit full ISO-8601 `+05:30` strings directly.
- **Why:** LLMs frequently drop offsets, confuse AM/PM silently, or emit UTC `Z` instead of IST. Keeping timezone math in pure code prevents subtle 5.5-hour bugs and makes every edge case trivially testable. Storing `+05:30` in SQLite keeps DB inspection human-readable for India; emitting UTC `Z` in `.ics` avoids `VTIMEZONE` quirks across Google/Apple/Android/Outlook calendars.
- **Status:** Accepted.

## D06 — Append-Only Event Log Enforced by SQLite Triggers
- **Decision:** Store current task state in `tasks` and every state change in `task_events` inside one `BEGIN IMMEDIATE` transaction, guarded by `BEFORE UPDATE` and `BEFORE DELETE` triggers that `RAISE(ABORT)`.
- **Alternative:** Event-source-only (no `tasks` table) or soft-enforced append-only convention in Python.
- **Why:** Keeping `tasks` as the projection avoids replaying events on every UI render while SQLite `CHECK` constraints + triggers structurally prevent invalid states (`done` without `verified_at`, mutated history).
- **Status:** Accepted.

## D07 — Optional `recipient_phone` for WhatsApp Drafts (`wa.me/?text=...`)
- **Decision:** Allow `whatsapp_draft` tasks with `recipient_phone: null`. If phone is omitted, build `https://wa.me/?text=<encoded>` and display `recipient_name` on the card so the user taps the link and picks the contact in WhatsApp. Never invent a phone number. Missing `message` still triggers `needs_input`.
- **Alternative:** Require a 10-digit phone number for every WhatsApp draft (`needs_input` whenever omitted).
- **Why:** Asking a user to dictate a 10-digit number on voice (with no Contacts API in v1) is terrible UX and breaks natural Hindi/Marathi voice notes like *"Raju ko message draft bana do"*. WhatsApp's official `wa.me/?text=...` link natively opens the contact picker with the message pre-filled.
- **Status:** Confirmed by user (25 Dec 2026).

## D08 — Explicit Honesty Contract for `wa.me` Links AND `.ics` Files
- **Decision:**
  - `whatsapp_draft` `done` = **"draft link ready, tap to send"**, never *"message sent"*.
  - `reminder` / `calendar_event` `done` = **"calendar file ready, tap to add"**, never *"reminder set"* or *"event added"*.
- **Alternative:** Say *"Reminder set"* or *"WhatsApp sent"* once the artifact is generated.
- **Why:** Kaam cannot observe whether the user imported the `.ics` file or hit Send inside WhatsApp. Saying otherwise violates the verifier honesty invariant.
- **Status:** Confirmed by user (25 Dec 2026).

## D09 — `draft` Is a Real Persisted Transition, Immediately Validated
- **Decision:** Every accepted `create` proposal is inserted with `status='draft'` (event `task_created`), immediately evaluated by Validator, and transitioned in the same turn to `needs_input` or `awaiting_approval` (event `validation_needs_input` / `validation_passed`).
- **Alternative:** Skip inserting `draft` and insert straight as `needs_input`/`awaiting_approval`.
- **Why:** Preserves all 7 specified states meaningfully in the audit trail while ensuring the user never sees stuck `draft` rows.
- **Status:** Accepted.

## D10 — Corrections Require Open-Task Context + Explicit `operation` Field
- **Decision:** Pass currently open tasks (`needs_input`, `awaiting_approval`) with their `id`, `title`, `action_type`, and current time/message into the Planner prompt. Support `operation: "create" | "update" | "cancel"` with `target_task_id`. Never permit Planner corrections on `running`, `done`, or `cancelled` tasks. On an `update` to a task that already has an unambiguous stored time (e.g., `16:00`), a bare hour like *"Nahi, 5 baje"* may inherit the existing task's AM/PM period if the resulting time is in the future; on `create` or when the target task had no time, bare hours always force `needs_input`.
- **Alternative:** Treat every voice note independently with no prior task context, or reject all bare hours even during contextual corrections.
- **Why:** Natural voice follow-ups like *"nahi, 5 baje"* or *"cancel kar do"* are required for the hackathon demo and eval set. Without open-task context and `target_task_id`, corrections spawn duplicates instead of fixing the pending task; allowing meridiem inheritance *only* from an existing unambiguous task keeps creation strictly safe while making follow-up corrections feel natural.
- **Status:** Accepted.

## D11 — Synchronous Local Execution in `POST /api/tasks/{id}/approve`
- **Decision:** Execute and verify locally inside the `/approve` request handler with atomic `awaiting_approval -> running -> done|failed` transitions and boot-time recovery for orphaned `running` rows.
- **Alternative:** Background job queue / worker thread / Celery / APScheduler.
- **Why:** v1 actions (writing a tiny `.ics` file, validating a `wa.me` URL, inserting a SQLite row) take <20 ms. A background worker adds race conditions, polling endpoints, and failure states for zero gain.
- **Status:** Accepted.

## D12 — Optimistic Locking + Payload Hash Binding for Approvals
- **Decision:** `POST /api/tasks/{id}/approve` and `/retry` require both `expected_version` and `payload_hash`. Any edit increments `version`, recomputes `payload_hash`, clears `approved_*`, and forces re-approval.
- **Alternative:** Approve by `task_id` alone.
- **Why:** Prevents TOCTOU bugs where a voice correction or edit updates a task right as the user clicks Approve in another tab, guaranteeing the user executes *only* what they visually approved.
- **Status:** Accepted.

## D13 — Deterministic Reply Templates (No Free-Form LLM Replies After Execution)
- **Decision:** `kaam/replies.py` formats confirmation, clarification, and failure speech/text from verified DB rows and `VerificationResult`. Planner's `user_message` is used *only* for `chitchat` and `refused` turns (where no task mutation occurred).
- **Alternative:** Ask `sarvam-105b` to narrate the result after execution.
- **Why:** Eliminates a known ARYA bug (where the LLM once said an email was sent *"with the original text"* after an approved edit) and guarantees zero extra LLM latency after tapping Approve.
- **Status:** Accepted.

## D14 — `bulbul:v3` WAV Blob Playback, User-Language Reply, Server-Generated Only
- **Decision:** Use `bulbul:v3` REST `POST /text-to-speech` returning base64 WAV, replying in the user's detected language (`mixed` → `hi-IN`). `POST /api/tts` accepts **only `reply_id`** belonging to the caller's `session_id` (never arbitrary client text).
- **Alternative:** Allow client to send arbitrary `text` to `/api/tts`, or use MSE streaming / `bulbul:v4-flash`.
- **Why:** Accepting only `reply_id` prevents a public demo from being abused as a free Sarvam TTS proxy. `bulbul:v3` keeps the speaker list simple (37 names); Marathi voice quality will be checked by ear during `T1`/UI QA.
- **Status:** Confirmed by user (25 Dec 2026).

## D15 — Web Lookup Cut; Hosted Demo Scope Added
- **Decision:** Cut web lookup entirely. Add `session_id` scoping on all reads/writes, `KAAM_DEMO_PASSCODE`, `KAAM_DAILY_CAP` (`usage_daily`), `KAAM_ALLOWED_ORIGINS`, and `Dockerfile` with `ffmpeg`.
- **Alternative:** Local-only demo + optional web lookup stretch goal.
- **Why:** Judges need a working public URL with a shared passcode plus a demo video, and cutting web lookup protects the 5-day solo schedule.
- **Status:** Confirmed by user (25 Dec 2026).

## D16 — `time_phrase` Substring Scoping & `refusals[]` Alongside `proposals[]`
- **Decision:** Every proposal includes `time_phrase` (exact transcript substring); Validator verifies it is a real substring and scans for AM/PM cues **only inside `time_phrase`**. Replace single `refusal_reason` with `refusals[]`, allowed alongside valid `proposals[]` (`intent: "partial"`).
- **Alternative:** Scan the entire transcript for AM/PM words; fail whole turn if any part is unsupported.
- **Why:** In multi-task notes like *"kal subah 9 baje call aur kal 5 baje dentist"*, whole-transcript scanning leaks *"subah"* onto the ambiguous dentist task. And in mixed valid+unsupported requests, valid tasks shouldn't be thrown away just because one request must be refused.
- **Status:** Confirmed by user (25 Dec 2026).

## D17 — `email_draft` Compose Link & Google Calendar Link Beside `.ics`
- **Decision:** Add `email_draft` to the 28 Dec scope as a pre-filled compose link (`mailto:` / Gmail compose URL, `to_email` optional, never connects to SMTP, never reported as *"sent"*). Also show a pre-filled Google Calendar compose link (`calendar.google.com/calendar/render?action=TEMPLATE&...`) beside every verified `.ics` download for `reminder` and `calendar_event`.
- **Alternative:** Gmail OAuth / SMTP integration for real email sending; `.ics`-only calendar output.
- **Why:** Pre-filled compose links give users one-tap convenience without OAuth setup, credential risk, or accidental sends, matching the same honesty contract as `wa.me/?text=`.
- **Status:** Confirmed by user (25 Dec 2026).

## D18 — Floating Companion via Document Picture-in-Picture (Gated 29 Dec)
- **Decision:** Add a 29 Dec ticket for an optional floating companion window using the Document Picture-in-Picture API (minimal orb, tap to talk, status label, approve button), falling back seamlessly to the normal page when unsupported. Start with a spike testing whether mic recording (`getUserMedia` / `MediaRecorder`) works reliably when initiated from the PiP window. **Do not start until all core actions and evals pass.**
- **Alternative:** Electron/Tauri desktop overlay or always-on popup window.
- **Why:** Zero extra packaging or desktop install for a web hackathon demo, while gating it behind core completion protects the 30 Dec submission deadline.
- **Status:** Confirmed by user (25 Dec 2026).
