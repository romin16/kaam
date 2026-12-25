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
    print("\n--- LLM (sarvam-105b strict json_schema) ---")
    for effort in ("low", None):
        body: dict = {
            "model": "sarvam-105b",
            "max_tokens": 1024,
            "messages": [
                {"role": "system", "content": "You are Kaam Planner. Propose structured tasks only. Never execute or claim completion."},
                {"role": "user", "content": "now_ist=2026-12-25T10:30:00+05:30\nTranscript: Note down buy milk and eggs."},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "kaam_plan", "strict": True, "schema": PLANNER_SCHEMA},
            },
        }
        if effort is not None:
            body["reasoning_effort"] = effort
        else:
            body["reasoning_effort"] = None
            body["temperature"] = 0
        t0 = time.perf_counter()
        resp = client.post(f"{BASE}/v2/chat/completions", headers=headers, json=body)
        ms = round((time.perf_counter() - t0) * 1000)
        if resp.is_success:
            content = resp.json()["choices"][0]["message"]["content"]
            parsed = json.loads(content)
            print(
                f"LLM (effort={effort!r}): OK latency_ms={ms} "
                f"intent={parsed.get('intent')} proposals={len(parsed.get('proposals', []))} "
                f"refusals={len(parsed.get('refusals', []))}"
            )
            return
        print(f"LLM (effort={effort!r}): FAIL status={resp.status_code} body={resp.text[:300]}")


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
