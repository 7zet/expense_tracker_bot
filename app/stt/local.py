"""Local Whisper inference with faster-whisper (CTranslate2, int8, CPU).

`faster_whisper` is imported lazily: it is installed only in the worker-stt image, and the bot,
the API and unit tests never need it. The model is loaded once and kept in memory; inference
runs in a worker thread so the arq event loop stays responsive.
"""

from __future__ import annotations

import asyncio
import threading
import time
from pathlib import Path
from typing import Any

from app.stt.base import Segment, SttError, Transcript, join_segments
from app.stt.models import Backend, DecodeOptions


class LocalWhisperProvider:
    def __init__(
        self,
        name: str,
        model_dir: Path,
        *,
        decode: DecodeOptions | None = None,
        compute_type: str = "int8",
        cpu_threads: int = 0,
        num_workers: int = 1,
    ) -> None:
        self._name = name
        self.model_dir = model_dir
        self.decode = decode or DecodeOptions()
        self.compute_type = compute_type
        self.cpu_threads = cpu_threads
        self.num_workers = num_workers  # parallel transcriptions the model accepts
        self._model: Any = None
        self._lock = threading.Lock()

    @property
    def name(self) -> str:
        return self._name

    @property
    def backend(self) -> str:
        return Backend.CTRANSLATE2.value

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def load(self) -> None:
        with self._lock:
            if self._model is not None:
                return
            from faster_whisper import WhisperModel

            self._model = WhisperModel(
                str(self.model_dir),
                device="cpu",
                compute_type=self.compute_type,
                cpu_threads=self.cpu_threads,
                num_workers=self.num_workers,
                local_files_only=True,
            )

    def _run(self, audio: Path, language: str) -> tuple[list[Segment], float]:
        self.load()
        d = self.decode
        segments, info = self._model.transcribe(
            str(audio),
            language=language,
            task="transcribe",
            beam_size=d.beam_size,
            best_of=1,
            temperature=d.temperature,
            repetition_penalty=d.repetition_penalty,
            no_repeat_ngram_size=d.no_repeat_ngram_size,
            condition_on_previous_text=False,
            without_timestamps=True,
            vad_filter=False,
        )
        # `segments` is a generator: iterating it runs the decoder.
        result = [
            Segment(
                text=s.text,
                avg_logprob=float(s.avg_logprob),
                no_speech_prob=float(s.no_speech_prob),
                tokens=len(s.tokens),
            )
            for s in segments
        ]
        return result, float(info.duration)

    async def transcribe(self, audio: Path, *, language: str) -> Transcript:
        started = time.monotonic()
        try:
            segments, duration = await asyncio.to_thread(self._run, audio, language)
        except Exception as exc:  # any inference/load failure is an STT error for the caller
            raise SttError(f"{self.name}: {type(exc).__name__}: {exc}") from exc
        text, avg_logprob, no_speech = join_segments(segments)
        return Transcript(
            text=text,
            model=self.name,
            language=language,
            avg_logprob=avg_logprob,
            no_speech_prob=no_speech,
            duration_sec=duration,
            latency_ms=round((time.monotonic() - started) * 1000),
            tried=(self.name,),
        )
