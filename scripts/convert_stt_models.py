"""Download the two Uzbek Whisper fine-tunes and convert them to CTranslate2 int8 (CLAUDE.md §4.2).

Run it in the `stt-tools` image, which writes into the `stt_models` volume:

    make stt-models                                   # both models
    make stt-models args="--only primary"             # just rubaistt
    make stt-models args="--sample data/stt_eval/audio/taksi.ogg"

or on a machine with the `stt` + `stt-convert` groups installed:

    uv run --group stt --group stt-convert \
        python scripts/convert_stt_models.py --models-dir ./models

Per model:
1. `huggingface_hub.snapshot_download` of the weights, config, tokenizer and preprocessor files
   into `<models>/hf/<owner>__<name>/` (rubaistt ships no `tokenizer.json`: it is generated from
   its slow tokenizer files with `WhisperTokenizerFast`, so faster-whisper never needs network);
2. `ctranslate2` `TransformersConverter` (= `ct2-transformers-converter`) with
   `--quantization int8 --copy_files tokenizer.json preprocessor_config.json` into
   `<models>/<STT_*_MODEL>/` (written to a temp dir first, renamed when complete) plus
   `stt_model.json` with the source repo, revision and decoding settings;
3. verification: load the converted model with faster-whisper (int8, CPU) and transcribe a
   sample (`--sample`, else the first entry of data/stt_eval/manifest.jsonl, else 2 s of
   generated tone — that only proves the model runs);
4. the download is deleted after a successful conversion (`--keep-download` keeps it). If the
   conversion fails, the download is kept and used by the worker's transformers fallback
   (`TransformersWhisperProvider`, needs the stt-tools image: `STT_IMAGE_TARGET=stt-tools`).

Disk: rubaistt ≈ 3.1 GB download → ≈ 0.8 GB converted; BuzzASR ≈ 3.1 GB → ≈ 1.6 GB. Peak while
converting one model ≈ download + converted. RAM: ≈ 4–7 GB during conversion.
Exit code 0 = every requested model is usable (converted or fallback), 1 = something failed.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

ROOT: Final = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:  # `python scripts/convert_stt_models.py` from the repo root
    sys.path.insert(0, str(ROOT))

from app.config import Settings  # noqa: E402
from app.stt.models import (  # noqa: E402
    BUZZASR,
    CT2_MARKER,
    RUBAISTT,
    SPECS,
    ModelSpec,
    Role,
    hf_fallback_dir,
)

QUANTIZATION: Final = "int8"
GB: Final = 1024**3
# Rough sizes in GB: (download, converted int8). Used for the free-space check.
SIZES_GB: Final = {RUBAISTT.key: (3.1, 0.8), BUZZASR.key: (3.1, 1.6)}
DOWNLOAD_PATTERNS: Final = ("*.json", "*.txt", "*.safetensors")
MANIFEST: Final = ROOT / "data" / "stt_eval" / "manifest.jsonl"
FFMPEG: Final = shutil.which("ffmpeg") or "/usr/bin/ffmpeg"


def out(line: str = "") -> None:
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


@dataclass(slots=True)
class Report:
    role: str
    repo: str
    target: str
    status: str = "pending"  # converted | present | fallback | failed
    detail: str = ""
    size_gb: float | None = None
    verify: str = ""

    @property
    def usable(self) -> bool:
        return self.status in {"converted", "present", "fallback"}


def dir_size_gb(path: Path) -> float:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) / GB


def required_gb(specs: Sequence[ModelSpec]) -> float:
    """Free space needed: all converted models + the biggest single download (one at a time)."""
    if not specs:
        return 0.0
    return sum(SIZES_GB[s.key][1] for s in specs) + max(SIZES_GB[s.key][0] for s in specs)


# --------------------------------------------------------------------------- steps
def download(spec: ModelSpec, target: Path) -> str:
    """Snapshot of the repo files we need; returns the revision (commit sha)."""
    from huggingface_hub import HfApi, snapshot_download

    revision = HfApi().model_info(spec.repo).sha or "main"
    snapshot_download(
        spec.repo,
        revision=revision,
        local_dir=str(target),
        allow_patterns=list(DOWNLOAD_PATTERNS),
    )
    return revision


def ensure_fast_tokenizer(source: Path) -> None:
    """faster-whisper loads `tokenizer.json`; build it from vocab/merges if the repo lacks it."""
    if (source / "tokenizer.json").is_file():
        return
    from transformers import WhisperTokenizerFast

    WhisperTokenizerFast.from_pretrained(str(source)).save_pretrained(str(source))
    if not (source / "tokenizer.json").is_file():
        raise RuntimeError("could not generate tokenizer.json")


def convert(spec: ModelSpec, source: Path, output: Path) -> None:
    """`ct2-transformers-converter --quantization int8 --copy_files ...` via the Python API."""
    from ctranslate2.converters import TransformersConverter

    copy_files = [name for name in spec.copy_files if (source / name).is_file()]
    TransformersConverter(
        str(source),
        copy_files=copy_files,
        load_as_float16=True,  # halves RAM while loading; int8 weights are the same
        low_cpu_mem_usage=True,
    ).convert(str(output), quantization=QUANTIZATION, force=True)


def write_metadata(spec: ModelSpec, output: Path, revision: str) -> None:
    meta = {
        "repo": spec.repo,
        "revision": revision,
        "license": spec.license,
        "base": spec.base,
        "quantization": QUANTIZATION,
        "decode": asdict(spec.decode),
        "converted_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    (output / "stt_model.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")


def find_sample(explicit: Path | None) -> Path | None:
    if explicit is not None:
        return explicit
    if MANIFEST.is_file():
        for line in MANIFEST.read_text(encoding="utf-8").splitlines():
            if line.strip():
                audio = MANIFEST.parent / json.loads(line)["audio"]
                if audio.is_file():
                    return audio
    return None


def sample_wav(sample: Path | None, workdir: Path) -> Path:
    """16 kHz mono WAV of the sample (or of 2 s of generated tone)."""
    wav = workdir / "sample.wav"
    source = ["-i", str(sample)] if sample else ["-f", "lavfi", "-i", "sine=f=220:d=2"]
    subprocess.run(  # noqa: S603 - fixed arguments
        [FFMPEG, "-nostdin", "-loglevel", "error", "-y", *source, "-ac", "1", "-ar", "16000",
         str(wav)],
        check=True,
    )  # fmt: skip
    return wav


def verify(name: str, location: Path, spec: ModelSpec, wav: Path, *, fallback: bool) -> str:
    import asyncio

    from app.stt.hf import TransformersWhisperProvider
    from app.stt.local import LocalWhisperProvider

    provider: Any = (
        TransformersWhisperProvider(name, location, decode=spec.decode)
        if fallback
        else LocalWhisperProvider(name, location, decode=spec.decode)
    )
    started = time.monotonic()
    provider.load()
    load_sec = time.monotonic() - started
    result = asyncio.run(provider.transcribe(wav, language="uz"))
    rtf = (result.latency_ms / 1000) / result.duration_sec if result.duration_sec else 0
    logprob = f"{result.avg_logprob:.2f}" if result.avg_logprob is not None else "n/a"
    return (
        f"load {load_sec:.1f}s, {result.latency_ms} ms for {result.duration_sec:.1f}s "
        f'(RTF {rtf:.2f}), avg_logprob {logprob}: "{result.text[:80]}"'
    )


# --------------------------------------------------------------------------- orchestration
@dataclass(slots=True)
class Steps:
    """Injectable for tests (the real ones need network, torch and ctranslate2)."""

    download: Callable[[ModelSpec, Path], str] = download
    tokenizer: Callable[[Path], None] = ensure_fast_tokenizer
    convert: Callable[[ModelSpec, Path, Path], None] = convert
    verify: Callable[..., str] | None = verify


def process(
    role: Role,
    name: str,
    models_dir: Path,
    *,
    steps: Steps,
    wav: Path | None,
    force: bool = False,
    keep_download: bool = False,
) -> Report:
    spec = SPECS[role]
    target = models_dir / name
    hf_dir = hf_fallback_dir(models_dir, spec)
    report = Report(role=role.value, repo=spec.repo, target=str(target))
    out(f"\n== {role.value}: {spec.repo} ({spec.license}, base {spec.base}) → {target}")

    fallback = False
    if (target / CT2_MARKER).is_file() and not force:
        report.status, report.detail = "present", "already converted (use --force to redo)"
        out(f"   {report.detail}")
    else:
        try:
            out("   downloading…")
            revision = steps.download(spec, hf_dir)
            out(f"   downloaded revision {revision[:12]} ({dir_size_gb(hf_dir):.2f} GB)")
            steps.tokenizer(hf_dir)
        except Exception as exc:
            report.status, report.detail = "failed", f"download: {type(exc).__name__}: {exc}"
            out(f"   FAILED {report.detail}")
            return report
        tmp_target = target.with_name(target.name + ".partial")
        shutil.rmtree(tmp_target, ignore_errors=True)
        try:
            out(f"   converting to CTranslate2 {QUANTIZATION}…")
            steps.convert(spec, hf_dir, tmp_target)
            write_metadata(spec, tmp_target, revision)
            shutil.rmtree(target, ignore_errors=True)
            tmp_target.rename(target)
            report.status = "converted"
            out(f"   converted ({dir_size_gb(target):.2f} GB)")
            if not keep_download:
                shutil.rmtree(hf_dir, ignore_errors=True)
                out("   removed the download (the converted model is all the worker needs)")
        except Exception as exc:
            shutil.rmtree(tmp_target, ignore_errors=True)
            fallback = True
            report.status = "fallback"
            report.detail = (
                f"conversion failed ({type(exc).__name__}: {exc}); the transformers checkpoint "
                f"in {hf_dir} is used instead — run worker-stt with STT_IMAGE_TARGET=stt-tools"
            )
            out(f"   CONVERSION FAILED: {type(exc).__name__}: {exc}")
            out(f"   keeping {hf_dir} for the transformers fallback")

    location = hf_dir if fallback else target
    report.size_gb = round(dir_size_gb(location), 2) if location.exists() else None
    if steps.verify is not None and wav is not None:
        try:
            report.verify = steps.verify(name, location, spec, wav, fallback=fallback)
            out(f"   verified: {report.verify}")
        except Exception as exc:
            report.status = "failed"
            report.verify = f"verification failed: {type(exc).__name__}: {exc}"
            out(f"   {report.verify}")
    return report


def summary(reports: Sequence[Report]) -> str:
    lines = [
        "| Role | Model | Status | Size | Verification |",
        "|---|---|---|---|---|",
    ]
    for r in reports:
        size = f"{r.size_gb:.2f} GB" if r.size_gb is not None else "–"
        note = r.verify or r.detail or "–"
        lines.append(f"| {r.role} | {r.repo} | {r.status} | {size} | {note} |")
    return "\n".join(lines)


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    settings = Settings()
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--models-dir", type=Path, default=Path(settings.stt_models_dir))
    parser.add_argument("--only", choices=[r.value for r in Role])
    parser.add_argument("--primary-name", default=settings.stt_primary_model)
    parser.add_argument("--secondary-name", default=settings.stt_secondary_model)
    parser.add_argument("--sample", type=Path, help="audio file to verify with")
    parser.add_argument("--skip-verify", action="store_true")
    parser.add_argument("--force", action="store_true", help="convert again even if present")
    parser.add_argument("--keep-download", action="store_true")
    parser.add_argument("--ignore-disk", action="store_true", help="skip the free disk space check")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None, *, steps: Steps | None = None) -> int:
    args = parse_args(argv)
    steps = steps or Steps()
    roles = [Role(args.only)] if args.only else list(Role)
    names = {Role.PRIMARY: args.primary_name, Role.SECONDARY: args.secondary_name}
    models_dir: Path = args.models_dir
    models_dir.mkdir(parents=True, exist_ok=True)

    todo = [
        SPECS[r] for r in roles if args.force or not (models_dir / names[r] / CT2_MARKER).is_file()
    ]
    free_gb = shutil.disk_usage(models_dir).free / GB
    need_gb = required_gb(todo)
    out(f"models dir: {models_dir} · free {free_gb:.1f} GB · needed ≈ {need_gb:.1f} GB")
    if need_gb > free_gb and not args.ignore_disk:
        out("Not enough free disk space. Free some space or pass --ignore-disk.")
        return 1

    reports: list[Report] = []
    with tempfile.TemporaryDirectory(prefix="stt-convert-") as tmp:
        wav: Path | None = None
        if not args.skip_verify and steps.verify is not None:
            sample = find_sample(args.sample)
            out(f"verification sample: {sample or 'generated 2 s tone (no speech)'}")
            wav = sample_wav(sample, Path(tmp))
        for role in roles:
            reports.append(
                process(
                    role,
                    names[role],
                    models_dir,
                    steps=steps,
                    wav=wav,
                    force=args.force,
                    keep_download=args.keep_download,
                )
            )
    out("\n" + summary(reports))
    if all(r.usable for r in reports):
        out("\nDone. Restart worker-stt to load them (`make stt-models` does it for you).")
        return 0
    out("\nSome models are not usable — see above. The worker still starts without them.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
