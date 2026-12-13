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
    webapp_url: str = ""  # bo'sh bo'lsa, botda ilova tugmalari chiqmaydi
    session_secret: str = ""
    initdata_max_age: int = 3600
    cors_origins: tuple[str, ...] = ()
    webapp_dir: Path = Path("webapp/dist")


def _webapp_url(value: str) -> str:
    """Telegram https bo'lmagan manzilli tugmani rad etadi va xabarning o'zi ham bormay qoladi."""
    url = value.strip().rstrip("/")
    if url and not url.startswith("https://"):
        logging.getLogger("config").warning("WEBAPP_URL https:// bilan boshlanishi kerak: ilova tugmalari chiqmaydi")
        return ""
    return url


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
        webapp_url=_webapp_url(os.getenv("WEBAPP_URL") or ""),
        session_secret=os.getenv("API_SESSION_SECRET", ""),
        initdata_max_age=int(os.getenv("INITDATA_MAX_AGE") or 3600),
        cors_origins=tuple(x.strip() for x in os.getenv("CORS_ORIGINS", "").split(",") if x.strip()),
        webapp_dir=Path(os.getenv("WEBAPP_DIR") or "webapp/dist"),
    )


def setup_logging() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for noisy in ("httpx", "httpx2", "aiogram.event", "apscheduler", "alembic"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
