"""Real inference with the converted models (slow, needs ~3 GB RAM and `make stt-models`).

Deselected by default (`-m 'not stt'` in pytest addopts) and never run in CI. Run with
`make test-stt` (stt-tools image, `stt_models` volume) or, with the stt groups installed,
`uv run --group stt pytest -m stt tests/stt`.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app.config import Settings
from app.stt.engine import build_engine, make_local_provider
from app.stt.models import SPECS, Role, locate_model

pytestmark = pytest.mark.stt

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "data" / "stt_eval" / "manifest.jsonl"


@pytest.fixture(scope="module")
def settings() -> Settings:
    return Settings()


@pytest.fixture(scope="module")
def wav(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str | None]:
    """(16 kHz WAV, reference text) — the first manifest sample, else 2 s of tone."""
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("ffmpeg is not installed")
    out = tmp_path_factory.mktemp("stt") / "sample.wav"
    source = ["-f", "lavfi", "-i", "sine=f=220:d=2"]
    reference = None
    if MANIFEST.is_file():
        first = json.loads(MANIFEST.read_text(encoding="utf-8").splitlines()[0])
        source, reference = ["-i", str(MANIFEST.parent / first["audio"])], first["text"]
    subprocess.run(  # noqa: S603 - fixed arguments
        [ffmpeg, "-nostdin", "-loglevel", "error", "-y", *source, "-ac", "1", "-ar", "16000",
         str(out)],
        check=True,
    )  # fmt: skip
    return out, reference


@pytest.mark.parametrize("role", list(Role))
async def test_model_transcribes(
    role: Role, settings: Settings, wav: tuple[Path, str | None]
) -> None:
    name = settings.stt_primary_model if role is Role.PRIMARY else settings.stt_secondary_model
    location = locate_model(Path(settings.stt_models_dir), name, SPECS[role])
    if location is None:
        pytest.skip(f"{name} is not in {settings.stt_models_dir} — run `make stt-models`")
    provider = make_local_provider(name, location, SPECS[role], num_workers=1)
    audio, reference = wav
    result = await provider.transcribe(audio, language="uz")
    assert result.model == name
    assert result.duration_sec > 0
    if reference is not None:
        assert result.text.strip(), "a real speech sample must produce text"
        assert result.avg_logprob is not None


async def test_engine_cascade(settings: Settings, wav: tuple[Path, str | None]) -> None:
    engine = await build_engine(settings)
    if not engine.local_ready:
        pytest.skip("local models are not available — run `make stt-models`")
    audio, _reference = wav
    result = await engine.local.transcribe(audio, language="uz")  # type: ignore[union-attr]
    assert result.tried
    assert result.latency_ms > 0
