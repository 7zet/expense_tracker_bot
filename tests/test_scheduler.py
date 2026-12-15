import asyncio
from datetime import datetime

import pytest
from aiogram import Bot
from aiogram.exceptions import TelegramForbiddenError, TelegramNetworkError
from aiogram.methods import SendMessage

from scheduler.notifier import Notifier, start_scheduler
from services import assets, finance, planner, projects, users
from services.users import open_context
from tests.conftest import TZ, later
from tests.test_bot import FakeTelegram


class Telegram(FakeTelegram):
    """fail: shu foydalanuvchiga yuborishda chiqadigan xato."""

    def __init__(self):
        super().__init__()
        self.fail = {}

    async def make_request(self, bot, method, timeout=None):
        if error := self.fail.get(getattr(method, "chat_id", None)):
            raise error
        return await super().make_request(bot, method, timeout)


class Robot:
    def __init__(self, db, allowed=frozenset()):
        self.telegram = Telegram()
        self.notifier = Notifier(db, Bot("1:test", session=self.telegram), allowed)

    async def at(self, moment: str) -> list[str]:
        """Shu paytdagi tick yuborgan matnlar."""
        self.telegram.calls.clear()
        await self.notifier.tick(datetime.fromisoformat(moment).replace(tzinfo=TZ))
        return self.telegram.texts


@pytest.fixture
def robot(db, ctx):
    return Robot(db)


async def project(ctx, name="Aziz", **kw):
    r = await projects.create_project(ctx, client_name=name, **{"type": "to'y", "price": 5_000_000, **kw})
    return r["project"]["id"]


# --- brif ---


async def test_empty_brief_is_short_and_sent_once(robot):
    assert await robot.at("2026-12-13 07:59") == []
    assert await robot.at("2026-12-13 08:00") == ["☀️ Xayrli tong, Videograf! Bugun rejada hech narsa yo'q."]
    assert await robot.at("2026-12-13 08:01") == []
    assert len(await robot.at("2026-12-14 08:00")) == 1


async def test_full_brief(robot, ctx):
    await project(ctx, client_phone="901234567", shoot_date="2026-12-13", shoot_time="10:00", deadline="2026-12-14")
    await planner.add_task(ctx, "Diskni olish", due_date="2026-12-13")
    (text,) = await robot.at("2026-12-13 08:00")
    for part in ("Bugun 13-dekabr, yakshanba", "10:00", "901234567", "ertaga", "Diskni olish", "1 ta, 5 000 000 so'm"):
        assert part in text


async def test_brief_catches_up_after_restart_but_not_at_night(robot):
    assert len(await robot.at("2026-12-13 10:30")) == 1
    assert await robot.at("2026-12-14 11:00") == []


async def test_brief_time_timezone_and_off(robot, ctx):
    await users.update_settings(ctx, brief_time="07:30", tz="Asia/Dubai")  # Toshkentdan 1 soat orqada
    assert await robot.at("2026-12-13 08:29") == []
    assert len(await robot.at("2026-12-13 08:30")) == 1
    await users.update_settings(ctx, brief_enabled=False)
    assert await robot.at("2026-12-14 08:30") == []


async def test_new_user_gets_no_brief_for_the_past(db, robot):
    await open_context(db, 5, datetime(2026, 12, 13, 8, 30, tzinfo=TZ), name="Yangi")
    await robot.at("2026-12-13 08:31")
    assert [c.chat_id for c in robot.telegram.named("SendMessage")] == [1]


# --- eslatma ---


async def test_reminder_on_time_once_and_in_history(robot, ctx):
    await planner.set_reminder(ctx, "Sardorga qo'ng'iroq", "2026-12-12 16:00")
    assert await robot.at("2026-12-12 15:59") == []
    assert await robot.at("2026-12-12 16:00") == ["⏰ Sardorga qo'ng'iroq"]
    assert await robot.at("2026-12-12 16:01") == []
    assert (await users.get_history(ctx))[-1] == {"user": "[avtomatik xabar]", "assistant": "⏰ Sardorga qo'ng'iroq"}


async def test_late_reminder_shows_planned_time(robot, ctx):
    await planner.set_reminder(ctx, "Dori", "2026-12-12 16:00")
    assert await robot.at("2026-12-12 18:00") == ["⏰ Dori (vaqti 12-dekabr, 16:00 edi)"]


# --- checklist ---


async def test_checklist_evening_before_shoot(robot, ctx):
    assert await robot.at("2026-12-12 20:00") == []
    await project(ctx, shoot_date="2026-12-13", shoot_time="10:00")  # 20:00 dan keyin qo'shildi
    await assets.add_equipment(ctx, "Sony", "kamera")
    (text,) = await robot.at("2026-12-12 21:00")
    for part in ("Ertaga s'yomka", "10:00", "Sony (kamera)", "☐ Batareyalarni zaryadlash"):
        assert part in text
    assert await robot.at("2026-12-12 21:01") == []


# --- qarz, deadline, ijara, fayl ---


async def test_debt_alert_after_7_days_then_weekly(robot, ctx):
    pid = await project(ctx)
    await projects.set_project_status(ctx, pid, "topshirildi", changed_on="2026-12-07")
    for day in range(12, 14):
        assert not any("qarzlar" in t for t in await robot.at(f"2026-12-{day} 10:00"))
    (text,) = [t for t in await robot.at("2026-12-14 10:00") if "qarzlar" in t]
    assert "topshirilganiga 7 kun" in text and "Azizga qarz xabari yoz" in text and "?" not in text
    for day in range(15, 21):
        assert not any("qarzlar" in t for t in await robot.at(f"2026-12-{day} 10:00"))
    assert any("14 kun" in t for t in await robot.at("2026-12-21 10:00"))
    await finance.add_payment(later(ctx, days=10), pid, 5_000_000)
    assert not any("qarzlar" in t for t in await robot.at("2026-12-28 10:00"))


async def test_alerts_without_brief(robot, ctx):
    await users.update_settings(ctx, brief_enabled=False)
    pid = await project(ctx, deadline="2026-12-16")
    await assets.add_equipment(ctx, "Dron", "dron", status="ijaraga olingan", return_date="2026-12-14")
    await assets.add_file_record(ctx, pid, "T7", delete_after="2026-12-15")
    sent = {day: "\n".join(await robot.at(f"2026-12-{day} 10:00")) for day in range(13, 21)}
    assert [d for d, t in sent.items() if "Deadline" in t] == [13, 15, 17]  # 3 kun, 1 kun, o'tdi
    assert [d for d, t in sent.items() if "Dron" in t] == [13, 14, 15]
    assert [d for d, t in sent.items() if "o'chirsa bo'ladi" in t] == [15]
    assert [d for d, t in sent.items() if "zaxira" in t] == [13, 20]


async def test_moved_deadline_alerts_again(robot, ctx):
    await users.update_settings(ctx, brief_enabled=False)
    pid = await project(ctx, deadline="2026-12-14")
    assert len(await robot.at("2026-12-13 10:00")) == 1
    await projects.update_project(ctx, pid, {"deadline": "2026-12-15"})
    assert len(await robot.at("2026-12-14 10:00")) == 1


async def test_with_brief_deadline_is_not_repeated_separately(robot, ctx):
    await project(ctx, deadline="2026-12-14")
    assert "Deadline" in (await robot.at("2026-12-13 08:00"))[0]
    assert await robot.at("2026-12-13 10:00") == []


# --- hisobotlar ---


async def test_weekly_report_on_monday(robot, ctx):
    await finance.add_expense(ctx, 200_000, "texnika", spent_on="2026-12-07")
    await finance.add_expense(ctx, 100_000, "ovqat", spent_on="2026-12-06")
    assert await robot.at("2026-12-13 09:00") != []  # yakshanba: faqat brif
    await robot.at("2026-12-14 08:00")
    (text,) = await robot.at("2026-12-14 09:00")
    for part in ("Haftalik hisobot: 7-dekabr - 13-dekabr", "Chiqim: 200 000 so'm (+100%)", "30-noyabr - 6-dekabr"):
        assert part in text
    assert await robot.at("2026-12-14 09:01") == []


async def test_monthly_report_with_chart(robot, ctx):
    await finance.add_expense(ctx, 200_000, "texnika", spent_on="2026-12-07")
    await robot.at("2027-01-01 08:00")
    (text,) = await robot.at("2027-01-01 10:00")
    assert "Oylik hisobot: 1-dekabr - 31-dekabr" in text
    assert robot.telegram.named("SendPhoto")[0].photo.filename == "hisobot_2026-12-01_2026-12-31.png"
    await robot.at("2027-01-01 10:01")
    assert robot.telegram.calls == []


async def test_empty_period_sends_no_report(robot):
    await robot.at("2027-02-01 08:00")  # dushanba va oyning 1-kuni
    assert await robot.at("2027-02-01 10:00") == []


# --- nosozliklar ---


def failure(kind):
    return kind(method=SendMessage(chat_id=1, text="x"), message="x")


async def test_network_error_is_retried(robot, ctx):
    await planner.set_reminder(ctx, "Dori", "2026-12-12 16:00")
    robot.telegram.fail[1] = failure(TelegramNetworkError)
    assert await robot.at("2026-12-12 16:00") == []
    robot.telegram.fail.clear()
    assert await robot.at("2026-12-12 16:01") == ["⏰ Dori"]


async def test_blocked_user_does_not_stop_others(robot, ctx, other):
    await planner.set_reminder(ctx, "A", "2026-12-12 16:00")
    await planner.set_reminder(other, "B", "2026-12-12 16:00")
    robot.telegram.fail[1] = failure(TelegramForbiddenError)
    assert await robot.at("2026-12-12 16:00") == ["⏰ B"]
    robot.telegram.fail.clear()
    assert await robot.at("2026-12-12 16:01") == []  # bloklagan odamga cheksiz urinilmaydi


async def test_removed_user_gets_nothing(db, ctx, other):
    robot = Robot(db, allowed=frozenset({2}))
    await robot.at("2026-12-13 08:00")
    assert [c.chat_id for c in robot.telegram.named("SendMessage")] == [2]


async def test_scheduler_runs_tick_every_minute():
    class Probe:
        async def tick(self, now):
            assert now.tzinfo is not None

    scheduler = start_scheduler(Probe())
    (job,) = scheduler.get_jobs()
    assert (job.max_instances, job.coalesce) == (1, True)
    first = job.trigger.get_next_fire_time(None, datetime(2026, 12, 12, 10, 0, 30, tzinfo=TZ))
    second = job.trigger.get_next_fire_time(first, first)
    assert (second - first).total_seconds() in (0, 60)
    await job.func()
    scheduler.shutdown(wait=False)
    await asyncio.sleep(0)


async def test_messages_open_matching_screen(db, ctx):
    robot = Robot(db)
    robot.notifier = Notifier(db, Bot("1:test", session=robot.telegram), webapp_url="https://ilova.test")
    await project(ctx, shoot_date="2026-12-15")
    await planner.set_reminder(ctx, "Qo'ng'iroq", "2026-12-14 07:00")
    await finance.add_expense(ctx, 50_000, "transport")

    async def urls(moment):
        await robot.at(moment)
        return [c.reply_markup.inline_keyboard[-1][0].web_app.url.removeprefix("https://ilova.test")
                for c in robot.telegram.named("SendMessage")]

    assert await urls("2026-12-14 07:00") == ["/calendar?tab=tasks"]
    assert await urls("2026-12-14 08:00") == ["/"]
    assert await urls("2026-12-14 09:00") == ["/reports?period=week&day=2026-12-07"]
    assert await urls("2026-12-14 20:00") == ["/equipment?tab=checklist"]
