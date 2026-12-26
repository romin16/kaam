"""Pure follow-through views and open-app nudge scheduling (IST, no SMS/calls)."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from kaam.time_ist import IST

QUIET_START_HOUR = 22  # 10 PM IST
QUIET_END_HOUR = 8     # 8 AM IST
MAX_NUDGES = 3
OVERDUE_REPEAT_INTERVAL = timedelta(hours=2)
DONE_HIDE_AFTER = timedelta(hours=24)


def is_quiet_hours_ist(now_dt: datetime) -> bool:
    local = now_dt.astimezone(IST)
    return local.hour >= QUIET_START_HOUR or local.hour < QUIET_END_HOUR


def _parse_dt(raw: str | None) -> datetime | None:
    if not raw or not isinstance(raw, str):
        return None
    try:
        dt = datetime.fromisoformat(raw)
        return dt.astimezone(IST) if dt.tzinfo is not None else None
    except ValueError:
        return None


def filter_tasks_by_view(
    tasks: list[dict[str, Any]],
    view: str,
    now_dt: datetime,
    *,
    include_older: bool = False,
) -> list[dict[str, Any]]:
    now_local = now_dt.astimezone(IST)
    out: list[dict[str, Any]] = []
    for task in tasks:
        if task.get("status") == "cancelled":
            continue
        user_state = task.get("user_state", "pending")
        if view == "done":
            if user_state != "completed":
                continue
            if include_older:
                out.append(task)
                continue
            completed_dt = _parse_dt(task.get("completed_at"))
            if completed_dt is not None and (now_local - completed_dt) <= DONE_HIDE_AFTER:
                out.append(task)
        elif view == "overdue":
            if user_state != "pending":
                continue
            due_dt = _parse_dt(task.get("due_at_ist"))
            if due_dt is not None and due_dt <= now_local:
                out.append(task)
        elif view == "pending":
            if user_state != "pending":
                continue
            due_dt = _parse_dt(task.get("due_at_ist"))
            if due_dt is None or due_dt > now_local:
                out.append(task)
        else:
            out.append(task)
    return out


def compute_due_nudges(tasks: list[dict[str, Any]], now_dt: datetime) -> list[dict[str, Any]]:
    """Return gentle in-app nudges due right now.

    Schedule per task (verified `done` tasks still `user_state='pending'`):
    - 1h before due (`before_1h`)
    - at due (`due`)
    - every 2h overdue (`overdue_2h`)
    Max 3 nudges total. Zero nudges during 10 PM–8 AM IST.
    """
    now_local = now_dt.astimezone(IST)
    if is_quiet_hours_ist(now_local):
        return []

    nudges: list[dict[str, Any]] = []
    for task in tasks:
        if task.get("status") != "done" or task.get("user_state", "pending") != "pending":
            continue
        count = int(task.get("nudge_count") or 0)
        if count >= MAX_NUDGES:
            continue
        due_dt = _parse_dt(task.get("due_at_ist"))
        if due_dt is None:
            continue
        last_dt = _parse_dt(task.get("last_nudge_at"))
        last_stage = task.get("last_nudge_stage")

        stage: str | None = None
        message = ""
        if due_dt - timedelta(hours=1) <= now_local < due_dt:
            if last_stage != "before_1h":
                stage = "before_1h"
                mins = max(1, int((due_dt - now_local).total_seconds() // 60))
                message = f"Coming up in {mins} min: {task['title']}"
        elif due_dt <= now_local < due_dt + OVERDUE_REPEAT_INTERVAL:
            if last_stage != "due":
                stage = "due"
                message = f"Due now: {task['title']}"
        elif now_local >= due_dt + OVERDUE_REPEAT_INTERVAL:
            if last_dt is None or (now_local - last_dt) >= OVERDUE_REPEAT_INTERVAL:
                stage = "overdue_2h"
                hours = max(2, int((now_local - due_dt).total_seconds() // 3600))
                message = f"Overdue by {hours}h: {task['title']}"

        if stage:
            nudges.append(
                {
                    "task_id": task["id"],
                    "title": task["title"],
                    "stage": stage,
                    "nudge_number": count + 1,
                    "max_nudges": MAX_NUDGES,
                    "due_at_ist": task["due_at_ist"],
                    "message": message,
                }
            )
    return nudges
