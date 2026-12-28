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
- See **M6** below (all milestones implemented; ready for manual QA, Docker build, deploy, and demo video).

---

## M6 — Floating PiP Companion (DONE WITH PENDING MIC SPIKE — 26 Dec 2026)

### Done
- Added `static/pip.js` and wired it into `static/index.html`:
  - Feature-detected (`"documentPictureInPicture" in window`); `#pip-btn` stays hidden on unsupported browsers (Firefox/Safari/mobile) so normal page works unchanged.
  - Opens a 280×270 floating Lotus window with SVG lotus button, live status line (`kaam:state`), latest `awaiting_approval` task title, and inline **Approve** button (`kaam:tasks`).
  - Calls `window.KaamUI.toggleRecord()` / `approveTask()` in the **opener window** context to avoid PiP document mic-permission quirks.
  - Cleans up cleanly on `pagehide`. Zero `innerHTML`.
- Added `tests/test_m6_pip.py` (offline contract + XSS hygiene check).
- Added `docs/LATER.md` capturing post-hackathon deferred ideas (zero scope creep).

### Test Output
- `uv run ruff check .` → `All checks passed!`
- `uv run pytest -v` → `30 passed, 1 warning in 1.63s`
- Live HTTP probe (`uvicorn` on `127.0.0.1:8021`): `/health`, `/`, `/static/styles.css`, `/static/app.js`, `/static/pip.js`, `/static/manifest.json`, `/static/sw.js`, `/favicon.ico` → all `200 OK`.
- `uv run python scripts/check_secrets.py` → `Secret scan passed: no configured secret, email, or phone patterns found.`
- **NOT RUN / PENDING (honest spike status):** Physical microphone recording started from inside a live Chrome/Edge Document Picture-in-Picture window cannot be automated in this environment (no real mic hardware / interactive PiP session). Per your rule, if mic fails when you click **Float** → lotus button on 28 Dec, skip PiP by removing `<script src="/static/pip.js"></script>` from `static/index.html`.

### What You Must Check By Hand (28–29 Dec)
1. **PiP mic spike:** In Chrome/Edge at `http://127.0.0.1:8000`, click **Float** → tap the lotus inside the floating window while another app/tab is focused. Confirm recording starts, stops, and returns a task. If blocked, remove `pip.js` script tag.
2. **Marathi voice by ear:** Record a Marathi voice note and verify `bulbul:v3` (`mr-IN`, `shubh`) sounds clear.
3. **Real artifact imports:** Download one `.ics` file (import into Google/Windows Calendar, verify exact IST time + `VALARM`), tap one `Google Calendar` link, one `wa.me` link, and one `mailto:` / `Gmail` link.
4. **Follow-through & UI:** Test Pending/Overdue/Done tabs, "I did it" / Undo, Edit/Clarify IST form, mobile viewport, and PWA Install prompt.
5. **Docker + Deploy:** Start Docker Desktop, run `docker build -t kaam .`, deploy with `SARVAM_API_KEY`, `KAAM_DEMO_PASSCODE`, `KAAM_DAILY_CAP`, `KAAM_ALLOWED_ORIGINS`.

---

## Hour-vs-Cue Validator & Full 43-Case Live Eval (DONE — 27 Dec 2026)

### Done
- `kaam/validator.py`: added `hour_matches_time_cue(time_phrase, hour)` enforcing that every cue inside `time_phrase` agrees with the resolved 24h hour:
  - Morning (`subah`/`subhe`/`subha`/`suba`/`savere`/`sawere`/`morning`/`sakali`/`सुबह`/`सकाळी`): `04–11`
  - Afternoon (`dopahar`/`dopher`/`dupahar`/`afternoon`/`dupari`/`दोपहर`/`दुपारी`): `12–16`
  - Evening (`shaam`/`sham`/`saam`/`evening`/`sandhyakali`/`शाम`/`संध्याकाळी`): `16–21`
  - Night (`raat`/`rat`/`night`/`ratri`/`रात`/`रात्री`): `19–23` or `00–03` (handles `raat` after midnight)
  - `am`/`a.m.` (`00–11`), `pm`/`p.m.` (`12–23`), `noon` (`12`), `midnight` (`0`)
  - Bare `12 baje` still forces `needs_input`; `dopahar 12 baje` accepts `12:00` (rejects `00:00`); `raat 12 baje` accepts `00:00` (rejects `12:00`); `subah 12 baje` rejected to `needs_input`.
- `tests/test_validator_m1.py`: added mismatch/valid/bare-12 matrix test.
- `evals/run.py`: added polite `--delay 2.5` spacing and `429` retry/backoff (first unpaced run hit Sarvam `HTTP 429` after `eval-18`).

### Test Output
- `uv run ruff check .` → `All checks passed!`
- `uv run pytest -q` → `34 passed, 1 warning in 1.86s`
- **Full 43-case live eval (`--live --delay 2.5`, single un-throttled pass):**
  - **`38/43 (88.4%) | p50=467ms | p95=1209ms`**
  - 100% on `eval-36`–`eval-43` (8/8), `missing_details_*` (7/7 + `eval-31` + `eval-43`), `correction_*` (3/3), `chitchat_*` (2/2), `refused_*` (2/2), `email_draft` (3/3).
  - 5 model misses: `eval-07` (missing WhatsApp message), `eval-13` (`31st December` → `2027-01-01`), `eval-21` (empty `recipient_name`), `eval-22` (2 tasks instead of 3), `eval-32` (failed closed safely after 2 invalid JSON outputs).
- `uv run python scripts/check_secrets.py` → `Secret scan passed: no configured secret, email, or phone patterns found.`

---

## Phase 2 — Accuracy Only (DONE — 28 Dec 2026)

### Done (No New Features)
- `kaam/validator.py`:
  - Added `sanjhe`/`sanjh` (evening `16–21`) and `dopehar`/`duphar` (afternoon `12–16`), whole-word match only.
  - Added explicit `raat` after-midnight rule: `"aaj raat 12 baje"` / `"aaj raat 1 baje"` (hours `0–3` with night cue on today's date when already past) rolls forward `+1 day` to tonight's upcoming midnight/early-morning IST.
  - Added **spoken clock-hour consistency check** (`(hhmm[0] % 12) == (spoken_12 % 12)`) catching model bugs like `"aaj rat 10 baje"` → `00:10` (`eval-40`) and `"5 baje"` → `16:00` (`eval-24`). On contextual `update` to an unambiguous open task, uses spoken hour + inherited AM/PM.
- `kaam/sarvam/planner.py`:
  - Removed 18-null-key bloat from `JSON_SHAPE_EXAMPLE` (only `operation`/`action_type`/`title` required; omit unused optional fields) to eliminate invented keys and whitespace loops.
  - Normalized Devanagari numerals `०`–`९` → `0`–`9` in the prompt copy sent to `sarvam-105b` (original transcript kept untouched in DB/UI; fixes `eval-25`).
  - Added explicit rules for `date_ist=null` when no date is spoken, exact explicit calendar dates, and `sanjhe`/`dopehar`/`duphar`/`raat 12 baje`/`raat 1 baje`.
- `evals/cases.jsonl`: added `eval-44`–`eval-52` (**52 cases total**; no existing expected answers weakened or modified): `sanjhe`, `dopehar`, `dupahar`, `dopahar 12 baje`, `raat 12 baje`, `raat 1 baje`, bare `kal 12 baje`, `subhedar` non-cue, contradictory `subah 20:00`.
- `tests/test_validator_m1.py`: added tests for `raat` after-midnight rollover, `sanjhe`/`dopehar`/`duphar` whole-word check, `aaj rat 10 baje` + `00:10` rejection, and `update` spoken-hour resolution (`5 baje` on `16:00` → `17:00`).

### Eval & Test Results (28 Dec 2026)
- `uv run ruff check .` → `All checks passed!`
- `uv run pytest -q` → `34 passed, 1 warning in 1.83s`
- **Pass 1 (52 cases, `--live --delay 2.5`):** `42/52 (80.8%) | p50=556ms | p95=3219ms`
  - Root cause A — JSON bloat / extra keys / whitespace loop (4): `eval-29`, `eval-30`, `eval-33`, `eval-43`
  - Root cause B — Validator missing spoken-hour check (2): `eval-40` (`00:10` for `rat 10`), `eval-24` (`16:00` echoed for `5 baje`)
  - Root cause C — Devanagari numeral blind spot (1): `eval-25` (`५` misread as missing hour)
  - Root cause D — Model date / multi-task slips (3): `eval-13` (`31st Dec` → `2027-01-01`), `eval-19` (defaulted `date_ist` to today), `eval-23` (dropped note task)
- **Pass 2 after root-cause fixes (52 cases, `--live --delay 2.5`):**
  - **`47/52 (90.4%) | p50=414ms | p95=763ms`** (**+5 cases, p95 4.2× faster**)
  - 5 remaining misses (all safe failures or date slip): `eval-11` (`in 2 hours` omitted `date_ist`), `eval-12` (`aaj raat 9:30` `needs_input`), `eval-13` (`31st Dec` → `2027-01-01`), `eval-19` (invented `start_at_ist`, failed closed), `eval-42` (`udya sandhyakali 6 vajta` `needs_input`).
- `uv run python scripts/check_secrets.py` → `Secret scan passed: no configured secret, email, or phone patterns found.`

---

## Final Accuracy Round — Deterministic Code Resolution (DONE — 28 Dec 2026)

Accuracy work is **STOPPED** after this final 52-case run.

### Findings on `eval-12` & `eval-42` (Live Inspection)
- `eval-12` (`"Aaj raat 9:30 baje mummy ko call karne ka reminder lagao."`): model returned `{"intent":"actionable","detected_language":"hi-IN","proposals":[{"operation":"create","action_type":"reminder","title":"Aaj raat 9:30 baje mummy ko call karne ka reminder lagao","time_phrase":"Aaj raat 9:30 baje","date_ist":"2026-12-25","time_ist":"22:30","time_confidence":"exact","alarm_minutes_before":0}],"refusals":[],"user_message":""}`. The spoken clock-hour consistency check (`22 % 12 == 10 != 9`) caught the model's `9 + 12 = 22` arithmetic slip and sent it to `needs_input`.
- `eval-42` (`"udya sandhyakali 6 vajta report pathvaycha reminder lav"`): passed on re-inspection (`539ms`), confirming Pass 2's miss was a transient model slip.

### Done (No New Features)
- `kaam/validator.py`:
  - Added `has_any_date_or_time_signal()`, `parse_relative_duration_ist()`, `parse_explicit_dates_from_phrase()`, and `resolve_hour_from_phrase_cue()` (all scoped to `time_phrase`).
  - Relative duration (`"in N hours/minutes"`, `"N ghante/minute mein/baad"`) resolved directly from `now_ist_dt`.
  - Explicit calendar dates (`"31st December"`) resolved directly in code; invalid date tokens or multiple distinct dates force `needs_input` (`["date_ist"]`).
  - Deterministic cue math fixes model hour arithmetic slips (like `raat 9:30` → model `22:30` fixed to `21:30`) **only** when `hour_matches_time_cue` and minutes already agree, so contradictory cues (`subah 20:00`, `shaam 06:00`) and minute swaps (`rat 10 baje` → `00:10`) still fail closed to `needs_input`.
  - Requests with no date/time signal (when `transcript.strip()` is non-empty, preserving `PATCH` UI edits) end as `needs_input` with `date_ist`/`time_ist` omitted from payload even if the model invents them.
- `kaam/sarvam/planner.py`: explicitly listed `start_at_ist` among forbidden extra keys.
- `tests/test_validator_m1.py`: added `test_deterministic_cue_math_relative_duration_explicit_date_and_empty_fields()`.

### Eval & Test Results (28 Dec 2026)
- `uv run ruff check .` → `All checks passed!`
- `uv run pytest -q` → `35 passed, 1 warning in 1.64s`
- **Final 52-case live run (`--live --delay 2.5`):** **`50/52 (96.2%) | p50=361ms | p95=1014ms`** (100% pass on `eval-11`, `eval-12`, `eval-13`, `eval-42`, and `eval-01`–`eval-18`, `eval-20`–`eval-22`, `eval-24`–`eval-52`).
- Remaining 2 failures (both failed safely, zero false approvals):
  1. `eval-19` (`missing_details_no_date_no_time`): `sarvam-105b` emitted extra forbidden key `proposals.0.start_at_ist='10:30'` on both attempts → Pydantic `extra="forbid"` rejected and failed closed with `planner_error`.
  2. `eval-23` (`multi_task_partial_needs_input`): model left `note` body/checklist empty → validator safely returned `needs_input` (`missing_fields=['body']`).

---

## M5 — Lotus UI & Installable PWA (DONE — 26 Dec 2026)

### Done
- Rebuilt `static/index.html`, `static/styles.css`, and `static/app.js` with exact Lotus palette:
  - Ivory `#FBF6EC`, Indigo `#1F2150`, Pink `#B8336A`, Marigold `#E8A13A`, Green `#2F6B4F`.
  - Original inline SVG lotus talk button with idle / listening (pulse) / thinking (marigold ring) / speaking (green glow) states.
  - Mobile-first layout (`max-width: 680px`, ≥42–44px tap targets, safe-area inset padding).
  - Pending / Overdue / Done (24h) tabs, "I did it" / Undo buttons, inline Edit / Clarify IST form, Retry / Cancel, gentle open-app nudge banner (60s polling, paused when tab hidden, zero SMS/calls).
  - Verified artifact links + honesty captions for all 5 actions (`.ics` + Google Calendar link, `wa.me`, `mailto:` + Gmail compose, notes).
  - Strict XSS hygiene: zero `innerHTML` anywhere in `static/app.js`.
- Added installable PWA assets: `static/manifest.json`, `static/sw.js` (app-shell only; never caches `/api/*` or `/health`), `static/icons/lotus.svg`, `static/icons/icon-192.png`, `static/icons/icon-512.png`, and `GET /favicon.ico` route in `kaam/app.py`.
- Exposed `window.KaamUI` hook + `kaam:state` / `kaam:tasks` custom events for M6 PiP companion.
- Added `tests/test_m5_ui_pwa.py`.

### Test Output
- `uv run ruff check .` → `All checks passed!`
- `uv run pytest -v` → `29 passed, 1 warning in 1.65s`
- `uv run python scripts/check_secrets.py` → `Secret scan passed: no configured secret, email, or phone patterns found.`

### What You Must Check By Hand
- Open `http://127.0.0.1:8000` on desktop + mobile viewport (DevTools responsive mode) and verify Lotus styling, SVG lotus button animation, Pending/Overdue/Done tabs, Edit/Clarify form, and PWA "Install Kaam" prompt in Chrome/Edge.
- Listen to a Marathi `bulbul:v3` confirmation by ear.

---

## M4 — Follow-Through State & Nudges (DONE — 26 Dec 2026)

### Done
- `kaam/nudges.py` (pure):
  - `is_quiet_hours_ist`: blocks all nudges **10 PM–8 AM IST** (`hour >= 22 or hour < 8`).
  - `compute_due_nudges`: fires `before_1h` (1h before due), `due` (at due), and `overdue_2h` (every 2h overdue), **max 3 nudges total**, only for verified `status='done'` tasks with `user_state='pending'`. Zero SMS or calls.
  - `filter_tasks_by_view`: `pending`, `overdue`, `done` (hides `completed` after **24h**, **never deletes**; `include_older=true` still returns older history).
- `kaam/store.py`: added additive column migrations (`user_state`, `completed_at`, `nudge_count`, `last_nudge_at`, `last_nudge_stage`), `set_user_state`, and `ack_nudge`.
- `kaam/app.py`: wired `GET /api/tasks?view=pending|overdue|done`, `POST /api/tasks/{id}/complete` ("I did it"), `POST /api/tasks/{id}/uncomplete` (Undo), `GET /api/nudges`, and `POST /api/nudges/{id}/ack`.
- Added TDD suite `tests/test_m4_followthrough.py`.

### Test Output
- `uv run ruff check .` → `All checks passed!`
- `uv run pytest -v` → `27 passed, 1 warning in 1.55s`
- `uv run python scripts/check_secrets.py` → `Secret scan passed: no configured secret, email, or phone patterns found.`

### What You Must Check By Hand
- In the browser (after M5), verify "I did it" moves a verified task to Done while leaving execution status intact, Undo moves it back, and open-app nudges stay silent between 10 PM–8 AM IST.
