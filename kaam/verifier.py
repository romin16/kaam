"""Independent read-back verifier. Only verifier approval transitions running -> done."""
from __future__ import annotations

from typing import Any

from kaam.models import VerificationResult
from kaam.store import KaamStore


def verify_task(store: KaamStore, task: dict[str, Any], *, artifact_ref: str) -> VerificationResult:
    if task["action_type"] != "note":
        return VerificationResult(ok=False, reason=f"No verifier for action '{task['action_type']}'")
    row = store.get_note_by_task(task["id"])
    if row is None:
        return VerificationResult(ok=False, reason="Note row missing after insert")
    payload = task["payload"]
    expected_title = str(payload["title"])
    expected_body = str(payload.get("body", ""))
    expected_checklist = [str(x) for x in payload.get("checklist", [])]
    if row["id"] != artifact_ref:
        return VerificationResult(ok=False, reason="Note ID mismatch")
    if row["title"] != expected_title or row["body"] != expected_body or row["checklist"] != expected_checklist:
        return VerificationResult(ok=False, reason="Saved note content does not match approved payload")
    return VerificationResult(
        ok=True,
        evidence={"artifact_kind": "note_row", "note_id": row["id"], "title": row["title"]},
    )
