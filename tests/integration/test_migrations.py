"""The Alembic migrations build exactly the schema the models describe, and downgrade cleanly."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import Connection, inspect, make_url, text
from sqlalchemy.ext.asyncio import create_async_engine

from alembic import command
from app.models import Base
from tests.conftest import TEST_DATABASE_URL, _ensure_database, _unavailable

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
_TEST_URL = make_url(TEST_DATABASE_URL)
MIGRATIONS_DB_URL = _TEST_URL.set(database=f"{_TEST_URL.database}_migrations").render_as_string(
    hide_password=False
)


def _alembic_config() -> Config:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    config.set_main_option("sqlalchemy.url", MIGRATIONS_DB_URL)
    return config


def _diff(conn: Connection) -> list[Any]:
    context = MigrationContext.configure(conn, opts={"compare_type": True})
    return list(compare_metadata(context, Base.metadata))


def _tables(conn: Connection) -> set[str]:
    return set(inspect(conn).get_table_names())


async def test_upgrade_matches_models_and_downgrade_is_clean() -> None:
    try:
        await _ensure_database(MIGRATIONS_DB_URL)
    except Exception as exc:
        _unavailable("Postgres", exc)
    engine = create_async_engine(MIGRATIONS_DB_URL)
    config = _alembic_config()
    try:
        async with engine.begin() as conn:  # start from scratch
            await conn.execute(text("DROP SCHEMA public CASCADE"))
            await conn.execute(text("CREATE SCHEMA public"))

        # alembic/env.py runs its own event loop, so drive it from a worker thread.
        await asyncio.to_thread(command.upgrade, config, "head")
        async with engine.connect() as conn:
            assert await conn.run_sync(_diff) == [], "models and migrations differ"
            assert {
                "users",
                "spaces",
                "memberships",
                "categories",
                "raw_inputs",
                "drafts",
                "transactions",
                "space_hints",
            } <= await conn.run_sync(_tables)

        await asyncio.to_thread(command.downgrade, config, "base")
        async with engine.connect() as conn:
            assert await conn.run_sync(_tables) == {"alembic_version"}

        await asyncio.to_thread(command.upgrade, config, "head")  # and up again
    finally:
        await engine.dispose()
