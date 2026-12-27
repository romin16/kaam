"""Offline validator & live sarvam-105b eval runner for evals/cases.jsonl."""
from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from kaam.config import load_settings
from kaam.models import ValidatedProposal
from kaam.sarvam.planner import PlannerError, SarvamPlannerClient
from kaam.validator import validate_planner_output

CASES_PATH = Path(__file__).parent / "cases.jsonl"


def load_cases(path: Path = CASES_PATH) -> list[dict[str, Any]]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    ids = [r["id"] for r in rows]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate eval case IDs found")
    return rows


def check_case(
    case: dict[str, Any],
    *,
    actual_intent: str,
    actual_tasks: list[ValidatedProposal],
    actual_refusals: list[dict[str, str]],
) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    exp_intent = case["expected_intent"]
    if actual_intent != exp_intent:
        reasons.append(f"intent {actual_intent!r} != {exp_intent!r}")

    min_ref = int(case.get("expected_refusals_min", 0))
    if len(actual_refusals) < min_ref:
        reasons.append(f"refusals {len(actual_refusals)} < {min_ref}")

    exp_tasks = case.get("expected_tasks", [])
    if len(actual_tasks) != len(exp_tasks):
        reasons.append(f"task_count {len(actual_tasks)} != {len(exp_tasks)}")
        return False, reasons

    used: set[int] = set()
    for exp in exp_tasks:
        match_idx = None
        for idx, act in enumerate(actual_tasks):
            if idx in used:
                continue
            if act.action_type == exp["action_type"] and act.operation == exp["operation"]:
                match_idx = idx
                break
        if match_idx is None:
            reasons.append(f"missing {exp['operation']}:{exp['action_type']}")
            continue
        used.add(match_idx)
        act = actual_tasks[match_idx]

        if act.status != exp["expected_status"]:
            reasons.append(f"{act.action_type} status {act.status!r} != {exp['expected_status']!r}")
        if "target_task_id" in exp and act.target_task_id != exp["target_task_id"]:
            reasons.append(f"{act.action_type} target {act.target_task_id!r} != {exp['target_task_id']!r}")
        if "due_at_ist" in exp and act.due_at_ist != exp["due_at_ist"]:
            reasons.append(f"{act.action_type} due_at_ist {act.due_at_ist!r} != {exp['due_at_ist']!r}")
        if "start_at_ist" in exp and act.payload.get("start_at_ist") != exp["start_at_ist"]:
            reasons.append(f"{act.action_type} start {act.payload.get('start_at_ist')!r} != {exp['start_at_ist']!r}")
        if "end_at_ist" in exp and act.payload.get("end_at_ist") != exp["end_at_ist"]:
            reasons.append(f"{act.action_type} end {act.payload.get('end_at_ist')!r} != {exp['end_at_ist']!r}")
        if "date_ist" in exp and exp["date_ist"] and act.due_at_ist and not act.due_at_ist.startswith(exp["date_ist"]):
            reasons.append(f"{act.action_type} date mismatch {act.due_at_ist!r}")
        if "recipient_phone" in exp and act.payload.get("recipient_phone") != exp["recipient_phone"]:
            reasons.append(f"phone {act.payload.get('recipient_phone')!r} != {exp['recipient_phone']!r}")
        if "recipient_name" in exp and exp["recipient_name"]:
            got_name = (act.payload.get("recipient_name") or "").casefold()
            if exp["recipient_name"].casefold() not in got_name:
                reasons.append(f"recipient_name {got_name!r} missing {exp['recipient_name']!r}")
        if "message_contains" in exp and exp["message_contains"].casefold() not in (act.payload.get("message") or "").casefold():
            reasons.append(f"message missing {exp['message_contains']!r}")
        if "to_email" in exp and act.payload.get("to_email") != exp["to_email"]:
            reasons.append(f"to_email {act.payload.get('to_email')!r} != {exp['to_email']!r}")
        if "subject_contains" in exp and exp["subject_contains"].casefold() not in (act.payload.get("subject") or "").casefold():
            reasons.append(f"subject missing {exp['subject_contains']!r}")
        if "body_contains" in exp and exp["body_contains"].casefold() not in (act.payload.get("body") or "").casefold():
            reasons.append(f"body missing {exp['body_contains']!r}")
        if "location" in exp and exp["location"].casefold() not in (act.payload.get("location") or "").casefold():
            reasons.append(f"location missing {exp['location']!r}")
        if "checklist_min_items" in exp and len(act.payload.get("checklist") or []) < exp["checklist_min_items"]:
            reasons.append(f"checklist len {len(act.payload.get('checklist') or [])} < {exp['checklist_min_items']}")
        if exp.get("missing_fields") == [] and act.missing_fields:
            reasons.append(f"unexpected missing_fields {act.missing_fields}")
        for mf in exp.get("missing_fields", []):
            if mf not in act.missing_fields:
                reasons.append(f"missing_fields {act.missing_fields} lacks {mf!r}")

    return len(reasons) == 0, reasons


async def run_live(cases: list[dict[str, Any]], *, verbose: bool = False, delay_s: float = 2.5) -> int:
    cfg = load_settings()
    planner = SarvamPlannerClient(
        api_key=cfg.sarvam_api_key,
        model=cfg.llm_model,
        max_tokens=cfg.llm_max_tokens,
        reasoning_effort=cfg.llm_reasoning_effort,
        response_format_mode=cfg.llm_response_format,
    )
    latencies: list[int] = []
    passed = 0
    failures: list[tuple[str, str, list[str]]] = []
    try:
        for idx, case in enumerate(cases):
            if idx > 0 and delay_s > 0:
                await asyncio.sleep(delay_s)
            t0 = time.perf_counter()
            res = None
            last_exc: PlannerError | None = None
            for retry in range(3):
                try:
                    res = await planner.plan(
                        transcript=case["transcript"],
                        now_ist=case["now_ist"],
                        open_tasks=case.get("open_tasks", []),
                        notes_only_slice=False,
                    )
                    last_exc = None
                    break
                except PlannerError as exc:
                    last_exc = exc
                    if "returned an error" in str(exc) and retry < 2:
                        await asyncio.sleep(8 * (retry + 1))
                        continue
                    break
            try:
                if res is None:
                    raise last_exc or PlannerError("Planner failed")
                ms = round((time.perf_counter() - t0) * 1000)
                latencies.append(ms)
                now_dt = datetime.fromisoformat(case["now_ist"])
                tasks, refusals = validate_planner_output(
                    res.plan,
                    transcript=case["transcript"],
                    now_ist_dt=now_dt,
                    open_tasks=case.get("open_tasks", []),
                    notes_only_slice=False,
                )
                ok, reasons = check_case(
                    case,
                    actual_intent=res.plan.intent,
                    actual_tasks=tasks,
                    actual_refusals=refusals,
                )
            except PlannerError as exc:
                ms = round((time.perf_counter() - t0) * 1000)
                latencies.append(ms)
                ok, reasons = False, [f"planner_error: {exc}"]

            status = "PASS" if ok else "FAIL"
            if ok:
                passed += 1
            else:
                failures.append((case["id"], case["category"], reasons))
            print(f"{status}\t{case['id']}\t{case['category']}\t{ms}ms\t{'; '.join(reasons)}", flush=True)
            if verbose and not ok and res is not None:
                print(f"  RAW: {res.raw_json[:600]}", flush=True)
    finally:
        await planner.close()

    total = len(cases)
    pct = (passed / total * 100) if total else 0.0
    p50 = round(statistics.median(latencies)) if latencies else 0
    p95 = round(sorted(latencies)[min(len(latencies) - 1, int(len(latencies) * 0.95))]) if latencies else 0
    print(f"\nSUMMARY: {passed}/{total} ({pct:.1f}%) | p50={p50}ms | p95={p95}ms")
    if failures:
        print(f"FAILED ({len(failures)}):")
        for cid, cat, rs in failures:
            print(f"  - {cid} ({cat}): {'; '.join(rs)}")
    return 0 if passed == total else 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true", help="Call sarvam-105b on selected cases")
    parser.add_argument("--ids", default="", help="Comma-separated case IDs (e.g. eval-01,eval-31)")
    parser.add_argument("--verbose", action="store_true", help="Print raw model JSON for failed cases")
    parser.add_argument("--delay", type=float, default=2.5, help="Seconds to wait between live calls")
    args = parser.parse_args()
    cases = load_cases()
    if args.ids.strip():
        wanted = {x.strip() for x in args.ids.split(",") if x.strip()}
        cases = [c for c in cases if c["id"] in wanted]
    if not args.live:
        print(f"Offline schema check OK: {len(cases)} cases loaded from {CASES_PATH.name}")
        return 0
    return asyncio.run(run_live(cases, verbose=args.verbose, delay_s=args.delay))


if __name__ == "__main__":
    raise SystemExit(main())
