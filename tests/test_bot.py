"""Haqiqiy aiogram dispatcher, soxta Telegram tarmog'i."""

import asyncio
from datetime import datetime
from itertools import count

import pytest
from aiogram import Bot, Dispatcher
from aiogram.client.session.base import BaseSession
from aiogram.methods import GetFile, SendMessage
from aiogram.types import Chat, File, Message, Update

from agent.types import Attachment, Confirmation, Reply
from bot.__main__ import main
from bot.handlers import COMMANDS, build_router
from bot.middleware import UserMiddleware
from bot.sending import send_reply
from config import load_config
from services import finance, records, users
from tests.conftest import NOW
from tests.test_agent import agent as make_agent
from tests.test_agent import say, use


class FakeTelegram(BaseSession):
    def __init__(self):
        super().__init__()
        self.calls = []
        self.file = b"fayl"

    async def make_request(self, bot, method, timeout=None):
        self.calls.append(method)
        if isinstance(method, SendMessage):
            return Message(message_id=1, date=datetime.now(), chat=Chat(id=method.chat_id, type="private"))
        if isinstance(method, GetFile):
            return File(file_id=method.file_id, file_unique_id="u", file_path="voice/file_1.oga")
        return True

    async def stream_content(self, url, *args, **kwargs):
        if isinstance(self.file, Exception):
            raise self.file
        yield self.file

    async def close(self):
        pass

    def named(self, name):
        return [c for c in self.calls if type(c).__name__ == name]

    @property
    def texts(self):
        return [c.text for c in self.named("SendMessage")]


class Stand:
    def __init__(self, db, *script, allowed=frozenset(), agent=None, transcriber=None, config=None):
        self.telegram = FakeTelegram()
        self.bot = Bot("1:test", session=self.telegram)
        self.agent, self.claude = make_agent(*script)
        self.dispatcher = Dispatcher(agent=agent or self.agent, transcriber=transcriber, config=config)
        self.dispatcher.include_router(
            build_router(UserMiddleware(db, "Asia/Tashkent", allowed, clock=lambda: NOW))
        )
        self.ids = count(1)

    def message(self, user=1, chat="private", **content):
        return {
            "message_id": next(self.ids), "date": 1_765_000_000, "chat": {"id": user if chat == "private" else -5, "type": chat},
            "from": {"id": user, "is_bot": False, "first_name": "Videograf"}, **content,
        }

    async def feed(self, **update):
        data = Update.model_validate({"update_id": next(self.ids), **update}, context={"bot": self.bot})
        await self.dispatcher.feed_update(self.bot, data)

    async def text(self, text, **kw):
        await self.feed(message=self.message(text=text, **kw))

    async def press(self, data, user=1, markup=None):
        message = self.message(user, text="?", **({"reply_markup": markup} if markup else {}))
        await self.feed(callback_query={
            "id": "1", "from": {"id": user, "is_bot": False, "first_name": "V"}, "chat_instance": "1",
            "data": data, "message": message})


async def test_text_goes_through_agent_with_typing(db, ctx):
    stand = Stand(db, use(("add_expense", {"amount": 45_000, "category": "transport"})), say("Tekshiring"))
    await stand.text("taksiga 45 ming")
    assert stand.telegram.texts == ["Tekshiring\n\n💰 Saqlaymizmi?\nHarajat: 45 000 so'm, transport, 12-dekabr"]
    assert stand.telegram.named("SendChatAction")[0].action == "typing"
    await stand.text("ha")
    assert stand.telegram.texts[-1] == "✅ Harajat #1: 45 000 so'm, transport, 12-dekabr"
    assert (await finance.get_summary(ctx, ctx.today, ctx.today))["expense"] == 45_000


async def test_every_command_answers_without_claude(db):
    stand = Stand(db)
    for name in ("start", "help", "yoqbunday", *COMMANDS):
        stand.telegram.calls.clear()
        await stand.text(f"/{name}")
        assert stand.telegram.texts or stand.telegram.named("SendDocument"), name
    assert stand.claude.requests == []


async def test_start_then_name(db, ctx):
    stand = Stand(db, use(("update_settings", {"name": "Ali"})), say("Tanishganimdan xursandman, Ali!"))
    await stand.text("/start")
    assert "Sizni qanday chaqiray?" in stand.telegram.texts[0]
    await stand.text("Ali")
    assert "qanday chaqiray" in stand.claude.requests[0]["messages"][1]["content"]
    assert (await users.get_settings(ctx))["name"] == "Ali"


async def test_reset_clears_history(db, ctx):
    stand = Stand(db, say("Salom"))
    await stand.text("salom")
    await stand.text("/reset")
    assert await users.get_history(ctx) == []


async def test_access_control(db):
    stand = Stand(db, say("Salom"), allowed=frozenset({1}))
    await stand.text("salom", user=99)
    await stand.text("/qarzlar", user=99)
    await stand.press("del:yes:x", user=99)
    assert stand.claude.requests == []
    assert all("99" in t and "shaxsiy" in t for t in stand.telegram.texts) and len(stand.telegram.texts) == 2
    await stand.text("salom", user=1)
    assert stand.telegram.texts[-1] == "Salom"


async def test_group_chats_are_ignored(db):
    stand = Stand(db)
    await stand.text("/qarzlar", chat="group")
    await stand.text("salom", chat="supergroup")
    assert stand.telegram.calls == []


async def test_other_content_gets_an_answer(db):
    stand = Stand(db)
    await stand.feed(message=stand.message(dice={"emoji": "🎲", "value": 1}))
    assert len(stand.telegram.texts) == 1


async def delete_request(db, ctx):
    e = await finance.add_expense(ctx, 45_000, "transport", description="taksi")
    stand = Stand(db, use(("delete_record", {"kind": "expense", "record_id": e["id"]})), say("Topdim."))
    await stand.text("oxirgisini o'chir")
    markup = stand.telegram.named("SendMessage")[0].reply_markup
    return stand, markup, markup.inline_keyboard[0]


async def test_delete_button(db, ctx):
    stand, markup, (yes, _) = await delete_request(db, ctx)
    await stand.press(yes.callback_data, user=2)  # boshqa odam bosa olmaydi
    assert len(await records.get_recent(ctx)) == 1
    await stand.press(yes.callback_data, markup=markup.model_dump())
    assert await records.get_recent(ctx) == []
    assert "O'chirildi" in stand.telegram.texts[-1]
    assert stand.telegram.named("EditMessageReplyMarkup")[0].reply_markup is None
    assert len(stand.telegram.named("AnswerCallbackQuery")) == 2
    assert "O'chirildi" in (await users.get_history(ctx))[-1]["assistant"]
    await stand.press(yes.callback_data)  # ikkinchi bosish zararsiz
    assert "O'chirilmadi" in stand.telegram.texts[-1]


async def test_reject_button(db, ctx):
    stand, _, (yes, no) = await delete_request(db, ctx)
    await stand.press(no.callback_data)
    await stand.press(yes.callback_data)
    assert len(await records.get_recent(ctx)) == 1


async def test_crash_still_answers(db):
    class Broken:
        async def handle(self, ctx, text):
            raise RuntimeError("ichki")

    stand = Stand(db, agent=Broken())
    await stand.text("salom")
    assert "Kutilmagan xato" in stand.telegram.texts[0] and "ichki" not in stand.telegram.texts[0]


async def test_quick_messages_keep_order(db):
    seen = []

    class Slow:
        async def handle(self, ctx, text):
            await asyncio.sleep(0.03 if text == "0" else 0)
            seen.append(text)
            return Reply(text)

    stand = Stand(db, agent=Slow())
    await asyncio.gather(*(stand.text(str(i)) for i in range(5)))
    assert seen == ["0", "1", "2", "3", "4"]


async def test_send_reply_parts():
    telegram = FakeTelegram()
    items = [Confirmation("t1", "Harajat #1: x"), Confirmation("t2", "Harajat #2: y")]
    reply = Reply("a" * 5000, ["forward"], [Attachment("a.png", b"1"), Attachment("a.xlsx", b"2")], items)
    await send_reply(Bot("1:test", session=telegram), 1, reply)
    first, last, forward = telegram.named("SendMessage")
    assert first.reply_markup is None and len(last.reply_markup.inline_keyboard) == 2
    assert "Harajat #2" in last.reply_markup.inline_keyboard[1][0].text
    assert forward.text == "forward"
    assert len(telegram.named("SendPhoto")) == len(telegram.named("SendDocument")) == 1


async def test_startup_without_keys_explains(monkeypatch):
    monkeypatch.setattr("config.load_dotenv", lambda: None)
    monkeypatch.setenv("TELEGRAM_TOKEN", "")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    with pytest.raises(SystemExit, match="TELEGRAM_TOKEN, ANTHROPIC_API_KEY"):
        await main()


# --- ilova tugmalari ---

URL = "https://ilova.test"


def links(stand):
    """Xabarlardagi ilova tugmalari ochadigan manzillar (tugma bo'lmasa None)."""
    found = []
    for call in stand.telegram.named("SendMessage"):
        markup = call.reply_markup
        apps = [b.web_app.url for row in markup.inline_keyboard for b in row if b.web_app] if markup else []
        found.append(apps[0].removeprefix(URL) if apps else None)
    return found


async def test_commands_open_matching_screen(db):
    stand = Stand(db)
    stand.dispatcher["webapp_url"] = URL
    for name, path in (("start", "/"), ("app", "/"), ("bugun", "/"), ("qarzlar", "/finance?tab=debts"), ("hisobot", "/reports")):
        stand.telegram.calls.clear()
        await stand.text(f"/{name}")
        assert links(stand) == [path], name


async def test_no_app_buttons_without_url(db):
    stand = Stand(db)
    for name in ("start", "app", "bugun", "qarzlar", "hisobot"):
        await stand.text(f"/{name}")
    assert set(links(stand)) == {None}


async def test_agent_reply_links_to_the_project_it_touched(db, ctx):
    one = {"client_name": "Aziz", "type": "to'y", "price": 5_000_000}
    two = {"client_name": "Sardor", "type": "klip"}
    stand = Stand(
        db,
        use(("create_project", one)), say("✅ Yozdim"),
        use(("add_payment", {"project_id": 1, "amount": 1_000_000})), say(""),
        use(("create_project", two), ("get_project", {"project_id": 1})), say("Ikkitasi"),
        use(("get_debts", {})), say("Qarzlar"),
        use(("add_expense", {"amount": 45_000, "category": "transport"})), say("✅ Harajat"),
    )
    stand.dispatcher["webapp_url"] = URL
    for text in ("yangi loyiha", "to'lov keldi", "ha", "ikkitasini ko'rsat", "kim qarz", "taksi", "ha"):
        await stand.text(text)
    assert links(stand) == ["/projects/1", None, "/projects/1", None, "/finance?tab=debts", None, None]


def test_webapp_url_must_be_https(monkeypatch):
    for value, expected in (("https://a.uz/", "https://a.uz"), ("http://a.uz", ""), ("", "")):
        monkeypatch.setenv("WEBAPP_URL", value)
        assert load_config().webapp_url == expected
