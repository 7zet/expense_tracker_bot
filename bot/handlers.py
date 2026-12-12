"""Telegram handlerlari. Buyruqlar agentsiz, to'g'ridan-to'g'ri servislardan javob beradi."""

import asyncio
import logging
from contextlib import suppress
from datetime import datetime

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, ErrorEvent, Message
from aiogram.utils.chat_action import ChatActionSender

from agent.loop import Agent
from agent.types import Attachment
from bot import media, render
from bot.middleware import UserMiddleware
from bot.sending import CONFIRM, REJECT, send_attachment, send_reply, send_text
from config import Config
from db.backup import backup
from reports.build import excel_file, report_chart
from services import assets, finance, overview, users
from services.context import Ctx

log = logging.getLogger(__name__)

SEND_LIMIT = 49 * 1024 * 1024  # Telegram botlar 50 MB gacha fayl yubora oladi

COMMANDS = {
    "bugun": "Bugungi ishlar",
    "hafta": "7 kunlik jadval",
    "qarzlar": "Kim qancha qarz",
    "hisobot": "Shu oy hisoboti",
    "excel": "Barcha ma'lumotlar Excel faylda",
    "texnika": "Texnika ro'yxati",
    "sozlamalar": "Sozlamalar",
    "yordam": "Qo'llanma",
    "reset": "Suhbat xotirasini tozalash",
}


async def start(message: Message, bot: Bot, ctx: Ctx) -> None:
    text = render.welcome((await users.get_settings(ctx))["name"])
    await send_text(bot, message.chat.id, text)
    # Keyingi "Ali" degan xabar ism ekanini agent shu tarixdan biladi
    await users.save_exchange(ctx, "/start", "Salom! Sizni qanday chaqiray? Ismingizni yozib yuboring.")


async def today(message: Message, bot: Bot, ctx: Ctx) -> None:
    await send_text(bot, message.chat.id, render.today(await overview.get_day_overview(ctx)))


async def week(message: Message, bot: Bot, ctx: Ctx) -> None:
    await send_text(bot, message.chat.id, render.week(await overview.get_week_overview(ctx)))


async def debts(message: Message, bot: Bot, ctx: Ctx) -> None:
    await send_text(bot, message.chat.id, render.debts(await finance.get_debts(ctx)))


async def report(message: Message, bot: Bot, ctx: Ctx) -> None:
    data = await overview.get_month_report(ctx)
    await send_text(bot, message.chat.id, render.summary(data["current"], data["previous"]))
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


async def settings(message: Message, bot: Bot, ctx: Ctx) -> None:
    await send_text(bot, message.chat.id, render.settings(await users.get_settings(ctx)))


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


async def chat(message: Message, bot: Bot, ctx: Ctx, agent: Agent) -> None:
    async with ChatActionSender.typing(chat_id=message.chat.id, bot=bot):
        reply = await agent.handle(ctx, message.text)
    await send_reply(bot, message.chat.id, reply)


async def unsupported(message: Message) -> None:
    await message.answer("Buni tushunmadim. Matn, ovozli xabar yoki chek rasmini yuboring.")


async def decide(query: CallbackQuery, bot: Bot, ctx: Ctx, agent: Agent) -> None:
    await query.answer()
    approved = query.data.startswith(CONFIRM)
    token = query.data.removeprefix(CONFIRM).removeprefix(REJECT)
    result = await agent.decide(ctx, token, approved)
    await _drop_buttons(query)
    await send_text(bot, query.from_user.id, result)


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
        ("bugun", today), ("hafta", week), ("qarzlar", debts), ("hisobot", report), ("excel", excel), ("texnika", equipment),
        ("sozlamalar", settings), ("yordam", help_), ("reset", reset),
        ("backup", backup_now),
    ):
        router.message.register(handler, Command(name))
    router.message.register(help_, Command("help"))
    router.message.register(unknown_command, F.text.startswith("/"))
    router.message.register(chat, F.text)
    router.message.register(media.voice, F.voice | F.audio)
    router.message.register(media.photo, F.photo | F.document.mime_type.startswith("image/"))
    router.message.register(unsupported)
    router.callback_query.register(decide, F.data.startswith(CONFIRM) | F.data.startswith(REJECT))
    return router
