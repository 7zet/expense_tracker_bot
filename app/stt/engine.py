"""The STT worker's set of providers: built once at startup, never crashing.

Missing models (empty `/models` volume), a missing `faster-whisper`, a missing ffmpeg or an empty
`GROQ_API_KEY` only make the matching engine unavailable; the reason is kept for `/stt_status`
and the bot tells users voice is not available instead of failing.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path

from app.config import Settings
from app.domain.enums import Language
from app.logging import get_logger
from app.stt.audio import ffmpeg_available
from app.stt.base import LocalModel, SpeechProvider
from app.stt.cascade import CascadeProvider
from app.stt.groq_provider import GroqWhisperProvider
from app.stt.hf import TransformersWhisperProvider
from app.stt.local import LocalWhisperProvider
from app.stt.models import SPECS, Backend, ModelLocation, ModelSpec, Role, locate_model
from app.stt.routing import Engine, preferred_engine, resolve_engine

log = get_logger(__name__)


@dataclass(slots=True)
class ModelSlot:
    """One local model: where it is, whether it is loaded, or why it is not available."""

    role: Role
    name: str
    provider: LocalModel | None = None
    error: str | None = None
    lazy: bool = False

    @property
    def backend(self) -> str | None:
        return self.provider.backend if self.provider is not None else None

    @property
    def loaded(self) -> bool:
        return self.provider is not None and self.provider.loaded


class SttEngine:
    def __init__(
        self,
        *,
        local: SpeechProvider | None,
        groq: SpeechProvider | None,
        preferred: dict[Language, Engine],
        slots: list[ModelSlot] | None = None,
        ffmpeg_ok: bool = True,
        groq_model: str = "",
    ) -> None:
        self.local = local
        self.groq = groq
        self.preferred = preferred
        self.slots = slots or []
        self.ffmpeg_ok = ffmpeg_ok
        self.groq_model = groq_model

    @property
    def local_ready(self) -> bool:
        return self.local is not None and self.ffmpeg_ok

    @property
    def groq_ready(self) -> bool:
        return self.groq is not None and self.ffmpeg_ok

    def engine_for(self, language: Language) -> Engine | None:
        return resolve_engine(
            language,
            self.preferred[language],
            local_ready=self.local_ready,
            groq_ready=self.groq_ready,
        )

    def provider_for(self, language: Language) -> SpeechProvider | None:
        engine = self.engine_for(language)
        if engine is Engine.LOCAL:
            return self.local
        if engine is Engine.GROQ:
            return self.groq
        return None

    def routes(self) -> dict[str, str]:
        return {
            lang.value: (engine.value if (engine := self.engine_for(lang)) else "unavailable")
            for lang in Language
        }


def make_local_provider(
    name: str, location: ModelLocation, spec: ModelSpec, *, num_workers: int
) -> LocalModel:
    if location.backend is Backend.CTRANSLATE2:
        return LocalWhisperProvider(
            name, location.path, decode=spec.decode, num_workers=num_workers
        )
    return TransformersWhisperProvider(name, location.path, decode=spec.decode)


async def _prepare_slot(role: Role, name: str, settings: Settings, *, load_now: bool) -> ModelSlot:
    spec = SPECS[role]
    slot = ModelSlot(role=role, name=name, lazy=not load_now)
    location = locate_model(Path(settings.stt_models_dir), name, spec)
    if location is None:
        slot.error = f"not found in {settings.stt_models_dir} (run `make stt-models`)"
        log.warning("stt.model_missing", role=role.value, model=name, dir=settings.stt_models_dir)
        return slot
    provider = make_local_provider(name, location, spec, num_workers=settings.stt_max_jobs)
    if load_now:
        try:
            await asyncio.to_thread(provider.load)
        except Exception as exc:  # ImportError, corrupt files, out of memory...
            slot.error = f"failed to load: {type(exc).__name__}: {exc}"[:300]
            log.exception("stt.model_load_failed", role=role.value, model=name)
            return slot
        log.info("stt.model_loaded", role=role.value, model=name, backend=provider.backend)
    if location.backend is Backend.TRANSFORMERS:
        log.warning("stt.model_fallback", role=role.value, model=name, path=str(location.path))
    slot.provider = provider
    return slot


async def build_engine(settings: Settings) -> SttEngine:
    """Locate and load the local models, set up Groq. Never raises."""
    primary = await _prepare_slot(Role.PRIMARY, settings.stt_primary_model, settings, load_now=True)
    secondary = await _prepare_slot(
        Role.SECONDARY,
        settings.stt_secondary_model,
        settings,
        load_now=not settings.stt_secondary_lazy,
    )
    local: SpeechProvider | None
    if primary.provider is not None:
        local = CascadeProvider(
            primary.provider,
            secondary.provider,
            threshold=settings.stt_cascade_threshold,
            max_no_speech=settings.stt_no_speech_threshold,
        )
    else:
        local = secondary.provider  # the heavy model alone is still better than nothing
    groq: SpeechProvider | None = None
    if settings.groq_configured:
        groq = GroqWhisperProvider(
            settings.groq_api_key.get_secret_value().strip(),
            settings.groq_stt_model,
            timeout_sec=settings.groq_timeout_sec,
            max_retries=settings.groq_max_retries,
        )
    ffmpeg_ok = ffmpeg_available()
    if not ffmpeg_ok:
        log.error("stt.ffmpeg_missing")
    engine = SttEngine(
        local=local,
        groq=groq,
        preferred={lang: preferred_engine(lang, settings) for lang in Language},
        slots=[primary, secondary],
        ffmpeg_ok=ffmpeg_ok,
        groq_model=settings.groq_stt_model,
    )
    log.info(
        "stt.engine_ready",
        routes=engine.routes(),
        local=local.name if local is not None else None,
        groq=groq.name if groq is not None else None,
    )
    return engine
