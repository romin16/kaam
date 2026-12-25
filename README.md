# Kaam

Voice-to-task web app for Hindi, Marathi, English, and mixed speech — built for the **Sarvam Year-End Hackathon (*Stop Procrastinating*)**.

**Pipeline:** Saaras (`saaras:v4`) → Planner (`sarvam-105b`, strict JSON schema) → Validator (pure code) → User Approval → Executor → Verifier (read-back check) → Bulbul (`bulbul:v3`).

> **Current status (25 Dec 2026 thin slice):** End-to-end voice → note task → approve → SQLite verify → Bulbul confirmation is implemented. Full 4-action support (`.ics` reminders, `.ics` calendar events, `wa.me` drafts, contextual corrections) and hosted demo hardening are scheduled for 28–29 Dec per [docs/TICKETS.md](docs/TICKETS.md).

## Windows CMD Setup

```cmd
cd C:\Users\abc\Downloads\kaam
copy .env.example .env
notepad .env
```

Fill in `SARVAM_API_KEY` inside `.env` (never commit `.env`). Then install dependencies and run:

```cmd
uv sync --extra dev
uv run python scripts/sarvam_smoke.py
uv run uvicorn kaam.app:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000` in Chrome or Edge.

### Checks

```cmd
uv run pytest -q
uv run ruff check .
uv run python scripts/check_secrets.py
```

## Reused from ARYA

Nothing in `reference/` is committed (gitignored). All reused pieces were scanned for secrets and personal data before copying:

- **Audio duration/silence hallucination filter** (`voice/stt_filter.py` + `config/voice.yaml`) → adapted into `kaam/voice_utils.py` and `config/voice.yaml`.
- **TTS PII masking** (`voice/pii_mask.py`) → copied into `kaam/voice_utils.py` (`mask_for_tts`).
- **Browser mic capture & TTS interruption guards** (`frontend/arya.html`: `getMicStream` reuse, `MediaRecorder` MIME fallback, `speakGeneration` counter + `AbortController` + blob cleanup) → adapted into `static/app.js` with a **28 s hard cap** and countdown bar.
- **IST `ZoneInfo("Asia/Kolkata")` pattern** (`core/graph/runtime.py`) → extracted into pure `kaam/time_ist.py`.
- **Secret scanner** (`scripts/check_secrets.py`) → adapted and extended with `SARVAM_API_KEY`.
- **Dropped:** desktop control, browser automation, n8n workflows, LangGraph/LangChain/MCP, Postgres/pgvector, personal memory, ElevenLabs, Groq, Porcupine wake word, Langfuse.

## Docs

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- [docs/schema.md](docs/schema.md)
- [docs/DECISIONS.md](docs/DECISIONS.md)
- [docs/TICKETS.md](docs/TICKETS.md)
- [evals/cases.jsonl](evals/cases.jsonl) (32 cases)
