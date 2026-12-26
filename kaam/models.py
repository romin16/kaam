"""Typed domain models, PlannerOutput contract, and strict JSON schema."""
from __future__ import annotations

import hashlib
import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ActionType = Literal["reminder", "calendar_event", "whatsapp_draft", "email_draft", "note"]
TaskStatus = Literal[
    "draft",
    "needs_input",
    "awaiting_approval",
    "running",
    "done",
    "failed",
    "cancelled",
]
DetectedLanguage = Literal["en-IN", "hi-IN", "mr-IN", "mixed"]
ReplyLanguage = Literal["en-IN", "hi-IN", "mr-IN"]
PlannerIntent = Literal["actionable", "correction", "chitchat", "refused", "partial"]
ProposalOp = Literal["create", "update", "cancel"]
TimeConfidence = Literal["exact", "ambiguous", "missing", "not_needed"]

ALLOWED_ACTIONS: frozenset[str] = frozenset(
    {"reminder", "calendar_event", "whatsapp_draft", "email_draft", "note"}
)


def canonical_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def payload_hash(payload: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def resolve_reply_language(detected: str | None) -> ReplyLanguage:
    if detected in {"mr-IN", "mr"}:
        return "mr-IN"
    if detected in {"hi-IN", "hi", "mixed"}:
        return "hi-IN"
    return "en-IN"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RefusalItem(StrictModel):
    reason: str = Field(max_length=300)
    snippet: str = Field(max_length=300)


class Proposal(StrictModel):
    operation: ProposalOp
    target_task_id: str | None = None
    action_type: ActionType
    title: str = Field(max_length=120)
    time_phrase: str | None = None
    date_ist: str | None = None
    time_ist: str | None = None
    end_time_ist: str | None = None
    time_confidence: TimeConfidence = "missing"
    ambiguity_reason: str | None = None
    location: str | None = None
    recipient_name: str | None = None
    recipient_phone: str | None = None
    to_email: str | None = None
    subject: str | None = None
    message: str | None = None
    body: str | None = None
    checklist: list[str] = Field(default_factory=list)
    alarm_minutes_before: int | None = None


class PlannerOutput(StrictModel):
    intent: PlannerIntent
    detected_language: DetectedLanguage
    proposals: list[Proposal] = Field(default_factory=list, max_length=8)
    refusals: list[RefusalItem] = Field(default_factory=list, max_length=8)
    user_message: str = Field(default="", max_length=600)


PLANNER_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["intent", "detected_language", "proposals", "refusals", "user_message"],
    "properties": {
        "intent": {"type": "string", "enum": ["actionable", "correction", "chitchat", "refused", "partial"]},
        "detected_language": {"type": "string", "enum": ["en-IN", "hi-IN", "mr-IN", "mixed"]},
        "proposals": {
            "type": "array",
            "maxItems": 8,
            "items": {
                "type": "object",
                "additionalProperties": False,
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
                    "to_email",
                    "subject",
                    "message",
                    "body",
                    "checklist",
                    "alarm_minutes_before",
                ],
                "properties": {
                    "operation": {"type": "string", "enum": ["create", "update", "cancel"]},
                    "target_task_id": {"type": ["string", "null"]},
                    "action_type": {
                        "type": "string",
                        "enum": ["reminder", "calendar_event", "whatsapp_draft", "email_draft", "note"],
                    },
                    "title": {"type": "string"},
                    "time_phrase": {"type": ["string", "null"]},
                    "date_ist": {"type": ["string", "null"]},
                    "time_ist": {"type": ["string", "null"]},
                    "end_time_ist": {"type": ["string", "null"]},
                    "time_confidence": {"type": "string", "enum": ["exact", "ambiguous", "missing", "not_needed"]},
                    "ambiguity_reason": {"type": ["string", "null"]},
                    "location": {"type": ["string", "null"]},
                    "recipient_name": {"type": ["string", "null"]},
                    "recipient_phone": {"type": ["string", "null"]},
                    "to_email": {"type": ["string", "null"]},
                    "subject": {"type": ["string", "null"]},
                    "message": {"type": ["string", "null"]},
                    "body": {"type": ["string", "null"]},
                    "checklist": {"type": "array", "items": {"type": "string"}},
                    "alarm_minutes_before": {"type": ["integer", "null"]},
                },
            },
        },
        "refusals": {
            "type": "array",
            "maxItems": 8,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["reason", "snippet"],
                "properties": {
                    "reason": {"type": "string"},
                    "snippet": {"type": "string"},
                },
            },
        },
        "user_message": {"type": "string"},
    },
}


class ValidatedProposal(BaseModel):
    operation: ProposalOp
    target_task_id: str | None = None
    action_type: ActionType
    title: str
    payload: dict[str, Any]
    status: Literal["needs_input", "awaiting_approval", "cancelled"]
    due_at_ist: str | None = None
    missing_fields: list[str] = Field(default_factory=list)
    clarification_prompt: str | None = None


class VerificationResult(BaseModel):
    ok: bool
    reason: str = ""
    evidence: dict[str, Any] = Field(default_factory=dict)
