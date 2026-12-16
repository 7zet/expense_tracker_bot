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
    openai_api_key: str
    transcribe_model: str
    database_url: str
    backup_dir: Path
    default_tz: str
    allowed_users: frozenset[int]
    owner_id: int | None
    llm_provider: str = "anthropic"
    llm_model: str = ""
    speech_model: str = "gpt-4o-mini-tts"  # qo'ng'iroqdagi ovoz, ElevenLabs bo'lmasa yoki ishlamasa
    elevenlabs_api_key: str = ""
    elevenlabs_model: str = "eleven_v4"
    elevenlabs_voice: str = "dQR1p9Ft6NUixxE7xn1l"  # Dilzoda, o'zbek diktori
    webapp_url: str = ""  # bo'sh bo'lsa, botda ilova tugmalari chiqmaydi
    session_secret: str = ""
    initdata_max_age: int = 3600
    cors_origins: tuple[str, ...] = ()
    webapp_dir: Path = Path("webapp/dist")


    @property
    def llm_key(self) -> str:
        return self.openai_api_key if self.llm_provider == "openai" else self.anthropic_api_key


def _llm() -> tuple[str, str]:
    """Provayder va model. CLAUDE_MODEL: eski nom, faqat Anthropic uchun."""
    provider = (os.getenv("LLM_PROVIDER") or "anthropic").strip().lower()
    if provider not in ("anthropic", "openai"):
        raise SystemExit("LLM_PROVIDER faqat anthropic yoki openai bo'lishi mumkin")
    model = (os.getenv("LLM_MODEL") or "").strip()
    if provider == "anthropic":
        model = model or os.getenv("CLAUDE_MODEL") or "claude-sonnet-5-5"
    return provider, model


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
    llm_provider, llm_model = _llm()
    return Config(
        telegram_token=os.getenv("TELEGRAM_TOKEN", ""),
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", ""),
        openai_api_key=os.getenv("OPENAI_API_KEY", ""),
        transcribe_model=os.getenv("TRANSCRIBE_MODEL") or "gpt-transcribe",
        database_url=os.getenv("DATABASE_URL") or "postgresql://bot:bot@localhost:5432/bot",
        backup_dir=Path(os.getenv("BACKUP_DIR") or "data/backups"),
        default_tz=os.getenv("DEFAULT_TZ") or "Asia/Tashkent",
        allowed_users=frozenset(int(x) for x in allowed.split(",") if x.strip()),
        owner_id=int(os.getenv("OWNER_ID") or 0) or None,
        speech_model=os.getenv("SPEECH_MODEL") or "gpt-4o-mini-tts",
        elevenlabs_api_key=os.getenv("ELEVENLABS_API_KEY", ""),
        elevenlabs_model=os.getenv("ELEVENLABS_MODEL") or "eleven_v4",
        elevenlabs_voice=os.getenv("ELEVENLABS_VOICE") or "dQR1p9Ft6NUixxE7xn1l",
        llm_provider=llm_provider,
        llm_model=llm_model,
        webapp_url=_webapp_url(os.getenv("WEBAPP_URL") or ""),
        session_secret=os.getenv("API_SESSION_SECRET", ""),
        initdata_max_age=int(os.getenv("INITDATA_MAX_AGE") or 3600),
        cors_origins=tuple(x.strip() for x in os.getenv("CORS_ORIGINS", "").split(",") if x.strip()),
        webapp_dir=Path(os.getenv("WEBAPP_DIR") or "webapp/dist"),
    )


def setup_logging() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for noisy in ("httpx", "httpx2", "aiogram.event", "apscheduler", "alembic", "telethon", "pytgcalls", "ntgcalls"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
