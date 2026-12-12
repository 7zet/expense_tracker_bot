"""Speech-to-text worker. Own container (`runtime-stt` image: + faster-whisper,
ffmpeg), own queue (`expense_tracker:stt`), so inference never runs in the bot's event loop.

Run: `arq app.workers.stt.WorkerSettings`

`transcribe` job:
1. route by language (`app.stt.routing`): local Uzbek cascade or Groq; none → polite message;
2. download the voice / video note into a private temp dir, ffmpeg → 16 kHz mono WAV,
   transcribe; the temp dir is removed in `finally`, whatever happens;
3. the transcript goes through the same pipeline as a text message (fast path → LLM, space
   suggestion, drafts) and is stored in `raw_inputs` with the model and its avg log-probability;
4. the "🎧 Listening…" placeholder is edited into the card(s), in the user's language, with the
   🎤 transcript line — or into a friendly error + "type it instead" hint.

Startup never fails because of STT: missing models (empty volume), a missing ffmpeg or an empty
`GROQ_API_KEY` only make an engine unavailable (`/stt_status` shows why).
"""

from __future__ import annotations

import asyncio
import contextlib
import shutil
import tempfile
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar, Final

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError
from aiogram.utils.i18n import I18n
from aiogram.utils.i18n import gettext as _
from aiohttp import ClientError
from redis.exceptions import RedisError

from app.ai.factory import create_ai_parser
from app.ai.parser import ParseStatus
from app.bot.delivery import BotTarget, deliver_draft_cards
from app.bot.i18n import create_i18n
from app.bot.routers.input_text import status_message
from app.bot.routers.input_voice import (
    heard_line,
    no_speech_text,
    too_long_text,
    voice_failed_text,
    voice_unavailable_text,
)
from app.config import APP_SLUG, get_settings
from app.db import create_engine, create_session_factory
from app.domain.enums import DEFAULT_LANGUAGE, Language, Source
from app.logging import get_logger, redact, setup_logging
from app.repositories import UserRepository
from app.services import TextInputService, VoiceMeta
from app.services.errors import NoWritableSpaceError
from app.stt.audio import AudioTooLongError, convert_to_wav
from app.stt.base import SpeechProvider, SttError, Transcript
from app.stt.engine import SttEngine, build_engine
from app.stt.status import PUBLISH_EVERY_SEC, ModelState, SttStatus, SttStatusStore, rss_mb
from app.workers.common import (
    SHUTDOWN_WAIT_SEC,
    STT_QUEUE,
    close_worker_resources,
    create_fx_context,
    redis_settings,
)

log = get_logger(__name__)

# Download + ffmpeg + both models for a 60 s message stays far below this on a modern CPU.
TRANSCRIBE_TIMEOUT_SEC: Final = 240
JOB_TIMEOUT_SEC: Final = 300
# Own prefix: leftovers of other programs in the temp directory are never touched.
TMP_PREFIX: Final = f"{APP_SLUG}-stt-"
# Outcomes counted as failures in the status (the rest are normal answers to the user).
FAILED: Final = frozenset({"error", "unavailable"})


def utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass(slots=True)
class SttRuntime:
    """The loaded engine + counters, published to Redis for the bot and `/stt_status`."""

    engine: SttEngine
    store: SttStatusStore
    started_at: datetime
    max_jobs: int = 1
    jobs_ok: int = 0
    jobs_failed: int = 0
    last_error: str | None = None
    last_error_at: datetime | None = None

    def record(self, outcome: str) -> None:
        if outcome in FAILED:
            self.jobs_failed += 1
        else:
            self.jobs_ok += 1

    def record_error(self, message: str) -> None:
        self.last_error = redact(message)[:300]
        self.last_error_at = utcnow()

    def snapshot(self) -> SttStatus:
        engine = self.engine
        return SttStatus(
            started_at=self.started_at,
            updated_at=utcnow(),
            models=[
                ModelState(
                    role=slot.role.value,
                    name=slot.name,
                    backend=slot.backend,
                    loaded=slot.loaded,
                    lazy=slot.lazy,
                    error=slot.error,
                )
                for slot in engine.slots
            ],
            local_ready=engine.local_ready,
            groq_ready=engine.groq_ready,
            groq_model=engine.groq_model,
            ffmpeg=engine.ffmpeg_ok,
            routes=engine.routes(),
            rss_mb=rss_mb(),
            max_jobs=self.max_jobs,
            jobs_ok=self.jobs_ok,
            jobs_failed=self.jobs_failed,
            last_error=self.last_error,
            last_error_at=self.last_error_at,
        )

    async def publish(self) -> None:
        try:
            await self.store.publish(self.snapshot())
        except (RedisError, OSError) as exc:
            log.warning("stt.status_publish_failed", error=str(exc)[:200])


async def _publish_loop(runtime: SttRuntime) -> None:
    while True:
        await asyncio.sleep(PUBLISH_EVERY_SEC)
        await runtime.publish()


def _language(code: str) -> Language:
    try:
        return Language(code)
    except ValueError:
        return DEFAULT_LANGUAGE


async def _reply(target: BotTarget, text: str) -> None:
    """Edit the placeholder into `text`; a failing send is logged, never raised."""
    try:
        await target.replace_placeholder(text, None)
    except TelegramAPIError as exc:
        log.info("stt.reply_failed", error=type(exc).__name__)


def remove_leftover_audio(tmp_root: Path | None = None) -> int:
    """Delete audio directories of jobs that were killed before their `finally` ran. Called at
    start and shutdown, when no job of this (single) worker process is running."""
    root = tmp_root or Path(tempfile.gettempdir())
    leftovers = list(root.glob(f"{TMP_PREFIX}*"))
    for path in leftovers:
        shutil.rmtree(path, ignore_errors=True)
    if leftovers:
        log.warning("stt.leftover_audio_removed", count=len(leftovers))
    return len(leftovers)


async def transcribe_file(
    bot: Bot,
    provider: SpeechProvider,
    file_id: str,
    language: Language,
    *,
    max_duration_sec: int,
    tmp_root: Path | None = None,
) -> Transcript:
    """Download → WAV → text. Audio exists on disk only inside this call."""
    workdir = Path(tempfile.mkdtemp(prefix=TMP_PREFIX, dir=tmp_root))
    try:
        source = workdir / "input"
        await bot.download(file_id, destination=source)
        wav = workdir / "audio.wav"
        await convert_to_wav(source, wav, max_duration_sec=max_duration_sec)
        async with asyncio.timeout(TRANSCRIBE_TIMEOUT_SEC):
            return await provider.transcribe(wav, language=language.value)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


async def _run_job(
    ctx: dict[str, Any],
    runtime: SttRuntime,
    bot: Bot,
    target: BotTarget,
    *,
    file_id: str,
    user_id: int,
    language: Language,
    kind: str,
) -> str:
    i18n: I18n = ctx["i18n"]
    provider = runtime.engine.provider_for(language)
    if provider is None:
        log.warning("stt.unavailable", language=language.value, routes=runtime.engine.routes())
        await _reply(target, voice_unavailable_text())
        return "unavailable"

    settings = get_settings()
    try:
        transcript = await transcribe_file(
            bot,
            provider,
            file_id,
            language,
            max_duration_sec=settings.stt_max_duration_sec,
            tmp_root=ctx.get("tmp_root"),
        )
    except AudioTooLongError as exc:
        log.info("stt.too_long", duration=round(exc.duration_sec, 1), kind=kind)
        await _reply(target, too_long_text(settings.stt_max_duration_sec))
        return "too_long"
    except (SttError, TelegramAPIError, ClientError, TimeoutError) as exc:
        error = redact(f"{type(exc).__name__}: {exc}")
        log.error("stt.transcribe_failed", provider=provider.name, kind=kind, error=error[:300])
        runtime.record_error(error)
        await _reply(target, voice_failed_text())
        return "error"
    log.info(
        "stt.transcribed",
        model=transcript.model,
        tried=list(transcript.tried),
        escalated=transcript.escalated,
        avg_logprob=transcript.avg_logprob,
        no_speech_prob=transcript.no_speech_prob,
        duration=round(transcript.duration_sec, 1),
        latency_ms=transcript.latency_ms,
        chars=len(transcript.text),
        kind=kind,
    )
    if transcript.is_empty:
        await _reply(target, no_speech_text())
        return "no_speech"

    async with ctx["session_factory"]() as session:
        user = await UserRepository(session).get(user_id)
        if user is None:
            log.warning("stt.user_gone", user_id=user_id)
            return "no_user"
        fx = ctx.get("fx")
        service = TextInputService(
            session, ctx["ai_parser"], fx=fx.service(session) if fx is not None else None
        )
        with i18n.use_locale(user.language.value):  # the user may have switched language
            try:
                result = await service.handle(
                    user,
                    transcript.text,
                    source=Source.VOICE,
                    voice=VoiceMeta(transcript.model, transcript.avg_logprob),
                )
            except NoWritableSpaceError:
                await _reply(
                    target,
                    _("🔒 You can only view your spaces — there is nowhere to add a record."),
                )
                return "no_space"
            if result.status is not ParseStatus.OK:
                await session.commit()  # the transcript is kept, like a text message
                await _reply(
                    target, status_message(result.status) + "\n" + heard_line(transcript.text)
                )
                return result.status.value
            await deliver_draft_cards(target, result.drafts, user, session, fx)
            await session.commit()
    return "ok"


async def transcribe(
    ctx: dict[str, Any],
    file_id: str,
    user_id: int,
    chat_id: int,
    message_id: int,
    lang: str = DEFAULT_LANGUAGE.value,
    kind: str = "voice",
) -> str:
    """Voice / video note → transcript → draft card(s) in place of the placeholder message."""
    bot: Bot | None = ctx.get("bot")
    if bot is None:
        log.warning("stt.skipped", reason="no BOT_TOKEN")
        return "no_bot"
    runtime: SttRuntime = ctx["stt"]
    i18n: I18n = ctx["i18n"]
    language = _language(lang)
    target = BotTarget(bot, chat_id, message_id)
    started = time.monotonic()
    with i18n.context(), i18n.use_locale(language.value):
        try:
            outcome = await _run_job(
                ctx,
                runtime,
                bot,
                target,
                file_id=file_id,
                user_id=user_id,
                language=language,
                kind=kind,
            )
        except Exception as exc:  # last resort: the user must never be left with "Listening…"
            log.exception("stt.job_failed", user_id=user_id)
            runtime.record_error(f"{type(exc).__name__}: {exc}")
            await _reply(target, voice_failed_text())
            outcome = "error"
    runtime.record(outcome)
    await runtime.publish()
    log.info(
        "stt.job_done",
        outcome=outcome,
        user_id=user_id,
        ms=round((time.monotonic() - started) * 1000),
    )
    return outcome


async def stt_heartbeat(ctx: dict[str, Any]) -> str:
    """Proves the STT queue works end to end."""
    return "stt:pong"


async def on_startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    setup_logging(settings.log_level, json=settings.is_prod)
    remove_leftover_audio()
    ctx["engine"] = create_engine(settings)
    ctx["session_factory"] = create_session_factory(ctx["engine"])
    token = settings.bot_token.get_secret_value()
    ctx["bot"] = (
        Bot(token=token, default=DefaultBotProperties(parse_mode=ParseMode.HTML)) if token else None
    )
    ctx["i18n"] = create_i18n()
    ctx["ai_parser"] = create_ai_parser(settings, ctx["redis"])
    ctx["fx"], ctx["http"] = create_fx_context(settings, ctx["redis"])
    engine = await build_engine(settings)
    runtime = SttRuntime(
        engine=engine,
        store=SttStatusStore(ctx["redis"]),
        started_at=utcnow(),
        max_jobs=settings.stt_max_jobs,
    )
    ctx["stt"] = runtime
    await runtime.publish()
    ctx["status_task"] = asyncio.create_task(_publish_loop(runtime))
    log.info(
        "worker_stt.started",
        models_dir=settings.stt_models_dir,
        routes=engine.routes(),
        max_jobs=settings.stt_max_jobs,
        secondary_lazy=settings.stt_secondary_lazy,
    )


async def on_shutdown(ctx: dict[str, Any]) -> None:
    task: asyncio.Task[None] | None = ctx.get("status_task")
    if task is not None:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
    runtime: SttRuntime | None = ctx.get("stt")
    if runtime is not None:
        with contextlib.suppress(RedisError, OSError):
            await runtime.store.clear()  # the bot stops offering voice right away
    await close_worker_resources(ctx)
    remove_leftover_audio(ctx.get("tmp_root"))
    log.info("worker_stt.stopped")


class WorkerSettings:
    functions: ClassVar[list[Any]] = [transcribe, stt_heartbeat]
    queue_name = STT_QUEUE
    redis_settings = redis_settings(get_settings())
    max_jobs = get_settings().stt_max_jobs
    job_timeout = JOB_TIMEOUT_SEC
    # arq would keep the arguments (user, chat and file id) in Redis for an hour; nobody reads them.
    keep_result = 0
    job_completion_wait = SHUTDOWN_WAIT_SEC
    on_startup = on_startup
    on_shutdown = on_shutdown
