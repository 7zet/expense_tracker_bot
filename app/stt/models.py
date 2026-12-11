"""The two fine-tuned Uzbek Whisper models (CLAUDE.md §4.2) and where to find them on disk.

Decoding settings follow each model card on Hugging Face (read 2026-12-11):

* `islomov/rubaistt_v2_medium` (Apache-2.0, Whisper medium, 80 mel bins): 16 kHz mono input,
  `language="uz"`, task `transcribe`, plain `model.generate()` = greedy, no timestamps
  (`generation_config.json`: `return_timestamps: false`). The card's example targets clips of up
  to 30 s; longer audio is decoded in 30 s windows by faster-whisper.
* `BuzzASR/uzbek` (MIT, fine-tuned Whisper large-v3, 128 mel bins): 16 kHz mono input,
  `generate(num_beams=1, no_repeat_ngram_size=3, repetition_penalty=1.2)`; language/task are
  baked into its generation config (we still pass `language="uz"` explicitly).

Both are run with temperature 0 only (the cards use deterministic decoding, and a temperature
fallback would blur the `avg_logprob` signal the cascade relies on).

Layout of `STT_MODELS_DIR` (written by `scripts/convert_stt_models.py`):

    <STT_PRIMARY_MODEL>/model.bin, config.json, tokenizer.json, preprocessor_config.json, ...
    <STT_SECONDARY_MODEL>/...                       (CTranslate2 int8, used by faster-whisper)
    hf/<owner>__<name>/                             (only if conversion failed: the original
                                                     transformers checkpoint, used as fallback)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Final


class Backend(StrEnum):
    CTRANSLATE2 = "ctranslate2"  # faster-whisper (default)
    TRANSFORMERS = "transformers"  # fallback when the CTranslate2 conversion failed


class Role(StrEnum):
    PRIMARY = "primary"
    SECONDARY = "secondary"


@dataclass(frozen=True, slots=True)
class DecodeOptions:
    beam_size: int = 1
    repetition_penalty: float = 1.0
    no_repeat_ngram_size: int = 0
    temperature: float = 0.0


@dataclass(frozen=True, slots=True)
class ModelSpec:
    key: str
    repo: str
    license: str
    base: str
    decode: DecodeOptions = field(default_factory=DecodeOptions)
    # Files faster-whisper needs next to model.bin.
    copy_files: tuple[str, ...] = ("tokenizer.json", "preprocessor_config.json")


RUBAISTT: Final = ModelSpec(
    key="rubaistt",
    repo="islomov/rubaistt_v2_medium",
    license="Apache-2.0",
    base="openai/whisper-medium",
)
BUZZASR: Final = ModelSpec(
    key="buzzasr",
    repo="BuzzASR/uzbek",
    license="MIT",
    base="openai/whisper-large-v3",
    decode=DecodeOptions(repetition_penalty=1.2, no_repeat_ngram_size=3),
)
SPECS: Final = {Role.PRIMARY: RUBAISTT, Role.SECONDARY: BUZZASR}

CT2_MARKER: Final = "model.bin"
HF_MARKER: Final = "config.json"


def hf_fallback_dir(models_dir: Path, spec: ModelSpec) -> Path:
    return models_dir / "hf" / spec.repo.replace("/", "__")


@dataclass(frozen=True, slots=True)
class ModelLocation:
    backend: Backend
    path: Path


def locate_model(models_dir: Path, dir_name: str, spec: ModelSpec) -> ModelLocation | None:
    """The converted model if present, else the transformers fallback checkpoint, else None."""
    converted = models_dir / dir_name
    if (converted / CT2_MARKER).is_file():
        return ModelLocation(Backend.CTRANSLATE2, converted)
    fallback = hf_fallback_dir(models_dir, spec)
    if (fallback / HF_MARKER).is_file():
        return ModelLocation(Backend.TRANSFORMERS, fallback)
    return None
