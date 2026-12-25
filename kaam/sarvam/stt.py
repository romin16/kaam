"""Saaras STT client (REST limit: 30 seconds)."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import httpx

logger = logging.getLogger("kaam.stt")
STT_URL = "https://api.sarvam.ai/speech-to-text"


class STTError(RuntimeError):
    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class STTResult:
    transcript: str
    language_code: str
    language_probability: float | None
    latency_ms: int


class SaarasClient:
    def __init__(
        self,
        *,
        api_key: str,
        model: str = "saaras:v4",
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self._client = http_client or httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0))
        self._owns_client = http_client is None

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def transcribe(
        self,
        *,
        audio_bytes: bytes,
        filename: str,
        content_type: str,
    ) -> STTResult:
        if not self.api_key or self.api_key.startswith("your_"):
            raise STTError("SARVAM_API_KEY is not configured.", status_code=503)
        base_content_type = (content_type or "audio/webm").split(";", 1)[0].strip().lower() or "audio/webm"
        headers = {"api-subscription-key": self.api_key}
        last_exc: Exception | None = None
        for attempt in range(2):
            t0 = time.perf_counter()
            try:
                resp = await self._client.post(
                    STT_URL,
                    headers=headers,
                    files={"file": (filename or "note.webm", audio_bytes, base_content_type)},
                    data={"model": self.model, "mode": "codemix", "language_code": "unknown"},
                )
                ms = round((time.perf_counter() - t0) * 1000)
                if resp.status_code >= 500 and attempt == 0:
                    logger.warning("stt_retry status=%s latency_ms=%s", resp.status_code, ms)
                    continue
                if resp.is_error:
                    logger.warning(
                        "stt_failed status=%s content_type=%s latency_ms=%s body=%s",
                        resp.status_code,
                        base_content_type,
                        ms,
                        resp.text[:240],
                    )
                    raise STTError("Transcription service returned an error.", status_code=502)
                data = resp.json()
                transcript = str(data.get("transcript", "")).strip()
                lang = str(data.get("language_code") or "unknown")
                prob_raw = data.get("language_probability")
                prob = float(prob_raw) if isinstance(prob_raw, (int, float)) else None
                logger.info("stt_ok model=%s lang=%s latency_ms=%s", self.model, lang, ms)
                return STTResult(transcript=transcript, language_code=lang, language_probability=prob, latency_ms=ms)
            except (httpx.TimeoutException, httpx.ConnectError) as exc:
                last_exc = exc
                if attempt == 0:
                    continue
        raise STTError(f"Transcription service is unreachable: {type(last_exc).__name__}", status_code=502)
