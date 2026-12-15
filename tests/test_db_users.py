import asyncio
from datetime import UTC, datetime

import pytest

from db import crud
from services import clients, finance, users
from services.errors import InvalidInput


async def test_same_user_writes_one_after_another(ctx, other):
    """Ikki jarayon bir vaqtda "Aziz" desa, bitta mijoz yaratiladi."""
    found = await asyncio.gather(*(clients.add_client(c, "Aziz") for c in (ctx, ctx, ctx, other)))
    assert sorted(f["created"] for f in found) == [False, False, True, True]


async def test_nul_character_is_dropped(ctx):
    await users.save_exchange(ctx, "a\x00b", "c")
    assert (await users.get_history(ctx))[0]["user"] == "ab"


async def test_transaction_rolls_back(ctx):
    with pytest.raises(RuntimeError):
        async with ctx.db.transaction() as conn:
            await crud.insert(conn, "clients", 1, {"name": "X", "created_at": ctx.stamp})
            raise RuntimeError
    async with ctx.db.read() as conn:
        assert await crud.list_rows(conn, "clients", 1) == []


async def test_parallel_writes_all_saved(ctx):
    await asyncio.gather(*(finance.add_expense(ctx, 1000, "ovqat") for _ in range(20)))
    assert (await finance.get_summary(ctx, ctx.today, ctx.today))["expense"] == 20_000


async def test_crud_rejects_unknown_names(ctx):
    async with ctx.db.read() as conn:
        with pytest.raises(ValueError):
            await crud.list_rows(conn, "users; DROP TABLE users", 1)
        with pytest.raises(ValueError):
            await crud.update(conn, "clients", 1, 1, {"name = 'x' --": 1})


async def test_settings(ctx):
    assert await users.get_settings(ctx) == {
        "name": "Videograf", "tz": "Asia/Tashkent", "brief_time": "08:00", "brief_enabled": True, "calls_enabled": False,
        "language": "uz",
        "modules": {"finance": True, "tasks": True, "equipment": True, "files": True, "templates": True},
    }
    changed = await users.update_settings(ctx, name="Ali", brief_time="7:30", brief_enabled=False)
    assert (changed["name"], changed["brief_time"], changed["brief_enabled"]) == ("Ali", "07:30", False)
    for bad in ({"brief_time": "25:00"}, {"tz": "Mars/Olympus"}, {"tz": "../etc"}, {}, {"language": "fr"},
                {"modules": {"yoq": False}}, {"modules": {"files": 0}}):
        with pytest.raises(InvalidInput):
            await users.update_settings(ctx, **bad)


async def test_reopening_keeps_settings_and_uses_user_timezone(ctx):
    await users.update_settings(ctx, tz="America/New_York", name="Ali")
    # UTC 02:00: Toshkentda 13-dekabr, Nyu-Yorkda hali 12-dekabr
    again = await users.open_context(ctx.db, 1, datetime(2026, 12, 13, 2, 0, tzinfo=UTC), name="Yangi")
    assert again.today.isoformat() == "2026-12-12"
    assert (await users.get_settings(again))["name"] == "Ali"


async def test_history_keeps_last_12_and_resets(ctx, other):
    for i in range(15):
        await users.save_exchange(ctx, f"savol {i}", f"javob {i}")
    await users.save_exchange(other, "boshqa", "boshqa")
    history = await users.get_history(ctx)
    assert [h["user"] for h in history] == [f"savol {i}" for i in range(3, 15)]
    await users.reset_history(ctx)
    assert await users.get_history(ctx) == []
    assert len(await users.get_history(other)) == 1
