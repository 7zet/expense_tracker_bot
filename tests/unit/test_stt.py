"""app/stt without real models: cascade decisions, routing, engine building, providers with
fake SDKs, worker status (CLAUDE.md §4). Real inference is in tests marked `stt`."""

from __future__ import annotations

import sys
import wave
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import groq
import httpx
import pytest

from app.bot.routers.admin import stt_status_text
from app.config import Settings
from app.domain.enums import Language
from app.stt.base import Segment, SttError, Transcript, join_segments
from app.stt.cascade import CascadeProvider, better, is_confident
from app.stt.engine import SttEngine, build_engine
from app.stt.groq_provider import GroqWhisperProvider
from app.stt.hf import TransformersWhisperProvider, read_wav_samples
from app.stt.local import LocalWhisperProvider
from app.stt.models import BUZZASR, RUBAISTT, Backend, hf_fallback_dir, locate_model
from app.stt.routing import Engine, preferred_engine, resolve_engine
from app.stt.status import ModelState, SttStatus, SttStatusStore, rss_mb

AUDIO = Path("audio.wav")


def result(
    text: str = "taksi yigirma besh ming",
    *,
    model: str = "primary",
    logprob: float | None = -0.2,
    no_speech: float | None = 0.01,
) -> Transcript:
    return Transcript(
        text=text,
        model=model,
        language="uz",
        avg_logprob=logprob,
        no_speech_prob=no_speech,
        tried=(model,),
    )


class FakeSpeech:
    def __init__(self, name: str, answer: Transcript | Exception) -> None:
        self._name = name
        self.answer = answer
        self.calls: list[tuple[Path, str]] = []

    @property
    def name(self) -> str:
        return self._name

    async def transcribe(self, audio: Path, *, language: str) -> Transcript:
        self.calls.append((audio, language))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def settings(**overrides: Any) -> Settings:
    return Settings(_env_file=None, **overrides)


def write_wav(path: Path, seconds: float = 1.0, *, rate: int = 16_000, channels: int = 1) -> Path:
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(b"\x00\x00" * channels * int(rate * seconds))
    return path


# --------------------------------------------------------------------------- segments
def test_join_segments_weights_logprob_by_tokens_and_takes_lowest_no_speech() -> None:
    text, avg, no_speech = join_segments(
        [
            Segment(" obed  qildim ", avg_logprob=-0.1, no_speech_prob=0.02, tokens=3),
            Segment("qirq besh ming", avg_logprob=-0.5, no_speech_prob=0.4, tokens=1),
            Segment("   ", avg_logprob=-3.0, no_speech_prob=0.9, tokens=5),  # blank: ignored
        ]
    )
    assert text == "obed qildim qirq besh ming"
    assert avg == pytest.approx((-0.1 * 3 - 0.5) / 4)
    assert no_speech == 0.02


def test_join_segments_without_speech() -> None:
    assert join_segments([]) == ("", None, 1.0)
    assert join_segments([Segment("hi")]) == ("hi", None, None)


# --------------------------------------------------------------------------- cascade rules
@pytest.mark.parametrize(
    ("transcript", "confident"),
    [
        (result(logprob=-0.2), True),
        (result(logprob=-0.6), True),  # threshold is inclusive
        (result(logprob=-0.61), False),
        (result(no_speech=0.7), False),
        (result(text="  "), False),
        (result(logprob=None, no_speech=None), True),  # nothing to judge by
    ],
)
def test_is_confident(transcript: Transcript, confident: bool) -> None:
    assert is_confident(transcript, threshold=-0.6, max_no_speech=0.6) is confident


def test_better_prefers_text_then_logprob_and_ties_keep_the_first() -> None:
    a, b = result(model="a", logprob=-0.9), result(model="b", logprob=-0.4)
    assert better(a, b).model == "b"
    assert better(b, a).model == "b"
    assert better(result(model="a"), result(model="b")).model == "a"
    assert better(result(text="", model="a", logprob=0), b).model == "b"
    assert better(a, result(model="b", logprob=None)).model == "a"


async def test_cascade_confident_primary_skips_secondary() -> None:
    primary = FakeSpeech("rubaistt", result(model="rubaistt", logprob=-0.3))
    secondary = FakeSpeech("buzzasr", result(model="buzzasr", logprob=-0.1))
    cascade = CascadeProvider(primary, secondary, threshold=-0.6, max_no_speech=0.6)

    out = await cascade.transcribe(AUDIO, language="uz")

    assert out.model == "rubaistt"
    assert not out.escalated
    assert out.tried == ("rubaistt",)
    assert secondary.calls == []
    assert primary.calls == [(AUDIO, "uz")]
    assert cascade.name == "cascade(rubaistt→buzzasr)"


@pytest.mark.parametrize(
    "unsure",
    [
        result(model="rubaistt", logprob=-1.2),
        result(model="rubaistt", logprob=-0.1, no_speech=0.9),
        result(model="rubaistt", text=""),
    ],
)
async def test_cascade_unsure_primary_asks_secondary_and_keeps_the_better(
    unsure: Transcript,
) -> None:
    secondary = FakeSpeech("buzzasr", result(model="buzzasr", logprob=-0.5))
    cascade = CascadeProvider(
        FakeSpeech("rubaistt", unsure), secondary, threshold=-0.6, max_no_speech=0.6
    )
    out = await cascade.transcribe(AUDIO, language="uz")
    assert out.escalated
    assert out.tried == ("rubaistt", "buzzasr")
    expected = better(unsure, secondary.answer)  # type: ignore[arg-type]
    assert out.model == expected.model


async def test_cascade_keeps_primary_when_secondary_is_worse() -> None:
    cascade = CascadeProvider(
        FakeSpeech("rubaistt", result(model="rubaistt", logprob=-0.8)),
        FakeSpeech("buzzasr", result(model="buzzasr", logprob=-1.5)),
        threshold=-0.6,
        max_no_speech=0.6,
    )
    out = await cascade.transcribe(AUDIO, language="uz")
    assert (out.model, out.escalated) == ("rubaistt", True)


async def test_cascade_secondary_failure_returns_primary() -> None:
    cascade = CascadeProvider(
        FakeSpeech("rubaistt", result(model="rubaistt", logprob=-2.0)),
        FakeSpeech("buzzasr", SttError("oom")),
        threshold=-0.6,
        max_no_speech=0.6,
    )
    out = await cascade.transcribe(AUDIO, language="uz")
    assert out.model == "rubaistt"
    assert out.tried == ("rubaistt", "buzzasr")


async def test_cascade_primary_failure_goes_to_secondary() -> None:
    cascade = CascadeProvider(
        FakeSpeech("rubaistt", SttError("broken")),
        FakeSpeech("buzzasr", result(model="buzzasr")),
        threshold=-0.6,
        max_no_speech=0.6,
    )
    out = await cascade.transcribe(AUDIO, language="uz")
    assert (out.model, out.escalated, out.tried) == ("buzzasr", True, ("rubaistt", "buzzasr"))


async def test_cascade_without_secondary() -> None:
    lonely = CascadeProvider(
        FakeSpeech("rubaistt", result(model="rubaistt", logprob=-3.0)),
        None,
        threshold=-0.6,
        max_no_speech=0.6,
    )
    assert lonely.name == "rubaistt"
    assert (await lonely.transcribe(AUDIO, language="uz")).model == "rubaistt"
    failing = CascadeProvider(
        FakeSpeech("rubaistt", SttError("x")), None, threshold=-0.6, max_no_speech=0.6
    )
    with pytest.raises(SttError):
        await failing.transcribe(AUDIO, language="uz")


# --------------------------------------------------------------------------- routing
def test_preferred_engine_follows_config() -> None:
    default = settings()
    assert preferred_engine(Language.UZ, default) is Engine.LOCAL
    assert preferred_engine(Language.EN, default) is Engine.GROQ
    swapped = settings(stt_uz_provider="groq", stt_en_provider="local")
    assert preferred_engine(Language.UZ, swapped) is Engine.GROQ
    assert preferred_engine(Language.EN, swapped) is Engine.LOCAL


@pytest.mark.parametrize(
    ("language", "preferred", "local", "groq_ok", "expected"),
    [
        (Language.UZ, Engine.LOCAL, True, True, Engine.LOCAL),
        (Language.UZ, Engine.LOCAL, False, True, Engine.GROQ),  # empty volume → Groq
        (Language.UZ, Engine.LOCAL, False, False, None),
        (Language.UZ, Engine.GROQ, True, False, Engine.LOCAL),  # no key → local
        (Language.EN, Engine.GROQ, True, True, Engine.GROQ),
        (Language.EN, Engine.GROQ, True, False, None),  # never English on Uzbek models
        (Language.EN, Engine.LOCAL, True, False, Engine.LOCAL),  # explicit choice
        (Language.EN, Engine.LOCAL, False, True, Engine.GROQ),
    ],
)
def test_resolve_engine(
    language: Language, preferred: Engine, local: bool, groq_ok: bool, expected: Engine | None
) -> None:
    assert resolve_engine(language, preferred, local_ready=local, groq_ready=groq_ok) is expected


def test_engine_routes_and_providers() -> None:
    local, remote = FakeSpeech("local", result()), FakeSpeech("groq", result())
    preferred = {Language.UZ: Engine.LOCAL, Language.EN: Engine.GROQ}
    engine = SttEngine(local=local, groq=remote, preferred=preferred)
    assert engine.provider_for(Language.UZ) is local
    assert engine.provider_for(Language.EN) is remote
    assert engine.routes() == {"uz": "local", "en": "groq"}

    no_models = SttEngine(local=None, groq=remote, preferred=preferred)
    assert no_models.provider_for(Language.UZ) is remote
    no_ffmpeg = SttEngine(local=local, groq=remote, preferred=preferred, ffmpeg_ok=False)
    assert no_ffmpeg.routes() == {"uz": "unavailable", "en": "unavailable"}
    assert no_ffmpeg.provider_for(Language.UZ) is None


# --------------------------------------------------------------------------- models on disk
def test_locate_model(tmp_path: Path) -> None:
    assert locate_model(tmp_path, "rubaistt-ct2", RUBAISTT) is None
    fallback = hf_fallback_dir(tmp_path, RUBAISTT)
    fallback.mkdir(parents=True)
    (fallback / "config.json").write_text("{}")
    assert fallback.name == "islomov__rubaistt_v2_medium"
    located = locate_model(tmp_path, "rubaistt-ct2", RUBAISTT)
    assert located is not None
    assert located.backend is Backend.TRANSFORMERS
    converted = tmp_path / "rubaistt-ct2"
    converted.mkdir()
    (converted / "model.bin").write_bytes(b"")
    located = locate_model(tmp_path, "rubaistt-ct2", RUBAISTT)
    assert located is not None
    assert (located.backend, located.path) == (Backend.CTRANSLATE2, converted)


def test_model_card_decode_settings() -> None:
    assert (RUBAISTT.decode.beam_size, RUBAISTT.decode.repetition_penalty) == (1, 1.0)
    assert BUZZASR.decode.beam_size == 1
    assert BUZZASR.decode.repetition_penalty == 1.2
    assert BUZZASR.decode.no_repeat_ngram_size == 3


async def test_build_engine_without_models_never_crashes(tmp_path: Path) -> None:
    engine = await build_engine(settings(stt_models_dir=str(tmp_path)))
    assert engine.local is None
    assert engine.groq is None
    assert engine.routes() == {"uz": "unavailable", "en": "unavailable"}
    assert [slot.role.value for slot in engine.slots] == ["primary", "secondary"]
    assert all(slot.error and "make stt-models" in slot.error for slot in engine.slots)


async def test_build_engine_routes_uzbek_to_groq_when_models_are_missing(tmp_path: Path) -> None:
    engine = await build_engine(settings(stt_models_dir=str(tmp_path), groq_api_key="gsk_test"))
    if not engine.ffmpeg_ok:
        pytest.skip("ffmpeg is not installed")
    assert isinstance(engine.groq, GroqWhisperProvider)
    assert engine.routes() == {"uz": "groq", "en": "groq"}


def _fake_models(root: Path, *names: str) -> None:
    for name in names:
        (root / name).mkdir()
        (root / name / "model.bin").write_bytes(b"")


async def test_build_engine_loads_primary_and_keeps_secondary_lazy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_models(tmp_path, "p", "s")
    loaded: list[str] = []
    monkeypatch.setattr(LocalWhisperProvider, "load", lambda self: loaded.append(self.name))
    engine = await build_engine(
        settings(
            stt_models_dir=str(tmp_path),
            stt_primary_model="p",
            stt_secondary_model="s",
            stt_secondary_lazy=True,
        )
    )
    assert loaded == ["p"]  # the secondary waits for its first use
    assert isinstance(engine.local, CascadeProvider)
    assert engine.local.threshold == -0.6
    primary, secondary = engine.slots
    assert (primary.backend, secondary.lazy, secondary.error) == ("ctranslate2", True, None)
    assert isinstance(engine.local.secondary, LocalWhisperProvider)
    assert engine.local.secondary.decode == BUZZASR.decode


async def test_build_engine_survives_a_model_that_fails_to_load(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_models(tmp_path, "p", "s")

    def load(self: LocalWhisperProvider) -> None:
        if self.name == "p":
            raise ImportError("No module named 'faster_whisper'")

    monkeypatch.setattr(LocalWhisperProvider, "load", load)
    engine = await build_engine(
        settings(stt_models_dir=str(tmp_path), stt_primary_model="p", stt_secondary_model="s")
    )
    primary, secondary = engine.slots
    assert primary.error is not None
    assert "faster_whisper" in primary.error
    assert engine.local is secondary.provider  # the heavy model alone still serves Uzbek


# --------------------------------------------------------------------------- local provider
@pytest.fixture
def fake_faster_whisper(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    class WhisperModel:
        def __init__(self, path: str, **kwargs: Any) -> None:
            calls.append({"init": path, **kwargs})

        def transcribe(self, audio: str, **kwargs: Any) -> tuple[Any, Any]:
            calls.append({"audio": audio, **kwargs})
            segments = iter(
                [
                    SimpleNamespace(
                        text=" taksi", avg_logprob=-0.2, no_speech_prob=0.05, tokens=[1, 2]
                    ),
                    SimpleNamespace(
                        text=" 25 ming", avg_logprob=-0.4, no_speech_prob=0.1, tokens=[3, 4]
                    ),
                ]
            )
            return segments, SimpleNamespace(duration=3.5)

    module = ModuleType("faster_whisper")
    module.WhisperModel = WhisperModel  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "faster_whisper", module)
    return calls


async def test_local_provider_uses_model_card_settings(
    fake_faster_whisper: list[dict[str, Any]], tmp_path: Path
) -> None:
    provider = LocalWhisperProvider("buzzasr", tmp_path, decode=BUZZASR.decode, num_workers=2)
    assert not provider.loaded
    out = await provider.transcribe(tmp_path / "a.wav", language="uz")

    init, call = fake_faster_whisper
    assert init["init"] == str(tmp_path)
    assert (init["device"], init["compute_type"], init["num_workers"]) == ("cpu", "int8", 2)
    assert init["local_files_only"] is True
    assert call["language"] == "uz"
    assert (call["beam_size"], call["temperature"]) == (1, 0.0)
    assert (call["repetition_penalty"], call["no_repeat_ngram_size"]) == (1.2, 3)
    assert call["condition_on_previous_text"] is False
    assert provider.loaded
    assert out.text == "taksi 25 ming"
    assert out.avg_logprob == pytest.approx(-0.3)
    assert (out.no_speech_prob, out.duration_sec, out.model) == (0.05, 3.5, "buzzasr")

    provider.load()  # idempotent: no second WhisperModel
    assert sum("init" in c for c in fake_faster_whisper) == 1


async def test_local_provider_wraps_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(sys.modules, "faster_whisper", None)  # import fails
    provider = LocalWhisperProvider("rubaistt", tmp_path)
    with pytest.raises(SttError, match="rubaistt"):
        await provider.transcribe(tmp_path / "a.wav", language="uz")


# --------------------------------------------------------------------------- transformers fallback
def test_transformers_fallback_reads_mono_wav_only(tmp_path: Path) -> None:
    frames, rate = read_wav_samples(write_wav(tmp_path / "a.wav", 0.5))
    assert (len(frames), rate) == (16_000, 16_000)
    with pytest.raises(SttError, match="mono"):
        read_wav_samples(write_wav(tmp_path / "b.wav", 0.5, channels=2))
    provider = TransformersWhisperProvider("rubaistt-hf", tmp_path)
    assert (provider.backend, provider.loaded) == ("transformers", False)


# --------------------------------------------------------------------------- groq
class FakeTranscriptions:
    def __init__(self, response: Any = None, error: Exception | None = None) -> None:
        self.response = response
        self.error = error
        self.kwargs: dict[str, Any] = {}

    async def create(self, **kwargs: Any) -> Any:
        self.kwargs = kwargs
        if self.error is not None:
            raise self.error
        return self.response


def groq_client(transcriptions: FakeTranscriptions) -> Any:
    return SimpleNamespace(audio=SimpleNamespace(transcriptions=transcriptions))


async def test_groq_provider_reads_verbose_json(tmp_path: Path) -> None:
    from groq.types.audio import Transcription

    response = Transcription.model_validate(
        {
            "text": " Coffee three dollars.",
            "duration": 2.4,
            "segments": [
                {
                    "text": " Coffee three dollars.",
                    "avg_logprob": -0.25,
                    "no_speech_prob": 0.01,
                    "tokens": [1, 2, 3],
                }
            ],
        }
    )
    api = FakeTranscriptions(response)
    provider = GroqWhisperProvider("key", "whisper-large-v3", client=groq_client(api))
    out = await provider.transcribe(write_wav(tmp_path / "a.wav"), language="en")

    assert api.kwargs["model"] == "whisper-large-v3"
    assert api.kwargs["language"] == "en"
    assert api.kwargs["response_format"] == "verbose_json"
    assert api.kwargs["temperature"] == 0.0
    assert api.kwargs["file"][0] == "a.wav"
    assert (out.text, out.avg_logprob, out.no_speech_prob) == ("Coffee three dollars.", -0.25, 0.01)
    assert (out.duration_sec, out.model) == (2.4, "groq:whisper-large-v3")


async def test_groq_provider_plain_text_answer_and_errors(tmp_path: Path) -> None:
    from groq.types.audio import Transcription

    audio = write_wav(tmp_path / "a.wav", 1.5)
    api = FakeTranscriptions(Transcription(text="Taxi  twenty"))
    out = await GroqWhisperProvider("k", "m", client=groq_client(api)).transcribe(
        audio, language="en"
    )
    assert (out.text, out.avg_logprob, out.duration_sec) == ("Taxi twenty", None, 1.5)

    request = httpx.Request("POST", "https://api.groq.com")
    error = groq.APIConnectionError(request=request)
    failing = GroqWhisperProvider("k", "m", client=groq_client(FakeTranscriptions(error=error)))
    with pytest.raises(SttError, match="APIConnectionError"):
        await failing.transcribe(audio, language="en")


def test_groq_client_gets_timeout_and_retries() -> None:
    provider = GroqWhisperProvider("gsk_x", "whisper-large-v3", timeout_sec=12, max_retries=3)
    assert provider.client.max_retries == 3
    assert provider.client.timeout == 12


# --------------------------------------------------------------------------- status
class FakeRedis:
    def __init__(self) -> None:
        self.data: dict[str, Any] = {}
        self.ttl: dict[str, int] = {}

    async def set(self, key: str, value: Any, ex: int | None = None) -> None:
        self.data[key] = value
        if ex is not None:
            self.ttl[key] = ex

    async def get(self, key: str) -> Any:
        return self.data.get(key)

    async def delete(self, key: str) -> None:
        self.data.pop(key, None)


def full_status(now: datetime) -> SttStatus:
    return SttStatus(
        host="stt-1",
        pid=7,
        started_at=now - timedelta(hours=2, minutes=5),
        updated_at=now - timedelta(seconds=20),
        models=[
            ModelState(role="primary", name="rubaistt", backend="ctranslate2", loaded=True),
            ModelState(role="secondary", name="buzzasr", backend="ctranslate2", lazy=True),
        ],
        local_ready=True,
        groq_ready=False,
        groq_model="whisper-large-v3",
        routes={"uz": "local", "en": "unavailable"},
        rss_mb=1834.4,
        max_jobs=2,
        jobs_ok=5,
        jobs_failed=1,
        last_error="SttError: <boom>",
        last_error_at=now - timedelta(minutes=3),
    )


async def test_status_store_round_trip_and_expiry() -> None:
    redis = FakeRedis()
    store = SttStatusStore(redis)
    assert await store.read() is None
    status = full_status(datetime.now(UTC))
    await store.publish(status)
    assert await store.read() == status
    assert next(iter(redis.ttl.values())) == 180
    redis.data[next(iter(redis.data))] = b"{not json"
    assert await store.read() is None
    await store.clear()
    assert redis.data == {}


def test_rss_is_measured() -> None:
    value = rss_mb()
    assert value is not None
    assert value > 0


def test_stt_status_text() -> None:
    now = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
    text = stt_status_text(full_status(now), 3, now)
    assert "updated 20s ago" in text
    assert "up 2h 5m" in text
    assert "Memory (RSS): 1834 MB" in text
    assert "primary: <code>rubaistt</code> — loaded (ctranslate2)" in text
    assert "secondary: <code>buzzasr</code> — not loaded yet (lazy, ctranslate2)" in text
    assert "groq: off (no GROQ_API_KEY)" in text
    assert "Routes: en → unavailable, uz → local" in text
    assert "Queue: 3 waiting" in text
    assert "Jobs: 5 ok, 1 failed" in text
    assert "SttError: &lt;boom&gt;" in text  # escaped

    down = stt_status_text(None, None, now)
    assert "not running" in down
    assert "Queue: unknown" in down


async def test_stt_status_command_and_admin_filter(monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import AsyncMock, MagicMock

    from redis.exceptions import ConnectionError as RedisConnectionError

    from app.bot.filters import IsAdmin
    from app.bot.routers import admin
    from app.bot.voice import VoiceInput

    redis = FakeRedis()
    store = SttStatusStore(redis)
    await store.publish(full_status(datetime.now(UTC)))
    queue_redis = MagicMock()
    queue_redis.zcard = AsyncMock(return_value=2)
    message = MagicMock()
    message.answer = AsyncMock()
    voice = VoiceInput(queue=MagicMock(), status=store, redis=queue_redis)
    await admin.cmd_stt_status(message, voice)
    assert "Queue: 2 waiting" in message.answer.await_args.args[0]

    queue_redis.zcard = AsyncMock(side_effect=RedisConnectionError("down"))
    await admin.cmd_stt_status(message, voice)
    assert "Queue: unknown" in message.answer.await_args.args[0]
    await admin.cmd_stt_status(message, None)
    assert "not configured" in message.answer.await_args.args[0]

    monkeypatch.setattr("app.bot.filters.get_settings", lambda: settings(admin_tg_id=99))
    assert await IsAdmin()(SimpleNamespace(from_user=SimpleNamespace(id=99)))  # type: ignore[arg-type]
    assert not await IsAdmin()(SimpleNamespace(from_user=SimpleNamespace(id=1)))  # type: ignore[arg-type]
    monkeypatch.setattr("app.bot.filters.get_settings", lambda: settings())
    assert not await IsAdmin()(SimpleNamespace(from_user=SimpleNamespace(id=99)))  # type: ignore[arg-type]
