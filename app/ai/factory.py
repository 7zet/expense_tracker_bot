"""Builds the configured LLM provider. Missing key / disabled AI → None (never a crash)."""

from __future__ import annotations

from redis.asyncio import Redis

from app.ai.gemini import GeminiProvider
from app.ai.parser import AIParser
from app.ai.provider import LLMProvider
from app.ai.rate_limit import Limit, RateLimiter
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


def create_ai_parser(settings: Settings, redis: Redis) -> AIParser:
    """LLM provider (None without a key / with AI disabled) + per-user Redis rate limit.
    Used by the bot and by the STT worker (voice transcripts go through the same parser)."""
    limiter = RateLimiter(
        redis,
        [
            Limit(settings.llm_rate_limit_per_minute, 60),
            Limit(settings.llm_rate_limit_per_day, 24 * 3600),
        ],
    )
    return AIParser(create_llm_provider(settings), limiter)
