"""Which engine transcribes a voice message (CLAUDE.md §4.1).

The user's language picks the preferred engine (`STT_UZ_PROVIDER`, `STT_EN_PROVIDER`). If it is
not available, the only fallbacks are:

* Uzbek: local models missing → Groq (whisper-large-v3 knows Uzbek, just less well), and
  Groq preferred but without a key → local models;
* English: Groq preferred but without a key → local models only if `STT_EN_PROVIDER=local` was
  chosen explicitly (the local models are Uzbek fine-tunes, so English never falls back to them).

`None` means "voice is not available for this user right now" — the bot says so politely.
"""

from __future__ import annotations

from enum import StrEnum

from app.config import Settings
from app.domain.enums import Language


class Engine(StrEnum):
    LOCAL = "local"
    GROQ = "groq"


def preferred_engine(language: Language, settings: Settings) -> Engine:
    choice = settings.stt_uz_provider if language is Language.UZ else settings.stt_en_provider
    return Engine(choice)


def resolve_engine(
    language: Language, preferred: Engine, *, local_ready: bool, groq_ready: bool
) -> Engine | None:
    ready = {Engine.LOCAL: local_ready, Engine.GROQ: groq_ready}
    if ready[preferred]:
        return preferred
    if preferred is Engine.LOCAL and groq_ready:
        return Engine.GROQ
    if preferred is Engine.GROQ and language is Language.UZ and local_ready:
        return Engine.LOCAL
    return None
