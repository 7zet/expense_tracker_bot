"""STT benchmark (CLAUDE.md §4.4): WER / CER (jiwer) and latency p50 / p95 per configuration.

    make stt-benchmark                                  # in the stt-tools image (models volume)
    make stt-benchmark args="--sweep -0.3,-0.4,-0.5,-0.6,-0.7,-0.8"
    uv run --group stt --group stt-convert python scripts/benchmark_stt.py --models-dir ./models

Input: `data/stt_eval/manifest.jsonl`, one JSON object per line:
`{"audio": "audio/taksi_01.ogg", "text": "taksi yigirma besh ming", "lang": "uz"}` (paths are
relative to the manifest; see data/stt_eval/README.md).

Configurations:
* `rubaistt` — primary model alone (Uzbek samples);
* `buzzasr`  — secondary model alone (Uzbek samples);
* `cascade`  — computed from the two runs above with the worker's own decision code
  (`app.stt.cascade.is_confident` / `better`); latency = primary, + secondary when escalated.
  Decoding is deterministic (temperature 0), so this equals running `CascadeProvider` — and it
  lets `--sweep` try many thresholds without transcribing again;
* `groq`     — Groq whisper-large-v3 (every sample, in its own language; needs GROQ_API_KEY).

A configuration whose model / key is missing is skipped with a note. Prints Markdown (copy it
into the README). Exit codes: 0 ok, 2 no manifest / no samples / nothing could run.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

ROOT: Final = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:  # `python scripts/benchmark_stt.py` from the repo root
    sys.path.insert(0, str(ROOT))

from app.config import Settings  # noqa: E402
from app.stt.base import SpeechProvider, SttError, Transcript  # noqa: E402
from app.stt.cascade import better, is_confident  # noqa: E402

DEFAULT_MANIFEST: Final = ROOT / "data" / "stt_eval" / "manifest.jsonl"
CONFIGS: Final = ("rubaistt", "buzzasr", "cascade", "groq")
LOCAL_LANG: Final = "uz"
FFMPEG: Final = shutil.which("ffmpeg") or "/usr/bin/ffmpeg"
APOSTROPHES: Final = re.compile(r"[ʻʼ‘’`´ʹ′]")
NOT_WORD: Final = re.compile(r"[^\w' ]+")


def out(line: str = "") -> None:
    sys.stdout.write(line + "\n")


def err(line: str) -> None:
    sys.stderr.write(line + "\n")


# --------------------------------------------------------------------------- samples
@dataclass(frozen=True, slots=True)
class Sample:
    audio: Path
    text: str
    lang: str


class ManifestError(Exception):
    pass


def load_manifest(path: Path) -> list[Sample]:
    if not path.is_file():
        raise ManifestError(
            f"No manifest at {path}. Record samples and describe them there "
            "(see data/stt_eval/README.md)."
        )
    samples = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            data = json.loads(line)
            sample = Sample(
                audio=(path.parent / data["audio"]).resolve(),
                text=str(data["text"]),
                lang=str(data.get("lang", LOCAL_LANG)),
            )
        except (json.JSONDecodeError, KeyError, TypeError) as exc:
            raise ManifestError(f"{path}:{number}: invalid line ({exc})") from exc
        if not sample.audio.is_file():
            raise ManifestError(f"{path}:{number}: audio file {sample.audio} does not exist")
        samples.append(sample)
    if not samples:
        raise ManifestError(f"{path} has no samples.")
    return samples


def normalize_text(text: str) -> str:
    """Lowercase, one apostrophe (o‘/oʻ/o' → o'), no punctuation, single spaces."""
    text = unicodedata.normalize("NFC", text).lower()
    text = APOSTROPHES.sub("'", text)
    text = NOT_WORD.sub(" ", text.replace("-", " "))
    return " ".join(text.split())


# --------------------------------------------------------------------------- metrics
@dataclass(slots=True)
class Run:
    """One configuration's results; `results[i]` belongs to `samples[i]` (None = not run)."""

    name: str
    results: list[Transcript | None] = field(default_factory=list)
    errors: int = 0
    note: str = ""


def percentile(values: Sequence[float], pct: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return math.nan
    rank = (len(ordered) - 1) * pct / 100
    low, high = math.floor(rank), math.ceil(rank)
    return ordered[low] + (ordered[high] - ordered[low]) * (rank - low)


@dataclass(frozen=True, slots=True)
class Metrics:
    name: str
    samples: int
    wer: float
    cer: float
    p50_ms: float
    p95_ms: float
    rtf: float
    escalated: float | None = None
    errors: int = 0
    note: str = ""


def score(run: Run, samples: Sequence[Sample]) -> Metrics:
    import jiwer

    pairs = [(s, r) for s, r in zip(samples, run.results, strict=True) if r is not None]
    if not pairs:
        return Metrics(run.name, 0, math.nan, math.nan, math.nan, math.nan, math.nan,
                       errors=run.errors, note=run.note)  # fmt: skip
    refs = [normalize_text(s.text) for s, _r in pairs]
    hyps = [normalize_text(r.text) for _s, r in pairs]
    latencies = [float(r.latency_ms) for _s, r in pairs]
    durations = [r.duration_sec for _s, r in pairs if r.duration_sec > 0]
    escalated = (
        sum(r.escalated for _s, r in pairs) / len(pairs) if run.name.startswith("cascade") else None
    )
    return Metrics(
        name=run.name,
        samples=len(pairs),
        wer=float(jiwer.wer(refs, hyps)),
        cer=float(jiwer.cer(refs, hyps)),
        p50_ms=percentile(latencies, 50),
        p95_ms=percentile(latencies, 95),
        rtf=(sum(latencies) / 1000 / sum(durations)) if durations else math.nan,
        escalated=escalated,
        errors=run.errors,
        note=run.note,
    )


def simulate_cascade(
    primary: Run, secondary: Run, *, threshold: float, max_no_speech: float
) -> Run:
    """The worker's cascade decision, replayed on stored per-model results."""
    run = Run(name=f"cascade ({threshold:+.2f})")
    for first, second in zip(primary.results, secondary.results, strict=True):
        if first is None:
            run.results.append(None)
            continue
        if second is None or is_confident(first, threshold=threshold, max_no_speech=max_no_speech):
            run.results.append(_with(first, latency=first.latency_ms, escalated=False))
            continue
        chosen = better(first, second)
        run.results.append(
            _with(chosen, latency=first.latency_ms + second.latency_ms, escalated=True)
        )
    return run


def _with(t: Transcript, *, latency: int, escalated: bool) -> Transcript:
    from dataclasses import replace

    return replace(t, latency_ms=latency, escalated=escalated)


def _fmt(value: float, spec: str) -> str:
    return "–" if math.isnan(value) else format(value, spec)


def markdown_table(rows: Sequence[Metrics]) -> str:
    lines = [
        "| Configuration | Samples | WER | CER | p50 latency | p95 latency | RTF | Escalated |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for m in rows:
        escalated = f"{m.escalated:.0%}" if m.escalated is not None else "–"
        lines.append(
            f"| {m.name} | {m.samples} | {_fmt(m.wer * 100, '.1f')}% | "
            f"{_fmt(m.cer * 100, '.1f')}% | {_fmt(m.p50_ms, '.0f')} ms | "
            f"{_fmt(m.p95_ms, '.0f')} ms | {_fmt(m.rtf, '.2f')} | {escalated} |"
        )
    notes = [f"- {m.name}: {m.note}" for m in rows if m.note]
    notes += [f"- {m.name}: {m.errors} sample(s) failed" for m in rows if m.errors]
    return "\n".join(lines + (["", *notes] if notes else []))


# --------------------------------------------------------------------------- running
def to_wav(sample: Sample, workdir: Path, index: int) -> Path:
    wav = workdir / f"{index:04d}.wav"
    subprocess.run(  # noqa: S603 - fixed arguments
        [FFMPEG, "-nostdin", "-loglevel", "error", "-y", "-i", str(sample.audio), "-vn",
         "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)],
        check=True,
    )  # fmt: skip
    return wav


async def run_provider(
    name: str,
    provider: SpeechProvider,
    samples: Sequence[Sample],
    wavs: Sequence[Path],
    *,
    only_lang: str | None,
) -> Run:
    run = Run(name=name)
    for sample, wav in zip(samples, wavs, strict=True):
        if only_lang is not None and sample.lang != only_lang:
            run.results.append(None)
            continue
        try:
            run.results.append(await provider.transcribe(wav, language=sample.lang))
        except SttError as exc:
            err(f"{name}: {sample.audio.name}: {exc}")
            run.results.append(None)
            run.errors += 1
    return run


def local_provider(settings: Settings, models_dir: Path, role: Any) -> tuple[Any, str]:
    """(provider or None, note). Loads the model now, so a broken model is reported here."""
    from app.stt.engine import make_local_provider
    from app.stt.models import SPECS, Role, locate_model

    name = settings.stt_primary_model if role is Role.PRIMARY else settings.stt_secondary_model
    location = locate_model(models_dir, name, SPECS[role])
    if location is None:
        return None, f"skipped: {name} not found in {models_dir} (run `make stt-models`)"
    provider = make_local_provider(name, location, SPECS[role], num_workers=1)
    try:
        provider.load()
    except Exception as exc:
        return None, f"skipped: {name} failed to load ({type(exc).__name__}: {exc})"
    return provider, f"{location.backend.value}, {name}"


async def benchmark(args: argparse.Namespace) -> int:
    try:
        samples = load_manifest(args.manifest)
    except ManifestError as exc:
        err(str(exc))
        return 2
    if args.limit:
        samples = samples[: args.limit]
    settings = Settings()
    configs = [c.strip() for c in args.configs.split(",") if c.strip()]
    out(f"{len(samples)} samples ({sum(s.lang == LOCAL_LANG for s in samples)} Uzbek)")

    from app.stt.models import Role

    runs: dict[str, Run] = {}
    with tempfile.TemporaryDirectory(prefix="stt-bench-") as tmp:
        wavs = [to_wav(s, Path(tmp), i) for i, s in enumerate(samples)]
        needed = {"rubaistt", "buzzasr"} if "cascade" in configs else set()
        for name, role in (("rubaistt", Role.PRIMARY), ("buzzasr", Role.SECONDARY)):
            if name not in configs and name not in needed:
                continue
            provider, note = local_provider(settings, args.models_dir, role)
            if provider is None:
                runs[name] = Run(name=name, results=[None] * len(samples), note=note)
                continue
            out(f"running {name} ({note})…")
            runs[name] = await run_provider(name, provider, samples, wavs, only_lang=LOCAL_LANG)
            runs[name].note = note
        if "groq" in configs:
            if settings.groq_configured:
                from app.stt.groq_provider import GroqWhisperProvider

                out("running groq…")
                groq = GroqWhisperProvider(
                    settings.groq_api_key.get_secret_value().strip(),
                    settings.groq_stt_model,
                    timeout_sec=settings.groq_timeout_sec,
                    max_retries=settings.groq_max_retries,
                )
                runs["groq"] = await run_provider("groq", groq, samples, wavs, only_lang=None)
                runs["groq"].note = settings.groq_stt_model
            else:
                runs["groq"] = Run(
                    name="groq", results=[None] * len(samples), note="skipped: no GROQ_API_KEY"
                )

    rows = []
    for name in configs:
        if name == "cascade":
            primary, secondary = runs["rubaistt"], runs["buzzasr"]
            run = simulate_cascade(
                primary,
                secondary,
                threshold=settings.stt_cascade_threshold,
                max_no_speech=settings.stt_no_speech_threshold,
            )
            if not any(primary.results) or not any(secondary.results):
                run.note = "skipped: needs both local models"
            rows.append(score(run, samples))
        elif name in runs:
            rows.append(score(runs[name], samples))
        else:
            err(f"unknown configuration {name!r} (choose from {', '.join(CONFIGS)})")
    out("")
    out(markdown_table(rows))

    if args.sweep and "rubaistt" in runs and "buzzasr" in runs:
        thresholds = [float(v) for v in args.sweep.split(",") if v.strip()]
        sweep = [
            score(
                simulate_cascade(
                    runs["rubaistt"],
                    runs["buzzasr"],
                    threshold=t,
                    max_no_speech=settings.stt_no_speech_threshold,
                ),
                samples,
            )
            for t in thresholds
        ]
        out("\nThreshold sweep (STT_CASCADE_THRESHOLD):\n")
        out(markdown_table(sweep))
    if args.per_sample:
        out("\nPer sample:\n")
        for i, sample in enumerate(samples):
            out(f"- {sample.audio.name}: ref “{sample.text}”")
            for name, run in runs.items():
                if (r := run.results[i]) is not None:
                    lp = f"{r.avg_logprob:.2f}" if r.avg_logprob is not None else "n/a"
                    out(f"  - {name} ({lp}, {r.latency_ms} ms): “{r.text}”")
    return 0 if any(m.samples for m in rows) else 2


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    settings = Settings()
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--models-dir", type=Path, default=Path(settings.stt_models_dir))
    parser.add_argument("--configs", default=",".join(CONFIGS))
    parser.add_argument("--sweep", help="comma-separated cascade thresholds, e.g. -0.4,-0.6,-0.8")
    parser.add_argument("--limit", type=int, default=0, help="only the first N samples")
    parser.add_argument("--per-sample", action="store_true", help="print every transcript")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    return asyncio.run(benchmark(parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
