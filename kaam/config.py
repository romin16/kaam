"""Environment-driven settings for Kaam. Never exposes secret values in repr or health checks."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")


def _parse_origins(raw: str) -> tuple[str, ...]:
    origins = [item.strip().rstrip("/") for item in raw.split(",") if item.strip()]
    return tuple(item for item in origins if item != "*") or (
        "http://127.0.0.1:8000",
        "http://localhost:8000",
    )


@dataclass(frozen=True)
class Settings:
    sarvam_api_key: str = field(default="", repr=False)
    host: str = "127.0.0.1"
    port: int = 8000
    allowed_origins: tuple[str, ...] = ("http://127.0.0.1:8000", "http://localhost:8000")
    demo_passcode: str = field(default="", repr=False)
    daily_cap: int = 200
    db_path: Path = ROOT / "data" / "kaam.db"
    artifacts_dir: Path = ROOT / "data" / "artifacts"
    stt_model: str = "saaras:v4"
    llm_model: str = "sarvam-105b"
    llm_max_tokens: int = 2048
    llm_reasoning_effort: str | None = None
    llm_response_format: str = "json_object"
    tts_model: str = "bulbul:v3"
    tts_speaker: str = "shubh"
    tts_codec: str = "wav"
    tts_legacy_payload: bool = False
    max_audio_seconds: float = 30.0
    max_audio_bytes: int = 10 * 1024 * 1024
    ffmpeg_path: str = "ffmpeg"

    @property
    def sarvam_key_configured(self) -> bool:
        return bool(self.sarvam_api_key) and not self.sarvam_api_key.startswith("your_")

    @property
    def passcode_required(self) -> bool:
        return bool(self.demo_passcode)


def load_settings() -> Settings:
    load_dotenv(ROOT / ".env", override=False)
    raw_effort = os.getenv("KAAM_LLM_REASONING_EFFORT", "none").strip().lower()
    effort = None if raw_effort in {"", "none", "null", "off"} else raw_effort
    resp_fmt = os.getenv("KAAM_LLM_RESPONSE_FORMAT", "json_object").strip().lower()
    if resp_fmt not in {"json_object", "json_schema"}:
        resp_fmt = "json_object"
    db_raw = Path(os.getenv("KAAM_DB_PATH", "data/kaam.db"))
    art_raw = Path(os.getenv("KAAM_ARTIFACTS_DIR", "data/artifacts"))
    return Settings(
        sarvam_api_key=os.getenv("SARVAM_API_KEY", "").strip(),
        host=os.getenv("KAAM_HOST", "127.0.0.1").strip() or "127.0.0.1",
        port=int(os.getenv("KAAM_PORT", "8000")),
        allowed_origins=_parse_origins(
            os.getenv("KAAM_ALLOWED_ORIGINS", "http://127.0.0.1:8000,http://localhost:8000")
        ),
        # Public submission runs without a passcode gate so judges open the app directly;
        # per-session HttpOnly cookies and KAAM_DAILY_CAP remain active.
        demo_passcode="",
        daily_cap=max(1, int(os.getenv("KAAM_DAILY_CAP", "200"))),
        db_path=db_raw if db_raw.is_absolute() else ROOT / db_raw,
        artifacts_dir=art_raw if art_raw.is_absolute() else ROOT / art_raw,
        stt_model=os.getenv("KAAM_STT_MODEL", "saaras:v4").strip() or "saaras:v4",
        llm_model=os.getenv("KAAM_LLM_MODEL", "sarvam-105b").strip() or "sarvam-105b",
        llm_max_tokens=max(256, int(os.getenv("KAAM_LLM_MAX_TOKENS", "2048"))),
        llm_reasoning_effort=effort,
        llm_response_format=resp_fmt,
        tts_model=os.getenv("KAAM_TTS_MODEL", "bulbul:v3").strip() or "bulbul:v3",
        tts_speaker=os.getenv("KAAM_TTS_SPEAKER", "shubh").strip().lower() or "shubh",
        tts_codec=os.getenv("KAAM_TTS_CODEC", "wav").strip().lower() or "wav",
        tts_legacy_payload=os.getenv("KAAM_TTS_LEGACY_PAYLOAD", "").strip() in {"1", "true", "yes"},
        max_audio_seconds=min(30.0, max(1.0, float(os.getenv("KAAM_MAX_AUDIO_SECONDS", "30")))),
        max_audio_bytes=max(1024, int(os.getenv("KAAM_MAX_AUDIO_BYTES", str(10 * 1024 * 1024)))),
        ffmpeg_path=os.getenv("KAAM_FFMPEG_PATH", "ffmpeg").strip() or "ffmpeg",
    )
