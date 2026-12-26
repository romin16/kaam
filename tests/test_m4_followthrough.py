"""TDD tests for M4 follow-through: separate user_state, I did it/undo, 24h hide (never delete), nudges."""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from kaam.app import create_app
from kaam.config import Settings
from kaam.nudges import compute_due_nudges, filter_tasks_by_view, is_quiet_hours_ist
from kaam.store import KaamStore
from kaam.time_ist import IST, format_ist


def test_quiet_hours_boundaries_ist() -> None:
    assert is_quiet_hours_ist(datetime(2026, 12, 26, 21, 59, tzinfo=IST)) is False
    assert is_quiet_hours_ist(datetime(2026, 12, 26, 22, 0, tzinfo=IST)) is True
    assert is_quiet_hours_ist(datetime(2026, 12, 27, 0, 30, tzinfo=IST)) is True
    assert is_quiet_hours_ist(datetime(2026, 12, 27, 7, 59, tzinfo=IST)) is True
    assert is_quiet_hours_ist(datetime(2026, 12, 27, 8, 0, tzinfo=IST)) is False


def test_nudge_schedule_1h_before_due_overdue_2h_max3_and_quiet_hours() -> None:
    due = datetime(2026, 12, 26, 14, 0, tzinfo=IST)
    base_task = {
        "id": "task-1",
        "title": "Pay bill",
        "action_type": "reminder",
        "status": "done",
        "user_state": "pending",
        "due_at_ist": format_ist(due),
        "nudge_count": 0,
        "last_nudge_at": None,
        "last_nudge_stage": None,
    }

    # Too early (>1h before).
    assert compute_due_nudges([base_task], due - timedelta(minutes=61)) == []

    # 1h before -> nudge #1 (stage: before_1h).
    n1 = compute_due_nudges([base_task], due - timedelta(minutes=45))
    assert len(n1) == 1 and n1[0]["stage"] == "before_1h"

    # Acked before_1h -> no repeat at -30m.
    t_after_1 = {**base_task, "nudge_count": 1, "last_nudge_at": format_ist(due - timedelta(minutes=45)), "last_nudge_stage": "before_1h"}
    assert compute_due_nudges([t_after_1], due - timedelta(minutes=30)) == []

    # At due -> nudge #2 (stage: due).
    n2 = compute_due_nudges([t_after_1], due)
    assert len(n2) == 1 and n2[0]["stage"] == "due"

    # Acked due -> not again at +1h59m; fires again at +2h (nudge #3, overdue).
    t_after_2 = {**base_task, "nudge_count": 2, "last_nudge_at": format_ist(due), "last_nudge_stage": "due"}
    assert compute_due_nudges([t_after_2], due + timedelta(hours=1, minutes=59)) == []
    n3 = compute_due_nudges([t_after_2], due + timedelta(hours=2))
    assert len(n3) == 1 and n3[0]["stage"] == "overdue_2h"

    # Max 3 reached -> NEVER nudges again.
    t_max = {**base_task, "nudge_count": 3, "last_nudge_at": format_ist(due + timedelta(hours=2)), "last_nudge_stage": "overdue_2h"}
    assert compute_due_nudges([t_max], due + timedelta(hours=10)) == []

    # Completed by user -> NEVER nudges.
    t_done = {**base_task, "user_state": "completed"}
    assert compute_due_nudges([t_done], due) == []

    # Quiet hours (22:30 IST) -> ZERO nudges even when overdue.
    quiet_due = datetime(2026, 12, 26, 22, 15, tzinfo=IST)
    t_quiet = {**base_task, "due_at_ist": format_ist(quiet_due)}
    assert compute_due_nudges([t_quiet], datetime(2026, 12, 26, 22, 30, tzinfo=IST)) == []


def test_views_pending_overdue_done_and_24h_hide_never_deletes() -> None:
    now = datetime(2026, 12, 26, 15, 0, tzinfo=IST)
    tasks = [
        {"id": "p", "status": "done", "user_state": "pending", "completed_at": None, "due_at_ist": format_ist(now + timedelta(hours=2))},
        {"id": "o", "status": "done", "user_state": "pending", "completed_at": None, "due_at_ist": format_ist(now - timedelta(minutes=10))},
        {"id": "d_new", "status": "done", "user_state": "completed", "completed_at": format_ist(now - timedelta(hours=5)), "due_at_ist": None},
        {"id": "d_old", "status": "done", "user_state": "completed", "completed_at": format_ist(now - timedelta(hours=25)), "due_at_ist": None},
        {"id": "c", "status": "cancelled", "user_state": "pending", "completed_at": None, "due_at_ist": None},
    ]
    assert [t["id"] for t in filter_tasks_by_view(tasks, "pending", now)] == ["p"]
    assert [t["id"] for t in filter_tasks_by_view(tasks, "overdue", now)] == ["o"]
    assert [t["id"] for t in filter_tasks_by_view(tasks, "done", now)] == ["d_new"]
    assert [t["id"] for t in filter_tasks_by_view(tasks, "done", now, include_older=True)] == ["d_new", "d_old"]


def test_api_complete_undo_and_nudge_ack_persistence(tmp_path: Path) -> None:
    db_path = tmp_path / "kaam.db"
    store = KaamStore(db_path)
    turn_id = store.create_turn(
        session_id="sess-m4",
        source="text",
        transcript="Note test",
        now_ist="2026-12-26T10:00:00+05:30",
        outcome="tasks_proposed",
        reply_id=None,
        reply_text="ok",
    )
    task = store.create_and_validate_task(
        session_id="sess-m4",
        turn_id=turn_id,
        action_type="note",
        title="Read spec",
        payload={"title": "Read spec", "body": "Finish review", "checklist": []},
        target_status="awaiting_approval",
    )
    app = create_app(settings=Settings(sarvam_api_key="test-key", db_path=db_path, artifacts_dir=tmp_path / "art"))
    with TestClient(app) as client:
        client.cookies.set("kaam_session", "sess-m4")
        # Approve execution -> status='done', user_state STILL 'pending'!
        appr = client.post(
            f"/api/tasks/{task['id']}/approve",
            json={"expected_version": 1, "payload_hash": task["payload_hash"]},
        )
        assert appr.status_code == 200
        assert appr.json()["task"]["status"] == "done"
        assert appr.json()["task"]["user_state"] == "pending"
        assert appr.json()["task"]["completed_at"] is None

        # "I did it" -> user_state='completed', completed_at set; execution status stays 'done'.
        done_res = client.post(f"/api/tasks/{task['id']}/complete")
        assert done_res.status_code == 200
        t_done = done_res.json()["task"]
        assert t_done["status"] == "done"
        assert t_done["user_state"] == "completed"
        assert t_done["completed_at"] is not None
        assert "+05:30" in t_done["completed_at"]

        # Undo -> back to pending.
        undo_res = client.post(f"/api/tasks/{task['id']}/uncomplete")
        assert undo_res.status_code == 200
        assert undo_res.json()["task"]["user_state"] == "pending"
        assert undo_res.json()["task"]["completed_at"] is None

        # Views work via query param.
        assert len(client.get("/api/tasks?view=pending").json()["tasks"]) == 1
        assert len(client.get("/api/tasks?view=done").json()["tasks"]) == 0
        # Nudges endpoint returns quiet_hours flag and list.
        nudges = client.get("/api/nudges")
        assert nudges.status_code == 200
        assert "nudges" in nudges.json()
