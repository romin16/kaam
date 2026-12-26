"""Independent read-back verifier for all 5 Kaam actions. Only verifier moves running -> done."""
from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from kaam.executor import (
    build_email_urls,
    build_google_calendar_url,
    escape_ics_text,
    safe_artifact_path,
    unfold_ics_lines,
)
from kaam.models import VerificationResult
from kaam.store import KaamStore
from kaam.time_ist import parse_ist_iso, to_ics_utc


def _verify_note(store: KaamStore, task: dict[str, Any], artifact_ref: str | None) -> VerificationResult:
    row = store.get_note_by_task(task["id"])
    if row is None:
        return VerificationResult(ok=False, reason="Note row missing after insert")
    payload = task["payload"]
    expected_title = str(payload["title"])
    expected_body = str(payload.get("body", ""))
    expected_checklist = [str(x) for x in payload.get("checklist", [])]
    if artifact_ref and row["id"] != artifact_ref:
        return VerificationResult(ok=False, reason="Note ID mismatch")
    if row["title"] != expected_title or row["body"] != expected_body or row["checklist"] != expected_checklist:
        return VerificationResult(ok=False, reason="Saved note content does not match approved payload")
    return VerificationResult(
        ok=True,
        evidence={"artifact_kind": "note_row", "note_id": row["id"], "title": row["title"]},
    )


def _verify_ics(task: dict[str, Any], artifact_ref: str, artifacts_dir: Path) -> VerificationResult:
    try:
        path = safe_artifact_path(artifacts_dir, artifact_ref)
    except ValueError as exc:
        return VerificationResult(ok=False, reason=str(exc))
    if not path.is_file():
        return VerificationResult(ok=False, reason="Calendar file missing")
    raw = path.read_bytes()
    if not raw or b"\r\n" not in raw:
        return VerificationResult(ok=False, reason="Calendar file empty or missing CRLF endings")
    lines = unfold_ics_lines(raw.decode("utf-8", errors="replace"))
    if not lines or lines[0] != "BEGIN:VCALENDAR" or lines[-1] != "END:VCALENDAR":
        return VerificationResult(ok=False, reason="Malformed VCALENDAR wrapper")
    if f"UID:{task['id']}@kaam.local" not in lines:
        return VerificationResult(ok=False, reason="UID mismatch in calendar file")

    payload = task["payload"]
    expected_summary = f"SUMMARY:{escape_ics_text(str(payload.get('title') or task['title']))}"
    if expected_summary not in lines:
        return VerificationResult(ok=False, reason="SUMMARY mismatch in calendar file")

    if task["action_type"] == "reminder":
        start_dt = parse_ist_iso(payload["due_at_ist"])
        end_dt = start_dt + timedelta(minutes=15)
        if "BEGIN:VALARM" not in lines:
            return VerificationResult(ok=False, reason="Reminder VALARM missing")
    else:
        start_dt = parse_ist_iso(payload["start_at_ist"])
        end_dt = parse_ist_iso(payload["end_at_ist"])
        loc = str(payload.get("location") or "")
        if loc and f"LOCATION:{escape_ics_text(loc)}" not in lines:
            return VerificationResult(ok=False, reason="LOCATION mismatch in calendar file")

    if f"DTSTART:{to_ics_utc(start_dt)}" not in lines or f"DTEND:{to_ics_utc(end_dt)}" not in lines:
        return VerificationResult(ok=False, reason="DTSTART/DTEND UTC mismatch")

    cal_url = build_google_calendar_url(task)
    if not cal_url or urlsplit(cal_url).hostname != "calendar.google.com":
        return VerificationResult(ok=False, reason="Invalid Google Calendar link")
    return VerificationResult(
        ok=True,
        evidence={"artifact_kind": "ics_file", "file": artifact_ref, "bytes": len(raw), "calendar_url": cal_url},
    )


def _verify_wa(task: dict[str, Any], artifact_ref: str) -> VerificationResult:
    parsed = urlsplit(artifact_ref)
    if parsed.scheme != "https" or parsed.hostname != "wa.me":
        return VerificationResult(ok=False, reason="Invalid wa.me URL host or scheme")
    payload = task["payload"]
    expected_phone = str(payload.get("recipient_phone") or "")
    actual_phone = parsed.path.lstrip("/")
    if expected_phone and actual_phone != expected_phone:
        return VerificationResult(ok=False, reason="WhatsApp phone mismatch")
    if not expected_phone and actual_phone:
        return VerificationResult(ok=False, reason="Unexpected WhatsApp phone in URL")
    texts = parse_qs(parsed.query, keep_blank_values=True).get("text", [])
    if len(texts) != 1 or texts[0] != str(payload.get("message") or ""):
        return VerificationResult(ok=False, reason="WhatsApp draft text mismatch")
    return VerificationResult(ok=True, evidence={"artifact_kind": "wa_link", "url": artifact_ref})


def _verify_email(task: dict[str, Any], artifact_ref: str) -> VerificationResult:
    parsed = urlsplit(artifact_ref)
    if parsed.scheme != "mailto":
        return VerificationResult(ok=False, reason="Invalid mailto scheme")
    payload = task["payload"]
    expected_to = str(payload.get("to_email") or "")
    if unquote(parsed.path) != expected_to:
        return VerificationResult(ok=False, reason="Email recipient mismatch")
    qs = parse_qs(parsed.query, keep_blank_values=True)
    if qs.get("subject", [""])[0] != str(payload.get("subject") or ""):
        return VerificationResult(ok=False, reason="Email subject mismatch")
    if qs.get("body", [""])[0] != str(payload.get("body") or ""):
        return VerificationResult(ok=False, reason="Email body mismatch")
    _, gmail_url = build_email_urls(payload)
    if urlsplit(gmail_url).hostname != "mail.google.com":
        return VerificationResult(ok=False, reason="Invalid Gmail compose URL")
    return VerificationResult(
        ok=True,
        evidence={"artifact_kind": "email_link", "mailto_url": artifact_ref, "gmail_url": gmail_url},
    )


def verify_task(
    store: KaamStore,
    task: dict[str, Any],
    *,
    artifact_ref: str,
    artifacts_dir: Path,
) -> VerificationResult:
    action = task["action_type"]
    if action == "note":
        return _verify_note(store, task, artifact_ref)
    if action in {"reminder", "calendar_event"}:
        return _verify_ics(task, artifact_ref, artifacts_dir)
    if action == "whatsapp_draft":
        return _verify_wa(task, artifact_ref)
    if action == "email_draft":
        return _verify_email(task, artifact_ref)
    return VerificationResult(ok=False, reason=f"No verifier for action '{action}'")
