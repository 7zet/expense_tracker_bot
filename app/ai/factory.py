"""Builds the configured LLM provider. Missing key / disabled AI → None (never a crash)."""

from __future__ import annotations

from app.ai.gemini import GeminiProvider
from app.ai.provider import LLMProvider
from app.config import Settings


def create_llm_provider(settings: Settings) -> LLMProvider | None:
    if not settings.llm_configured:
        return None
    return GeminiProvider(
        api_key=settings.gemini_api_key.get_secret_value().strip(),
        model=settings.gemini_model,
        timeout_sec=settings.gemini_timeout_sec,
        max_attempts=settings.gemini_max_attempts,
    )
