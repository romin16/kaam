"""Offline unit and end-to-end tests for the thin voice-to-note slice."""
from __future__ import annotations

import base64
import io
import json
import sqlite3
import wave
from datetime import datetime
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from kaam.app import create_app
from kaam.config import Settings
from kaam.models import PlannerOutput, Proposal, payload_hash
from kaam.sarvam.planner import PlannerError, SarvamPlannerClient
from kaam.sarvam.stt import SaarasClient
from kaam.sarvam.tts import BulbulClient
from kaam.store import ConflictError, KaamStore, NotFoundError
from kaam.time_ist import IST, format_ist, parse_ist_iso, to_ics_utc
from kaam.validator import validate_planner_output


def _make_wav(seconds: float = 0.5, sample_rate: int = 16000, amplitude: int = 0) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        frame = amplitude.to_bytes(2, "little", signed=True)
        wav.writeframes(frame * int(seconds * sample_rate))
    return buf.getvalue()


def _valid_note_json(title: str = "Grocery list", body: str = "Buy milk and eggs") -> str:
    return json.dumps(
        {
            "intent": "actionable",
            "detected_language": "en-IN",
            "proposals": [
                {
                    "operation": "create",
                    "target_task_id": None,
                    "action_type": "note",
                    "title": title,
                    "time_phrase": None,
                    "date_ist": None,
                    "time_ist": None,
                    "end_time_ist": None,
                    "time_confidence": "not_needed",
                    "ambiguity_reason": None,
                    "location": None,
                    "recipient_name": None,
                    "recipient_phone": None,
                    "message": None,
                    "body": body,
                    "checklist": ["Milk", "Eggs"],
                    "alarm_minutes_before": None,
                }
            ],
            "refusals": [],
            "user_message": "",
        }
    )


def test_time_ist_rejects_naive_and_utc_z() -> None:
    with pytest.raises(ValueError):
        parse_ist_iso("2026-12-26T10:00:00")
    with pytest.raises(ValueError):
        parse_ist_iso("2026-12-26T10:00:00Z")
    dt = parse_ist_iso("2026-12-26T10:00:00+05:30")
    assert format_ist(dt) == "2026-12-26T10:00:00+05:30"
    assert to_ics_utc(dt) == "20261226T043000Z"


def test_store_append_only_triggers_and_session_scope(tmp_path: Path) -> None:
    store = KaamStore(tmp_path / "kaam.db")
    turn_id = store.create_turn(
        session_id="sess-a",
        source="text",
        transcript="Note milk",
        now_ist="2026-12-25T10:30:00+05:30",
        outcome="tasks_proposed",
        reply_id=None,
        reply_text="ok",
    )
    task = store.create_and_validate_task(
        session_id="sess-a",
        turn_id=turn_id,
        action_type="note",
        title="Milk",
        payload={"title": "Milk", "body": "Buy milk", "checklist": []},
        target_status="awaiting_approval",
    )
    # Cross-session read must fail.
    with pytest.raises(NotFoundError):
        store.get_task("sess-b", task["id"])

    # Direct UPDATE/DELETE on task_events must abort.
    conn = sqlite3.connect(tmp_path / "kaam.db")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        conn.execute("UPDATE task_events SET actor='user'")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        conn.execute("DELETE FROM task_events")
    # done without verified_at/artifact_ref must abort.
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE tasks SET status='done' WHERE id=?", (task["id"],))
    conn.close()


def test_validator_time_phrase_scoping_and_refusals() -> None:
    now = datetime(2026, 12, 25, 10, 30, tzinfo=IST)
    transcript = "Kal subah 9 baje team call reminder lagao aur kal 5 baje dentist reminder lagao."
    plan = PlannerOutput(
        intent="actionable",
        detected_language="mixed",
        proposals=[
            Proposal(
                operation="create",
                target_task_id=None,
                action_type="reminder",
                title="Team call",
                time_phrase="Kal subah 9 baje",
                date_ist="2026-12-26",
                time_ist="09:00",
                end_time_ist=None,
                time_confidence="exact",
                ambiguity_reason=None,
                location=None,
                recipient_name=None,
                recipient_phone=None,
                message=None,
                body=None,
                checklist=[],
                alarm_minutes_before=0,
            ),
            Proposal(
                operation="create",
                target_task_id=None,
                action_type="reminder",
                title="Dentist",
                time_phrase="kal 5 baje",
                date_ist="2026-12-26",
                time_ist="17:00",
                end_time_ist=None,
                time_confidence="exact",  # Model wrongly claimed exact!
                ambiguity_reason=None,
                location=None,
                recipient_name=None,
                recipient_phone=None,
                message=None,
                body=None,
                checklist=[],
                alarm_minutes_before=0,
            ),
        ],
        refusals=[{"reason": "No email", "snippet": "email boss"}],
        user_message="",
    )
    items, refusals = validate_planner_output(plan, transcript=transcript, now_ist_dt=now, notes_only_slice=False)
    assert len(refusals) == 1
    assert items[0].status == "awaiting_approval"
    assert items[1].status == "needs_input"
    assert "time_ist" in items[1].missing_fields


@pytest.mark.asyncio
async def test_planner_retries_once_and_sets_max_tokens() -> None:
    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content))
        if len(calls) == 1:
            return httpx.Response(200, json={"choices": [{"message": {"content": "{not json"}}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": _valid_note_json()}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        planner = SarvamPlannerClient(api_key="test-key", max_tokens=1536, http_client=client)
        res = await planner.plan(transcript="Note down milk and eggs", now_ist="2026-12-25T10:30:00+05:30")
    assert res.attempts == 2
    assert all(c["max_tokens"] == 1536 for c in calls)
    assert res.plan.proposals[0].action_type == "note"


@pytest.mark.asyncio
async def test_planner_fails_closed_after_two_invalid_outputs() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": "bad"}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        planner = SarvamPlannerClient(api_key="test-key", http_client=client)
        with pytest.raises(PlannerError):
            await planner.plan(transcript="Note milk", now_ist="2026-12-25T10:30:00+05:30")


@pytest.mark.asyncio
async def test_e2e_voice_to_note_approve_verify_and_tts(tmp_path: Path) -> None:
    fake_wav = _make_wav(seconds=0.3, amplitude=500)
    tts_requests: list[dict] = []

    def stt_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"transcript": "Note down grocery list milk and eggs", "language_code": "en-IN", "language_probability": 0.98},
        )

    def llm_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": _valid_note_json()}}]})

    def tts_handler(request: httpx.Request) -> httpx.Response:
        tts_requests.append(json.loads(request.content))
        return httpx.Response(200, json={"request_id": "req-1", "audios": [base64.b64encode(fake_wav).decode()]})

    cfg = Settings(
        sarvam_api_key="test-key",
        db_path=tmp_path / "kaam.db",
        artifacts_dir=tmp_path / "artifacts",
        daily_cap=20,
    )
    app = create_app(
        settings=cfg,
        stt_client=SaarasClient(api_key="test-key", http_client=httpx.AsyncClient(transport=httpx.MockTransport(stt_handler))),
        planner_client=SarvamPlannerClient(api_key="test-key", http_client=httpx.AsyncClient(transport=httpx.MockTransport(llm_handler))),
        tts_client=BulbulClient(api_key="test-key", http_client=httpx.AsyncClient(transport=httpx.MockTransport(tts_handler))),
    )

    with TestClient(app) as client:
        # 1. Over-length audio (>30s) rejected before calling Sarvam.
        long_wav = _make_wav(seconds=31.0, amplitude=0)
        too_long = client.post("/api/turns/voice", files={"audio": ("long.wav", long_wav, "audio/wav")})
        assert too_long.status_code == 422

        # 2. Valid voice turn creates note in awaiting_approval (NOT done yet).
        ok_wav = _make_wav(seconds=1.0, amplitude=1000)
        turn = client.post(
            "/api/turns/voice",
            files={"audio": ("note.wav", ok_wav, "audio/wav")},
            headers={"Idempotency-Key": "idem-1"},
        )
        assert turn.status_code == 200
        body = turn.json()
        assert body["outcome"] == "tasks_proposed"
        assert len(body["tasks"]) == 1
        task = body["tasks"][0]
        assert task["status"] == "awaiting_approval"
        assert client.get("/api/notes").json()["notes"] == []

        # 3. Duplicate Idempotency-Key returns same turn, no duplicate task.
        replay = client.post(
            "/api/turns/voice",
            files={"audio": ("note.wav", ok_wav, "audio/wav")},
            headers={"Idempotency-Key": "idem-1"},
        )
        assert replay.json()["turn_id"] == body["turn_id"]

        # 4. Stale payload hash rejected.
        bad_approve = client.post(
            f"/api/tasks/{task['id']}/approve",
            json={"expected_version": task["version"], "payload_hash": "0" * 64},
        )
        assert bad_approve.status_code == 409

        # 5. Approve -> execute -> verify -> done.
        approved = client.post(
            f"/api/tasks/{task['id']}/approve",
            json={"expected_version": task["version"], "payload_hash": task["payload_hash"]},
        )
        assert approved.status_code == 200
        done_body = approved.json()
        assert done_body["task"]["status"] == "done"
        assert done_body["task"]["verified_at"] is not None

        # 6. Event log contains all 4 state transitions in order.
        events = client.get(f"/api/tasks/{task['id']}").json()["events"]
        assert [e["event_type"] for e in events] == [
            "task_created",
            "validation_passed",
            "execution_started",
            "execution_verified",
        ]

        # 7. Notes list returns verified note.
        notes = client.get("/api/notes").json()["notes"]
        assert len(notes) == 1
        assert notes[0]["title"] == "Grocery list"

        # 8. TTS speaks server-generated reply_id ONLY and rejects arbitrary text.
        tts_ok = client.post("/api/tts", json={"reply_id": done_body["reply_id"]})
        assert tts_ok.status_code == 200
        assert tts_ok.headers["content-type"] == "audio/wav"
        assert tts_ok.content == fake_wav
        assert tts_requests[0]["model"] == "bulbul:v3"

        tts_missing = client.post("/api/tts", json={"reply_id": "nonexistent-reply"})
        assert tts_missing.status_code == 404

        # 9. Cross-session cannot access note or reply.
        client.cookies.set("kaam_session", "attacker-session")
        assert client.get(f"/api/tasks/{task['id']}").status_code == 404
        assert client.post("/api/tts", json={"reply_id": done_body["reply_id"]}).status_code == 404


@pytest.mark.asyncio
async def test_stt_strips_codec_param_from_content_type() -> None:
    seen_body: list[bytes] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_body.append(request.content)
        return httpx.Response(200, json={"transcript": "hello", "language_code": "en-IN", "language_probability": 0.99})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        stt = SaarasClient(api_key="test-key", http_client=client)
        res = await stt.transcribe(
            audio_bytes=b"fake-webm",
            filename="note.webm",
            content_type="audio/webm;codecs=opus",
        )
    assert res.transcript == "hello"
    assert b"Content-Type: audio/webm\r\n" in seen_body[0]
    assert b"codecs=opus" not in seen_body[0]


def test_passcode_daily_cap_and_payload_hash(tmp_path: Path) -> None:
    h1 = payload_hash({"a": 1, "b": 2})
    h2 = payload_hash({"b": 2, "a": 1})
    assert h1 == h2

    def llm_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": _valid_note_json()}}]})

    cfg = Settings(
        sarvam_api_key="test-key",
        demo_passcode="secret-demo",
        daily_cap=1,
        db_path=tmp_path / "cap.db",
        artifacts_dir=tmp_path / "artifacts",
    )
    app = create_app(
        settings=cfg,
        planner_client=SarvamPlannerClient(api_key="test-key", http_client=httpx.AsyncClient(transport=httpx.MockTransport(llm_handler))),
    )
    with TestClient(app) as client:
        assert client.get("/api/tasks").status_code == 401
        assert client.post("/api/auth/login", json={"passcode": "wrong"}).status_code == 401
        assert client.post("/api/auth/login", json={"passcode": "secret-demo"}).status_code == 200
        assert client.get("/api/tasks").status_code == 200
        assert client.post("/api/turns/text", json={"text": "Note milk"}).status_code == 200
        assert client.post("/api/turns/text", json={"text": "Note eggs"}).status_code == 429

    _ = ConflictError
