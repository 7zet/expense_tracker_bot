"""app/stt/audio.py with a tiny generated audio (ffmpeg's `lavfi` sine source).

Needs the ffmpeg binary: skipped locally without it, but CI installs ffmpeg so these always
run there (REQUIRE_SERVICES=1 turns the skip into a failure).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import wave
from pathlib import Path

import pytest

from app.stt.audio import (
    SAMPLE_RATE,
    AudioError,
    AudioTooLongError,
    convert_to_wav,
    ffmpeg_available,
    ffmpeg_command,
    is_too_long,
    wav_duration,
)

FFMPEG = shutil.which("ffmpeg")


@pytest.fixture
def ffmpeg() -> str:
    if FFMPEG is None:
        msg = "ffmpeg is not installed"
        if os.getenv("REQUIRE_SERVICES") == "1":
            pytest.fail(msg)
        pytest.skip(msg)
    return FFMPEG


def generate(ffmpeg: str, path: Path, *args: str) -> Path:
    subprocess.run(  # noqa: S603 - fixed arguments, test helper
        [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", *args, str(path)],
        check=True,
    )
    return path


def voice_ogg(ffmpeg: str, path: Path, seconds: float = 1.5) -> Path:
    """An OGG/Opus file like a Telegram voice message (48 kHz)."""
    return generate(
        ffmpeg, path, "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
        "-ar", "48000", "-c:a", "libopus", "-b:a", "24k",
    )  # fmt: skip


def test_helpers() -> None:
    assert ffmpeg_available("definitely-not-ffmpeg-xyz") is False
    assert is_too_long(61, 60)
    assert not is_too_long(60, 60)
    assert not is_too_long(None, 60)
    cmd = ffmpeg_command(Path("in.ogg"), Path("out.wav"), max_duration_sec=60)
    assert cmd[cmd.index("-ar") + 1] == "16000"
    assert cmd[cmd.index("-ac") + 1] == "1"
    assert cmd[cmd.index("-t") + 1] == "62"  # decoding is capped just above the limit
    assert "-t" not in ffmpeg_command(Path("a"), Path("b"))


def test_wav_duration(tmp_path: Path) -> None:
    path = tmp_path / "a.wav"
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(b"\x00\x00" * SAMPLE_RATE * 2)
    assert wav_duration(path) == 2.0
    (tmp_path / "bad.wav").write_bytes(b"nope")
    with pytest.raises(AudioError):
        wav_duration(tmp_path / "bad.wav")


async def test_voice_ogg_to_16k_mono_wav(ffmpeg: str, tmp_path: Path) -> None:
    src = voice_ogg(ffmpeg, tmp_path / "voice.ogg")
    dst = tmp_path / "out.wav"
    duration = await convert_to_wav(src, dst, max_duration_sec=60, ffmpeg=ffmpeg)
    assert duration == pytest.approx(1.5, abs=0.1)
    with wave.open(str(dst), "rb") as wav:
        assert (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) == (16000, 1, 2)


async def test_video_note_mp4_audio_is_extracted(ffmpeg: str, tmp_path: Path) -> None:
    src = generate(
        ffmpeg, tmp_path / "note.mp4",
        "-f", "lavfi", "-i", "color=c=blue:s=64x64:d=1",
        "-f", "lavfi", "-i", "sine=frequency=300:duration=1",
        "-c:v", "mpeg4", "-c:a", "aac", "-shortest",
    )  # fmt: skip
    duration = await convert_to_wav(src, tmp_path / "out.wav", ffmpeg=ffmpeg)
    assert duration == pytest.approx(1.0, abs=0.15)


async def test_too_long_audio_is_rejected(ffmpeg: str, tmp_path: Path) -> None:
    src = voice_ogg(ffmpeg, tmp_path / "long.ogg", seconds=5)
    with pytest.raises(AudioTooLongError) as info:
        await convert_to_wav(src, tmp_path / "out.wav", max_duration_sec=2, ffmpeg=ffmpeg)
    assert info.value.max_sec == 2
    assert info.value.duration_sec <= 2 + 2 + 0.1  # decoding stopped at the cap


async def test_broken_files_raise_audio_error(ffmpeg: str, tmp_path: Path) -> None:
    junk = tmp_path / "junk.ogg"
    junk.write_bytes(b"\x00not audio" * 10)
    with pytest.raises(AudioError, match="ffmpeg failed"):
        await convert_to_wav(junk, tmp_path / "out.wav", ffmpeg=ffmpeg)

    silent_video = generate(
        ffmpeg, tmp_path / "mute.mp4", "-f", "lavfi", "-i", "color=c=red:s=64x64:d=1",
        "-c:v", "mpeg4",
    )  # fmt: skip
    with pytest.raises(AudioError):
        await convert_to_wav(silent_video, tmp_path / "out2.wav", ffmpeg=ffmpeg)


async def test_missing_ffmpeg_binary(tmp_path: Path) -> None:
    with pytest.raises(AudioError, match="not installed"):
        await convert_to_wav(tmp_path / "a.ogg", tmp_path / "b.wav", ffmpeg="no-such-ffmpeg-bin")
