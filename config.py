"""Sozlamalar .env fayldan o'qiladi."""

import logging
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True)
class Config:
    telegram_token: str
    anthropic_api_key: str
    claude_model: str
    openai_api_key: str
    transcribe_model: str
    database_url: str
    backup_dir: Path
    default_tz: str
    allowed_users: frozenset[int]
    owner_id: int | None


def load_config() -> Config:
    load_dotenv()
    allowed = os.getenv("ALLOWED_USERS", "")
    return Config(
        telegram_token=os.getenv("TELEGRAM_TOKEN", ""),
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", ""),
        claude_model=os.getenv("CLAUDE_MODEL") or "claude-sonnet-5-5",
        openai_api_key=os.getenv("OPENAI_API_KEY", ""),
        transcribe_model=os.getenv("TRANSCRIBE_MODEL") or "gpt-transcribe",
        database_url=os.getenv("DATABASE_URL") or "postgresql://bot:bot@localhost:5432/bot",
        backup_dir=Path(os.getenv("BACKUP_DIR") or "data/backups"),
        default_tz=os.getenv("DEFAULT_TZ") or "Asia/Tashkent",
        allowed_users=frozenset(int(x) for x in allowed.split(",") if x.strip()),
        owner_id=int(os.getenv("OWNER_ID") or 0) or None,
    )


def setup_logging() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for noisy in ("httpx", "httpx2", "aiogram.event", "apscheduler", "alembic"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
