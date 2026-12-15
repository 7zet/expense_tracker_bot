"""Telegram handlerlari. Buyruqlar agentsiz, to'g'ridan-to'g'ri servislardan javob beradi."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import suppress
from datetime import datetime
from functools import wraps

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, ErrorEvent, Message
from aiogram.utils.chat_action import ChatActionSender

from agent.loop import Agent
from agent.types import Attachment
from bot import media, render
from bot.middleware import UserMiddleware
from bot.sending import ACTIONS, app_button, call_buttons, parse_button, send_attachment, send_reply, send_text
from config import Config
from db.backup import backup
from modules import COMMANDS as MODULE_COMMANDS
from reports.build import excel_file, report_chart
from services import assets, calls, features, finance, overview, planner, users
from services.context import Ctx
from services.errors import NotFound

log = logging.getLogger(__name__)

SEND_LIMIT = 49 * 1024 * 1024  # Telegram botlar 50 MB gacha fayl yubora oladi

COMMANDS = {
    "bugun": "Bugungi ishlar",
    "hafta": "7 kunlik jadval",
    "qarzlar": "Kim qancha qarz",
    "hisobot": "Shu oy hisoboti",
    "excel": "Barcha ma'lumotlar Excel faylda",
    "texnika": "Texnika ro'yxati",
    "qongiroq": "Eslatma uchun qo'ng'iroq",
    "sozlamalar": "Sozlamalar",
    "yordam": "Qo'llanma",
    "reset": "Suhbat xotirasini tozalash",
}

APP_COMMAND = {"app": "Ilovani ochish"}  # faqat WEBAPP_URL berilganda ro'yxatga qo'shiladi


async def start(message: Message, bot: Bot, ctx: Ctx, webapp_url: str = "") -> None:
    text = render.welcome((await users.get_settings(ctx))["name"])
    await send_text(bot, message.chat.id, text, app_button(webapp_url, text="📱 Ilovani ochish"))
    # Keyingi "Ali" degan xabar ism ekanini agent shu tarixdan biladi
    await users.save_exchange(ctx, "/start", "Salom! Sizni qanday chaqiray? Ismingizni yozib yuboring.")


async def app(message: Message, bot: Bot, webapp_url: str = "") -> None:
    if not webapp_url:
        await message.answer("Ilova hali ulanmagan. Hamma narsani shu yerda yozib so'rasangiz bo'ladi.")
        return
    await send_text(bot, message.chat.id, "Loyihalar, pul, kalendar va hisobotlar ilovada:",
                    app_button(webapp_url, text="📱 Ilovani ochish"))


async def today(message: Message, bot: Bot, ctx: Ctx, webapp_url: str = "") -> None:
    text = render.today(await overview.get_day_overview(ctx))
    await send_text(bot, message.chat.id, text, app_button(webapp_url))


async def week(message: Message, bot: Bot, ctx: Ctx) -> None:
    await send_text(bot, message.chat.id, render.week(await overview.get_week_overview(ctx)))


async def debts(message: Message, bot: Bot, ctx: Ctx, webapp_url: str = "") -> None:
    text = render.debts(await finance.get_debts(ctx))
    await send_text(bot, message.chat.id, text, app_button(webapp_url, "/finance?tab=debts"))


async def report(message: Message, bot: Bot, ctx: Ctx, webapp_url: str = "") -> None:
    data = await overview.get_month_report(ctx)
    await send_text(bot, message.chat.id, render.summary(data["current"], data["previous"]),
                    app_button(webapp_url, "/reports"))
    async with ChatActionSender.upload_photo(chat_id=message.chat.id, bot=bot):
        start, end = data["current"]["start"], data["current"]["end"]
        image = await report_chart(ctx, start, end)
    if image:
        await send_attachment(bot, message.chat.id, Attachment(f"hisobot_{start}_{end}.png", image))


async def excel(message: Message, bot: Bot, ctx: Ctx) -> None:
    async with ChatActionSender.upload_document(chat_id=message.chat.id, bot=bot):
        data = await excel_file(ctx)
    await send_attachment(bot, message.chat.id, Attachment(f"videograf_{ctx.today.isoformat()}.xlsx", data))


async def equipment(message: Message, bot: Bot, ctx: Ctx) -> None:
    await send_text(bot, message.chat.id, render.equipment(await assets.list_equipment(ctx)))


async def settings(message: Message, bot: Bot, ctx: Ctx, webapp_url: str = "") -> None:
    await send_text(bot, message.chat.id, render.settings(await users.get_settings(ctx)),
                    app_button(webapp_url, "/settings"))


async def calls_setup(message: Message, bot: Bot, ctx: Ctx) -> None:
    await _send_calls(bot, ctx)


async def _send_calls(bot: Bot, ctx: Ctx) -> None:
    enabled = (await users.get_settings(ctx))["calls_enabled"]
    caller = await calls.caller(ctx.db, ctx.now)
    await send_text(bot, ctx.user_id, render.calls(enabled, caller),
                    call_buttons(enabled, caller["username"]) if caller else None)


async def calls_button(query: CallbackQuery, bot: Bot, ctx: Ctx) -> None:
    action = query.data.removeprefix("calls:")
    if action == "test":
        new = await calls.plan_test(ctx)
        await query.answer("Hozir qo'ng'iroq bo'ladi" if new else "Sinov allaqachon so'ralgan, biroz kuting")
        return
    await users.update_settings(ctx, calls_enabled=action == "on")
    await query.answer("Yoqildi" if action == "on" else "O'chirildi")
    await _drop_buttons(query)
    await _send_calls(bot, ctx)


async def todo_button(query: CallbackQuery, ctx: Ctx) -> None:
    """Eslatma ostidagi "Bajarildi" va "1 soatdan keyin"."""
    _, action, kind, record_id = query.data.split(":")
    record_id, answer = int(record_id), "✅ Bajarildi"
    try:
        if action == "later":
            again = await planner.snooze(ctx, kind, record_id)
            answer = f"⏰ {again['remind_at'][11:]} da yana eslataman"
        elif kind == "task":
            await planner.complete_task(ctx, record_id)
    except NotFound:
        answer = "Bu yozuv endi yo'q"
    await calls.release(ctx, kind, record_id)
    await query.answer(answer)
    await _drop_buttons(query)


async def help_(message: Message, bot: Bot) -> None:
    await send_text(bot, message.chat.id, render.HELP)


async def reset(message: Message, ctx: Ctx) -> None:
    await users.reset_history(ctx)
    await message.answer("Suhbat xotirasi tozalandi. Yozuvlaringiz joyida turibdi.")


async def backup_now(message: Message, bot: Bot, ctx: Ctx, config: Config) -> None:
    """Nusxada hamma foydalanuvchining ma'lumoti bor, shuning uchun faqat bot egasiga beriladi."""
    if ctx.user_id != config.owner_id:
        await message.answer("Zaxira nusxani faqat bot egasi olishi mumkin (.env dagi OWNER_ID).")
        return
    async with ChatActionSender.upload_document(chat_id=message.chat.id, bot=bot):
        file = await asyncio.to_thread(backup, config.database_url, config.backup_dir, datetime.now())
    size = file.stat().st_size
    if size > SEND_LIMIT:
        await message.answer(f"Nusxa olindi: {file.name}. Telegram orqali yuborish uchun katta, serverdan oling.")
        return
    await send_attachment(bot, message.chat.id, Attachment(file.name, file.read_bytes()))
    await message.answer("Zaxira nusxa tayyor. Ichida barcha ma'lumot bor, uni hech kimga yubormang.")


async def unknown_command(message: Message) -> None:
    await message.answer("Bunday buyruq yo'q. Ro'yxat: /yordam")


async def chat(message: Message, bot: Bot, ctx: Ctx, agent: Agent, webapp_url: str = "") -> None:
    async with ChatActionSender.typing(chat_id=message.chat.id, bot=bot):
        reply = await agent.handle(ctx, message.text)
    await send_reply(bot, message.chat.id, reply, webapp_url)


async def unsupported(message: Message) -> None:
    await message.answer("Buni tushunmadim. Matn, ovozli xabar yoki chek rasmini yuboring.")


async def decide(query: CallbackQuery, bot: Bot, ctx: Ctx, agent: Agent, webapp_url: str = "") -> None:
    await query.answer()
    action, token = parse_button(query.data)
    reply = await agent.decide(ctx, action, token)
    if action != "edit":  # tahrirlashdan keyin ham shu kartani saqlash yoki bekor qilish mumkin
        await _drop_buttons(query)
    await send_reply(bot, query.from_user.id, reply, webapp_url)


def _for_module(module: str, handler: Callable[..., Awaitable[None]]) -> Callable[..., Awaitable[None]]:
    """Foydalanuvchi bo'limni o'chirib qo'ygan bo'lsa, buyruq shuni aytadi."""

    @wraps(handler)
    async def guarded(message: Message, bot: Bot, ctx: Ctx, **kwargs: object) -> None:
        if ctx.has(module):
            await handler(message, bot=bot, ctx=ctx, **kwargs)
            return
        title = features.MODULES[module][0]
        await message.answer(f"\"{title}\" bo'limi o'chirilgan. Yoqish uchun \"{title} bo'limini yoq\" deb yozing.")

    return guarded


async def _drop_buttons(query: CallbackQuery) -> None:
    """Faqat bosilgan qatorni olib tashlaydi, boshqa yozuvlarning tugmalari qoladi."""
    if not isinstance(query.message, Message) or not query.message.reply_markup:
        return
    markup = query.message.reply_markup
    rows = [r for r in markup.inline_keyboard if all(b.callback_data != query.data for b in r)]
    with suppress(TelegramAPIError):  # xabar eskirgan yoki allaqachon o'zgargan bo'lishi mumkin
        await query.message.edit_reply_markup(
            reply_markup=markup.model_copy(update={"inline_keyboard": rows}) if rows else None
        )


async def on_error(event: ErrorEvent, bot: Bot) -> None:
    log.error("handler xatosi", exc_info=event.exception)
    source = event.update.message or event.update.callback_query
    if source and source.from_user:
        with suppress(TelegramAPIError):
            await bot.send_message(
                source.from_user.id, "Kutilmagan xato yuz berdi. Birozdan keyin qayta urinib ko'ring."
            )


def build_router(middleware: UserMiddleware) -> Router:
    router = Router()
    # Guruhda boshqalar ham ko'radi, shuning uchun bot faqat shaxsiy chatda ishlaydi
    router.message.filter(F.chat.type == "private")
    router.message.middleware(middleware)
    router.callback_query.middleware(middleware)
    router.error.register(on_error)

    router.message.register(start, CommandStart())
    for name, handler in (
        ("app", app), ("bugun", today), ("hafta", week), ("qarzlar", debts), ("hisobot", report),
        ("excel", excel), ("texnika", equipment), ("sozlamalar", settings), ("yordam", help_), ("reset", reset),
        ("backup", backup_now), ("qongiroq", calls_setup),
    ):
        if name in MODULE_COMMANDS:
            handler = _for_module(MODULE_COMMANDS[name], handler)
        router.message.register(handler, Command(name))
    router.message.register(help_, Command("help"))
    router.message.register(unknown_command, F.text.startswith("/"))
    router.message.register(chat, F.text)
    router.message.register(media.voice, F.voice | F.audio)
    router.message.register(media.photo, F.photo | F.document.mime_type.startswith("image/"))
    router.message.register(unsupported)
    router.callback_query.register(todo_button, F.data.regexp(r"^todo:(done|later):(task|reminder):\d+$"))
    router.callback_query.register(calls_button, F.data.in_({"calls:on", "calls:off", "calls:test"}))
    router.callback_query.register(decide, F.data.startswith(tuple(ACTIONS)))
    return router
