"""Qo'ng'iroq qiladigan akkauntning kirish ma'lumoti. Faqat data/ ichida turadi: git va image'ga tushmaydi.
Bu papkani olgan odam akkauntga kira oladi."""

import json
import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Account:
    api_id: int
    api_hash: str
    session: Path  # Telethon fayli (.session). Unda tanish foydalanuvchilar ham saqlanadi


def folder() -> Path:
    return Path(os.getenv("CALLS_DIR") or "data/qongiroq")


def load(path: Path) -> Account | None:
    """None: akkaunt hali ulanmagan."""
    file, session = path / "akkaunt.json", path / "akkaunt.session"
    if not file.exists() or not session.exists():
        return None
    data = json.loads(file.read_text())
    return Account(int(data["api_id"]), data["api_hash"], session)


def save(path: Path, api_id: int, api_hash: str) -> None:
    file = path / "akkaunt.json"
    file.touch(mode=0o600)
    file.chmod(0o600)
    file.write_text(json.dumps({"api_id": api_id, "api_hash": api_hash}))
