import asyncio
from datetime import timedelta

import pytest
from aiogram.exceptions import TelegramNetworkError, TelegramRetryAfter
from aiogram.methods import SendMessage

from db import crud
from services import jobs, planner, users
from tests.conftest import NOW
from tests.test_scheduler import Robot, failure


async def put(db, key="k", **kw):
    return await jobs.enqueue(db, **{"user_id": None, "kind": "x", "key": key, "run_at": NOW, "now": NOW, **kw})


async def rows(db):
    async with db.read() as conn:
        return await crud.fetch_all(conn, "SELECT * FROM jobs ORDER BY id")


async def test_same_key_is_queued_once(db, ctx, other):
    assert [await put(db), await put(db)] == [True, False]
    assert [await put(db, user_id=1), await put(db, user_id=2), await put(db, user_id=1)] == [True, True, False]


async def test_parallel_workers_never_share_a_job(db):
    for i in range(20):
        await put(db, f"k{i}")
    claimed = await asyncio.gather(*(jobs.claim(db, NOW) for _ in range(30)))
    ids = [j["id"] for j in claimed if j]
    assert len(ids) == len(set(ids)) == 20


async def test_crashed_worker_job_is_taken_again(db):
    await put(db)
    assert await jobs.claim(db, NOW)
    assert await jobs.claim(db, NOW + timedelta(minutes=14)) is None
    assert (await jobs.claim(db, NOW + timedelta(minutes=15)))["attempts"] == 2


async def test_gives_up_after_max_attempts(db):
    await put(db)
    now = NOW
    while job := await jobs.claim(db, now):
        await jobs.retry(db, job, now, "xato")
        now += timedelta(hours=1)
    (row,) = await rows(db)
    assert (row["status"], row["attempts"], row["last_error"]) == ("failed", jobs.MAX_ATTEMPTS, "xato")


async def test_old_finished_jobs_are_removed(db):
    await put(db)
    await jobs.finish(db, await jobs.claim(db, NOW), NOW)
    await jobs.clean(db, NOW + jobs.KEEP)
    assert len(await rows(db)) == 1
    await jobs.clean(db, NOW + jobs.KEEP + timedelta(seconds=1))
    assert await rows(db) == []


@pytest.fixture
def robot(db, ctx):
    return Robot(db)


async def test_restart_keeps_queue_and_records_error(db, ctx, robot):
    await planner.set_reminder(ctx, "Dori", "2026-12-12 16:00")
    robot.telegram.fail[1] = failure(TelegramNetworkError)
    await robot.at("2026-12-12 16:00")
    (row,) = await rows(db)
    assert (row["status"], row["attempts"]) == ("pending", 1) and "TelegramNetworkError" in row["last_error"]
    restarted = Robot(db)
    assert await restarted.at("2026-12-12 16:01") == ["⏰ Dori"]
    assert await restarted.at("2026-12-12 16:02") == []
    assert (await rows(db))[0]["status"] == "done"


async def test_telegram_asks_to_wait(ctx, robot):
    await planner.set_reminder(ctx, "Dori", "2026-12-12 16:00")
    robot.telegram.fail[1] = TelegramRetryAfter(SendMessage(chat_id=1, text="x"), "x", retry_after=200)
    await robot.at("2026-12-12 16:00")
    robot.telegram.fail.clear()
    assert await robot.at("2026-12-12 16:03") == []
    assert await robot.at("2026-12-12 16:04") == ["⏰ Dori"]


async def test_reminder_cancelled_while_waiting_for_retry(ctx, robot):
    reminder = await planner.set_reminder(ctx, "Dori", "2026-12-12 16:00")
    robot.telegram.fail[1] = failure(TelegramNetworkError)
    await robot.at("2026-12-12 16:00")
    robot.telegram.fail.clear()
    await planner.cancel_reminder(ctx, reminder["id"])
    assert await robot.at("2026-12-12 16:01") == []


async def test_brief_that_never_got_through_expires(db, robot):
    robot.telegram.fail[1] = failure(TelegramNetworkError)
    await robot.at("2026-12-13 08:00")
    robot.telegram.fail.clear()
    assert await robot.at("2026-12-13 11:00") == []
    assert [r["status"] for r in await rows(db) if r["kind"] == "brief"] == ["expired"]


async def test_late_evening_brief_does_not_cross_midnight(ctx, robot):
    await users.update_settings(ctx, brief_time="23:30")
    robot.telegram.fail[1] = failure(TelegramNetworkError)
    await robot.at("2026-12-13 23:30")
    robot.telegram.fail.clear()
    assert await robot.at("2026-12-14 00:10") == []


async def test_history_error_after_delivery_does_not_repeat_message(ctx, robot, monkeypatch):
    async def broken(*_):
        raise RuntimeError

    await planner.set_reminder(ctx, "Dori", "2026-12-12 16:00")
    monkeypatch.setattr("scheduler.notifier.users.save_exchange", broken)
    assert await robot.at("2026-12-12 16:00") == ["⏰ Dori"]
    assert await robot.at("2026-12-12 16:05") == []


async def test_system_job_runs_daily_and_retries(db):
    robot, runs = Robot(db), []

    async def backup(now):
        runs.append(now)
        if len(runs) == 1:
            raise OSError("disk to'la")

    robot.notifier._system = {"backup": backup}
    for moment in ("2026-12-13 06:00", "2026-12-13 06:01", "2026-12-13 20:00", "2026-12-14 05:00"):
        await robot.at(moment)
    assert len(runs) == 3  # xato, qayta urinish, ertasi kuni
