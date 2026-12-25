"""Deterministic executor. Never marks a task done — verifier owns that transition."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from kaam.store import KaamStore


@dataclass(frozen=True)
class ExecutionResult:
    artifact_kind: str
    artifact_ref: str


def execute_task(store: KaamStore, task: dict[str, Any]) -> ExecutionResult:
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
    raise NotImplementedError(f"Action '{action_type}' executor is scheduled for the 28 Dec slice.")
