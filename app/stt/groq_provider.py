"""Groq Whisper (`whisper-large-v3`) via the official `groq` SDK — English voice (CLAUDE.md §4.1).

Timeouts and retries are the SDK's own (`timeout`, `max_retries`: exponential backoff on
connection errors, 408/409/429 and 5xx). `verbose_json` gives per-segment `avg_logprob` and
`no_speech_prob`, so Groq results carry the same quality signals as the local models.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import groq

from app.stt.audio import wav_duration
from app.stt.base import Segment, SttError, Transcript, join_segments


def _segments(payload: Mapping[str, Any]) -> list[Segment]:
    result = []
    for raw in payload.get("segments") or []:
        if not isinstance(raw, Mapping):
            continue
        tokens = raw.get("tokens")
        result.append(
            Segment(
                text=str(raw.get("text") or ""),
                avg_logprob=_float(raw.get("avg_logprob")),
                no_speech_prob=_float(raw.get("no_speech_prob")),
                tokens=len(tokens) if isinstance(tokens, list) else 0,
            )
        )
    return result


def _float(value: object) -> float | None:
    return float(value) if isinstance(value, int | float) else None


class GroqWhisperProvider:
    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        timeout_sec: float = 30.0,
        max_retries: int = 2,
        client: Any = None,
    ) -> None:
        self.model = model
        self.client: Any = client or groq.AsyncGroq(
            api_key=api_key, timeout=timeout_sec, max_retries=max_retries
        )

    @property
    def name(self) -> str:
        return f"groq:{self.model}"

    async def transcribe(self, audio: Path, *, language: str) -> Transcript:
        started = time.monotonic()
        data = await asyncio.to_thread(audio.read_bytes)
        try:
            response = await self.client.audio.transcriptions.create(
                file=(audio.name, data),
                model=self.model,
                language=language,
                response_format="verbose_json",
                temperature=0.0,
            )
        except groq.APIError as exc:
            raise SttError(f"{self.name}: {type(exc).__name__}: {exc}") from exc
        payload: dict[str, Any] = dict(getattr(response, "model_extra", None) or {})
        segments = _segments(payload)
        if segments:
            text, avg_logprob, no_speech = join_segments(segments)
        else:  # plain `json` answer: text only
            text, avg_logprob, no_speech = " ".join(str(response.text).split()), None, None
        duration = _float(payload.get("duration"))
        return Transcript(
            text=text,
            model=self.name,
            language=language,
            avg_logprob=avg_logprob,
            no_speech_prob=no_speech,
            duration_sec=duration if duration is not None else wav_duration(audio),
            latency_ms=round((time.monotonic() - started) * 1000),
            tried=(self.name,),
        )
