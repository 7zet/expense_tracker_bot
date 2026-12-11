"""Ops commands for `ADMIN_TG_ID` only. Plain English (ops messages are not user UI).

/stt_status — what the STT worker last published (models, memory, routes, jobs, last error)
plus the live length of the STT queue. Other users get no answer at all.
"""

from __future__ import annotations

from datetime import UTC, datetime
from html import escape

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message
from redis.exceptions import RedisError

from app.bot.filters import IsAdmin
from app.bot.voice import VoiceInput
from app.stt.status import STATUS_TTL_SEC, SttStatus
from app.workers.common import STT_QUEUE

router = Router(name="admin")
router.message.filter(IsAdmin())


def _ago(moment: datetime, now: datetime) -> str:
    seconds = max(int((now - moment).total_seconds()), 0)
    if seconds < 120:
        return f"{seconds}s"
    if seconds < 7200:
        return f"{seconds // 60}m"
    return f"{seconds // 3600}h {seconds % 3600 // 60}m"


def stt_status_text(status: SttStatus | None, queue_length: int | None, now: datetime) -> str:
    queue = f"{queue_length} waiting" if queue_length is not None else "unknown"
    if status is None:
        return (
            "<b>STT worker: not running</b>\n"
            f"No status in Redis for the last {STATUS_TTL_SEC // 60} minutes — voice messages "
            f"are refused politely.\nQueue: {queue}"
        )
    lines = [
        f"<b>STT worker</b> · updated {_ago(status.updated_at, now)} ago",
        f"Host: <code>{escape(status.host)}</code> · pid {status.pid} · "
        f"up {_ago(status.started_at, now)}",
        "Memory (RSS): " + (f"{status.rss_mb:.0f} MB" if status.rss_mb is not None else "n/a"),
        f"ffmpeg: {'ok' if status.ffmpeg else 'MISSING'} · max jobs: {status.max_jobs}",
        "",
        "<b>Models</b>",
    ]
    for model in status.models:
        if model.loaded:
            state = f"loaded ({model.backend})"
        elif model.error:
            state = f"unavailable: {escape(model.error)}"
        elif model.lazy:
            state = f"not loaded yet (lazy, {model.backend})"
        else:
            state = "not loaded"
        lines.append(f"• {model.role}: <code>{escape(model.name)}</code> — {state}")
    groq = f"ready ({escape(status.groq_model)})" if status.groq_ready else "off (no GROQ_API_KEY)"
    lines.append(f"• groq: {groq}")
    routes = ", ".join(f"{lang} → {engine}" for lang, engine in sorted(status.routes.items()))
    lines += [
        "",
        f"Routes: {routes or 'none'}",
        f"Queue: {queue}",
        f"Jobs: {status.jobs_ok} ok, {status.jobs_failed} failed",
    ]
    if status.last_error:
        when = f" ({_ago(status.last_error_at, now)} ago)" if status.last_error_at else ""
        lines.append(f"Last error{when}: {escape(status.last_error)}")
    return "\n".join(lines)


@router.message(Command("stt_status"))
async def cmd_stt_status(message: Message, voice_input: VoiceInput | None = None) -> None:
    if voice_input is None:
        await message.answer("Voice input is not configured in this bot process.")
        return
    status = await voice_input.status.read()
    queue_length: int | None = None
    if voice_input.redis is not None:
        try:
            queue_length = int(await voice_input.redis.zcard(STT_QUEUE))
        except (RedisError, OSError):
            queue_length = None
    await message.answer(stt_status_text(status, queue_length, datetime.now(UTC)))
