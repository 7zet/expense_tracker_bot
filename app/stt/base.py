"""Speech-to-text building blocks: the provider protocol, results and errors (CLAUDE.md §4).

Every provider takes a 16 kHz mono WAV file (see `app.stt.audio`) and returns a `Transcript`
with the quality signals Whisper gives us (`avg_logprob`, `no_speech_prob`), which the cascade
uses to decide whether to ask the second, heavier model.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, runtime_checkable


class SttError(Exception):
    """A provider could not transcribe (model failure, API error, timeout...)."""


@dataclass(frozen=True, slots=True)
class Segment:
    """One decoded Whisper segment (provider-neutral)."""

    text: str
    avg_logprob: float | None = None
    no_speech_prob: float | None = None
    tokens: int = 0


@dataclass(frozen=True, slots=True)
class Transcript:
    text: str
    model: str  # the model whose text was kept
    language: str
    avg_logprob: float | None = None
    no_speech_prob: float | None = None
    duration_sec: float = 0.0
    latency_ms: int = 0  # wall time of the whole call (both models for an escalated cascade)
    escalated: bool = False  # cascade: the secondary model was asked too
    tried: tuple[str, ...] = field(default_factory=tuple)  # every model asked, in order

    @property
    def is_empty(self) -> bool:
        return not self.text.strip()


@runtime_checkable
class SpeechProvider(Protocol):
    @property
    def name(self) -> str: ...

    async def transcribe(self, audio: Path, *, language: str) -> Transcript: ...


@runtime_checkable
class LocalModel(SpeechProvider, Protocol):
    """A model that lives in this process: loaded once and kept in memory."""

    @property
    def backend(self) -> str: ...

    @property
    def loaded(self) -> bool: ...

    def load(self) -> None:
        """Blocking load (run it in a thread). Idempotent."""


def join_segments(segments: Iterable[Segment]) -> tuple[str, float | None, float | None]:
    """(text, token-weighted avg_logprob, lowest no_speech_prob) over the segments.

    The lowest no-speech probability is used: one segment with clear speech means the audio
    has speech, even if a trailing silence segment is unsure. No segments → ("", None, 1.0).
    """
    items = [s for s in segments if s.text.strip()]
    if not items:
        return "", None, 1.0
    text = " ".join(" ".join(s.text.split()) for s in items)
    weighted = [(s.avg_logprob, max(s.tokens, 1)) for s in items if s.avg_logprob is not None]
    avg = sum(lp * w for lp, w in weighted) / sum(w for _lp, w in weighted) if weighted else None
    no_speech = [s.no_speech_prob for s in items if s.no_speech_prob is not None]
    return text, avg, (min(no_speech) if no_speech else None)
