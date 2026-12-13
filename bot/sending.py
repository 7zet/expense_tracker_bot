"""Agent javobini Telegram xabarlariga aylantirib yuborish."""

from aiogram import Bot
from aiogram.types import BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

from agent.types import Attachment, Confirmation, Reply

LIMIT = 4096
CONFIRM, REJECT = "del:yes:", "del:no:"


def _units(text: str) -> int:
    """Telegram uzunlikni UTF-16 birliklarida sanaydi: emoji 2 birlik."""
    return len(text.encode("utf-16-le")) // 2


def split(text: str, limit: int = LIMIT) -> list[str]:
    """Uzun matnni iloji boricha abzas, qator yoki so'z chegarasida bo'ladi."""
    parts = []
    text = text.strip()
    while _units(text) > limit:
        size = used = 0
        for char in text:
            used += _units(char)
            if used > limit:
                break
            size += 1
        head = text[:size]
        for separator in ("\n\n", "\n", " "):
            cut = head.rfind(separator)
            if cut >= size // 2:
                size = cut
                break
        parts.append(text[:size].rstrip())
        text = text[size:].lstrip()
    return [p for p in (*parts, text) if p]


def keyboard(confirmations: list[Confirmation]) -> InlineKeyboardMarkup | None:
    if not confirmations:
        return None
    rows = []
    for item in confirmations:
        # Bir nechta bo'lsa, qaysi tugma qaysi yozuvniki ekani ko'rinsin: "Harajat #12"
        name = f" ({item.description.split(':')[0]})" if len(confirmations) > 1 else ""
        rows.append([
            InlineKeyboardButton(text=f"Ha, o'chir{name}", callback_data=CONFIRM + item.token),
            InlineKeyboardButton(text="Yo'q", callback_data=REJECT + item.token),
        ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def app_button(webapp_url: str, path: str = "/", text: str = "📱 Ilovada ochish") -> InlineKeyboardMarkup | None:
    """Ilovaning kerakli ekranini ochadigan tugma. Ilova ulanmagan bo'lsa (WEBAPP_URL bo'sh), tugma yo'q."""
    if not webapp_url:
        return None
    button = InlineKeyboardButton(text=text, web_app=WebAppInfo(url=webapp_url + path))
    return InlineKeyboardMarkup(inline_keyboard=[[button]])


async def send_text(bot: Bot, chat_id: int, text: str, markup: InlineKeyboardMarkup | None = None) -> None:
    parts = split(text)
    for i, part in enumerate(parts):
        await bot.send_message(chat_id, part, reply_markup=markup if i == len(parts) - 1 else None)


async def send_attachment(bot: Bot, chat_id: int, item: Attachment) -> None:
    file = BufferedInputFile(item.data, filename=item.filename)
    if item.filename.endswith(".png"):
        await bot.send_photo(chat_id, file)
    else:
        await bot.send_document(chat_id, file)


async def send_reply(bot: Bot, chat_id: int, reply: Reply, webapp_url: str = "") -> None:
    markup = keyboard(reply.confirmations)
    if markup is None and len(reply.screens) == 1:  # bir nechta loyiha bo'lsa, qaysinisi ekani noaniq
        markup = app_button(webapp_url, next(iter(reply.screens)))
    await send_text(bot, chat_id, reply.text, markup)
    for text in reply.forwards:
        await send_text(bot, chat_id, text)
    for item in reply.attachments:
        await send_attachment(bot, chat_id, item)
