from dataclasses import replace
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from db.database import Database
from services.users import open_context

TZ = ZoneInfo("Asia/Tashkent")
NOW = datetime(2026, 12, 12, 15, 0, tzinfo=TZ)  # shanba


@pytest.fixture
async def db(tmp_path):
    database = Database(tmp_path / "data" / "test.db")
    await database.migrate()
    return database


@pytest.fixture
async def ctx(db):
    return await open_context(db, 1, NOW, name="Videograf")


@pytest.fixture
async def other(db):
    return await open_context(db, 2, NOW, name="Boshqa")


def later(ctx, **delta):
    return replace(ctx, now=ctx.now + timedelta(**delta))
