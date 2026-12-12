"""Phase 6: voice / video note handler (bot side) and the `transcribe` worker task, against the
real DB, with fake STT providers and a fake Bot."""

from __future__ import annotations

import shutil
import wave
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from itertools import count
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import EditMessageText
from aiogram.utils.i18n import I18n
from aiohttp import ClientConnectionError
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.fake import FakeProvider
from app.ai.parser import AIParser
from app.ai.schemas import LLMTransaction
from app.bot.routers import input_voice
from app.bot.voice import VoiceInput
from app.domain.enums import DraftStatus, Language, Source, SpaceType
from app.models import Draft, RawInput, User
from app.services import DraftPayload, SpaceService
from app.stt.audio import AudioTooLongError
from app.stt.base import SttError, Transcript
from app.stt.engine import SttEngine
from app.stt.routing import Engine
from app.stt.status import SttStatus, SttStatusStore
from app.workers import stt as stt_worker
from app.workers.common import STT_QUEUE, TRANSCRIBE_JOB
from tests.integration.factories import make_onboarded_user, make_user
from tests.integration.test_phase2_handlers import buttons, make_message

pytestmark = pytest.mark.integration

_ids = count(7000)


@pytest.fixture
def ctx(i18n: I18n) -> Iterator[I18n]:
    with i18n.context(), i18n.use_locale("uz"):
        yield i18n


# =========================================================================== bot handler
class FakeQueue:
    def __init__(self, error: Exception | None = None) -> None:
        self.jobs: list[tuple[str, dict[str, Any]]] = []
        self.error = error

    async def enqueue_job(self, function: str, *args: Any, **kwargs: Any) -> Any:
        if self.error is not None:
            raise self.error
        self.jobs.append((function, kwargs))
        return SimpleNamespace(job_id="j1")


class FakeLimiter:
    def __init__(self, allowed: bool = True) -> None:
        self.allowed = allowed
        self.hits: list[int] = []

    async def hit(self, user_id: int) -> bool:
        self.hits.append(user_id)
        return self.allowed


def worker_status(*, local: bool = True, groq: bool = False) -> SttStatus:
    now = datetime.now(UTC)
    return SttStatus(started_at=now, updated_at=now, local_ready=local, groq_ready=groq)


async def voice_input(
    redis: Redis,
    status: SttStatus | None = None,
    *,
    queue: FakeQueue | None = None,
    limiter: FakeLimiter | None = None,
) -> VoiceInput:
    store = SttStatusStore(redis)
    if status is not None:
        await store.publish(status)
    return VoiceInput(
        queue=queue or FakeQueue(),
        status=store,
        limiter=limiter,  # type: ignore[arg-type]
    )


def voice_message(duration: int = 5, *, video_note: bool = False) -> MagicMock:
    message = make_message()
    media = SimpleNamespace(file_id="voice-file", duration=duration, file_size=12_000)
    message.voice = None if video_note else media
    message.video_note = media if video_note else None
    placeholders: list[MagicMock] = []

    async def answer(*args: object, **kwargs: object) -> MagicMock:
        sent = MagicMock()
        sent.chat = SimpleNamespace(id=42)
        sent.message_id = next(_ids)
        sent.edit_text = AsyncMock()
        placeholders.append(sent)
        return sent

    message.answer = AsyncMock(side_effect=answer)
    message.sent = placeholders
    return message


async def send_voice(
    message: MagicMock, user: User, session: AsyncSession, voice: VoiceInput | None
) -> None:
    handler = input_voice.on_video_note if message.video_note else input_voice.on_voice
    await handler(message, user, session, voice)


def answered(message: MagicMock) -> str:
    return str(message.answer.await_args.args[0])


async def test_voice_is_queued_with_a_listening_placeholder(
    db_session: AsyncSession, redis: Redis, ctx: I18n
) -> None:
    user = await make_onboarded_user(db_session)
    queue, limiter = FakeQueue(), FakeLimiter()
    message = voice_message()
    await send_voice(
        message,
        user,
        db_session,
        await voice_input(redis, worker_status(), queue=queue, limiter=limiter),
    )

    assert answered(message) == "🎧 Tinglayapman…"
    [(function, kwargs)] = queue.jobs
    placeholder = message.sent[0]
    assert function == TRANSCRIBE_JOB == stt_worker.transcribe.__name__
    assert kwargs == {
        "file_id": "voice-file",
        "user_id": user.id,
        "chat_id": 42,
        "message_id": placeholder.message_id,
        "lang": "uz",
        "kind": "voice",
        "_queue_name": STT_QUEUE,
    }
    assert limiter.hits == [user.id]


async def test_video_note_is_queued_too(db_session: AsyncSession, redis: Redis, ctx: I18n) -> None:
    user = await make_onboarded_user(db_session)
    queue = FakeQueue()
    await send_voice(
        voice_message(video_note=True),
        user,
        db_session,
        await voice_input(redis, worker_status(), queue=queue),
    )
    assert queue.jobs[0][1]["kind"] == "video_note"


async def test_long_voice_is_refused_before_queueing(
    db_session: AsyncSession, redis: Redis, ctx: I18n
) -> None:
    user = await make_onboarded_user(db_session)
    queue = FakeQueue()
    message = voice_message(duration=61)
    await send_voice(
        message, user, db_session, await voice_input(redis, worker_status(), queue=queue)
    )
    assert "juda uzun" in answered(message)
    assert "60" in answered(message)
    assert queue.jobs == []


@pytest.mark.parametrize(
    ("language", "status", "queued"),
    [
        ("uz", None, False),  # worker not running
        ("uz", worker_status(local=False, groq=False), False),  # empty volume, no key
        ("uz", worker_status(local=False, groq=True), True),  # Uzbek falls back to Groq
        ("en", worker_status(local=True, groq=False), False),  # English needs Groq
        ("en", worker_status(local=False, groq=True), True),
    ],
)
async def test_routing_by_language_and_availability(
    db_session: AsyncSession,
    redis: Redis,
    i18n: I18n,
    language: str,
    status: SttStatus | None,
    queued: bool,
) -> None:
    user = await make_onboarded_user(db_session, language_code=language)
    queue = FakeQueue()
    message = voice_message()
    with i18n.context(), i18n.use_locale(language):
        await send_voice(message, user, db_session, await voice_input(redis, status, queue=queue))
    assert bool(queue.jobs) is queued
    if not queued:
        assert "🎤" in answered(message)
        assert "taksi 25k" in answered(message)  # "type it instead" hint


async def test_voice_without_stt_context_or_onboarding(db_session: AsyncSession, ctx: I18n) -> None:
    user = await make_onboarded_user(db_session)
    message = voice_message()
    await send_voice(message, user, db_session, None)
    assert "Ovozli xabarlar hozircha ishlamayapti" in answered(message)

    newbie = await make_user(db_session)
    message = voice_message()
    await send_voice(message, newbie, db_session, None)
    assert "/start" in answered(message)


async def test_voice_rate_limit(db_session: AsyncSession, redis: Redis, ctx: I18n) -> None:
    user = await make_onboarded_user(db_session)
    queue = FakeQueue()
    message = voice_message()
    await send_voice(
        message,
        user,
        db_session,
        await voice_input(redis, worker_status(), queue=queue, limiter=FakeLimiter(allowed=False)),
    )
    assert answered(message).startswith("⏳")
    assert queue.jobs == []


async def test_voice_from_a_viewer_only_user(
    db_session: AsyncSession, redis: Redis, ctx: I18n, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import DraftService

    user = await make_onboarded_user(db_session)
    monkeypatch.setattr(DraftService, "writable_spaces", AsyncMock(return_value=[]))
    queue = FakeQueue()
    message = voice_message()
    await send_voice(
        message, user, db_session, await voice_input(redis, worker_status(), queue=queue)
    )
    assert answered(message).startswith("🔒")
    assert queue.jobs == []


async def test_enqueue_failure_edits_the_placeholder(
    db_session: AsyncSession, redis: Redis, ctx: I18n
) -> None:
    user = await make_onboarded_user(db_session)
    message = voice_message()
    queue = FakeQueue(error=RedisConnectionError("down"))
    await send_voice(
        message, user, db_session, await voice_input(redis, worker_status(), queue=queue)
    )
    edited = message.sent[0].edit_text.await_args.args[0]
    assert edited.startswith("⚠️")


# =========================================================================== worker task
class FakeBot:
    """Records downloads, edits and sends; `download` writes a few bytes to the destination."""

    def __init__(self, *, edit_error: Exception | None = None) -> None:
        self.downloads: list[Path] = []
        self.edits: list[dict[str, Any]] = []
        self.sent: list[dict[str, Any]] = []
        self.edit_error = edit_error

    async def download(self, file: str, destination: Path, **kwargs: Any) -> None:
        self.downloads.append(Path(destination))
        Path(destination).write_bytes(b"OggS fake voice")

    async def edit_message_text(self, **kwargs: Any) -> None:
        if self.edit_error is not None:
            raise self.edit_error
        self.edits.append(kwargs)

    async def send_message(self, chat_id: int, text: str, **kwargs: Any) -> SimpleNamespace:
        message_id = next(_ids)
        self.sent.append({"chat_id": chat_id, "text": text, "message_id": message_id, **kwargs})
        return SimpleNamespace(chat=SimpleNamespace(id=chat_id), message_id=message_id)

    def last_text(self) -> str:
        return str(self.edits[-1]["text"]) if self.edits else str(self.sent[-1]["text"])


class FakeSpeech:
    def __init__(self, answer: Transcript | Exception) -> None:
        self.answer = answer
        self.audio: list[Path] = []

    @property
    def name(self) -> str:
        return "fake-stt"

    async def transcribe(self, audio: Path, *, language: str) -> Transcript:
        self.audio.append(audio)
        assert audio.exists()  # the WAV exists only during the call
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def heard(text: str, *, model: str = "rubaistt_v2_medium-ct2-int8") -> Transcript:
    return Transcript(text=text, model=model, language="uz", avg_logprob=-0.31, duration_sec=3)


async def fake_convert(src: Path, dst: Path, **kwargs: Any) -> float:
    assert src.read_bytes().startswith(b"OggS")
    with wave.open(str(dst), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16_000)
        wav.writeframes(b"\x00\x00" * 16_000)
    return 1.0


@pytest.fixture(autouse=True)
def _no_ffmpeg_needed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stt_worker, "convert_to_wav", fake_convert)


def worker_ctx(
    session: AsyncSession,
    i18n: I18n,
    redis: Redis,
    tmp_path: Path,
    *,
    provider: FakeSpeech | None,
    bot: FakeBot | None = None,
    parser: AIParser | None = None,
) -> dict[str, Any]:
    @asynccontextmanager
    async def session_factory() -> AsyncIterator[AsyncSession]:
        yield session  # the test's session (its commits only release savepoints)

    preferred = {Language.UZ: Engine.LOCAL, Language.EN: Engine.LOCAL}
    engine = SttEngine(local=provider, groq=None, preferred=preferred)
    runtime = stt_worker.SttRuntime(
        engine=engine, store=SttStatusStore(redis), started_at=datetime.now(UTC)
    )
    return {
        "bot": bot or FakeBot(),
        "i18n": i18n,
        "session_factory": session_factory,
        "ai_parser": parser or AIParser(None, None),
        "fx": None,
        "stt": runtime,
        "tmp_root": tmp_path,
    }


async def run_job(ctx: dict[str, Any], user: User, *, lang: str = "uz") -> str:
    return await stt_worker.transcribe(
        ctx, "voice-file", user.id, chat_id=42, message_id=555, lang=lang
    )


async def drafts_of(session: AsyncSession, user: User) -> list[Draft]:
    return list(
        await session.scalars(select(Draft).where(Draft.user_id == user.id).order_by(Draft.id))
    )


async def raw_of(session: AsyncSession, user: User) -> list[RawInput]:
    return list(await session.scalars(select(RawInput).where(RawInput.user_id == user.id)))


async def test_transcribe_turns_the_placeholder_into_a_card(
    db_session: AsyncSession, redis: Redis, i18n: I18n, tmp_path: Path
) -> None:
    user = await make_onboarded_user(db_session)
    provider = FakeSpeech(heard("taksi 25 ming"))
    ctx = worker_ctx(db_session, i18n, redis, tmp_path, provider=provider)

    assert await run_job(ctx, user) == "ok"

    bot: FakeBot = ctx["bot"]
    [edit] = bot.edits
    assert (edit["chat_id"], edit["message_id"]) == (42, 555)
    assert "💸 <b>25 000 so'm</b>" in edit["text"]
    assert '🎤 "taksi 25 ming"' in edit["text"]
    assert buttons(edit["reply_markup"])[0] == "✅ Saqlash"

    [draft] = await drafts_of(db_session, user)
    assert (draft.source, draft.status, draft.message_id) == (
        Source.VOICE,
        DraftStatus.PENDING,
        555,
    )
    assert DraftPayload.model_validate(draft.payload).transcript == "taksi 25 ming"
    [raw] = await raw_of(db_session, user)
    assert (raw.source, raw.text) == (Source.VOICE, "taksi 25 ming")
    assert (raw.stt_model, raw.stt_avg_logprob) == ("rubaistt_v2_medium-ct2-int8", -0.31)
    assert draft.raw_input_id == raw.id

    # Audio existed only during processing: the private temp dir is gone.
    [downloaded] = bot.downloads
    assert not downloaded.parent.exists()
    assert list(tmp_path.iterdir()) == []
    status = await SttStatusStore(redis).read()
    assert status is not None
    assert (status.jobs_ok, status.jobs_failed) == (1, 0)


async def test_cards_are_rendered_in_the_users_language(
    db_session: AsyncSession, redis: Redis, i18n: I18n, tmp_path: Path
) -> None:
    user = await make_onboarded_user(db_session, language_code="en")
    ctx = worker_ctx(db_session, i18n, redis, tmp_path, provider=FakeSpeech(heard("coffee 3$")))
    assert await run_job(ctx, user, lang="en") == "ok"
    edit = ctx["bot"].edits[0]
    assert buttons(edit["reply_markup"])[0] == "✅ Save"
    assert '🎤 "coffee 3$"' in edit["text"]


async def test_several_records_in_one_voice(
    db_session: AsyncSession, redis: Redis, i18n: I18n, tmp_path: Path
) -> None:
    user = await make_onboarded_user(db_session)
    team = await SpaceService(db_session).create(user, name="Uy", space_type=SpaceType.TEAM)
    llm = FakeProvider(
        [
            LLMTransaction(kind="expense", amount="20000", currency="UZS", merchant="taksi"),
            LLMTransaction(kind="expense", amount="50000", currency="UZS", merchant="obed"),
        ]
    )
    ctx = worker_ctx(
        db_session,
        i18n,
        redis,
        tmp_path,
        provider=FakeSpeech(heard("uy uchun taksi yigirma ming va obed ellik ming")),
        parser=AIParser(llm, None),
    )
    assert await run_job(ctx, user) == "ok"
    bot: FakeBot = ctx["bot"]
    assert "2 ta" in bot.edits[0]["text"]  # the placeholder became the header
    assert len(bot.sent) == 2
    assert all("🎤" in sent["text"] for sent in bot.sent)
    drafts = await drafts_of(db_session, user)
    assert [d.message_id for d in drafts] == [m["message_id"] for m in bot.sent]
    assert {DraftPayload.model_validate(d.payload).space_id for d in drafts} == {team.id}


async def test_unintelligible_transcript_shows_what_was_heard(
    db_session: AsyncSession, redis: Redis, i18n: I18n, tmp_path: Path
) -> None:
    user = await make_onboarded_user(db_session)
    ctx = worker_ctx(
        db_session, i18n, redis, tmp_path, provider=FakeSpeech(heard("bugun havo juda yaxshi"))
    )
    assert await run_job(ctx, user) == "ai_unavailable"
    text = ctx["bot"].last_text()
    assert '🎤 "bugun havo juda yaxshi"' in text
    assert await drafts_of(db_session, user) == []
    [raw] = await raw_of(db_session, user)
    assert raw.text == "bugun havo juda yaxshi"


@pytest.mark.parametrize(
    ("answer", "outcome", "snippet"),
    [
        (heard("   "), "no_speech", "so'zlarni aniqlay olmadim"),
        (SttError("model crashed"), "error", "qayta ishlay olmadim"),
        (AudioTooLongError(75, 60), "too_long", "juda uzun"),
    ],
)
async def test_transcription_problems_become_friendly_messages(
    db_session: AsyncSession,
    redis: Redis,
    i18n: I18n,
    tmp_path: Path,
    answer: Transcript | Exception,
    outcome: str,
    snippet: str,
) -> None:
    user = await make_onboarded_user(db_session)
    ctx = worker_ctx(db_session, i18n, redis, tmp_path, provider=FakeSpeech(answer))
    assert await run_job(ctx, user) == outcome
    assert snippet in ctx["bot"].last_text()
    assert await drafts_of(db_session, user) == []
    assert list(tmp_path.iterdir()) == []  # cleaned up on errors too
    runtime: stt_worker.SttRuntime = ctx["stt"]
    if outcome == "error":
        assert runtime.jobs_failed == 1
        assert runtime.last_error is not None
        assert "model crashed" in runtime.last_error


async def test_no_engine_means_voice_not_available(
    db_session: AsyncSession, redis: Redis, i18n: I18n, tmp_path: Path
) -> None:
    user = await make_onboarded_user(db_session)
    ctx = worker_ctx(db_session, i18n, redis, tmp_path, provider=None)
    assert await run_job(ctx, user) == "unavailable"
    assert "ishlamayapti" in ctx["bot"].last_text()
    assert ctx["bot"].downloads == []


async def test_lost_placeholder_falls_back_to_a_new_message(
    db_session: AsyncSession, redis: Redis, i18n: I18n, tmp_path: Path
) -> None:
    user = await make_onboarded_user(db_session)
    lost = TelegramBadRequest(EditMessageText(text="x"), "message to edit not found")
    bot = FakeBot(edit_error=lost)
    ctx = worker_ctx(
        db_session, i18n, redis, tmp_path, provider=FakeSpeech(heard("non 8 ming")), bot=bot
    )
    assert await run_job(ctx, user) == "ok"
    [sent] = bot.sent
    [draft] = await drafts_of(db_session, user)
    assert "💸" in sent["text"]
    assert draft.message_id is not None
    assert draft.message_id != 555


async def test_unexpected_failure_still_answers(
    db_session: AsyncSession, redis: Redis, i18n: I18n, tmp_path: Path
) -> None:
    user = await make_onboarded_user(db_session)
    ctx = worker_ctx(db_session, i18n, redis, tmp_path, provider=FakeSpeech(heard("non 8 ming")))

    @asynccontextmanager
    async def broken() -> AsyncIterator[AsyncSession]:
        raise RuntimeError("db down")
        yield db_session  # pragma: no cover

    ctx["session_factory"] = broken
    assert await run_job(ctx, user) == "error"
    assert ctx["bot"].last_text().startswith("⚠️")


async def test_lost_connection_during_download_is_friendly(
    db_session: AsyncSession, redis: Redis, i18n: I18n, tmp_path: Path
) -> None:
    """aiohttp errors of the file download are not wrapped by aiogram."""
    user = await make_onboarded_user(db_session)
    ctx = worker_ctx(db_session, i18n, redis, tmp_path, provider=FakeSpeech(heard("x")))
    token = "1234567890:" + "AbCdEf-_12" * 4  # synthetic

    async def broken(*_args: Any, **_kwargs: Any) -> None:
        raise ClientConnectionError(f"https://api.telegram.org/file/bot{token}/voice.oga")

    ctx["bot"].download = broken
    assert await run_job(ctx, user) == "error"
    assert ctx["bot"].last_text().startswith("⚠️")
    assert token not in (ctx["stt"].last_error or "")  # shown in /stt_status
    assert list(tmp_path.iterdir()) == []


def test_finished_jobs_leave_no_user_data_in_redis() -> None:
    assert stt_worker.WorkerSettings.keep_result == 0


async def test_without_bot_token_the_job_is_skipped(
    db_session: AsyncSession, redis: Redis, i18n: I18n, tmp_path: Path
) -> None:
    user = await make_onboarded_user(db_session)
    ctx = worker_ctx(db_session, i18n, redis, tmp_path, provider=FakeSpeech(heard("x")))
    ctx["bot"] = None
    assert await run_job(ctx, user) == "no_bot"


async def test_worker_end_to_end_with_real_ffmpeg(
    db_session: AsyncSession,
    redis: Redis,
    i18n: I18n,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The real ffmpeg conversion inside the job (skipped without ffmpeg on the host)."""
    from app.stt import audio
    from tests.unit.test_stt_audio import voice_ogg

    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("ffmpeg is not installed")
    monkeypatch.setattr(stt_worker, "convert_to_wav", audio.convert_to_wav)
    sample = voice_ogg(ffmpeg, tmp_path / "sample.ogg")
    work = tmp_path / "work"
    work.mkdir()

    class OggBot(FakeBot):
        async def download(self, file: str, destination: Path, **kwargs: Any) -> None:
            self.downloads.append(Path(destination))
            Path(destination).write_bytes(sample.read_bytes())

    provider = FakeSpeech(heard("taksi 25 ming"))
    user = await make_onboarded_user(db_session)
    ctx = worker_ctx(db_session, i18n, redis, work, provider=provider, bot=OggBot())
    assert await run_job(ctx, user) == "ok"
    assert provider.audio[0].suffix == ".wav"
    assert list(work.iterdir()) == []


async def test_worker_starts_and_stops_without_models(
    redis: Redis, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.config import Settings

    settings = Settings(_env_file=None, stt_models_dir=str(tmp_path), redis_url="redis://x")
    monkeypatch.setattr(stt_worker, "get_settings", lambda: settings)
    ctx: dict[str, Any] = {"redis": redis}
    await stt_worker.on_startup(ctx)
    try:
        assert ctx["bot"] is None  # no BOT_TOKEN in these settings
        status = await SttStatusStore(redis).read()
        assert status is not None
        assert status.local_ready is False
        assert status.routes == {"uz": "unavailable", "en": "unavailable"}
        assert all(model.error for model in status.models)
    finally:
        await stt_worker.on_shutdown(ctx)
    assert await SttStatusStore(redis).read() is None
