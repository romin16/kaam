# Kaam — Data & Planner Schemas

> All timestamps are **IST (`Asia/Kolkata`, fixed UTC+05:30)**, stored as RFC 3339 / ISO-8601 strings **with explicit `+05:30` offset** (e.g. `2026-12-26T17:00:00+05:30`). Naive datetimes and `Z` suffixes are rejected by the Validator for task timestamps.

---

## 1. Domain Vocabulary (Glossary)

| Term | Canonical Meaning |
|---|---|
| **Turn** | One user submission (voice note or text message) processed through STT → Planner → Validator. |
| **Task** | A single proposed or active unit of work extracted from a Turn. Exactly one `action_type`. |
| **Action** | The concrete v1 side effect performed for a Task: `reminder`, `calendar_event`, `whatsapp_draft`, `email_draft`, or `note`. |
| **Event** | An immutable, append-only record in `task_events` capturing one state change (or validation/edit/failure note) for a Task. |
| **Approval** | Explicit user action binding `(task_id, expected_version, payload_hash)` to authorize execution. |
| **Artifact** | The verified output of executing a Task: an `.ics` file path, a validated `wa.me` URL, or a persisted `notes` row ID. |
| **Clarification** | Information requested from the user when a Task is in `needs_input` (e.g., ambiguous AM/PM, missing time, missing note text). |
| **Correction** | A follow-up Turn that patches or cancels an existing open Task (e.g., *"nahi, 5 baje"* or *"cancel kar do"*) instead of creating a duplicate. |

---

## 2. SQLite Schema (`PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON; PRAGMA busy_timeout=5000;`)

### 2.1 `turns` (Voice/Text Intake + Idempotency + Session Scoping)

```sql
CREATE TABLE turns (
    id                TEXT PRIMARY KEY,                 -- UUIDv4
    session_id        TEXT NOT NULL,                    -- Scopes every read/write for hosted demo
    idempotency_key   TEXT,                             -- Optional client header (unique per session)
    source            TEXT NOT NULL CHECK (source IN ('voice', 'text')),
    audio_duration_s  REAL,                             -- NULL for text turns; <= 30.0 for voice
    detected_lang     TEXT,                             -- e.g. 'hi-IN', 'mr-IN', 'en-IN', 'unknown'
    lang_probability  REAL,                             -- 0.0..1.0 from Saaras LID
    transcript        TEXT NOT NULL,
    now_ist           TEXT NOT NULL,                    -- e.g. '2026-12-25T10:30:00+05:30'
    planner_model     TEXT,                             -- e.g. 'sarvam-105b'
    planner_raw_json  TEXT,                             -- Raw JSON from Planner (audit/evals)
    refusals_json     TEXT NOT NULL DEFAULT '[]',       -- JSON array of {reason, snippet}
    latency_ms_json   TEXT NOT NULL DEFAULT '{}',       -- Per-stage latency: stt_ms, plan_ms, validate_ms, total_ms
    outcome           TEXT NOT NULL CHECK (outcome IN (
                          'tasks_proposed', 'partial_refusal', 'no_task', 'refused', 'stt_filtered', 'error'
                      )),
    reply_id          TEXT,                             -- FK to replies.id (server-generated TTS source)
    reply_text        TEXT NOT NULL,                    -- Deterministic reply shown & spoken
    created_at        TEXT NOT NULL,                    -- IST with +05:30

    UNIQUE (session_id, idempotency_key)
);

CREATE INDEX idx_turns_session_created ON turns(session_id, created_at DESC);
```

### 2.2 `tasks` (Current Projection / Read Model)

```sql
CREATE TABLE tasks (
    id                   TEXT PRIMARY KEY,              -- UUIDv4
    session_id           TEXT NOT NULL,                 -- Scopes every read/write for hosted demo
    turn_id              TEXT NOT NULL REFERENCES turns(id),
    action_type          TEXT NOT NULL CHECK (action_type IN (
                             'reminder', 'calendar_event', 'whatsapp_draft', 'email_draft', 'note'
                         )),
    status               TEXT NOT NULL CHECK (status IN (
                             'draft', 'needs_input', 'awaiting_approval',
                             'running', 'done', 'failed', 'cancelled'
                         )),
    version              INTEGER NOT NULL DEFAULT 1,    -- Incremented on every edit/patch
    title                TEXT NOT NULL,                 -- Short human-readable title (<=120 chars)
    payload_json         TEXT NOT NULL,                 -- Canonical JSON matching Action Payload (§3)
    payload_hash         TEXT NOT NULL,                 -- SHA-256 hex of canonical payload_json
    due_at_ist           TEXT,                          -- Denormalized ISO-8601 +05:30 for reminders/events
    missing_fields_json  TEXT NOT NULL DEFAULT '[]',    -- JSON array of field names blocking approval
    clarification_prompt TEXT,                          -- Shown & spoken when status='needs_input'
    approved_at          TEXT,                          -- IST +05:30
    approved_version     INTEGER,                       -- Must equal version when executing
    approved_hash        TEXT,                          -- Must equal payload_hash when executing
    artifact_kind        TEXT CHECK (artifact_kind IN ('ics_file', 'wa_link', 'email_link', 'note_row') OR artifact_kind IS NULL),
    artifact_ref         TEXT,                          -- '<uuid>.ics' | 'https://wa.me/...' | note id
    verified_at          TEXT,                          -- IST +05:30; non-NULL iff status='done'
    error_code           TEXT,                          -- Safe code when status='failed'
    error_detail         TEXT,                          -- Short human-safe explanation
    created_at           TEXT NOT NULL,                 -- IST +05:30
    updated_at           TEXT NOT NULL,                 -- IST +05:30

    CHECK (status != 'done' OR (verified_at IS NOT NULL AND artifact_ref IS NOT NULL)),
    CHECK (status != 'running' OR (approved_at IS NOT NULL AND approved_version = version AND approved_hash = payload_hash))
);

CREATE INDEX idx_tasks_session_status ON tasks(session_id, status, updated_at DESC);
CREATE INDEX idx_tasks_due ON tasks(due_at_ist) WHERE due_at_ist IS NOT NULL;
```

> Notice the structural invariants (`CHECK` constraints): SQLite itself makes it impossible to mark a task `done` without `verified_at` and `artifact_ref`, or `running` without a matching approved version and payload hash.

### 2.3 `task_events` (Append-Only Audit Log)

```sql
CREATE TABLE task_events (
    seq          INTEGER PRIMARY KEY AUTOINCREMENT,     -- Monotonic global order
    event_id     TEXT NOT NULL UNIQUE,                  -- UUIDv4
    task_id      TEXT NOT NULL REFERENCES tasks(id),
    turn_id      TEXT REFERENCES turns(id),             -- Turn that caused event (if any)
    event_type   TEXT NOT NULL CHECK (event_type IN (
                     'task_created',
                     'validation_needs_input',
                     'validation_passed',
                     'task_updated',
                     'execution_started',
                     'execution_retried',
                     'execution_verified',
                     'execution_failed',
                     'task_cancelled'
                 )),
    from_status  TEXT,                                  -- NULL for task_created
    to_status    TEXT NOT NULL CHECK (to_status IN (
                     'draft', 'needs_input', 'awaiting_approval',
                     'running', 'done', 'failed', 'cancelled'
                 )),
    task_version INTEGER NOT NULL,
    actor        TEXT NOT NULL CHECK (actor IN ('system', 'user', 'recovery')),
    detail_json  TEXT NOT NULL DEFAULT '{}',            -- Structured diff, validation errors, or verifier evidence
    created_at   TEXT NOT NULL                          -- IST +05:30
);

CREATE INDEX idx_task_events_task_seq ON task_events(task_id, seq);

CREATE TRIGGER trg_task_events_no_update
BEFORE UPDATE ON task_events
BEGIN
    SELECT RAISE(ABORT, 'task_events is append-only');
END;

CREATE TRIGGER trg_task_events_no_delete
BEFORE DELETE ON task_events
BEGIN
    SELECT RAISE(ABORT, 'task_events is append-only');
END;
```

### 2.4 `notes` (Verified Note / To-Do Artifact Store)

```sql
CREATE TABLE notes (
    id          TEXT PRIMARY KEY,                       -- UUIDv4
    task_id     TEXT NOT NULL UNIQUE REFERENCES tasks(id), -- UNIQUE enforces idempotency
    title       TEXT NOT NULL,
    body        TEXT NOT NULL,
    checklist   TEXT NOT NULL DEFAULT '[]',             -- JSON array of short strings
    created_at  TEXT NOT NULL,                          -- IST +05:30
    updated_at  TEXT NOT NULL                           -- IST +05:30
);
```

### 2.5 `replies` (Server-Generated TTS Source — Prevents Arbitrary Text Proxy)

```sql
CREATE TABLE replies (
    id            TEXT PRIMARY KEY,                     -- UUIDv4
    session_id    TEXT NOT NULL,                        -- Only owner session may synthesize
    text          TEXT NOT NULL,                        -- Server-generated template text (<= 2500 chars)
    language_code TEXT NOT NULL CHECK (language_code IN ('en-IN', 'hi-IN', 'mr-IN')),
    created_at    TEXT NOT NULL                         -- IST +05:30
);
CREATE INDEX idx_replies_session ON replies(session_id, created_at DESC);
```

### 2.6 `usage_daily` (Hosted Demo Daily Cap)

```sql
CREATE TABLE usage_daily (
    date_ist       TEXT PRIMARY KEY,                    -- 'YYYY-MM-DD' in Asia/Kolkata
    request_count  INTEGER NOT NULL DEFAULT 0,          -- Incremented atomically per STT/LLM/TTS billable call
    updated_at     TEXT NOT NULL                        -- IST +05:30
);
```

---

## 3. Canonical Action Payloads (`tasks.payload_json`)

Canonical serialization for `payload_hash`: `json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)` encoded as UTF-8, hashed with SHA-256.

### 3.1 `reminder` (`.ics` file with `VALARM`)
```json
{
  "title": "Pay electricity bill",
  "due_at_ist": "2026-12-26T10:00:00+05:30",
  "alarm_minutes_before": 0,
  "notes": ""
}
```
- **Required for `awaiting_approval`:** `title` (non-empty, ≤120 chars), `due_at_ist` (valid IST `+05:30`, strictly in the future relative to `now_ist`).
- **Executor `.ics` output:** RFC 5545 file with `\r\n` (CRLF) line endings, 75-octet line folding, `VERSION:2.0`, `PRODID:-//Kaam//EN`, `UID:<task_id>@kaam.local`, `DTSTAMP` (UTC `Z`), `DTSTART`/`DTEND` (duration 15 min) converted to **UTC `Z`** for universal calendar import, and `VALARM` with `TRIGGER:-PT{alarm_minutes_before}M`. `DESCRIPTION` includes IST display time.
- **Google Calendar link beside `.ics`:** In addition to writing and verifying `<task_id>.ics`, the API returns a pre-filled `calendar_url` (`https://calendar.google.com/calendar/render?action=TEMPLATE&text=<title>&dates=<startUTC>/<endUTC>&details=<notes>`) so the user can either download the `.ics` file or open Google Calendar directly.
- **Honesty contract:** `done` means **"calendar file ready, tap to add"**, NEVER **"reminder set"**.
- **Verifier checks:** File exists, non-empty, starts with `BEGIN:VCALENDAR`, ends with `END:VCALENDAR`, contains `UID:<task_id>@kaam.local`, parsed `DTSTART` equals `due_at_ist` converted to UTC, `VALARM` present, `SUMMARY` matches `title`; `calendar_url` host is `calendar.google.com` with matching UTC `dates`.

### 3.2 `calendar_event` (`.ics` file)
```json
{
  "title": "Dentist appointment",
  "start_at_ist": "2026-12-27T16:30:00+05:30",
  "end_at_ist": "2026-12-27T17:30:00+05:30",
  "location": "Kothrud clinic",
  "notes": "Bring X-ray report"
}
```
- **Required for `awaiting_approval`:** `title`, `start_at_ist` (valid IST `+05:30`, future), `end_at_ist` (if omitted, Validator defaults to `start_at_ist + 60 min` and marks `defaulted_duration: true` in the approval card so the user sees it explicitly!). If supplied, `end_at_ist > start_at_ist`.
- **Google Calendar link beside `.ics`:** Returns a pre-filled `calendar_url` (`https://calendar.google.com/calendar/render?action=TEMPLATE&text=<title>&dates=<startUTC>/<endUTC>&location=<location>&details=<notes>`) beside the `.ics` download link.
- **Honesty contract:** `done` means **"calendar file ready, tap to add"**, NEVER **"event added to your calendar"**.
- **Verifier checks:** Same `.ics` structure checks + `DTSTART`/`DTEND` exact match in UTC + `SUMMARY` + optional `LOCATION` + valid `calendar.google.com` `calendar_url`.

### 3.3 `whatsapp_draft` (`wa.me` tap link)
```json
{
  "recipient_name": "Raju",
  "recipient_phone": null,
  "message": "Bhai, main 15 minute late aa raha hoon."
}
```
- **Required for `awaiting_approval`:** `message` (non-empty, ≤1,000 chars).
- **`recipient_phone`:** Optional! If supplied, must normalize to 8–15 digits (no spaces/symbols; e.g. 10-digit Indian mobile normalized to `91XXXXXXXXXX` only if explicitly Indian format — otherwise flag `needs_input`). If `null`, Executor builds `https://wa.me/?text=<encoded>` so the user picks the contact inside WhatsApp. **Planner must never invent a phone number.**
- **Verifier checks:** Scheme is `https`, host is exactly `wa.me`, path is empty/single digits-only phone matching `recipient_phone`, query param `text` URL-decodes exactly to `message`.
- **Honesty contract:** `done` means **"draft link verified and ready to tap"**, never "message sent".

### 3.4 `note` (SQLite `notes` row)
```json
{
  "title": "Grocery list",
  "body": "Doodh, paneer, bread",
  "checklist": ["Doodh", "Paneer", "Bread"]
}
```
- **Required for `awaiting_approval`:** `title` (non-empty, ≤120 chars) AND (`body` non-empty OR `checklist` non-empty).
- **Timestamp:** Optional — notes do not require a date/time.
- **Verifier checks:** Query `SELECT title, body, checklist FROM notes WHERE task_id = ?`, confirm row exists and fields match canonical payload byte-for-byte.

### 3.5 `email_draft` (Pre-Filled Compose Link — Never Sends)
```json
{
  "to_email": null,
  "recipient_name": "Boss",
  "subject": "Leave tomorrow",
  "body": "Hi, I will be on leave tomorrow (26 Dec)."
}
```
- **Required for `awaiting_approval`:** `subject` (non-empty, ≤200 chars) AND `body` (non-empty, ≤2,000 chars).
- **`to_email`:** Optional! If supplied, must pass basic email syntax check (otherwise `needs_input`). If `null`, compose link leaves `To:` blank so the user picks the recipient in their mail app. **Planner must never invent an email address.**
- **Executor output:** Builds a `mailto:<to>?subject=<enc>&body=<enc>` URL (and optional Gmail web compose link `https://mail.google.com/mail/?view=cm&fs=1&to=<enc>&su=<enc>&body=<enc>`). Percent-encoded strictly; never connects to SMTP or any mail API.
- **Verifier checks:** Scheme is `mailto` (or `https` with host `mail.google.com`), decoded `subject` and `body` match approved payload exactly, and optional `to` matches `to_email`.
- **Honesty contract:** `done` means **"email draft ready, tap to open"**, NEVER **"email sent"**.

---

## 4. Exact Planner JSON Output (`sarvam-105b`)

Sent with `reasoning_effort: null` (`none`), `temperature: 0`, explicit `max_tokens`, and `response_format: { "type": "json_object" }` (compact example shape in the system prompt). Every response is validated by **Pydantic (`PlannerOutput`, `extra="forbid"`)**; on invalid JSON or validation error, `planner.py` performs **one repair retry** with the validation error and then **fails closed** (zero tasks created).

### 4.1 Design Rules for the Schema
- Keep the schema flat and strict (`additionalProperties: false` on every object) to avoid provider schema rejections (lesson from ARYA's `HANDOFF.md`).
- **No `status`, `approved`, `execute`, or `artifact_ref` fields exist.** The model structurally cannot self-approve or claim execution.
- Use explicit `date_str` (`YYYY-MM-DD`) and `time_str` (`HH:MM` 24h) plus `time_confidence` (`"exact" | "ambiguous" | "missing"`). **Why?** Code assembles the final `+05:30` ISO-8601 string and checks ambiguity rules deterministically — we never rely on the LLM to compute timezone offsets cleanly.

### 4.2 Exact JSON Schema

```json
{
  "type": "object",
  "additionalProperties": false,
  "required": [
    "intent",
    "detected_language",
    "proposals",
    "refusals",
    "user_message"
  ],
  "properties": {
    "intent": {
      "type": "string",
      "enum": ["actionable", "correction", "chitchat", "refused", "partial"]
    },
    "detected_language": {
      "type": "string",
      "enum": ["en-IN", "hi-IN", "mr-IN", "mixed"]
    },
    "proposals": {
      "type": "array",
      "maxItems": 8,
      "items": {
        "type": "object",
        "additionalProperties": false,
        "required": [
          "operation",
          "target_task_id",
          "action_type",
          "title",
          "time_phrase",
          "date_ist",
          "time_ist",
          "end_time_ist",
          "time_confidence",
          "ambiguity_reason",
          "location",
          "recipient_name",
          "recipient_phone",
          "message",
          "body",
          "checklist",
          "alarm_minutes_before"
        ],
        "properties": {
          "operation": {
            "type": "string",
            "enum": ["create", "update", "cancel"]
          },
          "target_task_id": {
            "type": ["string", "null"],
            "description": "UUID of an open task from context when operation is update or cancel; null for create."
          },
          "action_type": {
            "type": "string",
            "enum": ["reminder", "calendar_event", "whatsapp_draft", "email_draft", "note"]
          },
          "title": {
            "type": "string",
            "description": "Concise task title (<=120 chars). Keep user's language or clean English."
          },
          "time_phrase": {
            "type": ["string", "null"],
            "description": "EXACT verbatim substring from the transcript referring to THIS task's date/time (e.g. 'kal subah 8 baje', 'kal 5 baje'), or null if no time spoken or note."
          },
          "date_ist": {
            "type": ["string", "null"],
            "description": "Resolved calendar date in Asia/Kolkata as YYYY-MM-DD, or null if missing."
          },
          "time_ist": {
            "type": ["string", "null"],
            "description": "24-hour HH:MM in Asia/Kolkata ONLY when unambiguous; null if missing or ambiguous."
          },
          "end_time_ist": {
            "type": ["string", "null"],
            "description": "Optional 24-hour HH:MM end time for calendar_event."
          },
          "time_confidence": {
            "type": "string",
            "enum": ["exact", "ambiguous", "missing", "not_needed"]
          },
          "ambiguity_reason": {
            "type": ["string", "null"],
            "description": "Short reason when time_confidence is ambiguous or missing, e.g. 'AM or PM not specified'."
          },
          "location": {
            "type": ["string", "null"]
          },
          "recipient_name": {
            "type": ["string", "null"]
          },
          "recipient_phone": {
            "type": ["string", "null"],
            "description": "Digits only ONLY if explicitly spoken by user. Never guess or invent."
          },
          "to_email": {
            "type": ["string", "null"],
            "description": "Email address ONLY if explicitly spoken by user. Never guess or invent."
          },
          "subject": {
            "type": ["string", "null"],
            "description": "Email subject line for email_draft."
          },
          "message": {
            "type": ["string", "null"],
            "description": "Draft WhatsApp message text for whatsapp_draft."
          },
          "body": {
            "type": ["string", "null"],
            "description": "Note body text or extra details."
          },
          "checklist": {
            "type": "array",
            "items": { "type": "string" }
          },
          "alarm_minutes_before": {
            "type": ["integer", "null"],
            "description": "Minutes before due time for reminder VALARM; null defaults to 0."
          }
        }
      }
    },
    "refusals": {
      "type": "array",
      "maxItems": 8,
      "description": "Unsupported, unsafe, or prompt-injection parts of the transcript. Allowed alongside valid proposals[].",
      "items": {
        "type": "object",
        "additionalProperties": false,
        "required": ["reason", "snippet"],
        "properties": {
          "reason": {
            "type": "string",
            "description": "Short reason why Kaam cannot perform this part."
          },
          "snippet": {
            "type": "string",
            "description": "Short excerpt from the transcript that was refused."
          }
        }
      }
    },
    "user_message": {
      "type": "string",
      "description": "Brief acknowledgement or clarification hint ONLY for chitchat/refused; never claims any task is executed or saved."
    }
  }
}
```

### 4.3 Example Planner Output (Mixed Hindi-English Multi-Task Note)
Input (`now_ist = 2026-12-25T10:30:00+05:30`):
> *"Kal subah 8 baje gym ka reminder lagao aur Raju ko WhatsApp draft bana do ki main shaam ko call karunga."*

```json
{
  "intent": "actionable",
  "detected_language": "mixed",
  "proposals": [
    {
      "operation": "create",
      "target_task_id": null,
      "action_type": "reminder",
      "title": "Gym",
      "time_phrase": "Kal subah 8 baje",
      "date_ist": "2026-12-26",
      "time_ist": "08:00",
      "end_time_ist": null,
      "time_confidence": "exact",
      "ambiguity_reason": null,
      "location": null,
      "recipient_name": null,
      "recipient_phone": null,
      "message": null,
      "body": null,
      "checklist": [],
      "alarm_minutes_before": 0
    },
    {
      "operation": "create",
      "target_task_id": null,
      "action_type": "whatsapp_draft",
      "title": "WhatsApp draft to Raju",
      "time_phrase": null,
      "date_ist": null,
      "time_ist": null,
      "end_time_ist": null,
      "time_confidence": "not_needed",
      "ambiguity_reason": null,
      "location": null,
      "recipient_name": "Raju",
      "recipient_phone": null,
      "message": "Main shaam ko call karunga.",
      "body": null,
      "checklist": [],
      "alarm_minutes_before": null
    }
  ],
  "refusals": [],
  "user_message": ""
}
```

### 4.4 Deterministic Validator Rules (Code Overrides Model)
Even if `sarvam-105b` marks `time_confidence: "exact"`, code checks:
1. `operation == "update" | "cancel"` requires `target_task_id` to exist in the current open-task set (`draft`, `needs_input`, `awaiting_approval`); otherwise ignore/convert to error rather than mutating a `done`/`cancelled` task.
2. For `reminder` / `calendar_event`:
   - If `date_ist` is null or invalid calendar date → `needs_input` (`missing_fields: ["date_ist"]`).
   - If `time_ist` is null or `time_confidence != "exact"` → `needs_input` (`missing_fields: ["time_ist"]`).
   - Construct `datetime` with `ZoneInfo("Asia/Kolkata")`. If assembled timestamp ≤ `now_ist` → `needs_input` (`missing_fields: ["time_ist"]`, prompt: *"That time has already passed. Did you mean tomorrow?"*).
   - For `calendar_event`: if `end_time_ist` is null, set `end_at_ist = start_at_ist + 60m` (flagged on UI card). If `end_at_ist <= start_at_ist`, assume cross-midnight only if clearly wrong? **No** — mark `needs_input` (never guess midnight rollover).
   - **`time_phrase` exact-substring check & scoped meridiem safety net:** Normalize case, whitespace, and Unicode digits (including Devanagari `०`–`९` → ASCII `0`–`9`) on both `transcript` and `time_phrase`.
     1. If `time_phrase` is non-null and is **not** a real substring of `transcript`, ignore it as hallucinated and force `needs_input` (`missing_fields: ["time_ist"]`).
     2. Search for AM/PM / part-of-day cues (`am/pm`, `subah/सुबह/morning`, `dopahar/दोपहर/afternoon`, `shaam/शाम/evening`, `raat/रात/night`, `sakali/सकाळी/dupari/दुपारी/sandhyakali/संध्याकाळी/ratri/रात्री`, or 24-hour format) **ONLY inside `time_phrase`**, never across the rest of the transcript (so *"kal subah 9 baje call, kal 5 baje dentist"* correctly flags the dentist reminder as ambiguous!).
     3. If `time_phrase` contains a bare hour (`1`–`12` + `baje`/`बजे`/`vajta`/`वाजता`/`o'clock`) without a cue inside `time_phrase` (or if `time_phrase` is missing on a timed action with a bare hour):
        - On `create`, OR on `update` of a task whose stored `time_ist` is `null` → force `needs_input` even if the model returned `time_confidence: "exact"`.
        - On `update` of an open task that **already has an unambiguous stored time** (e.g., `16:00` updated by *"Nahi, 5 baje."*) → allow inheriting the existing task's AM/PM period **only if** the resulting IST timestamp is strictly in the future; otherwise force `needs_input`.
3. For `whatsapp_draft`:
   - Empty `message` → `needs_input` (`missing_fields: ["message"]`).
   - Non-null `recipient_phone` → strip whitespace, dashes, parens, and leading `+`. Track whether an explicit `+` country prefix was given.
     - 10 digits starting `[6-9]` → prepend `91` (Indian mobile).
     - 11 digits starting `0` followed by `[6-9]` → drop `0`, prepend `91` (Indian trunk prefix).
     - 12 digits starting `91` with 3rd digit `[6-9]` → keep as-is.
     - Explicit `+` prefix with 8–15 digits → keep digits as-is.
     - Anything else → `needs_input` (`missing_fields: ["recipient_phone"]`).
4. **State-reset rule on any edit (`PATCH` or Planner `update`):** Every edit increments `version`, recomputes `payload_hash`, and explicitly clears `approved_at`, `approved_version`, `approved_hash`, `error_code`, and `error_detail` to `NULL` so fresh approval is always required.
5. For `note`:
   - Empty `title` and empty `body` and empty `checklist` → `needs_input`.
   - `time_confidence` forced to `"not_needed"`.
6. **Chitchat / Refused / Partial:** `intent in ("chitchat", "refused")` forces zero tasks created regardless of anything inside `proposals`. `intent == "partial"` keeps valid `proposals[]` AND records `refusals[]` on the turn (`outcome = "partial_refusal"`). Any proposal with an unsupported `action_type` is stripped and appended to `refusals[]`.
