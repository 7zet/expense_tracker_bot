"""Eslatma qo'ng'iroqlari: qachon navbatga tushadi, nima deyiladi, javob bo'lmasa nima bo'ladi.
Telegram va ovoz soxta, haqiqiy qo'ng'iroq faqat qo'lda sinaladi."""

from datetime import datetime, timedelta

import aiohttp
import httpx
import numpy as np
import openai
import pytest
from aiogram import Bot
from aiohttp import web
from aiohttp.test_utils import TestServer

from calls import account
from calls.voice import RATE, ElevenLabsSpeaker, OpenAISpeaker, SpeechError, Voice, beep, script
from calls.worker import Caller
from db import crud
from services import calls, jobs, planner, users
from services.errors import InvalidInput
from services.users import open_context
from tests.conftest import NOW, TZ, later
from tests.test_bot import FakeTelegram, Stand
from tests.test_scheduler import Robot

ME = {"id": 99, "name": "Yordamchi", "username": "yordamchi"}


def at(moment):
    return datetime.fromisoformat(moment).replace(tzinfo=TZ)


class Phone:
    def __init__(self):
        self.known, self.results, self.rung = {1, 2}, [], []

    async def knows(self, user_id):
        return user_id in self.known

    async def ring(self, user_id, sound):
        self.rung.append((user_id, sound.decode()))
        result = self.results.pop(0) if self.results else "answered"
        if isinstance(result, Exception):
            raise result
        return result


class Speaker:
    async def speak(self, text, language):
        return text.encode()


class Office:
    """Scheduler va qo'ng'iroq jarayoni birga."""

    def __init__(self, db, allowed=frozenset()):
        self.db, self.robot, self.phone, self.telegram = db, Robot(db), Phone(), FakeTelegram()
        self.caller = Caller(db, Bot("1:test", session=self.telegram), self.phone, Speaker(), ME, allowed)

    async def at(self, moment):
        """(bot yuborgan matnlar, aytilgan gaplar)"""
        self.phone.rung.clear()
        texts = await self.robot.at(moment)
        while await self.caller.step(at(moment)):
            pass
        return texts, [text for _, text in self.phone.rung]

    async def jobs(self):
        async with self.db.read() as conn:
            return await crud.fetch_all(conn, "SELECT * FROM jobs WHERE kind = 'call' ORDER BY id")


@pytest.fixture
def office(db):
    return Office(db)


@pytest.fixture
async def on(ctx):
    await users.update_settings(ctx, calls_enabled=True, brief_enabled=False)
    return ctx


async def test_off_by_default(office, ctx):
    await planner.set_reminder(ctx, "Sardor", "2026-12-12 16:00")
    await planner.add_task(ctx, "soatsiz", due_date="2026-12-12")
    texts, said = await office.at("2026-12-12 16:00")
    assert texts == ["⏰ Sardor"] and said == [] and await office.jobs() == []


async def test_reminder_message_then_call_once(office, on):
    await planner.set_reminder(on, "Sardorga qo'ng'iroq", "2026-12-12 16:00")
    assert await office.at("2026-12-12 15:59") == ([], [])
    texts, said = await office.at("2026-12-12 16:00")
    assert texts == ["⏰ Sardorga qo'ng'iroq"]
    assert len(said) == 1 and said[0].startswith("Assalomu alaykum! Eslatma. Sardorga qo'ng'iroq.")
    assert await office.at("2026-12-12 16:10") == ([], [])


async def test_no_answer_rings_twice_only(office, on):
    office.phone.results = ["missed", "missed", "missed"]
    await planner.set_reminder(on, "x", "2026-12-12 16:00")
    assert len((await office.at("2026-12-12 16:00"))[1]) == 1
    assert (await office.at("2026-12-12 16:04"))[1] == []
    assert len((await office.at("2026-12-12 16:05"))[1]) == 1
    assert (await office.at("2026-12-12 16:15"))[1] == []
    (job,) = await office.jobs()
    assert (job["status"], job["last_error"]) == ("failed", "javob bermadi")


@pytest.mark.parametrize("result", ["answered", "declined"])
async def test_answered_or_declined_is_final(office, on, result):
    office.phone.results = [result]
    await planner.set_reminder(on, "x", "2026-12-12 16:00")
    await office.at("2026-12-12 16:00")
    assert (await office.at("2026-12-12 16:06"))[1] == []
    assert (await office.jobs())[0]["status"] == "done"


async def test_dropped_connection_is_retried(office, on):
    office.phone.results = ["dropped"]
    await planner.set_reminder(on, "x", "2026-12-12 16:00")
    await office.at("2026-12-12 16:00")
    assert (await office.jobs())[0]["last_error"] == "javob berildi, lekin aloqa ulanmadi"
    assert len((await office.at("2026-12-12 16:05"))[1]) == 1


async def test_crash_is_retried_and_does_not_stop_the_queue(office, on):
    office.phone.results = [RuntimeError("uzildi")]
    await planner.set_reminder(on, "x", "2026-12-12 16:00")
    await office.at("2026-12-12 16:00")
    assert len((await office.at("2026-12-12 16:05"))[1]) == 1


async def test_night_is_message_only(office, on):
    await planner.set_reminder(on, "kech", "2026-12-12 22:00")
    await planner.set_reminder(on, "erta", "2026-12-13 07:59")
    await planner.set_reminder(on, "tong", "2026-12-13 08:00")
    assert await office.at("2026-12-12 22:00") == (["⏰ kech"], [])
    assert await office.at("2026-12-13 07:59") == (["⏰ erta"], [])
    assert len((await office.at("2026-12-13 08:00"))[1]) == 1


async def test_task_rings_at_its_time(office, on):
    await planner.add_task(on, "Montaj", due_date="2026-12-13", due_time="14:30")
    await planner.add_task(on, "Disk", due_date="2026-12-13")
    texts, said = await office.at("2026-12-13 10:00")
    assert texts == ["⏰ Vazifa vaqti keldi: Disk"] and "Vazifa vaqti keldi. Disk." in said[0]
    assert await office.at("2026-12-13 14:29") == ([], [])
    assert (await office.at("2026-12-13 14:30"))[0] == ["⏰ Vazifa vaqti keldi: Montaj"]
    assert await office.at("2026-12-13 14:31") == ([], [])


async def test_same_time_tasks_share_one_call(office, on):
    for title in ("a1", "a2", "a3", "a4", "a5"):
        await planner.add_task(on, title, due_date="2026-12-13")
    texts, said = await office.at("2026-12-13 10:00")
    assert len(texts) == len(said) == 1 and "a3. Va yana 2 ta." in said[0] and "a4" not in said[0]


async def test_timed_task_sends_message_even_without_calls(office, ctx):
    await planner.add_task(ctx, "Montaj", due_date="2026-12-12", due_time="16:00")
    assert await office.at("2026-12-12 16:00") == (["⏰ Vazifa vaqti keldi: Montaj"], [])


async def test_task_added_after_its_hour_is_not_announced(office, on):
    await planner.add_task(on, "hozir yozildi", due_date="2026-12-12")  # soat 15:00
    assert await office.at("2026-12-12 15:01") == ([], [])


async def test_moved_task_is_announced_again(office, on):
    from services import records

    task = await planner.add_task(on, "x", due_date="2026-12-12", due_time="16:00")
    await office.at("2026-12-12 16:00")
    await records.update(later(on, hours=1), "task", task["id"], {"due_time": "18:00"})
    assert len((await office.at("2026-12-12 18:00"))[1]) == 1


async def test_overdue_once_a_day_until_done(office, on):
    task = await planner.add_task(on, "Eski ish", due_date="2026-12-12")
    texts, said = await office.at("2026-12-13 11:00")
    assert texts == ["⚠️ Muddati o'tgan vazifalar\n• Eski ish (12-dekabr)"] and "Muddati o'tgan" in said[0]
    assert await office.at("2026-12-13 12:00") == ([], [])
    assert len((await office.at("2026-12-14 11:00"))[1]) == 1
    await planner.complete_task(on, task["id"])
    assert await office.at("2026-12-15 11:00") == ([], [])


async def test_disabled_tasks_module(office, on):
    await planner.add_task(on, "x", due_date="2026-12-13")
    await users.update_settings(on, modules={"tasks": False})
    assert await office.at("2026-12-13 10:00") == await office.at("2026-12-14 11:00") == ([], [])


async def test_done_task_cancels_the_second_ring(office, on):
    office.phone.results = ["missed"]
    task = await planner.add_task(on, "x", due_date="2026-12-13")
    await office.at("2026-12-13 10:00")
    await planner.complete_task(on, task["id"])  # masalan, ilovadan
    assert (await office.at("2026-12-13 10:05"))[1] == []
    assert (await office.jobs())[0]["status"] == "cancelled"


async def test_unknown_user_gets_instructions_weekly(office, on):
    office.phone.known = set()
    for day in ("2026-12-13", "2026-12-14", "2026-12-21"):
        await planner.set_reminder(on, "x", f"{day} 12:00")
    sent = []
    for day in ("2026-12-13", "2026-12-14", "2026-12-21"):
        await office.at(f"{day} 12:00")
        sent.append(len(office.telegram.texts))
    assert sent == [1, 1, 2] and "@yordamchi" in office.telegram.texts[0]


async def test_privacy_refusal_is_explained(office, on):
    office.phone.results = ["forbidden"]
    await calls.plan_test(on)
    await office.caller.step(NOW)
    assert "Maxfiylik" in office.telegram.texts[0]


async def test_other_users_and_removed_access(db, on, other):
    office = Office(db, allowed=frozenset({2}))
    await calls.plan_test(on)
    await calls.plan_test(other)
    while await office.caller.step(NOW):
        pass
    assert [user for user, _ in office.phone.rung] == [2]


async def test_queues_are_separate(db, on):
    await calls.plan_test(on)
    assert await jobs.claim(db, NOW) is None
    assert (await jobs.claim(db, NOW, calls=True))["kind"] == "call"
    assert not await calls.plan_test(on)


async def test_old_call_expires(office, on):
    await planner.set_reminder(on, "x", "2026-12-12 16:00")
    await office.robot.at("2026-12-12 16:00")  # qo'ng'iroq jarayoni o'chiq
    assert (await office.at("2026-12-12 16:31"))[1] == []
    assert (await office.jobs())[0]["status"] == "expired"


async def test_greeting_only_bot_users_once(office, ctx):
    assert "/qongiroq" in await office.caller.greet(1, NOW)
    assert await office.caller.greet(1, NOW) is None and await office.caller.greet(777, NOW) is None


# --- tugmalar ---


async def waiting(office):
    return [j["payload"]["items"] for j in await office.jobs() if j["status"] == "pending"]


async def test_todo_buttons(db, office, on):
    stand = Stand(db)
    task = await planner.add_task(on, "Disk", due_date="2026-12-13")
    second = await planner.add_task(on, "Montaj", due_date="2026-12-13")
    await calls.plan(on, {"calls_enabled": True}, "due", "k", [("task", task["id"]), ("task", second["id"])])
    await stand.press(f"todo:done:task:{task['id']}")
    assert [t["title"] for t in await planner.list_tasks(on)] == ["Montaj"]
    assert await waiting(office) == [[["task", second["id"]]]]
    for _ in range(2):
        await stand.press(f"todo:later:task:{second['id']}")
    assert [(r["text"], r["remind_at"]) for r in await planner.list_reminders(on)] == [("Montaj", "2026-12-12 16:00")]
    assert await waiting(office) == []
    answers = [c.text for c in stand.telegram.named("AnswerCallbackQuery")]
    assert answers[:2] == ["✅ Bajarildi", "⏰ 16:00 da yana eslataman"]


async def test_todo_button_cannot_touch_others(db, on, other):
    task = await planner.add_task(on, "meniki", due_date="2026-12-13")
    stand = Stand(db)
    await stand.press(f"todo:done:task:{task['id']}", user=2)
    assert not (await planner.list_tasks(on))[0]["done_at"]
    assert stand.telegram.named("AnswerCallbackQuery")[0].text == "Bu yozuv endi yo'q"


async def test_setup_command(db, ctx):
    stand = Stand(db)
    await stand.text("/qongiroq")
    assert "hali sozlanmagan" in stand.telegram.texts[0]
    await calls.announce(db, NOW, ME)
    await stand.text("/qongiroq")
    message = stand.telegram.named("SendMessage")[-1]
    assert "@yordamchi" in message.text and "o'chirilgan" in message.text and "ulanmagan" not in message.text
    assert message.reply_markup.inline_keyboard[0][0].url == "https://t.me/yordamchi"
    await stand.press("calls:on")
    assert (await users.get_settings(ctx))["calls_enabled"] and "yoqilgan" in stand.telegram.texts[-1]
    await stand.press("calls:test")
    assert (await jobs.claim(db, NOW, calls=True))["payload"]["reason"] == "test"
    assert not (await calls.caller(db, NOW + timedelta(minutes=5)))["online"]


async def test_due_time_needs_a_date(ctx):
    with pytest.raises(InvalidInput, match="due_time"):
        await planner.add_task(ctx, "x", due_time="10:00")


# --- ovoz va akkaunt ---


def test_script_languages_and_length():
    assert script("test", [], "uz_cyrl") == script("test", [], "uz")
    assert script("reminder", ["Позвонить"], "ru") == "Здравствуйте! Напоминание. Позвонить. Повторяю. Позвонить."
    assert len(script("due", ["x" * 1000] * 9, "uz")) < 1100


class Speech:
    def __init__(self, result):
        self.audio = self.speech = self
        self.result = result

    async def create(self, **kwargs):
        if isinstance(self.result, Exception):
            raise self.result
        return type("R", (), {"content": self.result})()


async def test_voice_is_padded_48k_and_falls_back_to_beep():
    second = np.full(24_000, 1000, dtype="<i2").tobytes()
    sound = np.frombuffer(await Voice(OpenAISpeaker(Speech(second), "m")).speak("x"), dtype="<i2")
    assert len(sound) == 3 * RATE and sound[0] == 0 and sound[RATE * 2] == 1000
    for broken in (openai.APIConnectionError(request=httpx.Request("POST", "https://x")), b""):
        sound = await Voice(OpenAISpeaker(Speech(broken), "m")).speak("x")
        assert len(sound) // 2 == len(beep()) + 2 * RATE


class Broken:
    async def synthesize(self, text, language):
        raise SpeechError("kredit tugadi")


async def test_second_speaker_takes_over():
    second = np.full(24_000, 1000, dtype="<i2").tobytes()
    sound = np.frombuffer(await Voice(Broken(), OpenAISpeaker(Speech(second), "m")).speak("x"), dtype="<i2")
    assert len(sound) == 3 * RATE


async def test_elevenlabs_request(monkeypatch):
    seen, status = {}, 200

    async def handle(request):
        seen.update(body=await request.json(), key=request.headers["xi-api-key"], query=dict(request.query))
        return web.Response(status=status, body=b"ovoz")

    app = web.Application()
    app.router.add_post("/", handle)
    async with TestServer(app) as server, aiohttp.ClientSession() as session:
        monkeypatch.setattr(ElevenLabsSpeaker, "URL", str(server.make_url("/")))
        speaker = ElevenLabsSpeaker(session, "k", "eleven_v4", "v")
        assert await speaker.synthesize("Salom", "uz_cyrl") == b"ovoz"
        assert seen["body"] == {"model_id": "eleven_v4", "inputs": [{"text": "Salom", "voice_id": "v"}],
                                "language_code": "uz"}
        assert seen["key"] == "k" and seen["query"] == {"output_format": "pcm_24000"}
        status = 401
        with pytest.raises(SpeechError, match="401"):
            await speaker.synthesize("Salom", "uz")


def test_account_file_is_private(tmp_path):
    assert account.load(tmp_path) is None
    account.save(tmp_path, 1, "hash")
    assert account.load(tmp_path) is None  # kirish tugamagan
    (tmp_path / "akkaunt.session").touch()
    assert account.load(tmp_path).api_id == 1
    assert (tmp_path / "akkaunt.json").stat().st_mode & 0o777 == 0o600


async def test_find_context_does_not_create_users(db):
    assert await users.find_context(db, 5, NOW) is None
    await open_context(db, 5, NOW)
    assert await users.find_context(db, 5, NOW)
