"""Voice messages and video notes → STT worker → confirmation cards (CLAUDE.md §4.3).

The bot never transcribes: it checks what it can cheaply (duration from Telegram, writable
spaces, worker availability, per-user limit), answers with a "🎧 Listening…" placeholder and
queues `transcribe` on the STT queue. The worker downloads the file, transcribes it, runs the
same parser as text and edits the placeholder into the card(s) — or into a friendly error.

The texts below are shared with the worker (`app/workers/stt.py`).
"""

from __future__ import annotations

from html import escape
from typing import Final

from aiogram import F, Router
from aiogram.types import Message
from aiogram.utils.i18n import gettext as _
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.routers.input_text import simple_format_hint
from app.bot.voice import VoiceInput
from app.config import get_settings
from app.logging import get_logger
from app.models import User
from app.services import DraftService
from app.stt.audio import is_too_long
from app.stt.routing import preferred_engine, resolve_engine
from app.workers.common import STT_QUEUE, TRANSCRIBE_JOB

router = Router(name="input_voice")
log = get_logger(__name__)

MAX_TRANSCRIPT_PREVIEW: Final = 300


def listening_text() -> str:
    return _("🎧 Listening…")


def too_long_text(max_sec: int) -> str:
    return _(
        "🎤 This voice message is too long. Please keep it under {seconds} seconds — or type "
        "the record."
    ).format(seconds=max_sec)


def voice_unavailable_text() -> str:
    return (
        _("🎤 Voice messages are not available right now. Please type the record instead.")
        + "\n"
        + simple_format_hint()
    )


def voice_rate_limited_text() -> str:
    return _("⏳ That's a lot of voice messages in a row. Wait a minute, please — or type it.")


def voice_failed_text() -> str:
    return (
        _("⚠️ Sorry, I couldn't process this voice message. Please type it instead.")
        + "\n"
        + simple_format_hint()
    )


def no_speech_text() -> str:
    return (
        _("🤷 I couldn't make out any words in this voice message. Try again closer to the mic.")
        + "\n"
        + simple_format_hint()
    )


def heard_line(transcript: str) -> str:
    """'🎤 "…"' — what the bot understood (shown when no record could be made from it)."""
    text = transcript.strip()
    if len(text) > MAX_TRANSCRIPT_PREVIEW:
        text = text[: MAX_TRANSCRIPT_PREVIEW - 1].rstrip() + "…"
    return f'🎤 "{escape(text)}"'


@router.message(F.voice)
async def on_voice(
    message: Message,
    user: User,
    session: AsyncSession,
    voice_input: VoiceInput | None = None,
) -> None:
    voice = message.voice
    if voice is None:  # pragma: no cover - guarded by the filter
        return
    await process_voice(
        message, user, session, voice_input, file_id=voice.file_id, duration=voice.duration
    )


@router.message(F.video_note)
async def on_video_note(
    message: Message,
    user: User,
    session: AsyncSession,
    voice_input: VoiceInput | None = None,
) -> None:
    note = message.video_note
    if note is None:  # pragma: no cover - guarded by the filter
        return
    await process_voice(
        message,
        user,
        session,
        voice_input,
        file_id=note.file_id,
        duration=note.duration,
        kind="video_note",
    )


async def process_voice(
    message: Message,
    user: User,
    session: AsyncSession,
    voice_input: VoiceInput | None,
    *,
    file_id: str,
    duration: int | None,
    kind: str = "voice",
) -> None:
    if user.active_space_id is None:
        await message.answer(_("Please send /start first to set things up."))
        return
    settings = get_settings()
    if is_too_long(duration, settings.stt_max_duration_sec):
        log.info("voice.rejected", reason="too_long", duration=duration, kind=kind)
        await message.answer(too_long_text(settings.stt_max_duration_sec))
        return
    if not await DraftService(session).writable_spaces(user):
        await message.answer(
            _("🔒 You can only view your spaces — there is nowhere to add a record.")
        )
        return

    if voice_input is None:
        log.warning("voice.unavailable", reason="no STT queue configured")
        await message.answer(voice_unavailable_text())
        return
    status = await voice_input.status.read()
    engine = (
        resolve_engine(
            user.language,
            preferred_engine(user.language, settings),
            local_ready=status.local_ready,
            groq_ready=status.groq_ready,
        )
        if status is not None
        else None
    )
    if engine is None:
        log.warning(
            "voice.unavailable",
            reason="STT worker not running" if status is None else "no engine for language",
            language=user.language.value,
            routes=status.routes if status is not None else None,
        )
        await message.answer(voice_unavailable_text())
        return
    if voice_input.limiter is not None and not await voice_input.limiter.hit(user.id):
        log.info("voice.rate_limited", user_id=user.id)
        await message.answer(voice_rate_limited_text())
        return

    placeholder = await message.answer(listening_text())
    try:
        await voice_input.queue.enqueue_job(
            TRANSCRIBE_JOB,
            file_id=file_id,
            user_id=user.id,
            chat_id=placeholder.chat.id,
            message_id=placeholder.message_id,
            lang=user.language.value,
            kind=kind,
            _queue_name=STT_QUEUE,
        )
    except (RedisError, OSError) as exc:
        log.error("voice.enqueue_failed", error=str(exc)[:200])
        await placeholder.edit_text(voice_failed_text())
        return
    log.info("voice.queued", user_id=user.id, kind=kind, duration=duration, engine=engine.value)
