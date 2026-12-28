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
| **Planner** | `sarvam-105b` (`reasoning_effort=none`, `temperature=0`, `max_tokens=2048`, `json_object` + Pydantic + 1 repair retry) | `364–463 ms` (52-case eval `p50=361 ms`, `p95=1014 ms`) |
| **TTS** | `bulbul:v3` (`text` + `language_code`, `mixed` → `hi-IN`, server-generated `reply_id` only) | `659–818 ms` |

### Eval Results (`evals/cases.jsonl`, 52 cases — 28 Dec 2026)
- **Final full 52-case live run:** **`50/52 (96.2%)`**, `p50=361 ms`, `p95=1014 ms` (previous passes: `42/52 (80.8%)` → `47/52 (90.4%)` → **`50/52 (96.2%)`**).
- **50/50** on `eval-01`–`eval-18`, `eval-20`–`eval-22`, `eval-24`–`eval-52` — including deterministic relative duration (`eval-11`), cue math (`eval-12`), explicit calendar dates (`eval-13`), multi-task scoping (`eval-31`, `eval-32`), corrections (`eval-24`–`26`), chit-chat (`eval-27`–`28`), refusals/prompt-injection (`eval-29`–`30`), email drafts (`eval-33`–`35`), and all cue/midnight/boundary cases (`eval-36`–`52`).
- Zero false approvals on ambiguous times. The 2 remaining misses failed safely: `eval-19` (model emitted forbidden `start_at_ist` twice; Pydantic rejected and failed closed) and `eval-23` (model left `note` body empty; validator sent it to `needs_input`). See [docs/PROGRESS.md](docs/PROGRESS.md) for full details.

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

## Deploy on Render (Free Web Service, Docker)

The [Dockerfile](Dockerfile) installs `ffmpeg`, runs as non-root user `kaam`, binds to `0.0.0.0`, and uses Render's `$PORT` (`${PORT:-8000}`) with `--proxy-headers` for HTTPS cookies.

> **Free hosting caveat:** Render's **Free** web service **sleeps after inactivity** (first request takes ~30–60 s to wake up) and uses an **ephemeral filesystem**. **Every sleep/restart/redeploy resets saved tasks, notes, `.ics` files, and the SQLite `usage_daily` request counter.** Use this for live demoing only; attach a paid persistent disk at `/app/data` if you ever need durability.

### Render service settings
- **Environment / Runtime:** `Docker`
- **Branch:** `main`
- **Instance Type:** `Free`
- **Health Check Path:** `/health`
- **Dockerfile Path:** `./Dockerfile`

### Environment variables on Render (no secrets committed)

| Name | Required | Example Value | Purpose |
|---|---|---|---|
| `SARVAM_API_KEY` | **Yes** | `your_sarvam_api_key_here` | Server-side Sarvam API key (never sent to browser) |
| `KAAM_DEMO_PASSCODE` | **Yes** | `choose_a_shared_passcode` | Shared passcode judges enter on the unlock screen |
| `KAAM_ALLOWED_ORIGINS` | **Yes** | `https://kaam-xxxx.onrender.com` | Exact HTTPS origin(s), comma-separated, no wildcards |
| `KAAM_DAILY_CAP` | **Yes** | `200` | Daily IST billable request cap (`usage_daily` table) |
| `KAAM_DB_PATH` | Optional | `/app/data/kaam.db` | Already set in `Dockerfile` |
| `KAAM_ARTIFACTS_DIR` | Optional | `/app/data/artifacts` | Already set in `Dockerfile` |
| `KAAM_STT_MODEL` | Optional | `saaras:v4` | Default STT model |
| `KAAM_LLM_MODEL` | Optional | `sarvam-105b` | Default Planner model |
| `KAAM_LLM_MAX_TOKENS` | Optional | `2048` | Explicit `max_tokens` per Planner call |
| `KAAM_LLM_REASONING_EFFORT` | Optional | `none` | Must stay `none` for fast clean `json_object` output |
| `KAAM_LLM_RESPONSE_FORMAT` | Optional | `json_object` | Planner output format |
| `KAAM_TTS_MODEL` | Optional | `bulbul:v3` | Default TTS model |
| `KAAM_TTS_SPEAKER` | Optional | `shubh` | Default `bulbul:v3` speaker |
| `KAAM_TTS_CODEC` | Optional | `wav` | TTS audio codec (`wav` or `mp3`) |
| `KAAM_MAX_AUDIO_SECONDS` | Optional | `30` | Server-side duration cap (matches Saaras REST limit) |
| `KAAM_MAX_AUDIO_BYTES` | Optional | `10485760` | Server-side 10 MB upload cap |
| `KAAM_FFMPEG_PATH` | Optional | `ffmpeg` | Installed in `Dockerfile` |

### Local Docker check

```cmd
docker build -t kaam .
docker run -p 8000:8000 -e PORT=8000 -e SARVAM_API_KEY=your_sarvam_api_key_here -e KAAM_DEMO_PASSCODE=your_passcode -e KAAM_DAILY_CAP=200 -e KAAM_ALLOWED_ORIGINS=http://localhost:8000 kaam
```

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
