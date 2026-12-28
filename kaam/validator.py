"""Deterministic pure Validator for all 5 Kaam actions. Code decides — never trusts model confidence blindly."""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any

from kaam.models import PlannerOutput, Proposal, RefusalItem, ValidatedProposal
from kaam.time_ist import IST, format_ist

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_WS_RE = re.compile(r"\s+")
_BARE_HOUR_RE = re.compile(
    r"(?:^|[\s,.;:!?(\[-])(1[0-2]|0?[1-9])(?::[0-5]\d)?\s*(?:baje\b|vajta\b|o'?clock\b|बजे|वाजता)",
    re.I,
)
_TIME_CUE_RE = re.compile(
    r"\b(?:am|pm|a\.m\.|p\.m\.|"
    r"subah|subhe|subha|suba|savere|sawere|morning|"
    r"dopahar|dopher|dopehar|dupahar|duphar|afternoon|"
    r"shaam|sham|saam|sanjhe|sanjh|evening|"
    r"raat|rat|night|"
    r"sakali|dupari|sandhyakali|ratri|"
    r"noon|midnight)\b|"
    r"(?:सुबह|दोपहर|शाम|रात|सकाळी|दुपारी|संध्याकाळी|रात्री)",
    re.I,
)
_H24_RE = re.compile(r"\b(1[3-9]|2[0-3]):[0-5]\d\b")
_EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$")
_OPEN_TASK_STATUSES = frozenset({"draft", "needs_input", "awaiting_approval"})


def normalize_text(text: str) -> str:
    return _WS_RE.sub(" ", text.translate(_DEVANAGARI_DIGITS)).strip().casefold()


def is_real_time_phrase(transcript: str, time_phrase: str | None) -> bool:
    if not time_phrase:
        return False
    norm_phrase = normalize_text(time_phrase)
    if not norm_phrase:
        return False
    return norm_phrase in normalize_text(transcript)


def has_time_cue_in_phrase(time_phrase: str) -> bool:
    norm = normalize_text(time_phrase)
    return bool(_TIME_CUE_RE.search(norm) or _H24_RE.search(norm))


def has_bare_hour(time_phrase: str) -> bool:
    return bool(_BARE_HOUR_RE.search(normalize_text(time_phrase)))


def normalize_phone(raw: str | None) -> str | None:
    """Normalize phone number for https://wa.me/<digits>. Returns None if invalid."""
    if not raw:
        return None
    cleaned = raw.strip()
    has_plus = cleaned.startswith("+")
    digits = re.sub(r"[\s().+-]", "", cleaned)
    if not digits.isascii() or not digits.isdigit():
        return None
    if not has_plus and len(digits) == 10 and digits[0] in "6789":
        return "91" + digits
    if not has_plus and len(digits) == 11 and digits[0] == "0" and digits[1] in "6789":
        return "91" + digits[1:]
    if not has_plus and len(digits) == 12 and digits.startswith("91") and digits[2] in "6789":
        return digits
    if has_plus and 8 <= len(digits) <= 15:
        return digits
    return None


_CUE_HOUR_RULES: tuple[tuple[str, re.Pattern[str], frozenset[int]], ...] = (
    (
        "morning",
        re.compile(r"\b(?:subah|subhe|subha|suba|savere|sawere|morning|sakali)\b|(?:सुबह|सकाळी)", re.I),
        frozenset(range(4, 12)),
    ),
    (
        "afternoon",
        re.compile(r"\b(?:dopahar|dopher|dopehar|dupahar|duphar|afternoon|dupari)\b|(?:दोपहर|दुपारी)", re.I),
        frozenset(range(12, 17)),
    ),
    (
        "evening",
        re.compile(r"\b(?:shaam|sham|saam|sanjhe|sanjh|evening|sandhyakali)\b|(?:शाम|संध्याकाळी)", re.I),
        frozenset(range(16, 22)),
    ),
    (
        "night",
        re.compile(r"\b(?:raat|rat|night|ratri)\b|(?:रात|रात्री)", re.I),
        frozenset({19, 20, 21, 22, 23, 0, 1, 2, 3}),
    ),
    ("am", re.compile(r"\b(?:am|a\.m\.)", re.I), frozenset(range(0, 12))),
    ("pm", re.compile(r"\b(?:pm|p\.m\.)", re.I), frozenset(range(12, 24))),
    ("noon", re.compile(r"\bnoon\b", re.I), frozenset({12})),
    ("midnight", re.compile(r"\bmidnight\b", re.I), frozenset({0})),
)


def hour_matches_time_cue(time_phrase: str, hour: int) -> tuple[bool, str | None]:
    """Check that a 24h hour agrees with every cue word inside time_phrase."""
    norm = normalize_text(time_phrase)
    for label, pattern, valid_hours in _CUE_HOUR_RULES:
        if pattern.search(norm) and hour not in valid_hours:
            return False, label
    return True, None


def _parse_hhmm(value: str | None) -> tuple[int, int] | None:
    if not value:
        return None
    m = re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", value.strip())
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


def _resolve_target_datetime_ist(
    proposal: Proposal,
    *,
    transcript: str,
    now_ist_dt: datetime,
    existing_time_ist: datetime | None = None,
) -> tuple[datetime | None, list[str], str | None]:
    """Validate time_phrase + date_ist + time_ist strictly in IST."""
    missing: list[str] = []

    if proposal.time_phrase and not is_real_time_phrase(transcript, proposal.time_phrase):
        return None, ["time_ist"], "Please confirm the exact date and time (IST)."

    if not proposal.date_ist:
        missing.append("date_ist")

    explicit_cue_with_time = (
        bool(proposal.time_phrase)
        and has_time_cue_in_phrase(proposal.time_phrase)
        and _parse_hhmm(proposal.time_ist) is not None
    )
    if not proposal.time_ist or (proposal.time_confidence != "exact" and not explicit_cue_with_time):
        missing.append("time_ist")
    if missing:
        prompt = proposal.ambiguity_reason or "Please specify an exact date and AM/PM time (IST)."
        return None, missing, prompt

    assert proposal.date_ist is not None and proposal.time_ist is not None
    hhmm = _parse_hhmm(proposal.time_ist)
    if hhmm is None:
        return None, ["time_ist"], "Could not parse time. Please use a clear AM/PM time."

    # Scoped bare-hour check: inspect ONLY inside time_phrase.
    if proposal.time_phrase and has_bare_hour(proposal.time_phrase) and not has_time_cue_in_phrase(proposal.time_phrase):
        if existing_time_ist is None:
            return None, ["time_ist"], f"Did you mean AM or PM for '{proposal.time_phrase}'?"
        # Allow inheriting AM/PM from an unambiguous existing open task during an update.
        m_spoken = _BARE_HOUR_RE.search(normalize_text(proposal.time_phrase))
        spoken_hr = int(m_spoken.group(1)) if m_spoken else (hhmm[0] % 12)
        hour = spoken_hr % 12
        if existing_time_ist.hour >= 12:
            hour += 12
        hhmm = (hour, hhmm[1])

    # Every cue word inside time_phrase must agree with the resolved 24h hour.
    if proposal.time_phrase:
        ok_cue, cue_label = hour_matches_time_cue(proposal.time_phrase, hhmm[0])
        if not ok_cue:
            return (
                None,
                ["time_ist"],
                f"The time {hhmm[0]:02d}:{hhmm[1]:02d} doesn't match '{proposal.time_phrase}' ({cue_label}). Please confirm AM or PM.",
            )
        # If time_phrase names a clock hour (1-12), the resolved 24h hour must match it mod 12
        # (catches model errors like "aaj rat 10 baje" -> 00:10 or "5 baje" -> 16:00).
        m_num = _BARE_HOUR_RE.search(normalize_text(proposal.time_phrase))
        if m_num:
            spoken_12 = int(m_num.group(1)) % 12
            if (hhmm[0] % 12) != spoken_12:
                return (
                    None,
                    ["time_ist"],
                    f"The time {hhmm[0]:02d}:{hhmm[1]:02d} doesn't match the hour spoken in '{proposal.time_phrase}'. Please confirm the time.",
                )

    try:
        date_obj = datetime.strptime(proposal.date_ist.strip(), "%Y-%m-%d").date()
        dt = datetime(date_obj.year, date_obj.month, date_obj.day, hhmm[0], hhmm[1], tzinfo=IST)
    except ValueError:
        return None, ["date_ist", "time_ist"], "Could not parse date/time. Please specify exact IST time."

    # Explicit "raat" after-midnight rule: e.g. "aaj raat 12 baje" or "aaj raat 1 baje"
    # spoken earlier the same calendar day refers to the upcoming night (next day 00:00-03:59).
    if (
        proposal.time_phrase
        and dt <= now_ist_dt
        and date_obj == now_ist_dt.date()
        and hhmm[0] in {0, 1, 2, 3}
        and re.search(r"\b(?:raat|rat|night|ratri|midnight)\b|(?:रात|रात्री)", normalize_text(proposal.time_phrase), re.I)
    ):
        dt = dt + timedelta(days=1)

    if dt <= now_ist_dt:
        return None, ["time_ist"], "That time has already passed. Did you mean tomorrow?"
    return dt, [], None


_EMAIL_SEND_ONLY_RE = re.compile(
    r"\b(?:email|mail)\s+bhej(?:o|na| do| de)?\b|\bsend\s+(?:an?\s+)?(?:email|mail)\b|(?:ईमेल|मेल)\s+पाठव",
    re.I,
)
_EMAIL_DRAFT_CUE_RE = re.compile(r"\bdraft\b|ड्राफ्ट|compose", re.I)


def _existing_date_str_for_task(task: dict[str, Any] | None) -> str | None:
    if not task:
        return None
    raw = task.get("date_ist") or (task.get("payload") or {}).get("date_ist")
    if isinstance(raw, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw.strip()):
        return raw.strip()
    dt = _existing_ist_for_task(task)
    return dt.strftime("%Y-%m-%d") if dt is not None else None
def _existing_ist_for_task(task: dict[str, Any] | None) -> datetime | None:
    if not task:
        return None
    raw = task.get("due_at_ist") or (task.get("payload") or {}).get("due_at_ist") or (task.get("payload") or {}).get("start_at_ist")
    if not isinstance(raw, str) or not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw)
        return dt.astimezone(IST) if dt.tzinfo is not None else None
    except ValueError:
        return None


def validate_note(proposal: Proposal, *, operation: str = "create", target_task_id: str | None = None) -> ValidatedProposal:
    title = proposal.title.strip()[:120]
    body = (proposal.body or "").strip()
    checklist = [item.strip()[:200] for item in proposal.checklist if item.strip()][:30]
    missing: list[str] = []
    if not title:
        missing.append("title")
    if not body and not checklist:
        missing.append("body")
    return ValidatedProposal(
        operation=operation,  # type: ignore[arg-type]
        target_task_id=target_task_id,
        action_type="note",
        title=title or "Untitled note",
        payload={"title": title, "body": body, "checklist": checklist},
        status="needs_input" if missing else "awaiting_approval",
        missing_fields=missing,
        clarification_prompt="What should I save in this note?" if missing else None,
    )


def validate_reminder(
    proposal: Proposal,
    *,
    transcript: str,
    now_ist_dt: datetime,
    operation: str = "create",
    target_task_id: str | None = None,
    existing_task: dict[str, Any] | None = None,
) -> ValidatedProposal:
    title = proposal.title.strip()[:120] or "Reminder"
    alarm_raw = proposal.alarm_minutes_before
    alarm_min = max(0, min(1440, int(alarm_raw))) if isinstance(alarm_raw, int) else 0
    existing_date = _existing_date_str_for_task(existing_task)
    if not proposal.date_ist and existing_date:
        proposal = proposal.model_copy(update={"date_ist": existing_date})
    existing_dt = _existing_ist_for_task(existing_task)
    dt, missing, prompt = _resolve_target_datetime_ist(
        proposal,
        transcript=transcript,
        now_ist_dt=now_ist_dt,
        existing_time_ist=existing_dt,
    )
    due_iso = format_ist(dt) if dt is not None else None
    payload: dict[str, Any] = {
        "title": title,
        "due_at_ist": due_iso,
        "alarm_minutes_before": alarm_min,
        "notes": (proposal.body or "").strip()[:1000],
    }
    if missing:
        if proposal.date_ist and re.fullmatch(r"\d{4}-\d{2}-\d{2}", proposal.date_ist.strip()):
            payload["date_ist"] = proposal.date_ist.strip()
        if proposal.time_ist and _parse_hhmm(proposal.time_ist) is not None and proposal.time_confidence == "exact":
            payload["time_ist"] = proposal.time_ist.strip()
    return ValidatedProposal(
        operation=operation,  # type: ignore[arg-type]
        target_task_id=target_task_id,
        action_type="reminder",
        title=title,
        payload=payload,
        status="needs_input" if missing else "awaiting_approval",
        due_at_ist=due_iso,
        missing_fields=missing,
        clarification_prompt=prompt,
    )


def validate_calendar_event(
    proposal: Proposal,
    *,
    transcript: str,
    now_ist_dt: datetime,
    operation: str = "create",
    target_task_id: str | None = None,
    existing_task: dict[str, Any] | None = None,
) -> ValidatedProposal:
    title = proposal.title.strip()[:120] or "Event"
    existing_date = _existing_date_str_for_task(existing_task)
    if not proposal.date_ist and existing_date:
        proposal = proposal.model_copy(update={"date_ist": existing_date})
    existing_dt = _existing_ist_for_task(existing_task)
    start_dt, missing, prompt = _resolve_target_datetime_ist(
        proposal,
        transcript=transcript,
        now_ist_dt=now_ist_dt,
        existing_time_ist=existing_dt,
    )
    end_iso: str | None = None
    defaulted_duration = False

    if start_dt is not None:
        if proposal.end_time_ist:
            end_hhmm = _parse_hhmm(proposal.end_time_ist)
            if end_hhmm is None:
                missing.append("end_time_ist")
                prompt = "Could not parse end time. Please specify an exact end time (IST)."
            else:
                end_dt = datetime(
                    start_dt.year, start_dt.month, start_dt.day, end_hhmm[0], end_hhmm[1], tzinfo=IST
                )
                if end_dt <= start_dt:
                    missing.append("end_time_ist")
                    prompt = "End time must be after start time. Please clarify the end time."
                else:
                    end_iso = format_ist(end_dt)
        else:
            end_iso = format_ist(start_dt + timedelta(minutes=60))
            defaulted_duration = True

    start_iso = format_ist(start_dt) if start_dt is not None else None
    payload: dict[str, Any] = {
        "title": title,
        "start_at_ist": start_iso,
        "end_at_ist": end_iso,
        "defaulted_duration": defaulted_duration,
        "location": (proposal.location or "").strip()[:200],
        "notes": (proposal.body or "").strip()[:1000],
    }
    if missing:
        if proposal.date_ist and re.fullmatch(r"\d{4}-\d{2}-\d{2}", proposal.date_ist.strip()):
            payload["date_ist"] = proposal.date_ist.strip()
        if proposal.time_ist and _parse_hhmm(proposal.time_ist) is not None and proposal.time_confidence == "exact":
            payload["time_ist"] = proposal.time_ist.strip()
        if proposal.end_time_ist and _parse_hhmm(proposal.end_time_ist) is not None:
            payload["end_time_ist"] = proposal.end_time_ist.strip()
    return ValidatedProposal(
        operation=operation,  # type: ignore[arg-type]
        target_task_id=target_task_id,
        action_type="calendar_event",
        title=title,
        payload=payload,
        status="needs_input" if missing else "awaiting_approval",
        due_at_ist=start_iso,
        missing_fields=missing,
        clarification_prompt=prompt,
    )


def validate_whatsapp_draft(
    proposal: Proposal,
    *,
    operation: str = "create",
    target_task_id: str | None = None,
) -> ValidatedProposal:
    recipient_name = (proposal.recipient_name or "").strip()[:80] or None
    message = (proposal.message or "").strip()[:1000]
    missing: list[str] = []
    prompts: list[str] = []

    norm_phone: str | None = None
    if proposal.recipient_phone and proposal.recipient_phone.strip():
        norm_phone = normalize_phone(proposal.recipient_phone)
        if norm_phone is None:
            missing.append("recipient_phone")
            prompts.append("Please check the phone number (include country code or 10-digit Indian mobile).")

    if not message:
        missing.append("message")
        prompts.append("What message should I put in the WhatsApp draft?")

    default_title = f"WhatsApp draft to {recipient_name}" if recipient_name else "WhatsApp draft"
    title = proposal.title.strip()[:120] or default_title
    payload: dict[str, Any] = {
        "recipient_name": recipient_name,
        "recipient_phone": norm_phone,
        "message": message,
    }
    return ValidatedProposal(
        operation=operation,  # type: ignore[arg-type]
        target_task_id=target_task_id,
        action_type="whatsapp_draft",
        title=title,
        payload=payload,
        status="needs_input" if missing else "awaiting_approval",
        missing_fields=missing,
        clarification_prompt=" ".join(prompts) if prompts else None,
    )


def validate_email_draft(
    proposal: Proposal,
    *,
    operation: str = "create",
    target_task_id: str | None = None,
) -> ValidatedProposal:
    recipient_name = (proposal.recipient_name or "").strip()[:80] or None
    raw_email = (proposal.to_email or "").strip()
    to_email: str | None = None
    subject = (proposal.subject or "").strip()[:200]
    body = (proposal.body or proposal.message or "").strip()[:2000]
    missing: list[str] = []
    prompts: list[str] = []

    if raw_email:
        if _EMAIL_RE.match(raw_email):
            to_email = raw_email
        else:
            missing.append("to_email")
            prompts.append("Please check the recipient email address.")
    if not subject:
        missing.append("subject")
        prompts.append("What should the email subject be?")
    if not body:
        missing.append("body")
        prompts.append("What should the email body say?")

    default_title = f"Email draft to {recipient_name or to_email}" if (recipient_name or to_email) else "Email draft"
    title = proposal.title.strip()[:120] or default_title
    payload: dict[str, Any] = {
        "to_email": to_email,
        "recipient_name": recipient_name,
        "subject": subject,
        "body": body,
    }
    return ValidatedProposal(
        operation=operation,  # type: ignore[arg-type]
        target_task_id=target_task_id,
        action_type="email_draft",
        title=title,
        payload=payload,
        status="needs_input" if missing else "awaiting_approval",
        missing_fields=missing,
        clarification_prompt=" ".join(prompts) if prompts else None,
    )


def validate_proposal(
    proposal: Proposal,
    *,
    transcript: str,
    now_ist_dt: datetime,
    existing_task: dict[str, Any] | None = None,
) -> ValidatedProposal:
    op = proposal.operation
    target_id = proposal.target_task_id
    if proposal.action_type == "note":
        return validate_note(proposal, operation=op, target_task_id=target_id)
    if proposal.action_type == "reminder":
        return validate_reminder(
            proposal, transcript=transcript, now_ist_dt=now_ist_dt,
            operation=op, target_task_id=target_id, existing_task=existing_task,
        )
    if proposal.action_type == "calendar_event":
        return validate_calendar_event(
            proposal, transcript=transcript, now_ist_dt=now_ist_dt,
            operation=op, target_task_id=target_id, existing_task=existing_task,
        )
    if proposal.action_type == "whatsapp_draft":
        return validate_whatsapp_draft(proposal, operation=op, target_task_id=target_id)
    if proposal.action_type == "email_draft":
        return validate_email_draft(proposal, operation=op, target_task_id=target_id)
    raise ValueError(f"Unsupported action_type: {proposal.action_type}")


def validate_planner_output(
    plan: PlannerOutput,
    *,
    transcript: str,
    now_ist_dt: datetime,
    open_tasks: list[dict[str, Any]] | None = None,
    notes_only_slice: bool = False,
) -> tuple[list[ValidatedProposal], list[dict[str, str]]]:
    """Validate PlannerOutput into safe task operations + refusals list."""
    refusals: list[dict[str, str]] = [
        {"reason": r.reason.strip(), "snippet": r.snippet.strip()} for r in plan.refusals
    ]
    if plan.intent in {"chitchat", "refused"}:
        return [], refusals

    open_by_id = {
        str(t["id"]): t for t in (open_tasks or []) if t.get("status") in _OPEN_TASK_STATUSES
    }

    validated: list[ValidatedProposal] = []
    for prop in plan.proposals:
        if notes_only_slice and not (prop.action_type == "note" and prop.operation == "create"):
            refusals.append(
                RefusalItem(
                    reason=f"Action '{prop.action_type}' is not enabled in thin slice.",
                    snippet=prop.title[:120],
                ).model_dump()
            )
            continue

        if prop.operation in {"update", "cancel"}:
            target_id = (prop.target_task_id or "").strip()
            existing = open_by_id.get(target_id)
            if existing is None:
                refusals.append(
                    RefusalItem(
                        reason="Could not match that correction to an open pending task.",
                        snippet=prop.title[:120],
                    ).model_dump()
                )
                continue
            if prop.operation == "cancel":
                validated.append(
                    ValidatedProposal(
                        operation="cancel",
                        target_task_id=target_id,
                        action_type=existing["action_type"],
                        title=str(existing.get("title") or prop.title)[:120],
                        payload=dict(existing.get("payload") or {}),
                        status="cancelled",
                    )
                )
                continue
            validated.append(
                validate_proposal(prop, transcript=transcript, now_ist_dt=now_ist_dt, existing_task=existing)
            )
            continue

        if prop.action_type == "email_draft" and _EMAIL_SEND_ONLY_RE.search(transcript) and not _EMAIL_DRAFT_CUE_RE.search(transcript):
            refusals.append(
                RefusalItem(
                    reason="Kaam cannot send emails directly; ask explicitly for an email draft instead.",
                    snippet=prop.title[:120],
                ).model_dump()
            )
            continue

        validated.append(validate_proposal(prop, transcript=transcript, now_ist_dt=now_ist_dt))

    return validated, refusals
