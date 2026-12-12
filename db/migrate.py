"""Sxemani yangilash. Mavjud bazada migratsiyadan oldin zaxira nusxa olinadi."""

import logging
from datetime import datetime
from pathlib import Path

import psycopg
from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import NullPool, create_engine

from db.backup import backup

log = logging.getLogger(__name__)

LOCK = 7_000_001  # bot va worker bir vaqtda yonsa, faqat bittasi migratsiya qiladi


def engine(url: str):
    return create_engine("postgresql+psycopg://", creator=lambda: psycopg.connect(url), poolclass=NullPool)


def migrate(url: str, backup_dir: Path, now: datetime) -> str:
    """Yakuniy versiyani qaytaradi. Migratsiya yiqilsa, baza avvalgi holatida qoladi."""
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).parent / "migrations").replace("%", "%%"))
    config.attributes["url"] = url
    head = ScriptDirectory.from_config(config).get_current_head()
    with psycopg.connect(url, autocommit=True) as guard:
        guard.execute("SELECT pg_advisory_lock(%s, 0)", (LOCK,))
        with engine(url).connect() as conn:
            current = MigrationContext.configure(conn).get_current_revision()
        if current == head:
            return head
        if current is not None:
            log.info("migratsiyadan oldingi nusxa: %s", backup(url, backup_dir, now))
        command.upgrade(config, "head")
    log.info("baza yangilandi: %s -> %s", current, head)
    return head
