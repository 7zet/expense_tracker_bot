"""Application configuration (pydantic-settings, read from env / .env)."""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Project name. Keep it here only, so a rename is a one-line change.
APP_NAME = "Expense Tracker with AI"
# Identifier-safe slug (queue prefixes, health payload, DB defaults).
APP_SLUG = "expense_tracker"
# Used when GEMINI_MODEL is empty. Stable, fastest/cheapest Gemini text model per Google's
# model list (https://ai.google.dev/gemini-api/docs/models, checked 2026-12-10).
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"


class Environment(StrEnum):
    DEV = "dev"
    PROD = "prod"
    TEST = "test"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- general
    app_env: Environment = Environment.DEV
    log_level: str = "INFO"
    default_timezone: str = "Asia/Tashkent"
    default_currency: str = "UZS"

    # --- telegram
    bot_token: SecretStr = SecretStr("")
    bot_username: str = ""
    admin_tg_id: int | None = None
    # Updates (messages, taps) per user and minute; a burst of 100 forwards must still fit.
    bot_rate_limit_per_minute: int = Field(default=120, ge=1)

    # --- infrastructure
    database_url: str = (
        "postgresql+asyncpg://expense_tracker:expense_tracker@localhost:55432/expense_tracker"
    )
    redis_url: str = "redis://localhost:56379/0"
    db_echo: bool = False

    # --- web
    webapp_url: str = ""
    api_base_url: str = ""
    # Mini App initData older than this is rejected (Telegram signs it when the app opens).
    webapp_auth_max_age_sec: int = Field(default=86_400, ge=60)

    # Mini App API requests per user and minute (opening the dashboard takes about five).
    api_rate_limit_per_minute: int = Field(default=120, ge=1)

    # --- AI
    ai_features_enabled: bool = True
    gemini_api_key: SecretStr = SecretStr("")
    gemini_model: str = DEFAULT_GEMINI_MODEL
    gemini_timeout_sec: float = Field(default=20.0, gt=0)
    gemini_max_attempts: int = Field(default=3, ge=1, le=10)
    # Per-user LLM call limits (Redis fixed windows).
    llm_rate_limit_per_minute: int = Field(default=6, ge=1)
    llm_rate_limit_per_day: int = Field(default=200, ge=1)
    # Largest photo / image document sent to the vision model (Bot API downloads cap at 20 MB).
    image_max_mb: int = Field(default=10, ge=1, le=20)

    # --- forwarded bank / card notifications
    # Forwards arriving within this many seconds of each other are shown on one summary card
    # ("Save all" / "Review one by one"); 0 = every forward gets its own cards right away.
    forward_batch_window_sec: float = Field(default=3.0, ge=0, le=30)

    # --- drafts / transactions
    draft_ttl_hours: int = Field(default=24, ge=1)
    undo_window_minutes: int = Field(default=10, ge=1)

    # --- exchange rates
    cbu_rates_url: str = "https://cbu.uz/uz/arkhiv-kursov-valyut/json/"
    frankfurter_rates_url: str = "https://api.frankfurter.dev/v2/providers/cbu/rates"
    fx_http_timeout_sec: float = Field(default=8.0, gt=0)
    # Consecutive failed scheduled fetches (both sources down) before the admin is alerted.
    fx_alert_after_failures: int = Field(default=3, ge=1)

    # --- speech-to-text
    groq_api_key: SecretStr = SecretStr("")
    groq_stt_model: str = "whisper-large-v3"
    groq_timeout_sec: float = Field(default=30.0, gt=0)
    groq_max_retries: int = Field(default=2, ge=0, le=5)
    stt_uz_provider: Literal["local", "groq"] = "local"
    stt_en_provider: Literal["local", "groq"] = "groq"
    stt_models_dir: str = "/models"
    stt_primary_model: str = "rubaistt_v2_medium-ct2-int8"
    stt_secondary_model: str = "buzzasr-uzbek-ct2-int8"
    stt_cascade_threshold: float = -0.6
    # A primary result whose no-speech probability is above this also goes to the secondary.
    stt_no_speech_threshold: float = Field(default=0.6, ge=0, le=1)
    stt_secondary_lazy: bool = False
    stt_max_jobs: int = Field(default=2, ge=1)
    stt_max_duration_sec: int = Field(default=60, ge=1)
    # Voice messages per user (checked by the bot before a job is queued).
    stt_rate_limit_per_minute: int = Field(default=4, ge=1)
    stt_rate_limit_per_day: int = Field(default=100, ge=1)

    @field_validator("admin_tg_id", mode="before")
    @classmethod
    def _empty_str_is_none(cls, value: object) -> object:
        # `ADMIN_TG_ID=` (empty, as in .env.example) means "not set".
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("gemini_model", mode="after")
    @classmethod
    def _default_model(cls, value: str) -> str:
        # `GEMINI_MODEL=` (empty) falls back to the recommended default.
        return value.strip() or DEFAULT_GEMINI_MODEL

    @field_validator("bot_username", mode="after")
    @classmethod
    def _normalize_username(cls, value: str) -> str:
        # Accept "@name", "t.me/name" or "https://t.me/name"; store the bare username.
        value = value.strip().rstrip("/")
        for prefix in ("https://", "http://", "t.me/", "telegram.me/", "@"):
            value = value.removeprefix(prefix)
        return value

    @property
    def is_prod(self) -> bool:
        return self.app_env is Environment.PROD

    @property
    def image_max_bytes(self) -> int:
        return self.image_max_mb * 1024 * 1024

    @property
    def groq_configured(self) -> bool:
        """Groq speech-to-text is usable (an API key is set)."""
        return bool(self.groq_api_key.get_secret_value().strip())

    @property
    def llm_configured(self) -> bool:
        """AI parsing is usable: features enabled and a Gemini API key present."""
        return self.ai_features_enabled and bool(self.gemini_api_key.get_secret_value().strip())


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
