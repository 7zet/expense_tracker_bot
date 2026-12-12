"""Sozlamalar .env fayldan o'qiladi."""

import os
from dataclasses import dataclass

from dotenv import load_dotenv


@dataclass(frozen=True)
class Config:
    telegram_token: str
    anthropic_api_key: str
    claude_model: str
    openai_api_key: str
    transcribe_model: str
    db_path: str
    default_tz: str
    allowed_users: frozenset[int]


def load_config() -> Config:
    load_dotenv()
    allowed = os.getenv("ALLOWED_USERS", "")
    return Config(
        telegram_token=os.getenv("TELEGRAM_TOKEN", ""),
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", ""),
        claude_model=os.getenv("CLAUDE_MODEL") or "claude-sonnet-5-5",
        openai_api_key=os.getenv("OPENAI_API_KEY", ""),
        transcribe_model=os.getenv("TRANSCRIBE_MODEL") or "gpt-transcribe",
        db_path=os.getenv("DB_PATH") or "data/bot.db",
        default_tz=os.getenv("DEFAULT_TZ") or "Asia/Tashkent",
        allowed_users=frozenset(int(x) for x in allowed.split(",") if x.strip()),
    )
