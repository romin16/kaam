"""T1 live smoke probe for Sarvam STT, sarvam-105b strict JSON schema, and bulbul:v3 TTS.

Never prints the API key. Reads SARVAM_API_KEY from environment or .env.
"""
from __future__ import annotations

import base64
import io
import json
import os
import time
import wave
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

BASE = "https://api.sarvam.ai"

PLANNER_SCHEMA = {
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
                    "message",
                    "body",
                    "checklist",
                    "alarm_minutes_before",
                ],
                "properties": {
                    "operation": {"type": "string", "enum": ["create", "update", "cancel"]},
                    "target_task_id": {"type": ["string", "null"]},
                    "action_type": {"type": "string", "enum": ["reminder", "calendar_event", "whatsapp_draft", "note"]},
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


def make_silent_wav(seconds: float = 1.0, sample_rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(b"\x00\x00" * int(seconds * sample_rate))
    return buf.getvalue()


def test_tts(client: httpx.Client, headers: dict[str, str]) -> bytes | None:
    print("\n--- TTS (bulbul:v3) ---")
    payload_candidates = [
        ("text+language_code", {
            "text": "नमस्ते, आपका नोट सेव करने के लिए तैयार है।",
            "language_code": "hi-IN",
            "model": "bulbul:v3",
            "speaker": "shubh",
            "output_audio_codec": "wav",
        }),
        ("inputs+target_language_code", {
            "inputs": ["नमस्ते, आपका नोट सेव करने के लिए तैयार है।"],
            "target_language_code": "hi-IN",
            "model": "bulbul:v3",
            "speaker": "shubh",
        }),
    ]
    for label, body in payload_candidates:
        t0 = time.perf_counter()
        resp = client.post(f"{BASE}/text-to-speech", headers=headers, json=body)
        ms = round((time.perf_counter() - t0) * 1000)
        if resp.is_success:
            data = resp.json()
            audio = base64.b64decode(data["audios"][0])
            print(f"TTS ({label}): OK latency_ms={ms} audio_bytes={len(audio)}")
            return audio
        print(f"TTS ({label}): FAIL status={resp.status_code} body={resp.text[:250]}")
    return None


def test_stt(client: httpx.Client, headers: dict[str, str], audio_bytes: bytes) -> None:
    print("\n--- STT (saaras:v4) ---")
    t0 = time.perf_counter()
    resp = client.post(
        f"{BASE}/speech-to-text",
        headers=headers,
        files={"file": ("probe.wav", audio_bytes, "audio/wav")},
        data={"model": "saaras:v4", "mode": "codemix", "language_code": "unknown"},
    )
    ms = round((time.perf_counter() - t0) * 1000)
    if resp.is_success:
        data = resp.json()
        print(
            f"STT (saaras:v4): OK latency_ms={ms} "
            f"lang={data.get('language_code')} prob={data.get('language_probability')} "
            f"transcript={data.get('transcript')!r}"
        )
    else:
        print(f"STT (saaras:v4): FAIL status={resp.status_code} body={resp.text[:250]}")


def test_llm(client: httpx.Client, headers: dict[str, str]) -> None:
    print("\n--- LLM (sarvam-105b JSON modes) ---")
    schema_hint = json.dumps(PLANNER_SCHEMA, ensure_ascii=False)
    cases = [
        ("low+json_schema", "low", 2048, True),
        ("none+json_schema", None, 1024, True),
        ("none+json_object", None, 1024, False),
    ]
    for label, effort, max_tokens, strict_schema in cases:
        sys_msg = "You are Kaam Planner. Propose structured tasks only. Return compact single-line JSON. Never execute or claim completion."
        if not strict_schema:
            sys_msg += f"\nSchema:\n{schema_hint}"
        resp_fmt = (
            {
                "type": "json_schema",
                "json_schema": {"name": "kaam_plan", "strict": True, "schema": PLANNER_SCHEMA},
            }
            if strict_schema
            else {"type": "json_object"}
        )
        body: dict = {
            "model": "sarvam-105b",
            "max_tokens": max_tokens,
            "reasoning_effort": effort,
            "messages": [
                {"role": "system", "content": sys_msg},
                {"role": "user", "content": "now_ist=2026-12-25T10:30:00+05:30\nTranscript: Note down buy milk and eggs."},
            ],
            "response_format": resp_fmt,
        }
        if effort is None:
            body["temperature"] = 0
        t0 = time.perf_counter()
        resp = client.post(f"{BASE}/v2/chat/completions", headers=headers, json=body)
        ms = round((time.perf_counter() - t0) * 1000)
        if not resp.is_success:
            print(f"LLM ({label}): HTTP_FAIL status={resp.status_code} body={resp.text[:300]}")
            continue
        envelope = resp.json()
        choice = envelope["choices"][0]
        finish = choice.get("finish_reason")
        usage = envelope.get("usage", {})
        content = choice["message"].get("content") or ""
        try:
            parsed = json.loads(content)
            print(
                f"LLM ({label}): OK latency_ms={ms} finish={finish} usage={usage} "
                f"intent={parsed.get('intent')} proposals={len(parsed.get('proposals', []))} "
                f"refusals={len(parsed.get('refusals', []))} len={len(content)}"
            )
            print(f"  sample={json.dumps(parsed, ensure_ascii=False)[:320]}")
        except json.JSONDecodeError as exc:
            print(
                f"LLM ({label}): JSON_FAIL latency_ms={ms} finish={finish} usage={usage} "
                f"len={len(content)} err={exc}"
            )
            print(f"  head={content[:260]!r}")
            print(f"  tail={content[-220:]!r}")


def main() -> int:
    key = os.getenv("SARVAM_API_KEY", "").strip()
    if not key or key.startswith("your_"):
        print("SARVAM_API_KEY is missing or still a placeholder in .env / environment.")
        return 2
    headers = {"api-subscription-key": key}
    with httpx.Client(timeout=httpx.Timeout(45, connect=10)) as client:
        tts_audio = test_tts(client, headers)
        test_stt(client, headers, tts_audio or make_silent_wav())
        test_llm(client, headers)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
