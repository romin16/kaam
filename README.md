# Kaam

**Stop Procrastinating** — a voice-to-task web app for Hindi, Marathi, English, and code-mixed speech, built for the **Sarvam Year-End Hackathon**.

```mermaid
flowchart LR
    U["User (Voice <=28s / Text)"] --> STT["Saaras v4 STT\n(codemix, auto LID)"]
    STT --> LLM["sarvam-105b Planner\n(json_object, effort=none)"]
    LLM --> VAL["Deterministic Validator\n(time_phrase + IST + allowlist)"]
    VAL --> APP["User Approval\n(version + payload hash)"]
    APP --> EXE["Executor\n(.ics / wa.me / mailto / note)"]
    EXE --> VER["Read-back Verifier\n(only verifier marks done)"]
    VER --> TTS["Bulbul v3 TTS\n(server-generated reply only)"]
```

## What Kaam Does

- **5 verified actions** (all require explicit user approval):
  1. **Reminder** — RFC 5545 `.ics` file with `VALARM` + pre-filled Google Calendar link (*"calendar file ready, tap to add"*, never *"reminder set"*).
  2. **Calendar event** — RFC 5545 `.ics` file (defaults to +60 min if end time omitted, clearly flagged) + Google Calendar link.
  3. **WhatsApp draft** — `https://wa.me/...` link (`wa.me/?text=...` if no phone given; never invents numbers; *"draft ready, tap to send"*).
  4. **Email draft** — pre-filled `mailto:` + Gmail compose link (optional `to_email`; never connects to SMTP; *"email draft ready, tap to open"*).
  5. **Note / Checklist** — persisted to SQLite and read back before confirmation.
- **Refusals alongside valid tasks:** mixed requests like *"gym reminder + send email to boss"* keep the valid reminder and explain why email sending is refused.
- **Contextual corrections:** *"nahi, 5 baje"* or *"cancel kar do"* updates or cancels open pending tasks instead of duplicating them.
- **Append-only audit trail:** SQLite triggers block `UPDATE` and `DELETE` on `task_events`.

## Sarvam AI Models & Measured Latency (Live, 25–26 Dec 2026)

| Stage | Model & Mode | Measured Latency |
|---|---|---|
| **STT** | `saaras:v4` (`mode=codemix`, `language_code=unknown`, ≤30 s REST limit) | `261–266 ms` |
| **Planner** | `sarvam-105b` (`reasoning_effort=none`, `temperature=0`, `max_tokens=2048`, `json_object` + Pydantic + 1 repair retry) | `364–463 ms` (eval `p50=716 ms`) |
| **TTS** | `bulbul:v3` (`text` + `language_code`, `mixed` → `hi-IN`, server-generated `reply_id` only) | `659–818 ms` |

### Eval Results (`evals/cases.jsonl`, 35 cases)
- Initial full 35-case live run: **28/35 (80.0%)**, `p50=716 ms`, `p95=2889 ms` (0 prompt-injection failures, 0 ambiguous-time false approvals).
- After root-cause fixes (`next_7_days` table, checklist rule, verbatim phone rule, `end_time_ist=null` rule, send-vs-draft guard, date inheritance on open `needs_input` updates), targeted re-runs passed all 7 previously failing cases (`eval-03, eval-06, eval-08, eval-20, eval-25, eval-29, eval-32`). A full 35-case regression run is listed as a pre-submission check in [docs/PROGRESS.md](docs/PROGRESS.md).

## Windows CMD Setup (Local)

```cmd
cd C:\Users\abc\Downloads\kaam
copy .env.example .env
notepad .env
```

Set `SARVAM_API_KEY` inside `.env` (leave `KAAM_DEMO_PASSCODE` blank for local dev). Never commit `.env`.

```cmd
uv sync --extra dev
uv run python scripts\sarvam_smoke.py
uv run uvicorn kaam.app:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000` in Chrome or Edge.

## Docker / Hosted Deploy

The `Dockerfile` includes `ffmpeg` and runs as a non-root user.

```cmd
docker build -t kaam .
docker run -p 8000:8000 -e SARVAM_API_KEY=your_key -e KAAM_DEMO_PASSCODE=your_passcode -e KAAM_DAILY_CAP=200 -e KAAM_ALLOWED_ORIGINS=https://your-app.example.com kaam
```

Required env vars for a public demo (Render / Railway / Fly.io):
- `SARVAM_API_KEY` — server-side only (never exposed to the browser)
- `KAAM_DEMO_PASSCODE` — shared passcode judges enter to unlock a session
- `KAAM_DAILY_CAP` — IST daily billable request cap persisted in SQLite (`usage_daily`)
- `KAAM_ALLOWED_ORIGINS` — comma-separated exact HTTPS origin(s), no wildcards
- Mount a persistent volume at `/app/data` if you want SQLite + `.ics` artifacts to survive redeploys.

## Checks

```cmd
uv run pytest -q
uv run ruff check .
uv run python -m evals.run
uv run python scripts\check_secrets.py
```

## Honest v1 Limits

- No real email sending, WhatsApp sending, SMS, phone calls, or background push reminders (links open pre-filled drafts / calendar files for the user to confirm).
- Saaras REST STT caps audio at 30 s; Kaam enforces a **28 s** recording cap with a live countdown.
- Single-user/session SQLite storage (no accounts or OAuth; sessions are isolated via HttpOnly cookies).

## Reused from ARYA

Nothing from `reference/` is committed (gitignored). All reused files were scanned for secrets and personal data before copying:
- **Audio duration/silence hallucination filter** (`voice/stt_filter.py` + `config/voice.yaml`) → `kaam/voice_utils.py`, `config/voice.yaml`.
- **TTS PII masking** (`voice/pii_mask.py`) → `kaam/voice_utils.py` (`mask_for_tts`).
- **Browser mic capture & TTS interruption guards** (`frontend/arya.html`) → `static/app.js` (raised to 28 s hard cap + countdown).
- **IST `ZoneInfo("Asia/Kolkata")` pattern** (`core/graph/runtime.py`) → `kaam/time_ist.py`.
- **Secret scanner** (`scripts/check_secrets.py`) → extended with `SARVAM_API_KEY`.
- **Dropped:** desktop control, browser automation, n8n, LangGraph/LangChain/MCP, Postgres/pgvector, personal memory, ElevenLabs, Groq, Porcupine, Langfuse.
