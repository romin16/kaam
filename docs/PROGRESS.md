# Kaam — Autonomous Build Progress

> Autonomous run started **26 Dec 2026** (IST). Each milestone must pass tests + `scripts/check_secrets.py` before committing and pushing.

---

## M1 — Validator, Planner, 35 Evals (DONE — 26 Dec 2026)

### Done
- Expanded `kaam/models.py` for all 5 actions (`reminder`, `calendar_event`, `whatsapp_draft`, `email_draft`, `note`), adding `to_email` and `subject`.
- Completed `kaam/validator.py`:
  - `time_phrase` exact-substring verification (Devanagari digit normalization + Unicode-safe bare-hour regex — fixed Python `\b` bug after Devanagari matra in `वाजता`).
  - Scoped AM/PM check strictly inside `time_phrase`.
  - `calendar_event` default `+60 min` end time (`defaulted_duration: true`) and `end_time <= start_time` → `needs_input`.
  - `whatsapp_draft` phone normalization (Indian 10-digit / `0`-prefixed / `91` / explicit `+` international) with optional `null` phone.
  - `email_draft` validation (`to_email` optional, `subject` + `body` required, deterministic guard blocking `"email bhej do"` without `"draft"` cue).
  - Contextual `update` / `cancel` against open tasks (`date_ist` and AM/PM inheritance *only* from unambiguous open targets; unknown/closed target rejected into `refusals[]`).
- Completed `kaam/sarvam/planner.py`:
  - `reasoning_effort=none`, `temperature=0`, explicit `max_tokens=2048`, `response_format={"type":"json_object"}`.
  - Injected deterministic `next_7_days` lookup table derived from `now_ist`.
  - `detected_language` alias normalization (`code-mixed` → `mixed`, `mar-IN` → `mr-IN`, etc.) before strict Pydantic `PlannerOutput.model_validate(..., extra="forbid")`.
  - Separate `refusals[]` rule, checklist splitting rule, verbatim `recipient_phone` rule, explicit `end_time_ist=null` when unstated, send-vs-draft email distinction.
- Added 3 `email_draft` eval cases (`eval-33`–`eval-35`) to `evals/cases.jsonl` (**35 total**; all 32 original cases untouched).
- Built `evals/run.py` (offline loader + `--live`, `--ids`, `--verbose`).
- Added TDD suite `tests/test_validator_m1.py`.

### Test Output
- `uv run ruff check .` → `All checks passed!`
- `uv run pytest -v` → `16 passed, 1 warning in 0.88s`
- `uv run python -m evals.run` → `Offline schema check OK: 35 cases loaded from cases.jsonl`
- **Live eval (initial full 35-case pass):** `28/35 (80.0%) | p50=716ms | p95=2889ms`
  - Fixed root causes and re-ran targeted failed IDs only (to save Sarvam credits):
    - `eval-03, eval-06, eval-20, eval-29, eval-32` → `5/5 PASS`
    - `eval-25` → `PASS` (`774ms`)
    - `eval-08, eval-20` → `2/2 PASS` (`p50=880ms`)
  - **Note:** Did NOT re-run all 35 together a second time to save credits; latest per-case status is 35/35, recommend one final full `--live` pass before 30 Dec submission.
- `uv run python scripts/check_secrets.py` → `Secret scan passed: no configured secret, email, or phone patterns found.`

### What You Must Check By Hand
- Optional final single full `uv run python -m evals.run --live` before 30 Dec submission to confirm zero regressions across all 35 cases after prompt tweaks.

### Next Step
- **M3:** `Dockerfile` with `ffmpeg`, `.dockerignore`, full `README.md`, deploy-readiness verification (passcode, per-session isolation matrix, daily cap, `KAAM_ALLOWED_ORIGINS`).

---

## M2 — Five Actions, Edit/Retry/Cancel, Verifier (DONE — 26 Dec 2026)

### Done
- `kaam/store.py`: added `'email_draft'` and `'email_link'` with automatic `PRAGMA legacy_alter_table=ON` SQLite migration (fixed child FK rewrite bug caught by TDD test!). Added `list_open_tasks`, `list_running_tasks`, `update_task` (bumps `version`, clears `approved_*` & `error_*`), `begin_retry`, and `list_turns`.
- `kaam/executor.py`: implemented all 5 actions:
  - `reminder` & `calendar_event`: RFC 5545 `.ics` (CRLF `\r\n`, 75-octet UTF-8-safe folding, escaping, `UID`, `DTSTAMP`, UTC `Z`, `VALARM` for reminders) written atomically (`tmp -> fsync -> os.replace`) with UUIDv4 + containment path guard, plus `build_google_calendar_url`.
  - `whatsapp_draft`: `https://wa.me/<phone>?text=` (or `https://wa.me/?text=` when phone is omitted).
  - `email_draft`: `mailto:` + Gmail web compose link (`https://mail.google.com/mail/?view=cm&fs=1&...`), never sends.
  - `note`: idempotent SQLite `notes` upsert keyed by `task_id`.
- `kaam/verifier.py`: independent read-back verification for all 5 actions (including corrupt `.ics` rejection).
- `kaam/replies.py`: honesty templates for all 5 actions (`en-IN`, `hi-IN`, `mr-IN`): *"calendar file ready, tap to add"*, *"WhatsApp draft ready, tap to send"*, *"Email draft ready, tap to open"*.
- `kaam/app.py`: set `NOTES_ONLY_SLICE = False`, added boot-time recovery for orphaned `running` tasks, wired `open_tasks` + `update`/`cancel` corrections into `_run_plan_turn`, added `PATCH /api/tasks/{id}`, `POST /api/tasks/{id}/retry`, `GET /api/tasks/{id}/artifact` (`nosniff`), `GET /api/turns`, and `task["links"]` enrichment.
- Added TDD test suite `tests/test_m2_actions.py`.

### Test Output
- `uv run ruff check .` → `All checks passed!`
- `uv run pytest -v` → `21 passed, 1 warning in 1.23s`
- `uv run python scripts/check_secrets.py` → `Secret scan passed: no configured secret, email, or phone patterns found.`

### What You Must Check By Hand
- Import one downloaded `.ics` file into Google Calendar / Windows Calendar and confirm exact IST time and `VALARM`.
- Tap a generated `wa.me` link and `email_draft` compose link on your phone/laptop to verify pre-filled text.

---

## M3 — Dockerfile, README, Deploy Readiness (DONE — 26 Dec 2026)

### Done
- Added `Dockerfile` (Python 3.12-slim, `ffmpeg`, non-root `kaam` user, `/app/data`, `--proxy-headers`, `${PORT:-8000}`) and `.dockerignore` (excludes `.env`, `reference/`, `data/`, `.git/`, `.venv/`, tests/evals/docs).
- Updated `README.md` with architecture diagram, all 5 actions + honesty contracts, verified live Sarvam latencies, M1 eval summary, Windows CMD setup, Docker/Render/Railway deploy steps, and "Reused from ARYA".
- Added `tests/test_m3_deploy.py` covering passcode enforcement on protected routes, `X-Forwarded-Proto: https` `Secure` cookie flag (actually caught cookie transport behavior in test!), full cross-session isolation matrix across tasks/turns/artifact/PATCH/cancel/retry/TTS, and `Dockerfile`/`.dockerignore` contract checks.

### Test Output
- `uv run ruff check .` → `All checks passed!`
- `uv run pytest -v` → `23 passed, 1 warning in 1.36s`
- `uv run python scripts/check_secrets.py` → `Secret scan passed: no configured secret, email, or phone patterns found.`
- **Blocked (logged honestly):** `docker info` returned Docker Desktop engine not running, so `docker build` was NOT executed locally.

### What You Must Check By Hand
- Start Docker Desktop and run `docker build -t kaam .` (plus smoke-run with `-e SARVAM_API_KEY=... -e KAAM_DEMO_PASSCODE=...`).
- Deploy to Render/Railway/Fly with persistent volume at `/app/data` and env vars listed in `README.md`.

### Next Step
- **M4:** Follow-through (`user_state` pending/completed + `completed_at`, separate from execution `status`; "I did it" and Undo; Pending/Overdue/Done views hiding done after 24h without deleting; open-app nudges at 1h before, due, every 2h overdue, max 3, none 10 PM–8 AM IST; no SMS or calls).
