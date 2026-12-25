"""Bulbul v3 TTS client. Synthesizes server-generated replies only (masked for PII)."""
from __future__ import annotations

import base64
import logging
import time
from dataclasses import dataclass
from typing import Any

import httpx

from kaam.voice_utils import mask_for_tts

logger = logging.getLogger("kaam.tts")
TTS_URL = "https://api.sarvam.ai/text-to-speech"
MAX_TTS_CHARS = 2500


class TTSError(RuntimeError):
    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class TTSResult:
    audio_bytes: bytes
    media_type: str
    latency_ms: int


class BulbulClient:
    def __init__(
        self,
        *,
        api_key: str,
        model: str = "bulbul:v3",
        speaker: str = "shubh",
        codec: str = "wav",
        legacy_payload: bool = False,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.speaker = speaker.lower()
        self.codec = codec.lower()
        self.legacy_payload = legacy_payload
        self._client = http_client or httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0))
        self._owns_client = http_client is None

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    def _payload(self, safe_text: str, language_code: str) -> dict[str, Any]:
        if self.legacy_payload:
            return {
                "inputs": [safe_text],
                "target_language_code": language_code,
                "model": self.model,
                "speaker": self.speaker,
            }
        return {
            "text": safe_text,
            "language_code": language_code,
            "model": self.model,
            "speaker": self.speaker,
            "output_audio_codec": self.codec,
        }

    async def synthesize(self, *, text: str, language_code: str) -> TTSResult:
        if not self.api_key or self.api_key.startswith("your_"):
            raise TTSError("SARVAM_API_KEY is not configured.", status_code=503)
        safe_text = mask_for_tts(text.strip())[:MAX_TTS_CHARS]
        if not safe_text:
            raise TTSError("Reply text is empty.", status_code=400)
        lang = language_code if language_code in {"en-IN", "hi-IN", "mr-IN"} else "en-IN"
        headers = {"api-subscription-key": self.api_key, "Accept": "application/json"}
        t0 = time.perf_counter()
        try:
            resp = await self._client.post(TTS_URL, headers=headers, json=self._payload(safe_text, lang))
        except (httpx.TimeoutException, httpx.ConnectError) as exc:
            raise TTSError(f"Voice service is unreachable: {type(exc).__name__}", status_code=502) from exc
        ms = round((time.perf_counter() - t0) * 1000)
        if resp.is_error:
            logger.warning("tts_failed status=%s lang=%s latency_ms=%s", resp.status_code, lang, ms)
            raise TTSError("Voice synthesis failed.", status_code=502)
        try:
            audio_b64 = resp.json()["audios"][0]
            audio_bytes = base64.b64decode(audio_b64)
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise TTSError("Voice service returned invalid audio.", status_code=502) from exc
        media_type = "audio/mpeg" if self.codec == "mp3" else "audio/wav"
        logger.info("tts_ok model=%s speaker=%s lang=%s bytes=%s latency_ms=%s", self.model, self.speaker, lang, len(audio_bytes), ms)
        return TTSResult(audio_bytes=audio_bytes, media_type=media_type, latency_ms=ms)
