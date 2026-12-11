"""scripts/benchmark_stt.py and scripts/convert_stt_models.py without models or network:
manifest handling, text normalization, metrics, cascade replay, conversion orchestration."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from app.stt.base import Transcript
from app.stt.models import RUBAISTT, ModelSpec

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses resolve annotations via sys.modules
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def bench() -> ModuleType:
    return load("benchmark_stt")


@pytest.fixture(scope="module")
def conv() -> ModuleType:
    return load("convert_stt_models")


def t(text: str, *, logprob: float = -0.2, latency: int = 100, model: str = "m") -> Transcript:
    return Transcript(
        text=text,
        model=model,
        language="uz",
        avg_logprob=logprob,
        no_speech_prob=0.01,
        duration_sec=2.0,
        latency_ms=latency,
    )


# --------------------------------------------------------------------------- benchmark
def test_missing_manifest_exits_2(bench: ModuleType, tmp_path: Path, capsys: Any) -> None:
    assert bench.main(["--manifest", str(tmp_path / "none.jsonl")]) == 2
    assert "data/stt_eval/README.md" in capsys.readouterr().err


def test_manifest_validation(bench: ModuleType, tmp_path: Path) -> None:
    manifest = tmp_path / "manifest.jsonl"
    manifest.write_text("\n")
    with pytest.raises(bench.ManifestError, match="no samples"):
        bench.load_manifest(manifest)
    manifest.write_text(json.dumps({"audio": "audio/a.ogg", "text": "x"}) + "\n")
    with pytest.raises(bench.ManifestError, match="does not exist"):
        bench.load_manifest(manifest)
    (tmp_path / "audio").mkdir()
    (tmp_path / "audio" / "a.ogg").write_bytes(b"x")
    manifest.write_text(json.dumps({"audio": "audio/a.ogg", "text": "taksi"}) + "\n{bad\n")
    with pytest.raises(bench.ManifestError, match=":2:"):
        bench.load_manifest(manifest)
    manifest.write_text(json.dumps({"audio": "audio/a.ogg", "text": "taksi", "lang": "en"}))
    [sample] = bench.load_manifest(manifest)
    assert (sample.text, sample.lang, sample.audio.name) == ("taksi", "en", "a.ogg")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Oʻzbekiston, Toshkent!", "o'zbekiston toshkent"),
        ("g‘alla  —  qirq-besh MING so’m.", "g'alla qirq besh ming so'm"),
        ("  Taksi 25 000 ", "taksi 25 000"),
    ],
)
def test_normalize_text(bench: ModuleType, raw: str, expected: str) -> None:
    assert bench.normalize_text(raw) == expected


def test_percentile(bench: ModuleType) -> None:
    assert bench.percentile([100, 300, 200], 50) == 200
    assert bench.percentile([100, 200], 95) == pytest.approx(195)
    assert bench.percentile([], 50) != bench.percentile([], 50)  # NaN


def samples(bench: ModuleType, tmp_path: Path, *texts: str) -> list[Any]:
    return [
        bench.Sample(audio=tmp_path / f"{i}.ogg", text=x, lang="uz") for i, x in enumerate(texts)
    ]


def test_cascade_replay_and_scores(bench: ModuleType, tmp_path: Path) -> None:
    items = samples(bench, tmp_path, "taksi yigirma ming", "obed qirq ming")
    primary = bench.Run(
        "rubaistt",
        [t("taksi yigirma ming", logprob=-0.2), t("obet qirq", logprob=-1.1, latency=150)],
    )
    secondary = bench.Run(
        "buzzasr",
        [
            t("taksi yigirma", logprob=-0.1, latency=400),
            t("obed qirq ming", logprob=-0.4, latency=500),
        ],
    )
    cascade = bench.simulate_cascade(primary, secondary, threshold=-0.6, max_no_speech=0.6)
    first, second = cascade.results
    assert (first.text, first.escalated, first.latency_ms) == ("taksi yigirma ming", False, 100)
    assert (second.text, second.escalated, second.latency_ms) == ("obed qirq ming", True, 650)

    metrics = bench.score(cascade, items)
    assert (metrics.samples, metrics.wer, metrics.cer, metrics.escalated) == (2, 0.0, 0.0, 0.5)
    assert metrics.p50_ms == 375
    assert metrics.rtf == pytest.approx(0.75 / 4)

    alone = bench.score(primary, items)
    assert alone.wer == pytest.approx(2 / 6)  # "obet" substituted, "ming" deleted
    assert alone.escalated is None

    table = bench.markdown_table(
        [
            alone,
            metrics,
            bench.score(bench.Run("groq", [None, None], note="skipped: no GROQ_API_KEY"), items),
        ]
    )
    assert table.splitlines()[0].startswith("| Configuration | Samples | WER | CER |")
    assert "| rubaistt | 2 | 33.3% |" in table
    assert "| cascade (-0.60) | 2 | 0.0% | 0.0% | 375 ms |" in table
    assert "| groq | 0 | –% |" in table
    assert "- groq: skipped: no GROQ_API_KEY" in table


def test_benchmark_skips_unavailable_configs(
    bench: ModuleType, tmp_path: Path, capsys: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "a.ogg").write_bytes(b"x")
    manifest = tmp_path / "manifest.jsonl"
    manifest.write_text(json.dumps({"audio": "a.ogg", "text": "taksi"}) + "\n")
    monkeypatch.setattr(bench, "to_wav", lambda sample, workdir, index: workdir / "a.wav")
    monkeypatch.setenv("GROQ_API_KEY", "")
    code = bench.main(["--manifest", str(manifest), "--models-dir", str(tmp_path / "none")])
    output = capsys.readouterr().out
    assert code == 2  # nothing could run
    assert "rubaistt: skipped" in output
    assert "groq: skipped: no GROQ_API_KEY" in output
    assert "cascade (-0.60): skipped: needs both local models" in output


# --------------------------------------------------------------------------- conversion
def test_required_disk(conv: ModuleType) -> None:
    from app.stt.models import BUZZASR

    assert conv.required_gb([]) == 0
    assert conv.required_gb([RUBAISTT, BUZZASR]) == pytest.approx(0.8 + 1.6 + 3.1)


class FakeSteps:
    def __init__(self, *, convert_error: Exception | None = None) -> None:
        self.convert_error = convert_error
        self.calls: list[str] = []

    def download(self, spec: ModelSpec, target: Path) -> str:
        self.calls.append(f"download {spec.repo}")
        target.mkdir(parents=True, exist_ok=True)
        (target / "config.json").write_text("{}")
        (target / "model.safetensors").write_bytes(b"w" * 1000)
        return "abc123def4567890"

    def tokenizer(self, source: Path) -> None:
        self.calls.append("tokenizer")
        (source / "tokenizer.json").write_text("{}")

    def convert(self, spec: ModelSpec, source: Path, output: Path) -> None:
        self.calls.append(f"convert {spec.key}")
        if self.convert_error is not None:
            raise self.convert_error
        output.mkdir(parents=True)
        (output / "model.bin").write_bytes(b"m" * 10)

    def verify(
        self, name: str, location: Path, spec: ModelSpec, wav: Path, *, fallback: bool
    ) -> str:
        self.calls.append(f"verify {name} fallback={fallback}")
        return "ok"


def steps_of(conv: ModuleType, fake: FakeSteps) -> Any:
    return conv.Steps(
        download=fake.download, tokenizer=fake.tokenizer, convert=fake.convert, verify=fake.verify
    )


def test_conversion_writes_model_and_metadata_then_drops_the_download(
    conv: ModuleType, tmp_path: Path, capsys: Any
) -> None:
    fake = FakeSteps()
    code = conv.main(
        ["--models-dir", str(tmp_path), "--skip-verify", "--ignore-disk"],
        steps=steps_of(conv, fake),
    )
    assert code == 0
    primary = tmp_path / "rubaistt_v2_medium-ct2-int8"
    assert (primary / "model.bin").is_file()
    meta = json.loads((primary / "stt_model.json").read_text())
    assert (meta["repo"], meta["revision"], meta["quantization"]) == (
        "islomov/rubaistt_v2_medium",
        "abc123def4567890",
        "int8",
    )
    buzz = json.loads((tmp_path / "buzzasr-uzbek-ct2-int8" / "stt_model.json").read_text())
    assert buzz["decode"] == {
        "beam_size": 1,
        "repetition_penalty": 1.2,
        "no_repeat_ngram_size": 3,
        "temperature": 0.0,
    }
    assert not (tmp_path / "hf" / "islomov__rubaistt_v2_medium").exists()
    assert "| primary | islomov/rubaistt_v2_medium | converted |" in capsys.readouterr().out

    # Second run: nothing to do.
    again = FakeSteps()
    assert (
        conv.main(["--models-dir", str(tmp_path), "--skip-verify"], steps=steps_of(conv, again))
        == 0
    )
    assert again.calls == []


def test_failed_conversion_keeps_the_transformers_fallback(
    conv: ModuleType, tmp_path: Path, capsys: Any
) -> None:
    from app.stt.models import Backend, locate_model

    fake = FakeSteps(convert_error=RuntimeError("unsupported architecture"))
    wav = tmp_path / "s.wav"
    report = conv.process(
        conv.Role.PRIMARY, "rubaistt-ct2", tmp_path, steps=steps_of(conv, fake), wav=wav
    )
    assert report.status == "fallback"
    assert report.usable
    assert "unsupported architecture" in report.detail
    assert fake.calls[-1] == "verify rubaistt-ct2 fallback=True"
    assert not (tmp_path / "rubaistt-ct2").exists()
    assert not (tmp_path / "rubaistt-ct2.partial").exists()
    located = locate_model(tmp_path, "rubaistt-ct2", RUBAISTT)
    assert located is not None
    assert located.backend is Backend.TRANSFORMERS
    assert "CONVERSION FAILED" in capsys.readouterr().out


def test_failed_download_is_reported(conv: ModuleType, tmp_path: Path) -> None:
    def broken(spec: ModelSpec, target: Path) -> str:
        raise OSError("no network")

    steps = conv.Steps(download=broken, verify=None)
    report = conv.process(conv.Role.SECONDARY, "buzz", tmp_path, steps=steps, wav=None)
    assert (report.status, report.usable) == ("failed", False)
    assert "no network" in report.detail


def test_not_enough_disk_space_stops_early(
    conv: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    monkeypatch.setattr(conv.shutil, "disk_usage", lambda path: type("U", (), {"free": 10**9})())
    fake = FakeSteps()
    assert (
        conv.main(["--models-dir", str(tmp_path), "--skip-verify"], steps=steps_of(conv, fake)) == 1
    )
    assert fake.calls == []
    assert "Not enough free disk space" in capsys.readouterr().out
