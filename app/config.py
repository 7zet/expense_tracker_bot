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

    # --- infrastructure
    database_url: str = (
        "postgresql+asyncpg://expense_tracker:expense_tracker@localhost:55432/expense_tracker"
    )
    redis_url: str = "redis://localhost:56379/0"
    db_echo: bool = False

    # --- web
    webapp_url: str = ""
    api_base_url: str = ""

    # --- AI
    ai_features_enabled: bool = True
    gemini_api_key: SecretStr = SecretStr("")
    gemini_model: str = ""

    # --- speech-to-text
    groq_api_key: SecretStr = SecretStr("")
    groq_stt_model: str = "whisper-large-v3"
    stt_uz_provider: Literal["local", "groq"] = "local"
    stt_en_provider: Literal["local", "groq"] = "groq"
    stt_models_dir: str = "/models"
    stt_primary_model: str = "rubaistt_v2_medium-ct2-int8"
    stt_secondary_model: str = "buzzasr-uzbek-ct2-int8"
    stt_cascade_threshold: float = -0.6
    stt_secondary_lazy: bool = False
    stt_max_jobs: int = Field(default=2, ge=1)
    stt_max_duration_sec: int = Field(default=60, ge=1)

    @field_validator("admin_tg_id", mode="before")
    @classmethod
    def _empty_str_is_none(cls, value: object) -> object:
        # `ADMIN_TG_ID=` (empty, as in .env.example) means "not set".
        return None if isinstance(value, str) and not value.strip() else value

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


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
