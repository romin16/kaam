"""Deterministic executor for all 5 Kaam actions. Never marks a task done."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

from kaam.store import KaamStore
from kaam.time_ist import parse_ist_iso, to_ics_utc

_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)


@dataclass(frozen=True)
class ExecutionResult:
    artifact_kind: str
    artifact_ref: str


def escape_ics_text(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace("\r\n", "\\n")
        .replace("\r", "\\n")
        .replace("\n", "\\n")
        .replace(";", "\\;")
        .replace(",", "\\,")
    )


def fold_ics_line(line: str, max_octets: int = 75) -> str:
    raw = line.encode("utf-8")
    if len(raw) <= max_octets:
        return line
    chunks: list[str] = []
    cur = ""
    cur_bytes = 0
    limit = max_octets
    for ch in line:
        ch_len = len(ch.encode("utf-8"))
        if cur and cur_bytes + ch_len > limit:
            chunks.append(cur)
            cur = " " + ch
            cur_bytes = 1 + ch_len
            limit = max_octets
        else:
            cur += ch
            cur_bytes += ch_len
    if cur:
        chunks.append(cur)
    return "\r\n".join(chunks)


def unfold_ics_lines(content: str) -> list[str]:
    raw_lines = content.replace("\r\n", "\n").split("\n")
    out: list[str] = []
    for line in raw_lines:
        if not line:
            continue
        if line.startswith((" ", "\t")) and out:
            out[-1] += line[1:]
        else:
            out.append(line)
    return out


def safe_artifact_path(artifacts_dir: Path, filename: str) -> Path:
    stem = filename[:-4] if filename.endswith(".ics") else ""
    if not _UUID_RE.match(stem):
        raise ValueError("Invalid artifact filename")
    root = artifacts_dir.resolve()
    target = (root / filename).resolve()
    if root not in target.parents:
        raise ValueError("Artifact path escapes directory")
    return target


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def build_google_calendar_url(task: dict[str, Any]) -> str | None:
    payload = task["payload"]
    action = task["action_type"]
    if action == "reminder" and payload.get("due_at_ist"):
        start_dt = parse_ist_iso(payload["due_at_ist"])
        end_dt = start_dt + timedelta(minutes=15)
        location = ""
    elif action == "calendar_event" and payload.get("start_at_ist") and payload.get("end_at_ist"):
        start_dt = parse_ist_iso(payload["start_at_ist"])
        end_dt = parse_ist_iso(payload["end_at_ist"])
        location = str(payload.get("location") or "")
    else:
        return None
    dates = f"{to_ics_utc(start_dt)}/{to_ics_utc(end_dt)}"
    params = [
        ("action", "TEMPLATE"),
        ("text", str(payload.get("title") or task["title"])),
        ("dates", dates),
    ]
    if location:
        params.append(("location", location))
    details = str(payload.get("notes") or "")
    if details:
        params.append(("details", details))
    qs = "&".join(f"{k}={quote(v, safe='')}" for k, v in params)
    return f"https://calendar.google.com/calendar/render?{qs}"


def build_wa_url(payload: dict[str, Any]) -> str:
    phone = payload.get("recipient_phone")
    text = quote(str(payload.get("message") or ""), safe="")
    if phone:
        return f"https://wa.me/{phone}?text={text}"
    return f"https://wa.me/?text={text}"


def build_email_urls(payload: dict[str, Any]) -> tuple[str, str]:
    to = str(payload.get("to_email") or "").strip()
    subject = quote(str(payload.get("subject") or ""), safe="")
    body = quote(str(payload.get("body") or ""), safe="")
    mailto_to = quote(to, safe="@._+-") if to else ""
    mailto_url = f"mailto:{mailto_to}?subject={subject}&body={body}"
    gmail_params = ["view=cm", "fs=1"]
    if to:
        gmail_params.append(f"to={quote(to, safe='')}")
    gmail_params.append(f"su={subject}")
    gmail_params.append(f"body={body}")
    gmail_url = "https://mail.google.com/mail/?" + "&".join(gmail_params)
    return mailto_url, gmail_url


def build_task_links(task: dict[str, Any]) -> dict[str, str]:
    links: dict[str, str] = {}
    action = task["action_type"]
    if action in {"reminder", "calendar_event"}:
        cal_url = build_google_calendar_url(task)
        if cal_url:
            links["calendar_url"] = cal_url
        if task.get("status") == "done" and task.get("artifact_kind") == "ics_file":
            links["ics_download_url"] = f"/api/tasks/{task['id']}/artifact"
    elif action == "whatsapp_draft":
        if task.get("status") == "done" and task.get("artifact_ref"):
            links["wa_url"] = str(task["artifact_ref"])
    elif action == "email_draft":
        mailto_url, gmail_url = build_email_urls(task["payload"])
        if task.get("status") == "done":
            links["mailto_url"] = mailto_url
            links["gmail_url"] = gmail_url
    return links


def build_ics_bytes(task: dict[str, Any]) -> bytes:
    payload = task["payload"]
    action = task["action_type"]
    title = str(payload.get("title") or task["title"])
    notes = str(payload.get("notes") or "")
    dtstamp = datetime.now(tz=timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    if action == "reminder":
        start_dt = parse_ist_iso(payload["due_at_ist"])
        end_dt = start_dt + timedelta(minutes=15)
        ist_label = start_dt.strftime("%d %b %Y, %I:%M %p IST")
        location = ""
        alarm_min = max(0, int(payload.get("alarm_minutes_before") or 0))
    else:
        start_dt = parse_ist_iso(payload["start_at_ist"])
        end_dt = parse_ist_iso(payload["end_at_ist"])
        ist_label = f"{start_dt.strftime('%d %b %Y, %I:%M %p')} - {end_dt.strftime('%I:%M %p IST')}"
        location = str(payload.get("location") or "")
        alarm_min = None

    desc = f"{notes}\nTime: {ist_label}".strip() if notes else f"Time: {ist_label}"
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Kaam//EN",
        "CALSCALE:GREGORIAN",
        "BEGIN:VEVENT",
        f"UID:{task['id']}@kaam.local",
        f"DTSTAMP:{dtstamp}",
        f"DTSTART:{to_ics_utc(start_dt)}",
        f"DTEND:{to_ics_utc(end_dt)}",
        f"SUMMARY:{escape_ics_text(title)}",
        f"DESCRIPTION:{escape_ics_text(desc)}",
    ]
    if location:
        lines.append(f"LOCATION:{escape_ics_text(location)}")
    if alarm_min is not None:
        lines.extend(
            [
                "BEGIN:VALARM",
                f"TRIGGER:-PT{alarm_min}M",
                "ACTION:DISPLAY",
                f"DESCRIPTION:{escape_ics_text(title)}",
                "END:VALARM",
            ]
        )
    lines.extend(["END:VEVENT", "END:VCALENDAR"])
    folded = "\r\n".join(fold_ics_line(line) for line in lines) + "\r\n"
    return folded.encode("utf-8")


def execute_task(store: KaamStore, task: dict[str, Any], *, artifacts_dir: Path) -> ExecutionResult:
    action_type = task["action_type"]
    payload = task["payload"]

    if action_type == "note":
        note_id = store.upsert_note(
            task_id=task["id"],
            title=str(payload["title"]),
            body=str(payload.get("body", "")),
            checklist=[str(x) for x in payload.get("checklist", [])],
        )
        return ExecutionResult(artifact_kind="note_row", artifact_ref=note_id)

    if action_type in {"reminder", "calendar_event"}:
        filename = f"{task['id']}.ics"
        path = safe_artifact_path(artifacts_dir, filename)
        _write_atomic(path, build_ics_bytes(task))
        return ExecutionResult(artifact_kind="ics_file", artifact_ref=filename)

    if action_type == "whatsapp_draft":
        return ExecutionResult(artifact_kind="wa_link", artifact_ref=build_wa_url(payload))

    if action_type == "email_draft":
        mailto_url, _ = build_email_urls(payload)
        return ExecutionResult(artifact_kind="email_link", artifact_ref=mailto_url)

    raise ValueError(f"Unsupported action_type: {action_type}")
