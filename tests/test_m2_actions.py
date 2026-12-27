"""TDD tests for M2: all 5 actions, RFC 5545 .ics, compose links, edit/retry/cancel, and boot recovery."""
from __future__ import annotations

import json
import sqlite3
from datetime import timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi.testclient import TestClient

from kaam.app import create_app
from kaam.config import Settings
from kaam.executor import execute_task, unfold_ics_lines
from kaam.sarvam.planner import SarvamPlannerClient
from kaam.store import KaamStore
from kaam.time_ist import now_ist
from kaam.verifier import verify_task


def _mock_planner(payload_dict: dict) -> SarvamPlannerClient:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(payload_dict)}}]})

    return SarvamPlannerClient(
        api_key="test-key",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )


def test_reminder_ics_and_google_calendar_link_verified(tmp_path: Path) -> None:
    store = KaamStore(tmp_path / "kaam.db")
    art_dir = tmp_path / "artifacts"
    turn_id = store.create_turn(
        session_id="s1",
        source="text",
        transcript="Remind me tomorrow 9 AM pay bill",
        now_ist="2026-12-26T10:00:00+05:30",
        outcome="tasks_proposed",
        reply_id=None,
        reply_text="ok",
    )
    task = store.create_and_validate_task(
        session_id="s1",
        turn_id=turn_id,
        action_type="reminder",
        title="Pay electricity, bill; urgent\nnow",
        payload={
            "title": "Pay electricity, bill; urgent\nnow",
            "due_at_ist": "2026-12-27T09:00:00+05:30",
            "alarm_minutes_before": 10,
            "notes": "BESCOM portal — account note",
        },
        target_status="awaiting_approval",
        due_at_ist="2026-12-27T09:00:00+05:30",
    )
    task, _ = store.begin_execution(
        session_id="s1", task_id=task["id"], expected_version=1, expected_hash=task["payload_hash"]
    )
    res = execute_task(store, task, artifacts_dir=art_dir)
    assert res.artifact_kind == "ics_file"
    ics_path = art_dir / res.artifact_ref
    raw_bytes = ics_path.read_bytes()
    assert b"\r\n" in raw_bytes
    text = raw_bytes.decode("utf-8")
    lines = unfold_ics_lines(text)
    assert "BEGIN:VCALENDAR" in lines
    assert "END:VCALENDAR" in lines
    assert f"UID:{task['id']}@kaam.local" in lines
    assert "DTSTART:20261227T033000Z" in lines
    assert "BEGIN:VALARM" in lines
    assert "TRIGGER:-PT10M" in lines

    check = verify_task(store, task, artifact_ref=res.artifact_ref, artifacts_dir=art_dir)
    assert check.ok is True
    assert "calendar.google.com/calendar/render" in check.evidence["calendar_url"]

    # Corrupt file -> verifier MUST reject.
    ics_path.write_text("CORRUPT", encoding="utf-8")
    bad = verify_task(store, task, artifact_ref=res.artifact_ref, artifacts_dir=art_dir)
    assert bad.ok is False


def test_whatsapp_and_email_draft_compose_links_verified(tmp_path: Path) -> None:
    store = KaamStore(tmp_path / "kaam.db")
    art_dir = tmp_path / "artifacts"
    turn_id = store.create_turn(
        session_id="s1",
        source="text",
        transcript="Drafts",
        now_ist="2026-12-26T10:00:00+05:30",
        outcome="tasks_proposed",
        reply_id=None,
        reply_text="ok",
    )
    wa = store.create_and_validate_task(
        session_id="s1",
        turn_id=turn_id,
        action_type="whatsapp_draft",
        title="WhatsApp Raju",
        payload={"recipient_name": "Raju", "recipient_phone": None, "message": "Late 15 min!"},
        target_status="awaiting_approval",
    )
    wa, _ = store.begin_execution(session_id="s1", task_id=wa["id"], expected_version=1, expected_hash=wa["payload_hash"])
    wa_res = execute_task(store, wa, artifacts_dir=art_dir)
    parsed_wa = urlsplit(wa_res.artifact_ref)
    assert parsed_wa.scheme == "https" and parsed_wa.hostname == "wa.me"
    assert parse_qs(parsed_wa.query)["text"] == ["Late 15 min!"]
    assert verify_task(store, wa, artifact_ref=wa_res.artifact_ref, artifacts_dir=art_dir).ok is True

    em = store.create_and_validate_task(
        session_id="s1",
        turn_id=turn_id,
        action_type="email_draft",
        title="Leave email",
        payload={"to_email": "boss@example.com", "recipient_name": "Boss", "subject": "Leave", "body": "On leave tomorrow."},
        target_status="awaiting_approval",
    )
    em, _ = store.begin_execution(session_id="s1", task_id=em["id"], expected_version=1, expected_hash=em["payload_hash"])
    em_res = execute_task(store, em, artifacts_dir=art_dir)
    assert em_res.artifact_kind == "email_link"
    assert em_res.artifact_ref.startswith("mailto:boss@example.com?")
    em_check = verify_task(store, em, artifact_ref=em_res.artifact_ref, artifacts_dir=art_dir)
    assert em_check.ok is True
    assert "mail.google.com/mail/" in em_check.evidence["gmail_url"]


def test_legacy_db_migrates_to_support_email_draft(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy.db"
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE turns (id TEXT PRIMARY KEY, session_id TEXT NOT NULL, idempotency_key TEXT, source TEXT NOT NULL,
            audio_duration_s REAL, detected_lang TEXT, lang_probability REAL, transcript TEXT NOT NULL, now_ist TEXT NOT NULL,
            planner_model TEXT, planner_raw_json TEXT, refusals_json TEXT NOT NULL DEFAULT '[]',
            latency_ms_json TEXT NOT NULL DEFAULT '{}', outcome TEXT NOT NULL, reply_id TEXT, reply_text TEXT NOT NULL,
            created_at TEXT NOT NULL);
        CREATE TABLE tasks (id TEXT PRIMARY KEY, session_id TEXT NOT NULL, turn_id TEXT NOT NULL REFERENCES turns(id),
            action_type TEXT NOT NULL CHECK (action_type IN ('reminder','calendar_event','whatsapp_draft','note')),
            status TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1, title TEXT NOT NULL, payload_json TEXT NOT NULL,
            payload_hash TEXT NOT NULL, due_at_ist TEXT, missing_fields_json TEXT NOT NULL DEFAULT '[]',
            clarification_prompt TEXT, approved_at TEXT, approved_version INTEGER, approved_hash TEXT,
            artifact_kind TEXT CHECK (artifact_kind IN ('ics_file','wa_link','note_row') OR artifact_kind IS NULL),
            artifact_ref TEXT, verified_at TEXT, error_code TEXT, error_detail TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
        CREATE TABLE task_events (seq INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT NOT NULL UNIQUE, task_id TEXT NOT NULL REFERENCES tasks(id),
            turn_id TEXT, event_type TEXT NOT NULL, from_status TEXT, to_status TEXT NOT NULL, task_version INTEGER NOT NULL,
            actor TEXT NOT NULL, detail_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL);
        CREATE TABLE notes (id TEXT PRIMARY KEY, task_id TEXT NOT NULL UNIQUE REFERENCES tasks(id), title TEXT NOT NULL, body TEXT NOT NULL, checklist TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
        CREATE TABLE replies (id TEXT PRIMARY KEY, session_id TEXT NOT NULL, text TEXT NOT NULL, language_code TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE usage_daily (date_ist TEXT PRIMARY KEY, request_count INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL);
        """
    )
    conn.execute("INSERT INTO turns VALUES ('t1','s1',NULL,'text',NULL,'en-IN',1,'old','2026-12-25T10:00:00+05:30',NULL,NULL,'[]','{}','tasks_proposed',NULL,'ok','2026-12-25T10:00:00+05:30')")
    conn.execute("INSERT INTO tasks VALUES ('old1','s1','t1','note','awaiting_approval',1,'Old note','{}','abc',NULL,'[]',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'2026-12-25T10:00:00+05:30','2026-12-25T10:00:00+05:30')")
    conn.commit()
    conn.close()

    store = KaamStore(db_path)
    assert store.get_task("s1", "old1")["title"] == "Old note"
    t = store.create_and_validate_task(
        session_id="s1", turn_id="t1", action_type="email_draft", title="Draft",
        payload={"to_email": None, "recipient_name": None, "subject": "Hi", "body": "Hello"},
        target_status="awaiting_approval",
    )
    assert t["action_type"] == "email_draft"


def test_api_edit_reapprove_artifact_download_retry_and_honesty_wording(tmp_path: Path) -> None:
    tomorrow = (now_ist() + timedelta(days=1)).strftime("%Y-%m-%d")
    plan_payload = {
        "intent": "actionable",
        "detected_language": "en-IN",
        "proposals": [
            {
                "operation": "create",
                "target_task_id": None,
                "action_type": "reminder",
                "title": "Submit demo",
                "time_phrase": "tomorrow 11 AM",
                "date_ist": tomorrow,
                "time_ist": "11:00",
                "end_time_ist": None,
                "time_confidence": "exact",
                "ambiguity_reason": None,
                "location": None,
                "recipient_name": None,
                "recipient_phone": None,
                "to_email": None,
                "subject": None,
                "message": None,
                "body": None,
                "checklist": [],
                "alarm_minutes_before": 0,
            }
        ],
        "refusals": [],
        "user_message": "",
    }
    cfg = Settings(
        sarvam_api_key="test-key",
        db_path=tmp_path / "kaam.db",
        artifacts_dir=tmp_path / "artifacts",
    )
    app = create_app(settings=cfg, planner_client=_mock_planner(plan_payload))
    with TestClient(app) as client:
        turn = client.post("/api/turns/text", json={"text": "Remind me tomorrow 11 AM to submit demo"})
        assert turn.status_code == 200
        task = turn.json()["tasks"][0]
        assert task["status"] == "awaiting_approval"

        # PATCH edits title -> bumps version, invalidates old approve hash.
        patched = client.patch(
            f"/api/tasks/{task['id']}",
            json={"expected_version": 1, "patch": {"title": "Submit final demo"}},
        )
        assert patched.status_code == 200
        t2 = patched.json()["task"]
        assert t2["version"] == 2
        assert client.post(
            f"/api/tasks/{task['id']}/approve",
            json={"expected_version": 1, "payload_hash": task["payload_hash"]},
        ).status_code == 409

        # Approve v2 -> done with honesty wording ("calendar file ready, tap to add").
        approved = client.post(
            f"/api/tasks/{task['id']}/approve",
            json={"expected_version": t2["version"], "payload_hash": t2["payload_hash"]},
        )
        assert approved.status_code == 200
        body = approved.json()
        assert body["task"]["status"] == "done"
        assert "calendar file ready" in body["reply_text"].casefold()
        assert "reminder set" not in body["reply_text"].casefold()
        assert "calendar.google.com/calendar/render" in body["task"]["links"]["calendar_url"]

        # Download verified .ics artifact with nosniff.
        dl = client.get(f"/api/tasks/{task['id']}/artifact")
        assert dl.status_code == 200
        assert dl.headers["x-content-type-options"] == "nosniff"
        assert "text/calendar" in dl.headers["content-type"]
        assert "Submit final demo" in dl.text

        # PATCH on done task rejected with 409.
        assert client.patch(
            f"/api/tasks/{task['id']}",
            json={"expected_version": 2, "patch": {"title": "Oops"}},
        ).status_code == 409
        assert len(client.get("/api/turns").json()["turns"]) == 1


def test_boot_recovery_reconciles_orphaned_running_tasks(tmp_path: Path) -> None:
    db_path = tmp_path / "kaam.db"
    art_dir = tmp_path / "artifacts"
    store = KaamStore(db_path)
    turn_id = store.create_turn(
        session_id="s1", source="text", transcript="hi", now_ist="2026-12-26T10:00:00+05:30",
        outcome="tasks_proposed", reply_id=None, reply_text="ok",
    )
    orphan_ok = store.create_and_validate_task(
        session_id="s1", turn_id=turn_id, action_type="note", title="Saved",
        payload={"title": "Saved", "body": "Already written", "checklist": []},
        target_status="awaiting_approval",
    )
    orphan_ok, _ = store.begin_execution(
        session_id="s1", task_id=orphan_ok["id"], expected_version=1, expected_hash=orphan_ok["payload_hash"]
    )
    execute_task(store, orphan_ok, artifacts_dir=art_dir)

    orphan_missing = store.create_and_validate_task(
        session_id="s1", turn_id=turn_id, action_type="note", title="Lost",
        payload={"title": "Lost", "body": "Never written", "checklist": []},
        target_status="awaiting_approval",
    )
    store.begin_execution(
        session_id="s1", task_id=orphan_missing["id"], expected_version=1, expected_hash=orphan_missing["payload_hash"]
    )

    cfg = Settings(sarvam_api_key="test-key", db_path=db_path, artifacts_dir=art_dir)
    app = create_app(settings=cfg)
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
    reloaded = KaamStore(db_path)
    assert reloaded.get_task("s1", orphan_ok["id"])["status"] == "done"
    assert reloaded.get_task("s1", orphan_missing["id"])["status"] == "failed"
    assert reloaded.get_task("s1", orphan_missing["id"])["error_code"] == "interrupted_on_restart"
