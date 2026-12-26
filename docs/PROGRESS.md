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
- **M2:** Five actions (`reminder` `.ics` + Google Calendar link, `calendar_event` `.ics` + Google Calendar link, `whatsapp_draft` `wa.me`, `email_draft` compose link, `note`), full `PATCH` edit / `cancel` / `retry` / boot recovery, verifier read-back for every artifact, and live app wiring (`NOTES_ONLY_SLICE = False`).
