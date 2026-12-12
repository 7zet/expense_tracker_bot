"""Audio helpers: Telegram voice (OGG/Opus) or video note (MP4) → 16 kHz mono 16-bit WAV.

ffmpeg runs as a subprocess (never in the bot's event loop: only the STT worker calls this).
Decoding is capped a little above the allowed duration, so a file whose Telegram `duration` is
wrong cannot make us decode an hour of audio.
"""

from __future__ import annotations

import asyncio
import contextlib
import shutil
import wave
from pathlib import Path
from typing import Final

from app.stt.base import SttError

SAMPLE_RATE: Final = 16_000
FFMPEG_TIMEOUT_SEC: Final = 60.0
# Containers Telegram voice messages, video notes and audio come in (ffmpeg demuxer names).
INPUT_FORMATS: Final = "ogg,mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,wav,mp3,aac"
# Telegram reports whole seconds; allow this much over the limit before calling a file too long.
DURATION_TOLERANCE_SEC: Final = 1.0


class AudioError(SttError):
    """The file could not be decoded (no audio stream, corrupt file, ffmpeg missing...)."""


class AudioTooLongError(AudioError):
    def __init__(self, duration_sec: float, max_sec: float) -> None:
        super().__init__(f"audio is {duration_sec:.1f}s long (max {max_sec:.0f}s)")
        self.duration_sec = duration_sec
        self.max_sec = max_sec


def ffmpeg_available(ffmpeg: str = "ffmpeg") -> bool:
    return shutil.which(ffmpeg) is not None


def is_too_long(duration_sec: float | None, max_sec: float) -> bool:
    """Telegram's (integer) duration over the limit? Unknown duration is checked after decoding."""
    return duration_sec is not None and duration_sec > max_sec


def wav_duration(path: Path) -> float:
    """Length of a PCM WAV file in seconds."""
    try:
        with wave.open(str(path), "rb") as wav:
            rate = wav.getframerate()
            return wav.getnframes() / rate if rate else 0.0
    except (wave.Error, EOFError, OSError) as exc:
        raise AudioError(f"not a readable WAV file: {exc}") from exc


def ffmpeg_command(
    src: Path, dst: Path, *, max_duration_sec: float | None = None, ffmpeg: str = "ffmpeg"
) -> list[str]:
    cmd = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y"]
    # The file comes from a stranger: without these a crafted playlist (HLS, concat) could make
    # ffmpeg open other local files or URLs.
    cmd += ["-protocol_whitelist", "file", "-format_whitelist", INPUT_FORMATS, "-i", str(src)]
    # First audio stream only (video notes carry video too); mono, 16 kHz, 16-bit PCM.
    cmd += ["-vn", "-map", "0:a:0", "-ac", "1", "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le"]
    if max_duration_sec is not None:
        cmd += ["-t", f"{max_duration_sec + 2 * DURATION_TOLERANCE_SEC:.0f}"]
    cmd += ["-f", "wav", str(dst)]
    return cmd


async def convert_to_wav(
    src: Path,
    dst: Path,
    *,
    max_duration_sec: float | None = None,
    ffmpeg: str = "ffmpeg",
    timeout_sec: float = FFMPEG_TIMEOUT_SEC,
) -> float:
    """Decode `src` into a 16 kHz mono WAV at `dst`; returns the duration in seconds.

    Raises `AudioTooLongError` when the decoded audio is longer than `max_duration_sec`
    (+ tolerance) and `AudioError` when ffmpeg fails or the file has no audio.
    """
    cmd = ffmpeg_command(src, dst, max_duration_sec=max_duration_sec, ffmpeg=ffmpeg)
    try:
        process = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE
        )
    except FileNotFoundError as exc:
        raise AudioError(f"{ffmpeg} is not installed") from exc
    try:
        async with asyncio.timeout(timeout_sec):
            _stdout, stderr = await process.communicate()
    except TimeoutError as exc:
        with contextlib.suppress(ProcessLookupError):
            process.kill()
        await process.wait()
        raise AudioError(f"ffmpeg timed out after {timeout_sec:.0f}s") from exc
    if process.returncode != 0:
        detail = stderr.decode("utf-8", "replace").strip().splitlines()[-1:] or ["no details"]
        raise AudioError(f"ffmpeg failed ({process.returncode}): {detail[0][:200]}")
    duration = wav_duration(dst)
    if duration <= 0:
        raise AudioError("the file has no audio")
    if max_duration_sec is not None and duration > max_duration_sec + DURATION_TOLERANCE_SEC:
        raise AudioTooLongError(duration, max_duration_sec)
    return duration
