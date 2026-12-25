"""Deterministic pure Validator. Code decides — never trusts model confidence blindly."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from kaam.models import PlannerOutput, Proposal, RefusalItem, ValidatedProposal
from kaam.time_ist import IST

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_WS_RE = re.compile(r"\s+")
_BARE_HOUR_RE = re.compile(r"\b(1[0-2]|0?[1-9])(?::[0-5]\d)?\s*(baje|बजे|vajta|वाजता|o'?clock)\b", re.I)
_TIME_CUE_RE = re.compile(
    r"\b(am|pm|a\.m\.|p\.m\.|subah|morning|dopahar|afternoon|shaam|evening|raat|night|"
    r"sakali|dupari|sandhyakali|ratri|noon|midnight)\b|"
    r"(सुबह|दोपहर|शाम|रात|सकाळी|दुपारी|संध्याकाळी|रात्री)",
    re.I,
)
_H24_RE = re.compile(r"\b(1[3-9]|2[0-3]):[0-5]\d\b")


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


def validate_note(proposal: Proposal) -> ValidatedProposal:
    title = proposal.title.strip()[:120]
    body = (proposal.body or "").strip()
    checklist = [item.strip()[:200] for item in proposal.checklist if item.strip()][:30]
    missing: list[str] = []
    if not title:
        missing.append("title")
    if not body and not checklist:
        missing.append("body")
    if missing:
        return ValidatedProposal(
            operation="create",
            action_type="note",
            title=title or "Untitled note",
            payload={"title": title, "body": body, "checklist": checklist},
            status="needs_input",
            missing_fields=missing,
            clarification_prompt="What should I save in this note?",
        )
    return ValidatedProposal(
        operation="create",
        action_type="note",
        title=title,
        payload={"title": title, "body": body, "checklist": checklist},
        status="awaiting_approval",
    )


def validate_timed_preview(
    proposal: Proposal,
    *,
    transcript: str,
    now_ist_dt: datetime,
) -> ValidatedProposal:
    """Validate time_phrase scoping for reminder/calendar_event proposals.

    Full executor support for .ics lands in the 28 Dec slice; in the thin slice,
    these are validated cleanly and never falsely executed.
    """
    missing: list[str] = []
    prompt: str | None = None
    due_at_ist: str | None = None

    if proposal.time_phrase and not is_real_time_phrase(transcript, proposal.time_phrase):
        missing.append("time_ist")
        prompt = "Please confirm the exact date and time (IST)."
    elif proposal.time_confidence != "exact" or not proposal.date_ist or not proposal.time_ist:
        missing.append("time_ist" if not proposal.time_ist else "date_ist")
        prompt = proposal.ambiguity_reason or "Please specify an exact AM/PM time (IST)."
    elif proposal.time_phrase and has_bare_hour(proposal.time_phrase) and not has_time_cue_in_phrase(proposal.time_phrase):
        missing.append("time_ist")
        prompt = f"Did you mean AM or PM for '{proposal.time_phrase}'?"
    else:
        try:
            dt = datetime.fromisoformat(f"{proposal.date_ist}T{proposal.time_ist}:00").replace(tzinfo=IST)
            if dt <= now_ist_dt:
                missing.append("time_ist")
                prompt = "That time has already passed. Did you mean tomorrow?"
            else:
                due_at_ist = dt.isoformat()
        except ValueError:
            missing.append("time_ist")
            prompt = "Could not parse date/time. Please specify exact IST time."

    payload: dict[str, Any] = {
        "title": proposal.title.strip()[:120],
        "due_at_ist": due_at_ist,
        "time_phrase": proposal.time_phrase,
    }
    return ValidatedProposal(
        operation="create",
        action_type=proposal.action_type,
        title=proposal.title.strip()[:120] or "Untitled",
        payload=payload,
        status="needs_input" if missing else "awaiting_approval",
        due_at_ist=due_at_ist,
        missing_fields=missing,
        clarification_prompt=prompt,
    )


def validate_planner_output(
    plan: PlannerOutput,
    *,
    transcript: str,
    now_ist_dt: datetime,
    notes_only_slice: bool = False,
) -> tuple[list[ValidatedProposal], list[dict[str, str]]]:
    """Validate PlannerOutput into safe tasks + refusals list.

    When ``notes_only_slice=True`` (25 Dec thin slice), non-note proposals are
    explicitly placed into ``refusals`` rather than pretending they are executable.
    """
    refusals: list[dict[str, str]] = [
        {"reason": r.reason.strip(), "snippet": r.snippet.strip()} for r in plan.refusals
    ]
    if plan.intent in {"chitchat", "refused"}:
        return [], refusals

    validated: list[ValidatedProposal] = []
    for prop in plan.proposals:
        if prop.action_type == "note" and prop.operation == "create":
            validated.append(validate_note(prop))
        elif notes_only_slice:
            refusals.append(
                RefusalItem(
                    reason=f"Action '{prop.action_type}' is scheduled for the 28 Dec slice; thin slice supports notes only.",
                    snippet=prop.title[:120],
                ).model_dump()
            )
        elif prop.action_type in {"reminder", "calendar_event"} and prop.operation == "create":
            validated.append(validate_timed_preview(prop, transcript=transcript, now_ist_dt=now_ist_dt))
        else:
            refusals.append(
                RefusalItem(
                    reason=f"Unsupported operation '{prop.operation}' for '{prop.action_type}'.",
                    snippet=prop.title[:120],
                ).model_dump()
            )
    return validated, refusals
