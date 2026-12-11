"""Fallback provider: the original transformers checkpoint (used only if the CTranslate2
conversion of a model failed, see `scripts/convert_stt_models.py`).

Slower and heavier than faster-whisper (fp32 on CPU), so it is a safety net, not the default.
`transformers`, `torch` and `numpy` are imported lazily — they are not part of the default
worker-stt image (they come with the `stt-convert` dependency group).
"""

from __future__ import annotations

import asyncio
import threading
import time
import wave
from pathlib import Path
from typing import Any, Final

from app.stt.audio import SAMPLE_RATE
from app.stt.base import Segment, SttError, Transcript, join_segments
from app.stt.models import Backend, DecodeOptions

CHUNK_SECONDS: Final = 30  # Whisper's input window


def read_wav_samples(path: Path) -> tuple[bytes, int]:
    """Raw 16-bit PCM frames and the sample rate of a mono WAV file."""
    with wave.open(str(path), "rb") as wav:
        if wav.getsampwidth() != 2 or wav.getnchannels() != 1:
            raise SttError("expected 16-bit mono WAV")
        return wav.readframes(wav.getnframes()), wav.getframerate()


class TransformersWhisperProvider:
    def __init__(self, name: str, model_dir: Path, *, decode: DecodeOptions | None = None) -> None:
        self._name = name
        self.model_dir = model_dir
        self.decode = decode or DecodeOptions()
        self._model: Any = None
        self._processor: Any = None
        self._lock = threading.Lock()  # load once; generate() calls are serialized too

    @property
    def name(self) -> str:
        return self._name

    @property
    def backend(self) -> str:
        return Backend.TRANSFORMERS.value

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def load(self) -> None:
        with self._lock:
            if self._model is not None:
                return
            from transformers import WhisperForConditionalGeneration, WhisperProcessor

            self._processor = WhisperProcessor.from_pretrained(str(self.model_dir))
            model = WhisperForConditionalGeneration.from_pretrained(str(self.model_dir))
            self._model = model.eval()

    def _decode_chunk(self, chunk: Any, language: str) -> Segment:
        import torch

        features = self._processor(
            chunk, sampling_rate=SAMPLE_RATE, return_tensors="pt"
        ).input_features
        d = self.decode
        with torch.no_grad():
            out = self._model.generate(
                features,
                language=language,
                task="transcribe",
                num_beams=d.beam_size,
                do_sample=False,
                repetition_penalty=d.repetition_penalty,
                no_repeat_ngram_size=d.no_repeat_ngram_size,
                return_dict_in_generate=True,
                output_scores=True,
            )
            scores = self._model.compute_transition_scores(
                out.sequences, out.scores, normalize_logits=True
            )[0]
        text = self._processor.batch_decode(out.sequences, skip_special_tokens=True)[0]
        tokens = len(scores)
        avg = float(scores.mean()) if tokens else None
        return Segment(text=text, avg_logprob=avg, tokens=tokens)

    def _run(self, audio: Path, language: str) -> tuple[list[Segment], float]:
        import numpy as np

        frames, rate = read_wav_samples(audio)
        if rate != SAMPLE_RATE:
            raise SttError(f"expected {SAMPLE_RATE} Hz audio, got {rate}")
        self.load()
        samples = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
        step = CHUNK_SECONDS * SAMPLE_RATE
        with self._lock:
            segments = [
                self._decode_chunk(samples[start : start + step], language)
                for start in range(0, len(samples), step)
            ]
        return segments, len(samples) / SAMPLE_RATE

    async def transcribe(self, audio: Path, *, language: str) -> Transcript:
        started = time.monotonic()
        try:
            segments, duration = await asyncio.to_thread(self._run, audio, language)
        except SttError:
            raise
        except Exception as exc:  # any inference/load failure is an STT error for the caller
            raise SttError(f"{self.name}: {type(exc).__name__}: {exc}") from exc
        text, avg_logprob, _no_speech = join_segments(segments)
        return Transcript(
            text=text,
            model=self.name,
            language=language,
            avg_logprob=avg_logprob,
            no_speech_prob=None,  # not exposed by generate(); the cascade ignores None
            duration_sec=duration,
            latency_ms=round((time.monotonic() - started) * 1000),
            tried=(self.name,),
        )
