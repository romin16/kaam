"""SQLite WAL repository with append-only event log, state machine, and session scoping."""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from kaam.models import TaskStatus, canonical_json, payload_hash
from kaam.time_ist import now_ist_iso, today_ist_date


class StoreError(RuntimeError):
    """Base store error."""


class NotFoundError(StoreError):
    """Row missing or belongs to another session."""


class InvalidTransitionError(StoreError):
    """State transition violates ALLOWED_TRANSITIONS."""


class ConflictError(StoreError):
    """Optimistic lock version mismatch, payload hash mismatch, or already running."""


class DailyCapExceededError(StoreError):
    """Hosted demo daily request limit reached."""


ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"needs_input", "awaiting_approval", "cancelled"}),
    "needs_input": frozenset({"needs_input", "awaiting_approval", "cancelled"}),
    "awaiting_approval": frozenset({"needs_input", "awaiting_approval", "running", "cancelled"}),
    "running": frozenset({"done", "failed"}),
    "failed": frozenset({"running", "awaiting_approval", "needs_input", "cancelled"}),
    "done": frozenset(),
    "cancelled": frozenset(),
}

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS turns (
    id                TEXT PRIMARY KEY,
    session_id        TEXT NOT NULL,
    idempotency_key   TEXT,
    source            TEXT NOT NULL CHECK (source IN ('voice', 'text')),
    audio_duration_s  REAL,
    detected_lang     TEXT,
    lang_probability  REAL,
    transcript        TEXT NOT NULL,
    now_ist           TEXT NOT NULL,
    planner_model     TEXT,
    planner_raw_json  TEXT,
    refusals_json     TEXT NOT NULL DEFAULT '[]',
    latency_ms_json   TEXT NOT NULL DEFAULT '{}',
    outcome           TEXT NOT NULL CHECK (outcome IN (
                          'tasks_proposed', 'partial_refusal', 'no_task', 'refused', 'stt_filtered', 'error'
                      )),
    reply_id          TEXT,
    reply_text        TEXT NOT NULL,
    created_at        TEXT NOT NULL,
    UNIQUE (session_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS idx_turns_session_created ON turns(session_id, created_at DESC);

CREATE TABLE IF NOT EXISTS tasks (
    id                   TEXT PRIMARY KEY,
    session_id           TEXT NOT NULL,
    turn_id              TEXT NOT NULL REFERENCES turns(id),
    action_type          TEXT NOT NULL CHECK (action_type IN (
                             'reminder', 'calendar_event', 'whatsapp_draft', 'email_draft', 'note'
                         )),
    status               TEXT NOT NULL CHECK (status IN (
                             'draft', 'needs_input', 'awaiting_approval',
                             'running', 'done', 'failed', 'cancelled'
                         )),
    version              INTEGER NOT NULL DEFAULT 1,
    title                TEXT NOT NULL,
    payload_json         TEXT NOT NULL,
    payload_hash         TEXT NOT NULL,
    due_at_ist           TEXT,
    missing_fields_json  TEXT NOT NULL DEFAULT '[]',
    clarification_prompt TEXT,
    approved_at          TEXT,
    approved_version     INTEGER,
    approved_hash        TEXT,
    artifact_kind        TEXT CHECK (artifact_kind IN ('ics_file', 'wa_link', 'email_link', 'note_row') OR artifact_kind IS NULL),
    artifact_ref         TEXT,
    verified_at          TEXT,
    error_code           TEXT,
    error_detail         TEXT,
    user_state           TEXT NOT NULL DEFAULT 'pending' CHECK (user_state IN ('pending', 'completed')),
    completed_at         TEXT,
    nudge_count          INTEGER NOT NULL DEFAULT 0,
    last_nudge_at        TEXT,
    last_nudge_stage     TEXT,
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL,
    CHECK (status != 'done' OR (verified_at IS NOT NULL AND artifact_ref IS NOT NULL)),
    CHECK (status != 'running' OR (approved_at IS NOT NULL AND approved_version = version AND approved_hash = payload_hash))
);
CREATE INDEX IF NOT EXISTS idx_tasks_session_status ON tasks(session_id, status, updated_at DESC);

CREATE TABLE IF NOT EXISTS task_events (
    seq          INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id     TEXT NOT NULL UNIQUE,
    task_id      TEXT NOT NULL REFERENCES tasks(id),
    turn_id      TEXT REFERENCES turns(id),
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
    from_status  TEXT,
    to_status    TEXT NOT NULL CHECK (to_status IN (
                     'draft', 'needs_input', 'awaiting_approval',
                     'running', 'done', 'failed', 'cancelled'
                 )),
    task_version INTEGER NOT NULL,
    actor        TEXT NOT NULL CHECK (actor IN ('system', 'user', 'recovery')),
    detail_json  TEXT NOT NULL DEFAULT '{}',
    created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_task_events_task_seq ON task_events(task_id, seq);

CREATE TRIGGER IF NOT EXISTS trg_task_events_no_update
BEFORE UPDATE ON task_events
BEGIN
    SELECT RAISE(ABORT, 'task_events is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_task_events_no_delete
BEFORE DELETE ON task_events
BEGIN
    SELECT RAISE(ABORT, 'task_events is append-only');
END;

CREATE TABLE IF NOT EXISTS notes (
    id          TEXT PRIMARY KEY,
    task_id     TEXT NOT NULL UNIQUE REFERENCES tasks(id),
    title       TEXT NOT NULL,
    body        TEXT NOT NULL,
    checklist   TEXT NOT NULL DEFAULT '[]',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS replies (
    id            TEXT PRIMARY KEY,
    session_id    TEXT NOT NULL,
    text          TEXT NOT NULL,
    language_code TEXT NOT NULL CHECK (language_code IN ('en-IN', 'hi-IN', 'mr-IN')),
    created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_replies_session ON replies(session_id, created_at DESC);

CREATE TABLE IF NOT EXISTS usage_daily (
    date_ist       TEXT PRIMARY KEY,
    request_count  INTEGER NOT NULL DEFAULT 0,
    updated_at     TEXT NOT NULL
);
"""


def _decode_task(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "session_id": row["session_id"],
        "turn_id": row["turn_id"],
        "action_type": row["action_type"],
        "status": row["status"],
        "version": row["version"],
        "title": row["title"],
        "payload": json.loads(row["payload_json"]),
        "payload_hash": row["payload_hash"],
        "due_at_ist": row["due_at_ist"],
        "missing_fields": json.loads(row["missing_fields_json"]),
        "clarification_prompt": row["clarification_prompt"],
        "approved_at": row["approved_at"],
        "approved_version": row["approved_version"],
        "approved_hash": row["approved_hash"],
        "artifact_kind": row["artifact_kind"],
        "artifact_ref": row["artifact_ref"],
        "verified_at": row["verified_at"],
        "error_code": row["error_code"],
        "error_detail": row["error_detail"],
        "user_state": row["user_state"],
        "completed_at": row["completed_at"],
        "nudge_count": row["nudge_count"],
        "last_nudge_at": row["last_nudge_at"],
        "last_nudge_stage": row["last_nudge_stage"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _decode_event(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "seq": row["seq"],
        "event_id": row["event_id"],
        "task_id": row["task_id"],
        "turn_id": row["turn_id"],
        "event_type": row["event_type"],
        "from_status": row["from_status"],
        "to_status": row["to_status"],
        "task_version": row["task_version"],
        "actor": row["actor"],
        "detail": json.loads(row["detail_json"]),
        "created_at": row["created_at"],
    }


class KaamStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self.init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, isolation_level=None, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("PRAGMA busy_timeout=5000;")
        return conn

    @contextmanager
    def _write_tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE;")
                yield conn
                conn.execute("COMMIT;")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK;")
                raise
            finally:
                conn.close()

    def init_schema(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript(SCHEMA_SQL)
                self._migrate_legacy_tasks_table(conn)
                self._ensure_followthrough_columns(conn)
            finally:
                conn.close()

    @staticmethod
    def _ensure_followthrough_columns(conn: sqlite3.Connection) -> None:
        existing = {str(r["name"]) for r in conn.execute("PRAGMA table_info(tasks)").fetchall()}
        additions = [
            ("user_state", "TEXT NOT NULL DEFAULT 'pending' CHECK (user_state IN ('pending', 'completed'))"),
            ("completed_at", "TEXT"),
            ("nudge_count", "INTEGER NOT NULL DEFAULT 0"),
            ("last_nudge_at", "TEXT"),
            ("last_nudge_stage", "TEXT"),
        ]
        for col, ddl in additions:
            if col not in existing:
                conn.execute(f"ALTER TABLE tasks ADD COLUMN {col} {ddl};")

    @staticmethod
    def _migrate_legacy_tasks_table(conn: sqlite3.Connection) -> None:
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='tasks'"
        ).fetchone()
        if not row or not row["sql"]:
            return
        ddl = str(row["sql"])
        if "'email_draft'" in ddl and "'email_link'" in ddl:
            return
        conn.execute("PRAGMA foreign_keys=OFF;")
        conn.execute("PRAGMA legacy_alter_table=ON;")
        conn.execute("BEGIN IMMEDIATE;")
        try:
            conn.execute("ALTER TABLE tasks RENAME TO tasks_legacy_m1;")
            conn.execute(
                """CREATE TABLE tasks (
                    id                   TEXT PRIMARY KEY,
                    session_id           TEXT NOT NULL,
                    turn_id              TEXT NOT NULL REFERENCES turns(id),
                    action_type          TEXT NOT NULL CHECK (action_type IN (
                                             'reminder', 'calendar_event', 'whatsapp_draft', 'email_draft', 'note'
                                         )),
                    status               TEXT NOT NULL CHECK (status IN (
                                             'draft', 'needs_input', 'awaiting_approval',
                                             'running', 'done', 'failed', 'cancelled'
                                         )),
                    version              INTEGER NOT NULL DEFAULT 1,
                    title                TEXT NOT NULL,
                    payload_json         TEXT NOT NULL,
                    payload_hash         TEXT NOT NULL,
                    due_at_ist           TEXT,
                    missing_fields_json  TEXT NOT NULL DEFAULT '[]',
                    clarification_prompt TEXT,
                    approved_at          TEXT,
                    approved_version     INTEGER,
                    approved_hash        TEXT,
                    artifact_kind        TEXT CHECK (artifact_kind IN ('ics_file', 'wa_link', 'email_link', 'note_row') OR artifact_kind IS NULL),
                    artifact_ref         TEXT,
                    verified_at          TEXT,
                    error_code           TEXT,
                    error_detail         TEXT,
                    created_at           TEXT NOT NULL,
                    updated_at           TEXT NOT NULL,
                    CHECK (status != 'done' OR (verified_at IS NOT NULL AND artifact_ref IS NOT NULL)),
                    CHECK (status != 'running' OR (approved_at IS NOT NULL AND approved_version = version AND approved_hash = payload_hash))
                );"""
            )
            conn.execute(
                """INSERT INTO tasks SELECT
                    id, session_id, turn_id, action_type, status, version, title, payload_json,
                    payload_hash, due_at_ist, missing_fields_json, clarification_prompt,
                    approved_at, approved_version, approved_hash, artifact_kind, artifact_ref,
                    verified_at, error_code, error_detail, created_at, updated_at
                   FROM tasks_legacy_m1;"""
            )
            conn.execute("DROP TABLE tasks_legacy_m1;")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_session_status ON tasks(session_id, status, updated_at DESC);")
            conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.execute("PRAGMA legacy_alter_table=OFF;")
            conn.execute("PRAGMA foreign_keys=ON;")

    def check_health(self) -> bool:
        try:
            conn = self._connect()
            try:
                return conn.execute("SELECT 1").fetchone()[0] == 1
            finally:
                conn.close()
        except sqlite3.Error:
            return False

    def consume_daily_quota(self, daily_cap: int, count: int = 1) -> int:
        day = today_ist_date()
        ts = now_ist_iso()
        with self._write_tx() as conn:
            row = conn.execute("SELECT request_count FROM usage_daily WHERE date_ist = ?", (day,)).fetchone()
            current = int(row["request_count"]) if row else 0
            if current + count > daily_cap:
                raise DailyCapExceededError(f"Daily demo limit of {daily_cap} requests reached")
            new_count = current + count
            conn.execute(
                """INSERT INTO usage_daily (date_ist, request_count, updated_at)
                   VALUES (?, ?, ?)
                   ON CONFLICT(date_ist) DO UPDATE SET request_count = ?, updated_at = ?""",
                (day, new_count, ts, new_count, ts),
            )
            return new_count

    def create_reply(self, session_id: str, text: str, language_code: str) -> dict[str, str]:
        reply_id = str(uuid.uuid4())
        safe_text = text.strip()[:2500]
        lang = language_code if language_code in {"en-IN", "hi-IN", "mr-IN"} else "en-IN"
        ts = now_ist_iso()
        with self._write_tx() as conn:
            conn.execute(
                "INSERT INTO replies (id, session_id, text, language_code, created_at) VALUES (?, ?, ?, ?, ?)",
                (reply_id, session_id, safe_text, lang, ts),
            )
        return {"id": reply_id, "text": safe_text, "language_code": lang}

    def get_reply(self, session_id: str, reply_id: str) -> dict[str, Any]:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT id, session_id, text, language_code, created_at FROM replies WHERE id = ? AND session_id = ?",
                (reply_id, session_id),
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            raise NotFoundError("Reply not found for session")
        return dict(row)

    def get_turn_lang(self, session_id: str, turn_id: str) -> str | None:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT detected_lang FROM turns WHERE id = ? AND session_id = ?",
                (turn_id, session_id),
            ).fetchone()
        finally:
            conn.close()
        return str(row["detected_lang"]) if row and row["detected_lang"] else None

    def get_turn_by_idempotency(self, session_id: str, idempotency_key: str) -> dict[str, Any] | None:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM turns WHERE session_id = ? AND idempotency_key = ?",
                (session_id, idempotency_key),
            ).fetchone()
            if row is None:
                return None
            tasks = conn.execute(
                "SELECT * FROM tasks WHERE session_id = ? AND turn_id = ? ORDER BY created_at ASC",
                (session_id, row["id"]),
            ).fetchall()
        finally:
            conn.close()
        return {
            "turn_id": row["id"],
            "source": row["source"],
            "transcript": row["transcript"],
            "detected_lang": row["detected_lang"],
            "outcome": row["outcome"],
            "reply_id": row["reply_id"],
            "reply_text": row["reply_text"],
            "refusals": json.loads(row["refusals_json"]),
            "latency_ms": json.loads(row["latency_ms_json"]),
            "tasks": [_decode_task(t) for t in tasks],
        }

    def create_turn(
        self,
        *,
        session_id: str,
        source: str,
        transcript: str,
        now_ist: str,
        outcome: str,
        reply_id: str | None,
        reply_text: str,
        idempotency_key: str | None = None,
        audio_duration_s: float | None = None,
        detected_lang: str | None = None,
        lang_probability: float | None = None,
        planner_model: str | None = None,
        planner_raw_json: str | None = None,
        refusals: list[dict[str, str]] | None = None,
        latency_ms: dict[str, int] | None = None,
    ) -> str:
        turn_id = str(uuid.uuid4())
        ts = now_ist_iso()
        with self._write_tx() as conn:
            conn.execute(
                """INSERT INTO turns (
                       id, session_id, idempotency_key, source, audio_duration_s,
                       detected_lang, lang_probability, transcript, now_ist,
                       planner_model, planner_raw_json, refusals_json, latency_ms_json,
                       outcome, reply_id, reply_text, created_at
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    turn_id,
                    session_id,
                    idempotency_key,
                    source,
                    audio_duration_s,
                    detected_lang,
                    lang_probability,
                    transcript,
                    now_ist,
                    planner_model,
                    planner_raw_json,
                    json.dumps(refusals or [], ensure_ascii=False),
                    json.dumps(latency_ms or {}, ensure_ascii=False),
                    outcome,
                    reply_id,
                    reply_text,
                    ts,
                ),
            )
        return turn_id

    def _append_event(
        self,
        conn: sqlite3.Connection,
        *,
        task_id: str,
        turn_id: str | None,
        event_type: str,
        from_status: str | None,
        to_status: str,
        task_version: int,
        actor: str,
        detail: dict[str, Any] | None = None,
        ts: str | None = None,
    ) -> None:
        conn.execute(
            """INSERT INTO task_events (
                   event_id, task_id, turn_id, event_type, from_status, to_status,
                   task_version, actor, detail_json, created_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                str(uuid.uuid4()),
                task_id,
                turn_id,
                event_type,
                from_status,
                to_status,
                task_version,
                actor,
                json.dumps(detail or {}, ensure_ascii=False),
                ts or now_ist_iso(),
            ),
        )

    def create_and_validate_task(
        self,
        *,
        session_id: str,
        turn_id: str,
        action_type: str,
        title: str,
        payload: dict[str, Any],
        target_status: TaskStatus,
        due_at_ist: str | None = None,
        missing_fields: list[str] | None = None,
        clarification_prompt: str | None = None,
    ) -> dict[str, Any]:
        if target_status not in ALLOWED_TRANSITIONS["draft"]:
            raise InvalidTransitionError(f"draft -> {target_status} is not allowed")
        task_id = str(uuid.uuid4())
        p_json = canonical_json(payload)
        p_hash = payload_hash(payload)
        ts = now_ist_iso()
        with self._write_tx() as conn:
            conn.execute(
                """INSERT INTO tasks (
                       id, session_id, turn_id, action_type, status, version,
                       title, payload_json, payload_hash, due_at_ist,
                       missing_fields_json, clarification_prompt, created_at, updated_at
                   ) VALUES (?, ?, ?, ?, 'draft', 1, ?, ?, ?, ?, '[]', NULL, ?, ?)""",
                (task_id, session_id, turn_id, action_type, title, p_json, p_hash, due_at_ist, ts, ts),
            )
            self._append_event(
                conn,
                task_id=task_id,
                turn_id=turn_id,
                event_type="task_created",
                from_status=None,
                to_status="draft",
                task_version=1,
                actor="system",
                detail={"action_type": action_type, "title": title},
                ts=ts,
            )
            event_type = "validation_passed" if target_status == "awaiting_approval" else "validation_needs_input"
            conn.execute(
                """UPDATE tasks
                   SET status = ?, missing_fields_json = ?, clarification_prompt = ?, updated_at = ?
                   WHERE id = ? AND session_id = ?""",
                (
                    target_status,
                    json.dumps(missing_fields or [], ensure_ascii=False),
                    clarification_prompt,
                    ts,
                    task_id,
                    session_id,
                ),
            )
            self._append_event(
                conn,
                task_id=task_id,
                turn_id=turn_id,
                event_type=event_type,
                from_status="draft",
                to_status=target_status,
                task_version=1,
                actor="system",
                detail={"missing_fields": missing_fields or [], "prompt": clarification_prompt},
                ts=ts,
            )
            row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return _decode_task(row)

    def list_turns(self, session_id: str, limit: int = 20) -> list[dict[str, Any]]:
        safe_limit = max(1, min(100, int(limit)))
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM turns WHERE session_id = ? ORDER BY created_at DESC LIMIT ?",
                (session_id, safe_limit),
            ).fetchall()
        finally:
            conn.close()
        return [
            {
                "turn_id": r["id"],
                "source": r["source"],
                "detected_lang": r["detected_lang"],
                "transcript": r["transcript"],
                "outcome": r["outcome"],
                "refusals": json.loads(r["refusals_json"]),
                "latency_ms": json.loads(r["latency_ms_json"]),
                "reply_id": r["reply_id"],
                "reply_text": r["reply_text"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def list_open_tasks(self, session_id: str) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                """SELECT * FROM tasks
                   WHERE session_id = ? AND status IN ('draft', 'needs_input', 'awaiting_approval')
                   ORDER BY updated_at DESC LIMIT 20""",
                (session_id,),
            ).fetchall()
        finally:
            conn.close()
        return [_decode_task(r) for r in rows]

    def list_running_tasks(self) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute("SELECT * FROM tasks WHERE status = 'running'").fetchall()
        finally:
            conn.close()
        return [_decode_task(r) for r in rows]

    def update_task(
        self,
        *,
        session_id: str,
        task_id: str,
        expected_version: int,
        title: str,
        payload: dict[str, Any],
        target_status: TaskStatus,
        due_at_ist: str | None = None,
        missing_fields: list[str] | None = None,
        clarification_prompt: str | None = None,
        actor: str = "user",
        turn_id: str | None = None,
    ) -> dict[str, Any]:
        ts = now_ist_iso()
        p_json = canonical_json(payload)
        p_hash = payload_hash(payload)
        with self._write_tx() as conn:
            row = conn.execute(
                "SELECT * FROM tasks WHERE id = ? AND session_id = ?",
                (task_id, session_id),
            ).fetchone()
            if row is None:
                raise NotFoundError("Task not found")
            if row["status"] in {"running", "done", "cancelled"}:
                raise ConflictError(f"Cannot edit task in status '{row['status']}'.")
            if row["version"] != expected_version:
                raise ConflictError("Task changed since it was shown; reload and try again.")
            if target_status not in ALLOWED_TRANSITIONS[row["status"]]:
                raise InvalidTransitionError(f"{row['status']} -> {target_status} is not allowed")
            new_version = int(row["version"]) + 1
            conn.execute(
                """UPDATE tasks
                   SET status = ?, version = ?, title = ?, payload_json = ?, payload_hash = ?,
                       due_at_ist = ?, missing_fields_json = ?, clarification_prompt = ?,
                       approved_at = NULL, approved_version = NULL, approved_hash = NULL,
                       error_code = NULL, error_detail = NULL, updated_at = ?
                   WHERE id = ? AND session_id = ?""",
                (
                    target_status,
                    new_version,
                    title,
                    p_json,
                    p_hash,
                    due_at_ist,
                    json.dumps(missing_fields or [], ensure_ascii=False),
                    clarification_prompt,
                    ts,
                    task_id,
                    session_id,
                ),
            )
            ev_type = (
                "validation_needs_input"
                if target_status == "needs_input"
                else ("validation_passed" if row["status"] == "needs_input" else "task_updated")
            )
            self._append_event(
                conn,
                task_id=task_id,
                turn_id=turn_id or row["turn_id"],
                event_type=ev_type,
                from_status=row["status"],
                to_status=target_status,
                task_version=new_version,
                actor=actor,
                detail={"title": title, "missing_fields": missing_fields or [], "payload_hash": p_hash},
                ts=ts,
            )
            updated = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return _decode_task(updated)

    def begin_retry(
        self,
        *,
        session_id: str,
        task_id: str,
        expected_version: int,
        expected_hash: str,
    ) -> dict[str, Any]:
        ts = now_ist_iso()
        with self._write_tx() as conn:
            row = conn.execute(
                "SELECT * FROM tasks WHERE id = ? AND session_id = ?",
                (task_id, session_id),
            ).fetchone()
            if row is None:
                raise NotFoundError("Task not found")
            if row["version"] != expected_version or row["payload_hash"] != expected_hash:
                raise ConflictError("Task changed since it was shown.")
            if row["status"] != "failed":
                raise InvalidTransitionError(f"Only failed tasks can be retried (got {row['status']})")
            conn.execute(
                """UPDATE tasks
                   SET status = 'running', approved_at = ?, approved_version = ?, approved_hash = ?,
                       error_code = NULL, error_detail = NULL, updated_at = ?
                   WHERE id = ? AND session_id = ?""",
                (ts, expected_version, expected_hash, ts, task_id, session_id),
            )
            self._append_event(
                conn,
                task_id=task_id,
                turn_id=row["turn_id"],
                event_type="execution_retried",
                from_status="failed",
                to_status="running",
                task_version=row["version"],
                actor="user",
                detail={"approved_hash": expected_hash},
                ts=ts,
            )
            updated = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return _decode_task(updated)

    def get_task(self, session_id: str, task_id: str) -> dict[str, Any]:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM tasks WHERE id = ? AND session_id = ?",
                (task_id, session_id),
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            raise NotFoundError("Task not found")
        return _decode_task(row)

    def list_tasks(self, session_id: str, status: str | None = None) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            if status:
                rows = conn.execute(
                    "SELECT * FROM tasks WHERE session_id = ? AND status = ? ORDER BY updated_at DESC",
                    (session_id, status),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM tasks WHERE session_id = ? ORDER BY updated_at DESC",
                    (session_id,),
                ).fetchall()
        finally:
            conn.close()
        return [_decode_task(r) for r in rows]

    def list_task_events(self, session_id: str, task_id: str) -> list[dict[str, Any]]:
        # Ensure caller owns the task first.
        self.get_task(session_id, task_id)
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM task_events WHERE task_id = ? ORDER BY seq ASC",
                (task_id,),
            ).fetchall()
        finally:
            conn.close()
        return [_decode_event(r) for r in rows]

    def begin_execution(
        self,
        *,
        session_id: str,
        task_id: str,
        expected_version: int,
        expected_hash: str,
    ) -> tuple[dict[str, Any], bool]:
        """Atomically move awaiting_approval -> running.

        Returns (task, already_done). Raises ConflictError for running or stale version/hash.
        """
        ts = now_ist_iso()
        with self._write_tx() as conn:
            row = conn.execute(
                "SELECT * FROM tasks WHERE id = ? AND session_id = ?",
                (task_id, session_id),
            ).fetchone()
            if row is None:
                raise NotFoundError("Task not found")
            if row["version"] != expected_version or row["payload_hash"] != expected_hash:
                raise ConflictError("Task changed since it was shown; review and approve again.")
            if row["status"] == "done":
                return _decode_task(row), True
            if row["status"] == "running":
                raise ConflictError("Task is already running.")
            if "running" not in ALLOWED_TRANSITIONS[row["status"]]:
                raise InvalidTransitionError(f"Cannot approve task in status '{row['status']}'")
            conn.execute(
                """UPDATE tasks
                   SET status = 'running', approved_at = ?, approved_version = ?, approved_hash = ?,
                       error_code = NULL, error_detail = NULL, updated_at = ?
                   WHERE id = ? AND session_id = ?""",
                (ts, expected_version, expected_hash, ts, task_id, session_id),
            )
            self._append_event(
                conn,
                task_id=task_id,
                turn_id=row["turn_id"],
                event_type="execution_started",
                from_status=row["status"],
                to_status="running",
                task_version=row["version"],
                actor="user",
                detail={"approved_hash": expected_hash},
                ts=ts,
            )
            updated = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return _decode_task(updated), False

    def complete_verified(
        self,
        *,
        session_id: str,
        task_id: str,
        artifact_kind: str,
        artifact_ref: str,
        evidence: dict[str, Any],
        actor: str = "system",
    ) -> dict[str, Any]:
        ts = now_ist_iso()
        with self._write_tx() as conn:
            row = conn.execute(
                "SELECT * FROM tasks WHERE id = ? AND session_id = ?",
                (task_id, session_id),
            ).fetchone()
            if row is None:
                raise NotFoundError("Task not found")
            if row["status"] != "running":
                raise InvalidTransitionError(f"Only running tasks can become done (got {row['status']})")
            conn.execute(
                """UPDATE tasks
                   SET status = 'done', artifact_kind = ?, artifact_ref = ?, verified_at = ?,
                       error_code = NULL, error_detail = NULL, updated_at = ?
                   WHERE id = ? AND session_id = ?""",
                (artifact_kind, artifact_ref, ts, ts, task_id, session_id),
            )
            self._append_event(
                conn,
                task_id=task_id,
                turn_id=row["turn_id"],
                event_type="execution_verified",
                from_status="running",
                to_status="done",
                task_version=row["version"],
                actor=actor,
                detail=evidence,
                ts=ts,
            )
            updated = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return _decode_task(updated)

    def mark_failed(
        self,
        *,
        session_id: str,
        task_id: str,
        error_code: str,
        error_detail: str,
        actor: str = "system",
    ) -> dict[str, Any]:
        ts = now_ist_iso()
        with self._write_tx() as conn:
            row = conn.execute(
                "SELECT * FROM tasks WHERE id = ? AND session_id = ?",
                (task_id, session_id),
            ).fetchone()
            if row is None:
                raise NotFoundError("Task not found")
            if row["status"] != "running":
                raise InvalidTransitionError(f"Only running tasks can fail (got {row['status']})")
            conn.execute(
                """UPDATE tasks
                   SET status = 'failed', error_code = ?, error_detail = ?, updated_at = ?
                   WHERE id = ? AND session_id = ?""",
                (error_code, error_detail[:400], ts, task_id, session_id),
            )
            self._append_event(
                conn,
                task_id=task_id,
                turn_id=row["turn_id"],
                event_type="execution_failed",
                from_status="running",
                to_status="failed",
                task_version=row["version"],
                actor=actor,
                detail={"error_code": error_code, "error_detail": error_detail[:400]},
                ts=ts,
            )
            updated = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return _decode_task(updated)

    def cancel_task(self, *, session_id: str, task_id: str, expected_version: int) -> dict[str, Any]:
        ts = now_ist_iso()
        with self._write_tx() as conn:
            row = conn.execute(
                "SELECT * FROM tasks WHERE id = ? AND session_id = ?",
                (task_id, session_id),
            ).fetchone()
            if row is None:
                raise NotFoundError("Task not found")
            if row["version"] != expected_version:
                raise ConflictError("Task changed since it was shown.")
            if "cancelled" not in ALLOWED_TRANSITIONS[row["status"]]:
                raise InvalidTransitionError(f"Cannot cancel task in status '{row['status']}'")
            conn.execute(
                "UPDATE tasks SET status = 'cancelled', updated_at = ? WHERE id = ? AND session_id = ?",
                (ts, task_id, session_id),
            )
            self._append_event(
                conn,
                task_id=task_id,
                turn_id=row["turn_id"],
                event_type="task_cancelled",
                from_status=row["status"],
                to_status="cancelled",
                task_version=row["version"],
                actor="user",
                detail={},
                ts=ts,
            )
            updated = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return _decode_task(updated)

    def upsert_note(self, *, task_id: str, title: str, body: str, checklist: list[str]) -> str:
        ts = now_ist_iso()
        checklist_json = json.dumps(checklist, ensure_ascii=False)
        with self._write_tx() as conn:
            existing = conn.execute("SELECT id FROM notes WHERE task_id = ?", (task_id,)).fetchone()
            if existing:
                conn.execute(
                    "UPDATE notes SET title = ?, body = ?, checklist = ?, updated_at = ? WHERE task_id = ?",
                    (title, body, checklist_json, ts, task_id),
                )
                return str(existing["id"])
            note_id = str(uuid.uuid4())
            conn.execute(
                """INSERT INTO notes (id, task_id, title, body, checklist, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (note_id, task_id, title, body, checklist_json, ts, ts),
            )
            return note_id

    def get_note_by_task(self, task_id: str) -> dict[str, Any] | None:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM notes WHERE task_id = ?", (task_id,)).fetchone()
        finally:
            conn.close()
        if row is None:
            return None
        return {
            "id": row["id"],
            "task_id": row["task_id"],
            "title": row["title"],
            "body": row["body"],
            "checklist": json.loads(row["checklist"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def set_user_state(self, *, session_id: str, task_id: str, completed: bool) -> dict[str, Any]:
        ts = now_ist_iso()
        new_state = "completed" if completed else "pending"
        completed_at = ts if completed else None
        with self._write_tx() as conn:
            row = conn.execute(
                "SELECT * FROM tasks WHERE id = ? AND session_id = ?",
                (task_id, session_id),
            ).fetchone()
            if row is None:
                raise NotFoundError("Task not found")
            if row["status"] == "cancelled":
                raise InvalidTransitionError("Cannot mark a cancelled task complete.")
            conn.execute(
                "UPDATE tasks SET user_state = ?, completed_at = ?, updated_at = ? WHERE id = ? AND session_id = ?",
                (new_state, completed_at, ts, task_id, session_id),
            )
            updated = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return _decode_task(updated)

    def ack_nudge(self, *, session_id: str, task_id: str, stage: str) -> dict[str, Any]:
        ts = now_ist_iso()
        with self._write_tx() as conn:
            row = conn.execute(
                "SELECT * FROM tasks WHERE id = ? AND session_id = ?",
                (task_id, session_id),
            ).fetchone()
            if row is None:
                raise NotFoundError("Task not found")
            cur_count = int(row["nudge_count"] or 0)
            if cur_count < 3:
                conn.execute(
                    "UPDATE tasks SET nudge_count = ?, last_nudge_at = ?, last_nudge_stage = ?, updated_at = ? WHERE id = ? AND session_id = ?",
                    (cur_count + 1, ts, stage, ts, task_id, session_id),
                )
            updated = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return _decode_task(updated)

    def list_notes(self, session_id: str) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                """SELECT n.* FROM notes n
                   JOIN tasks t ON t.id = n.task_id
                   WHERE t.session_id = ? AND t.status = 'done'
                   ORDER BY n.updated_at DESC""",
                (session_id,),
            ).fetchall()
        finally:
            conn.close()
        return [
            {
                "id": r["id"],
                "task_id": r["task_id"],
                "title": r["title"],
                "body": r["body"],
                "checklist": json.loads(r["checklist"]),
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]
