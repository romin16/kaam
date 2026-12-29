"""TDD tests for M3 deploy readiness: passcode, full cross-session matrix, daily cap, HTTPS cookie, Dockerfile."""
from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from kaam.app import create_app
from kaam.config import ROOT, Settings
from kaam.sarvam.planner import SarvamPlannerClient
from kaam.time_ist import now_ist


def _reminder_planner() -> SarvamPlannerClient:
    tomorrow = (now_ist() + timedelta(days=1)).strftime("%Y-%m-%d")
    body = {
        "intent": "actionable",
        "detected_language": "en-IN",
        "proposals": [
            {
                "operation": "create",
                "action_type": "reminder",
                "title": "Pay rent",
                "time_phrase": "tomorrow 10 AM",
                "date_ist": tomorrow,
                "time_ist": "10:00",
                "time_confidence": "exact",
            }
        ],
        "refusals": [],
        "user_message": "",
    }
    return SarvamPlannerClient(
        api_key="test-key",
        http_client=httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda _: httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(body)}}]})
            )
        ),
    )


def test_full_cross_session_isolation_and_passcode_gate(tmp_path: Path) -> None:
    cfg = Settings(
        sarvam_api_key="test-key",
        demo_passcode="judge-pass-2026",
        daily_cap=10,
        allowed_origins=("https://kaam.example.com",),
        db_path=tmp_path / "kaam.db",
        artifacts_dir=tmp_path / "artifacts",
    )
    app = create_app(settings=cfg, planner_client=_reminder_planner())

    # Session A
    with TestClient(app, base_url="https://testserver") as client_a, TestClient(app) as client_b:
        # Unauthenticated requests blocked on every protected endpoint.
        for method, path in [
            ("GET", "/api/tasks"),
            ("GET", "/api/notes"),
            ("GET", "/api/turns"),
            ("POST", "/api/turns/text"),
        ]:
            resp = client_a.request(method, path, json={"text": "hi"} if method == "POST" else None)
            assert resp.status_code == 401, f"{method} {path} should require passcode"

        # Login with forwarded HTTPS marks cookie Secure.
        login_a = client_a.post(
            "/api/auth/login",
            json={"passcode": "judge-pass-2026"},
            headers={"X-Forwarded-Proto": "https"},
        )
        assert login_a.status_code == 200
        assert "secure" in login_a.headers["set-cookie"].lower()

        turn = client_a.post("/api/turns/text", json={"text": "Remind me tomorrow 10 AM pay rent"})
        assert turn.status_code == 200
        task = turn.json()["tasks"][0]
        reply_id = turn.json()["reply_id"]
        approved = client_a.post(
            f"/api/tasks/{task['id']}/approve",
            json={"expected_version": task["version"], "payload_hash": task["payload_hash"]},
        )
        assert approved.status_code == 200

        # Session B logs in with SAME shared passcode but gets its OWN session_id.
        assert client_b.post("/api/auth/login", json={"passcode": "judge-pass-2026"}).status_code == 200
        assert client_b.get("/api/tasks").json()["tasks"] == []
        assert client_b.get("/api/turns").json()["turns"] == []
        assert client_b.get(f"/api/tasks/{task['id']}").status_code == 404
        assert client_b.get(f"/api/tasks/{task['id']}/artifact").status_code == 404
        assert client_b.patch(f"/api/tasks/{task['id']}", json={"expected_version": 1, "patch": {"title": "hack"}}).status_code == 404
        assert client_b.post(f"/api/tasks/{task['id']}/cancel", json={"expected_version": 1}).status_code == 404
        assert client_b.post(
            f"/api/tasks/{task['id']}/retry",
            json={"expected_version": 1, "payload_hash": task["payload_hash"]},
        ).status_code == 404
        assert client_b.post("/api/tts", json={"reply_id": reply_id}).status_code == 404


def test_dockerfile_and_dockerignore_contract() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "ffmpeg" in dockerfile
    assert "USER kaam" in dockerfile
    assert "--host 0.0.0.0" in dockerfile
    assert "${PORT:-8000}" in dockerfile
    assert "--proxy-headers" in dockerfile

    dockerignore = (ROOT / ".dockerignore").read_text(encoding="utf-8")
    for entry in (".env", "reference/", "data/", ".git/"):
        assert entry in dockerignore


def test_load_settings_disables_passcode_for_open_submission(monkeypatch) -> None:
    from kaam.config import load_settings

    monkeypatch.setenv("KAAM_DEMO_PASSCODE", "old-render-passcode")
    cfg = load_settings()
    assert cfg.demo_passcode == ""
    assert cfg.passcode_required is False


def test_https_allowed_origin_passcode_and_daily_cap(tmp_path: Path) -> None:
    allowed = "https://kaam-demo.onrender.com"
    cfg = Settings(
        sarvam_api_key="test-key",
        demo_passcode="judge-pass-2026",
        daily_cap=1,
        allowed_origins=(allowed,),
        db_path=tmp_path / "kaam.db",
        artifacts_dir=tmp_path / "artifacts",
    )
    app = create_app(settings=cfg, planner_client=_reminder_planner())

    with TestClient(app, base_url="https://kaam-demo.onrender.com") as client:
        # Allowed HTTPS origin gets CORS credentials header; disallowed origin does not.
        ok_pre = client.options(
            "/api/auth/login",
            headers={"Origin": allowed, "Access-Control-Request-Method": "POST"},
        )
        assert ok_pre.headers.get("access-control-allow-origin") == allowed
        assert ok_pre.headers.get("access-control-allow-credentials") == "true"

        bad_pre = client.options(
            "/api/auth/login",
            headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
        )
        assert bad_pre.headers.get("access-control-allow-origin") is None

        # Passcode login behind HTTPS proxy sets Secure + HttpOnly + SameSite=lax.
        login = client.post(
            "/api/auth/login",
            json={"passcode": "judge-pass-2026"},
            headers={"Origin": allowed, "X-Forwarded-Proto": "https"},
        )
        assert login.status_code == 200
        cookie_hdr = login.headers["set-cookie"].lower()
        assert "secure" in cookie_hdr
        assert "httponly" in cookie_hdr
        assert "samesite=lax" in cookie_hdr

        # First billable request allowed; second hits daily cap (429).
        assert client.post("/api/turns/text", json={"text": "Remind me tomorrow 10 AM pay rent"}, headers={"Origin": allowed}).status_code == 200
        assert client.post("/api/turns/text", json={"text": "Remind me tomorrow 11 AM call"}, headers={"Origin": allowed}).status_code == 429
