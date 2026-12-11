"""Uzbek cascade (CLAUDE.md §4.2): fast primary model, heavy secondary only when unsure.

    audio → primary (rubaistt)
          → confident (avg_logprob ≥ threshold, no_speech_prob ≤ max, text not empty) → done
          → else → secondary (BuzzASR) → keep the better of the two

"Better" = non-empty text first, then the higher `avg_logprob`. A failing secondary never loses
the primary's answer; a failing primary goes straight to the secondary.
"""

from __future__ import annotations

import dataclasses
import time
from pathlib import Path

from app.logging import get_logger
from app.stt.base import SpeechProvider, SttError, Transcript

log = get_logger(__name__)


def is_confident(result: Transcript, *, threshold: float, max_no_speech: float) -> bool:
    if result.is_empty:
        return False
    if result.no_speech_prob is not None and result.no_speech_prob > max_no_speech:
        return False
    # No log-probability (e.g. a provider that doesn't expose it) → nothing to judge by.
    return result.avg_logprob is None or result.avg_logprob >= threshold


def better(first: Transcript, second: Transcript) -> Transcript:
    """The result to keep; ties go to `first` (the faster model)."""
    if first.is_empty != second.is_empty:
        return second if first.is_empty else first
    a = first.avg_logprob if first.avg_logprob is not None else float("-inf")
    b = second.avg_logprob if second.avg_logprob is not None else float("-inf")
    return second if b > a else first


class CascadeProvider:
    def __init__(
        self,
        primary: SpeechProvider,
        secondary: SpeechProvider | None,
        *,
        threshold: float,
        max_no_speech: float,
    ) -> None:
        self.primary = primary
        self.secondary = secondary
        self.threshold = threshold
        self.max_no_speech = max_no_speech

    @property
    def name(self) -> str:
        if self.secondary is None:
            return self.primary.name
        return f"cascade({self.primary.name}→{self.secondary.name})"

    async def transcribe(self, audio: Path, *, language: str) -> Transcript:
        started = time.monotonic()
        try:
            first = await self.primary.transcribe(audio, language=language)
        except SttError as exc:
            if self.secondary is None:
                raise
            log.warning("stt.primary_failed", model=self.primary.name, error=str(exc)[:300])
            second = await self.secondary.transcribe(audio, language=language)
            return self._finish(second, started, tried=(self.primary.name, second.model))

        if self.secondary is None or is_confident(
            first, threshold=self.threshold, max_no_speech=self.max_no_speech
        ):
            return self._finish(first, started, tried=(first.model,), escalated=False)

        try:
            second = await self.secondary.transcribe(audio, language=language)
        except SttError as exc:
            log.warning("stt.secondary_failed", model=self.secondary.name, error=str(exc)[:300])
            return self._finish(first, started, tried=(first.model, self.secondary.name))
        chosen = better(first, second)
        log.info(
            "stt.cascade",
            primary_logprob=first.avg_logprob,
            primary_no_speech=first.no_speech_prob,
            secondary_logprob=second.avg_logprob,
            kept=chosen.model,
        )
        return self._finish(chosen, started, tried=(first.model, second.model))

    @staticmethod
    def _finish(
        result: Transcript, started: float, *, tried: tuple[str, ...], escalated: bool = True
    ) -> Transcript:
        return dataclasses.replace(
            result,
            latency_ms=round((time.monotonic() - started) * 1000),
            escalated=escalated,
            tried=tried,
        )
