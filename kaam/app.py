"""FastAPI shell for Kaam (thin end-to-end voice-to-note slice)."""
from __future__ import annotations

import asyncio
import hmac
import logging
import shutil
import sqlite3
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, File, Header, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from kaam.config import ROOT, Settings, load_settings
from kaam.executor import execute_task
from kaam.models import resolve_reply_language
from kaam.replies import cancelled_reply, failed_reply, turn_reply, verified_done_reply
from kaam.sarvam.planner import PlannerError, SarvamPlannerClient
from kaam.sarvam.stt import STTError, SaarasClient
from kaam.sarvam.tts import BulbulClient, TTSError
from kaam.store import (
    ConflictError,
    DailyCapExceededError,
    InvalidTransitionError,
    KaamStore,
    NotFoundError,
)
from kaam.time_ist import now_ist, now_ist_iso
from kaam.validator import validate_planner_output
from kaam.verifier import verify_task
from kaam.voice_utils import is_known_hallucination, load_stt_settings, measure_audio

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("kaam.app")

SESSION_COOKIE = "kaam_session"
AUTH_COOKIE = "kaam_auth"
STATIC_DIR = ROOT / "static"
NOTES_ONLY_SLICE = True


def _err(code: str, message: str, status_code: int) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message, "details": {}}}, status_code=status_code)


class LoginRequest(BaseModel):
    passcode: str = Field(min_length=1, max_length=200)


class TextTurnRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class ApproveRequest(BaseModel):
    expected_version: int = Field(ge=1)
    payload_hash: str = Field(min_length=64, max_length=64)


class CancelRequest(BaseModel):
    expected_version: int = Field(ge=1)


class TTSRequest(BaseModel):
    reply_id: str = Field(min_length=1, max_length=80)


def create_app(
    *,
    settings: Settings | None = None,
    stt_client: SaarasClient | None = None,
    planner_client: SarvamPlannerClient | None = None,
    tts_client: BulbulClient | None = None,
) -> FastAPI:
    cfg = settings or load_settings()
    stt_settings = load_stt_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        store = KaamStore(cfg.db_path)
        stt = stt_client or SaarasClient(api_key=cfg.sarvam_api_key, model=cfg.stt_model)
        planner = planner_client or SarvamPlannerClient(
            api_key=cfg.sarvam_api_key,
            model=cfg.llm_model,
            max_tokens=cfg.llm_max_tokens,
            reasoning_effort=cfg.llm_reasoning_effort,
            response_format_mode=cfg.llm_response_format,
        )
        tts = tts_client or BulbulClient(
            api_key=cfg.sarvam_api_key,
            model=cfg.tts_model,
            speaker=cfg.tts_speaker,
            codec=cfg.tts_codec,
            legacy_payload=cfg.tts_legacy_payload,
        )
        app.state.settings = cfg
        app.state.store = store
        app.state.stt = stt
        app.state.planner = planner
        app.state.tts = tts
        app.state.stt_settings = stt_settings
        try:
            yield
        finally:
            if stt_client is None:
                await stt.close()
            if planner_client is None:
                await planner.close()
            if tts_client is None:
                await tts.close()

    app = FastAPI(title="Kaam", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(cfg.allowed_origins),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH"],
        allow_headers=["Content-Type", "Idempotency-Key"],
    )

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    def _auth_token() -> str:
        return hmac.new(cfg.demo_passcode.encode("utf-8"), b"kaam-auth-v1", "sha256").hexdigest()

    def _require_session(request: Request, response: Response) -> str:
        if cfg.passcode_required:
            cookie = request.cookies.get(AUTH_COOKIE, "")
            if not cookie or not hmac.compare_digest(cookie, _auth_token()):
                raise PermissionError("Passcode required")
        session_id = request.cookies.get(SESSION_COOKIE, "").strip()
        if not session_id:
            session_id = str(uuid.uuid4())
            response.set_cookie(
                SESSION_COOKIE,
                session_id,
                httponly=True,
                samesite="lax",
                secure=request.url.scheme == "https",
                max_age=7 * 86400,
            )
        return session_id

    def get_session(request: Request, response: Response) -> str:
        return _require_session(request, response)

    @app.exception_handler(PermissionError)
    async def _perm_error(_: Request, exc: PermissionError) -> JSONResponse:
        return _err("auth_required", str(exc), 401)

    @app.exception_handler(NotFoundError)
    async def _not_found(_: Request, exc: NotFoundError) -> JSONResponse:
        return _err("not_found", str(exc), 404)

    @app.exception_handler(ConflictError)
    async def _conflict(_: Request, exc: ConflictError) -> JSONResponse:
        return _err("conflict", str(exc), 409)

    @app.exception_handler(InvalidTransitionError)
    async def _invalid_transition(_: Request, exc: InvalidTransitionError) -> JSONResponse:
        return _err("invalid_transition", str(exc), 409)

    @app.exception_handler(DailyCapExceededError)
    async def _cap_error(_: Request, exc: DailyCapExceededError) -> JSONResponse:
        return _err("daily_cap_exceeded", str(exc), 429)

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/health")
    async def health(request: Request) -> dict[str, Any]:
        store: KaamStore = request.app.state.store
        return {
            "status": "ok",
            "db_ok": store.check_health(),
            "sarvam_key_configured": cfg.sarvam_key_configured,
            "ffmpeg_available": shutil.which(cfg.ffmpeg_path) is not None,
            "stt_model": cfg.stt_model,
            "llm_model": cfg.llm_model,
            "tts_model": cfg.tts_model,
            "time_ist": now_ist_iso(),
            "passcode_required": cfg.passcode_required,
            "notes_only_slice": NOTES_ONLY_SLICE,
        }

    @app.post("/api/auth/login")
    async def login(payload: LoginRequest, request: Request, response: Response) -> JSONResponse:
        if cfg.passcode_required and not hmac.compare_digest(payload.passcode, cfg.demo_passcode):
            return _err("invalid_passcode", "Wrong passcode.", 401)
        session_id = request.cookies.get(SESSION_COOKIE, "").strip() or str(uuid.uuid4())
        res = JSONResponse({"ok": True, "session_id": session_id})
        secure = request.url.scheme == "https"
        if cfg.passcode_required:
            res.set_cookie(AUTH_COOKIE, _auth_token(), httponly=True, samesite="lax", secure=secure, max_age=7 * 86400)
        res.set_cookie(SESSION_COOKIE, session_id, httponly=True, samesite="lax", secure=secure, max_age=7 * 86400)
        return res

    async def _run_plan_turn(
        *,
        app_state: Any,
        session_id: str,
        source: str,
        transcript: str,
        idempotency_key: str | None,
        audio_duration_s: float | None = None,
        detected_lang: str | None = None,
        lang_probability: float | None = None,
        stt_ms: int = 0,
        turn_started: float,
    ) -> dict[str, Any]:
        store: KaamStore = app_state.store
        planner: SarvamPlannerClient = app_state.planner
        current_dt = now_ist()
        current_iso = current_dt.isoformat()

        t_plan = time.perf_counter()
        plan_res = await planner.plan(
            transcript=transcript,
            now_ist=current_iso,
            open_tasks=[],
            notes_only_slice=NOTES_ONLY_SLICE,
        )
        plan_ms = round((time.perf_counter() - t_plan) * 1000)

        t_val = time.perf_counter()
        validated, refusals = validate_planner_output(
            plan_res.plan,
            transcript=transcript,
            now_ist_dt=current_dt,
            notes_only_slice=NOTES_ONLY_SLICE,
        )
        val_ms = round((time.perf_counter() - t_val) * 1000)

        effective_lang = resolve_reply_language(
            detected_lang if detected_lang and detected_lang != "unknown" else plan_res.plan.detected_language
        )

        if validated and refusals:
            outcome = "partial_refusal"
        elif validated:
            outcome = "tasks_proposed"
        elif refusals:
            outcome = "refused"
        else:
            outcome = "no_task"

        latency_ms = {
            "stt_ms": stt_ms,
            "plan_ms": plan_ms,
            "validate_ms": val_ms,
            "total_ms": round((time.perf_counter() - turn_started) * 1000),
        }

        placeholder_reply = turn_reply(
            effective_lang,
            tasks=[{"status": v.status} for v in validated],
            refusals=refusals,
            chitchat_message=plan_res.plan.user_message if outcome == "no_task" else "",
        )
        reply = store.create_reply(session_id, placeholder_reply, effective_lang)

        try:
            turn_id = store.create_turn(
                session_id=session_id,
                source=source,
                transcript=transcript,
                now_ist=current_iso,
                outcome=outcome,
                reply_id=reply["id"],
                reply_text=reply["text"],
                idempotency_key=idempotency_key,
                audio_duration_s=audio_duration_s,
                detected_lang=detected_lang or plan_res.plan.detected_language,
                lang_probability=lang_probability,
                planner_model=cfg.llm_model,
                planner_raw_json=plan_res.raw_json,
                refusals=refusals,
                latency_ms=latency_ms,
            )
        except sqlite3.IntegrityError:
            if idempotency_key:
                cached = store.get_turn_by_idempotency(session_id, idempotency_key)
                if cached is not None:
                    return cached
            raise

        created_tasks: list[dict[str, Any]] = []
        for item in validated:
            created_tasks.append(
                store.create_and_validate_task(
                    session_id=session_id,
                    turn_id=turn_id,
                    action_type=item.action_type,
                    title=item.title,
                    payload=item.payload,
                    target_status=item.status,
                    due_at_ist=item.due_at_ist,
                    missing_fields=item.missing_fields,
                    clarification_prompt=item.clarification_prompt,
                )
            )
        logger.info("turn_done source=%s outcome=%s tasks=%s refusals=%s latency=%s", source, outcome, len(created_tasks), len(refusals), latency_ms)
        return {
            "turn_id": turn_id,
            "source": source,
            "transcript": transcript,
            "detected_lang": effective_lang,
            "outcome": outcome,
            "reply_id": reply["id"],
            "reply_text": reply["text"],
            "refusals": refusals,
            "latency_ms": latency_ms,
            "tasks": created_tasks,
        }

    @app.post("/api/turns/text")
    async def turn_text(
        payload: TextTurnRequest,
        request: Request,
        session_id: str = Depends(get_session),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ):
        store: KaamStore = request.app.state.store
        if idempotency_key:
            cached = store.get_turn_by_idempotency(session_id, idempotency_key)
            if cached is not None:
                return cached
        store.consume_daily_quota(cfg.daily_cap)
        t0 = time.perf_counter()
        try:
            return await _run_plan_turn(
                app_state=request.app.state,
                session_id=session_id,
                source="text",
                transcript=payload.text.strip(),
                idempotency_key=idempotency_key,
                turn_started=t0,
            )
        except PlannerError as exc:
            return _err("planner_error", str(exc), exc.status_code)

    @app.post("/api/turns/voice")
    async def turn_voice(
        request: Request,
        audio: UploadFile = File(...),
        session_id: str = Depends(get_session),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ):
        store: KaamStore = request.app.state.store
        if idempotency_key:
            cached = store.get_turn_by_idempotency(session_id, idempotency_key)
            if cached is not None:
                return cached

        t0 = time.perf_counter()
        content = await audio.read()
        if not content:
            return _err("empty_audio", "Audio recording is empty.", 400)
        if len(content) > cfg.max_audio_bytes:
            return _err("audio_too_large", "Audio file exceeds the 10 MB limit.", 413)

        content_type = audio.content_type or "audio/webm"
        metrics = await asyncio.to_thread(measure_audio, content, content_type, cfg.ffmpeg_path)
        if metrics is not None and metrics.duration_seconds > cfg.max_audio_seconds:
            return _err(
                "audio_too_long",
                f"Voice note is too long ({metrics.duration_seconds:.1f}s). Max is {int(cfg.max_audio_seconds)}s.",
                422,
            )

        store.consume_daily_quota(cfg.daily_cap)
        stt: SaarasClient = request.app.state.stt
        try:
            stt_res = await stt.transcribe(
                audio_bytes=content,
                filename=audio.filename or "note.webm",
                content_type=content_type,
            )
        except STTError as exc:
            return _err("stt_error", str(exc), exc.status_code)

        if not stt_res.transcript or is_known_hallucination(stt_res.transcript, metrics, request.app.state.stt_settings):
            reply_text = "Didn't catch any speech. Hold the mic and try again."
            reply = store.create_reply(session_id, reply_text, "en-IN")
            latency = {"stt_ms": stt_res.latency_ms, "plan_ms": 0, "validate_ms": 0, "total_ms": round((time.perf_counter() - t0) * 1000)}
            turn_id = store.create_turn(
                session_id=session_id,
                source="voice",
                transcript="",
                now_ist=now_ist_iso(),
                outcome="stt_filtered",
                reply_id=reply["id"],
                reply_text=reply["text"],
                idempotency_key=idempotency_key,
                audio_duration_s=metrics.duration_seconds if metrics else None,
                detected_lang=stt_res.language_code,
                lang_probability=stt_res.language_probability,
                latency_ms=latency,
            )
            return {
                "turn_id": turn_id,
                "source": "voice",
                "transcript": "",
                "detected_lang": "en-IN",
                "outcome": "stt_filtered",
                "reply_id": reply["id"],
                "reply_text": reply["text"],
                "refusals": [],
                "latency_ms": latency,
                "tasks": [],
            }

        try:
            return await _run_plan_turn(
                app_state=request.app.state,
                session_id=session_id,
                source="voice",
                transcript=stt_res.transcript,
                idempotency_key=idempotency_key,
                audio_duration_s=metrics.duration_seconds if metrics else None,
                detected_lang=stt_res.language_code,
                lang_probability=stt_res.language_probability,
                stt_ms=stt_res.latency_ms,
                turn_started=t0,
            )
        except PlannerError as exc:
            return _err("planner_error", str(exc), exc.status_code)

    @app.get("/api/tasks")
    async def list_tasks(
        request: Request,
        status: str | None = None,
        session_id: str = Depends(get_session),
    ) -> dict[str, Any]:
        store: KaamStore = request.app.state.store
        return {"tasks": store.list_tasks(session_id, status), "now_ist": now_ist_iso()}

    @app.get("/api/tasks/{task_id}")
    async def get_task(
        task_id: str,
        request: Request,
        session_id: str = Depends(get_session),
    ) -> dict[str, Any]:
        store: KaamStore = request.app.state.store
        task = store.get_task(session_id, task_id)
        events = store.list_task_events(session_id, task_id)
        return {"task": task, "events": events}

    @app.post("/api/tasks/{task_id}/approve")
    async def approve_task(
        task_id: str,
        payload: ApproveRequest,
        request: Request,
        session_id: str = Depends(get_session),
    ) -> dict[str, Any]:
        store: KaamStore = request.app.state.store
        t0 = time.perf_counter()
        task, already_done = store.begin_execution(
            session_id=session_id,
            task_id=task_id,
            expected_version=payload.expected_version,
            expected_hash=payload.payload_hash,
        )
        lang = resolve_reply_language(store.get_turn_lang(session_id, task["turn_id"]))
        if already_done:
            reply_text = verified_done_reply(lang, task)
            reply = store.create_reply(session_id, reply_text, lang)
            return {"task": task, "reply_id": reply["id"], "reply_text": reply["text"], "idempotent_replay": True}

        try:
            exec_res = execute_task(store, task)
            check = verify_task(store, task, artifact_ref=exec_res.artifact_ref)
            if check.ok:
                done_task = store.complete_verified(
                    session_id=session_id,
                    task_id=task_id,
                    artifact_kind=exec_res.artifact_kind,
                    artifact_ref=exec_res.artifact_ref,
                    evidence=check.evidence,
                )
                reply_text = verified_done_reply(lang, done_task)
                reply = store.create_reply(session_id, reply_text, lang)
                logger.info("approve_verified task_id=%s latency_ms=%s", task_id, round((time.perf_counter() - t0) * 1000))
                return {"task": done_task, "reply_id": reply["id"], "reply_text": reply["text"]}
            failed = store.mark_failed(
                session_id=session_id,
                task_id=task_id,
                error_code="verification_failed",
                error_detail=check.reason,
            )
        except Exception as exc:
            logger.exception("approve_exec_failed task_id=%s", task_id)
            failed = store.mark_failed(
                session_id=session_id,
                task_id=task_id,
                error_code="execution_error",
                error_detail=type(exc).__name__,
            )
        reply = store.create_reply(session_id, failed_reply(lang), lang)
        return {"task": failed, "reply_id": reply["id"], "reply_text": reply["text"]}

    @app.post("/api/tasks/{task_id}/cancel")
    async def cancel_task(
        task_id: str,
        payload: CancelRequest,
        request: Request,
        session_id: str = Depends(get_session),
    ) -> dict[str, Any]:
        store: KaamStore = request.app.state.store
        task = store.cancel_task(session_id=session_id, task_id=task_id, expected_version=payload.expected_version)
        lang = resolve_reply_language(store.get_turn_lang(session_id, task["turn_id"]))
        reply = store.create_reply(session_id, cancelled_reply(lang, task["title"]), lang)
        return {"task": task, "reply_id": reply["id"], "reply_text": reply["text"]}

    @app.get("/api/notes")
    async def list_notes(request: Request, session_id: str = Depends(get_session)) -> dict[str, Any]:
        store: KaamStore = request.app.state.store
        return {"notes": store.list_notes(session_id)}

    @app.post("/api/tts")
    async def synthesize_reply(
        payload: TTSRequest,
        request: Request,
        session_id: str = Depends(get_session),
    ):
        store: KaamStore = request.app.state.store
        reply_row = store.get_reply(session_id, payload.reply_id)
        store.consume_daily_quota(cfg.daily_cap)
        tts: BulbulClient = request.app.state.tts
        try:
            result = await tts.synthesize(text=reply_row["text"], language_code=reply_row["language_code"])
        except TTSError as exc:
            return _err("tts_error", str(exc), exc.status_code)
        return Response(
            content=result.audio_bytes,
            media_type=result.media_type,
            headers={"Cache-Control": "no-cache", "X-TTS-Latency-Ms": str(result.latency_ms)},
        )

    return app


app = create_app()
