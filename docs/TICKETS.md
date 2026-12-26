# Kaam — Revised Implementation Schedule (25–30 Dec 2026)

> **Location:** `C:\Users\abc\Downloads\kaam`
> **Rule:** Vertical slices. Every ticket ends with a real runnable verification — never claim an untested pass.
> **Scope change:** Web lookup is **cut**. Hosted demo (passcode + session scoping + daily cap + Dockerfile with `ffmpeg`) is **in scope**.

---

## Timeline

| Date | Planned Work |
|---|---|
| **25 Dec (Today)** | `T0` scaffold + `T1` Sarvam smoke probe + **thin end-to-end voice-to-note slice** (`T2`–`T3` slim). Push to public repo. |
| **26 Dec** | Buffer day — max 1 small commit (e.g., minor prompt/UI tweak or bug fix). |
| **27 Dec** | Buffer day — max 1 small commit (e.g., eval case cleanup or test hardening). |
| **28 Dec** | Full validator (`time_phrase` scoping, bare-hour, phone/email norm), full planner (`json_object`, `reasoning_effort=none`, Pydantic + 1 retry + fail closed, `refusals[]`, multi-task, corrections), 32-case evals run, **all 5 actions** (`.ics` reminder + Google Calendar link, `.ics` event + Google Calendar link, `wa.me` draft, `email_draft` compose link, note), full approval/retry/cancel/edit flow. |
| **29 Dec** | UI polish (mobile + Marathi voice check by ear), `Dockerfile` with `ffmpeg`, passcode + daily cap + `KAAM_ALLOWED_ORIGINS`, deploy public URL, full QA, **then** (only after core actions & evals pass) floating companion spike + build using Document Picture-in-Picture. |
| **30 Dec** | Final README, 2–3 min demo video, secret scan, submit. **No new features.** |

---

## 25 Dec — T0: Repo Scaffold & Guardrails
- Initialize git repo at `C:\Users\abc\Downloads\kaam`, `.gitignore` (`.env`, `reference/`, `data/`, `*.db*`, `.venv/`), `pyproject.toml`, `.env.example` (keys/config names only, no secrets).
- Scan ARYA files (`voice/stt_filter.py`, `voice/pii_mask.py`, `config/voice.yaml`, `scripts/check_secrets.py`) for secrets and personal data **before** copying anything.
- Copy clean `scripts/check_secrets.py` extended with `SARVAM_API_KEY` pattern.
- **Acceptance test:** `uv run ruff check .`, `git check-ignore reference/ .env data/kaam.db`, and `python scripts/check_secrets.py` all pass.

## 25 Dec — T1: Sarvam Live Smoke Probe
- Build `scripts/sarvam_smoke.py` verifying with real `SARVAM_API_KEY`:
  1. `POST /speech-to-text` (`saaras:v4`, `mode=codemix`, `language_code=unknown`).
  2. `POST /v2/chat/completions` (`sarvam-105b`, `max_tokens` set explicitly, `response_format: json_schema` `strict: true` with nullable fields + `time_phrase` + `refusals[]`, testing `reasoning_effort: "low"` vs `null`).
  3. `POST /text-to-speech` (`bulbul:v3`, `hi-IN`/`mr-IN`/`en-IN`, confirming `{text, language_code}` vs `{inputs, target_language_code}`).
- **Acceptance test:** `python scripts/sarvam_smoke.py` prints `STT: OK`, `LLM_JSON_SCHEMA: OK`, `TTS: OK` with real latencies and zero secret leakage. Update `docs/ARCHITECTURE.md` §6 with verified exact payload shapes.

## 25 Dec — Thin End-to-End Slice (Voice → Note → Approve → SQLite → Bulbul)
- Thinnest working loop matching `docs/` strictly:
  - Browser records audio (hard 28 s cap + live countdown + `MediaRecorder` MIME fallback + stop/interrupt guard).
  - Server enforces session cookie scope (`session_id`), logs latency per stage (`stt_ms`, `plan_ms`, `validate_ms`, `tts_ms`), calls Saaras → `sarvam-105b` (explicit `max_tokens`, 1 repair retry on invalid JSON, then plain failure message) → deterministic Validator → saves `draft` → `awaiting_approval` (or `needs_input`) in SQLite WAL with append-only `task_events`.
  - User views card, clicks **Approve** (`expected_version` + `payload_hash`) → `running` → writes `notes` row → Verifier reads row back → `done` → saves server-generated reply in `replies` → `POST /api/tts` (accepts `reply_id` only) speaks confirmation via `bulbul:v3` in user's language (`mixed` → `hi-IN`).
  - `README.md` with **Windows CMD** setup steps and a **"Reused from ARYA"** section.
- **Acceptance test:** Real local browser run creates a note from a voice clip, approves it, verifies the SQLite row + `task_events`, and plays the Bulbul confirmation audio. Unit tests pass offline.

## 28 Dec — Full Engine & All 5 Actions
- Confirm Planner stays on `json_object` with `reasoning_effort=none`, `temperature=0`, explicit `max_tokens`, Pydantic validation (`PlannerOutput`, `extra="forbid"`), 1 repair retry, then fail closed (zero tasks).
- Complete `validator.py`: `time_phrase` exact-substring check + scoped AM/PM check (Unicode/Devanagari digits normalized), past-time check, phone & optional `to_email` validation, default `+60 min` calendar duration flag, `refusals[]` alongside `proposals[]`, contextual `update`/`cancel` corrections.
- Complete `executor.py` + `verifier.py`:
  - `reminder` & `calendar_event`: RFC 5545 `.ics` (CRLF `\r\n`, `DTSTAMP`, 75-octet folding, UTC `Z`, `VALARM` for reminders) **plus a pre-filled Google Calendar compose link** beside the `.ics` download.
  - `whatsapp_draft`: `wa.me` link builder (`wa.me/?text=` when no phone).
  - `email_draft`: pre-filled compose link (`mailto:` and/or Gmail compose URL, `to_email` optional, never connects to SMTP, **never reported as "sent"**).
  - `note`: SQLite upsert keyed on `task_id`.
  - Boot-time recovery for orphaned `running` rows.
- Complete `replies.py` honesty templates (*"calendar file ready, tap to add"* for reminder/event; *"draft ready, tap to send"* for WhatsApp; *"email draft ready, tap to open"* for email draft).
- Complete API routes: `PATCH /api/tasks/{id}`, `POST /retry`, `POST /cancel`, `GET /artifact`, `GET /notes`, `GET /turns`.
- Run `evals/run.py --live` across all **32 cases** in `evals/cases.jsonl`; target **≥85% overall**, **100% on `refused_*`**, **100% on ambiguous tasks not wrongly approved**.

## 29 Dec — UI Polish, Deploy & QA
- Full task-card UI (clarify inline IST picker, edit/re-approve, `+60 min` defaulted badge, `.ics` download **beside Google Calendar link**, `wa.me` link, `email_draft` compose link, refusal banner, Notes panel, mobile layout, favicon).
- Test Marathi (`mr-IN`) `bulbul:v3` voice **by ear** and pick the clearest speaker name.
- Hosted demo hardening: `KAAM_DEMO_PASSCODE`, `KAAM_DAILY_CAP` (`usage_daily`), `KAAM_ALLOWED_ORIGINS`, `Dockerfile` with `ffmpeg`.
- Deploy public URL and run full end-to-end QA (including cross-session isolation test and passcode rejection test).

## 29 Dec — Floating Companion (Document Picture-in-Picture) *(Gated)*
- **Gate:** Start **only after** all 28 Dec core actions (`.ics` + Google Calendar link, `wa.me`, `email_draft`, `note`) and the 32-case eval suite pass.
- **First spike:** Verify in Chrome/Edge whether mic recording (`getUserMedia` / `MediaRecorder`) works reliably when started from a button inside a Document Picture-in-Picture window (and whether recording continues when the main tab loses focus). Record the real result before writing UI code.
- **Scope (if spike passes):** Minimal floating window with: orb (idle / listening / thinking / speaking), tap-to-talk button (28 s cap + countdown), concise status line, and inline **Approve** button for the latest `awaiting_approval` task (bound to `expected_version` + `payload_hash`).
- **Fallback:** If `window.documentPictureInPicture` is unsupported (e.g., Firefox/Safari/mobile) or the user closes the PiP window, fall back seamlessly to the normal page with zero errors.
- **Acceptance test:**
  1. On unsupported browser / simulated missing API, button hides or shows fallback notice and normal page works unchanged.
  2. On Chrome/Edge, opening the companion pops out the floating window, orb reacts to state, tap-to-talk records + submits a turn, and Approve executes & verifies the task while staying synced with the main tab.

## 30 Dec — Ship
- Finalize `README.md` with architecture diagram, Sarvam models, eval score table, and honest v1 limits.
- Record 2–3 min demo video (Marathi voice note, Hinglish multi-task + correction, partial refusal, `.ics` import, `wa.me` draft, Bulbul voice reply).
- Run `scripts/check_secrets.py`, submit before deadline. **No new features.**
