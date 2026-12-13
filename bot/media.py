"""Ovozli xabar va rasmlar."""

import logging
from io import BytesIO
from typing import Any

from aiogram import Bot
from aiogram.types import Message
from aiogram.utils.chat_action import ChatActionSender

from agent.loop import Agent
from agent.speech import Transcriber, TranscriptionError
from agent.types import Image
from bot.sending import send_reply
from services.context import Ctx

log = logging.getLogger(__name__)

MAX_VOICE_SECONDS = 5 * 60
MAX_VOICE_BYTES = 20 * 1024 * 1024  # bot API'ning yuklab olish chegarasi
MAX_IMAGE_BYTES = 5 * 1024 * 1024
IMAGE_TYPES = frozenset({"image/jpeg", "image/png", "image/webp"})
QUOTE_LIMIT = 300
DOWNLOAD_FAILED = "Faylni Telegram'dan yuklab bo'lmadi. Qayta yuborib ko'ring."


async def _download(bot: Bot, file: Any) -> bytes | None:
    buffer = BytesIO()
    try:
        await bot.download(file, destination=buffer)
    except Exception as error:  # noqa: BLE001
        # Xato matnida bot tokenli URL bo'lishi mumkin, shuning uchun faqat turi yoziladi
        log.error("yuklab olish xatosi: %s", type(error).__name__)
        return None
    return buffer.getvalue()


def quote(text: str) -> str:
    flat = " ".join(text.split())
    if len(flat) > QUOTE_LIMIT:
        flat = flat[:QUOTE_LIMIT].rstrip() + "…"
    return f'🎙 "{flat}"'


async def voice(
    message: Message, bot: Bot, ctx: Ctx, agent: Agent, transcriber: Transcriber | None,
    webapp_url: str = "",
) -> None:
    if transcriber is None:
        await message.answer("Ovozli xabarlar hali sozlanmagan. Iltimos, matn bilan yozing.")
        return
    audio = message.voice or message.audio
    if audio.duration > MAX_VOICE_SECONDS or (audio.file_size or 0) > MAX_VOICE_BYTES:
        await message.answer("Ovoz juda uzun. 5 daqiqagacha bo'lganini yuboring.")
        return
    async with ChatActionSender.typing(chat_id=message.chat.id, bot=bot):
        data = await _download(bot, audio)
        if data is None:
            await message.answer(DOWNLOAD_FAILED)
            return
        # Telegram ovozi OGG/Opus, lekin .oga nomi bilan keladi. Provayder formatni nomdan taniydi
        name = "voice.ogg" if message.voice else (message.audio.file_name or "audio.mp3")
        try:
            text = await transcriber.transcribe(data, name)
        except TranscriptionError as error:
            await message.answer(str(error))
            return
        if not text:
            await message.answer("Ovozda gap eshitilmadi. Qayta yuborib ko'ring.")
            return
        reply = await agent.handle(ctx, text, voice=True)
    reply.text = f"{quote(text)}\n\n{reply.text}"
    await send_reply(bot, message.chat.id, reply, webapp_url)


async def photo(message: Message, bot: Bot, ctx: Ctx, agent: Agent, webapp_url: str = "") -> None:
    if message.photo:
        file, media_type = message.photo[-1], "image/jpeg"  # oxirgisi eng kattasi
    else:
        file, media_type = message.document, message.document.mime_type
    if media_type not in IMAGE_TYPES:
        await message.answer("Bu rasm turini ocholmayman. JPG yoki PNG yuboring.")
        return
    if (file.file_size or 0) > MAX_IMAGE_BYTES:
        await message.answer("Rasm juda katta. Uni fayl emas, oddiy rasm qilib yuboring.")
        return
    async with ChatActionSender.typing(chat_id=message.chat.id, bot=bot):
        data = await _download(bot, file)
        if data is None:
            await message.answer(DOWNLOAD_FAILED)
            return
        reply = await agent.handle(ctx, message.caption or "", image=Image(data, media_type))
    await send_reply(bot, message.chat.id, reply, webapp_url)
