"""Agent javobini Telegram xabarlariga aylantirib yuborish."""

from aiogram import Bot
from aiogram.types import BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

from agent.types import Attachment, Confirmation, Reply

LIMIT = 4096
# Tugma ma'lumotining boshi -> agent.decide amali. del:* oldingi versiyada yuborilgan tugmalarda ham bor
ACTIONS = {
    "del:yes:": "delete", "del:no:": "keep", "card:yes:": "save", "card:edit:": "edit", "card:no:": "drop",
    "undo:": "undo",
}
BUTTONS = {
    "delete": (("Ha, o'chir", "del:yes:"), ("Yo'q", "del:no:")),
    "card": (("✅ Saqlash", "card:yes:"), ("✏️ Tahrirlash", "card:edit:"), ("❌ Bekor", "card:no:")),
}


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


def parse_button(data: str) -> tuple[str, str]:
    """"card:yes:TOKEN" -> ("save", "TOKEN")"""
    prefix = next(p for p in ACTIONS if data.startswith(p))
    return ACTIONS[prefix], data.removeprefix(prefix)


def _rows(confirmations: list[Confirmation]) -> list[list[InlineKeyboardButton]]:
    rows = []
    for kind, buttons in BUTTONS.items():
        group = [c for c in confirmations if c.kind == kind]
        for number, item in enumerate(group, 1):
            # Bir nechta bo'lsa, qaysi tugma nimaniki ekani ko'rinsin: "Harajat #12" yoki karta raqami
            name = item.description.split(":")[0] if kind == "delete" else f"{number}-karta"
            first, *rest = [
                InlineKeyboardButton(text=text, callback_data=prefix + item.token) for text, prefix in buttons
            ]
            if len(group) > 1:
                first = first.model_copy(update={"text": f"{first.text} ({name})"})
            rows.append([first, *rest])
    return rows


def _undo_rows(confirmations: list[Confirmation]) -> list[list[InlineKeyboardButton]]:
    rows = []
    for item in (c for c in confirmations if c.kind == "undo"):
        # Yonida "❌ Bekor" bo'lsa, ikkalasi adashmasin: nima qaytarilishi yoziladi
        names = [line.split(":")[0] for line in item.description.split("\n")]
        name = names[0] + (f" va yana {len(names) - 1}" if len(names) > 1 else "")
        text = "↩️ Bekor qilish" if len(confirmations) == 1 else f"↩️ Bekor qilish: {name}"
        rows.append([InlineKeyboardButton(text=text, callback_data=f"undo:{item.token}")])
    return rows


def app_button(webapp_url: str, path: str = "/", text: str = "📱 Ilovada ochish") -> InlineKeyboardMarkup | None:
    """Ilovaning kerakli ekranini ochadigan tugma. Ilova ulanmagan bo'lsa (WEBAPP_URL bo'sh), tugma yo'q."""
    if not webapp_url:
        return None
    button = InlineKeyboardButton(text=text, web_app=WebAppInfo(url=webapp_url + path))
    return InlineKeyboardMarkup(inline_keyboard=[[button]])


def todo_rows(items: list[tuple[str, int, str]]) -> list[list[InlineKeyboardButton]]:
    """Eslatma ostidagi tugmalar. items: (turi, ID, nomi). Ko'p bo'lsa, birinchi beshtasi."""
    rows = []
    for kind, record_id, title in items[:5]:
        done, later = ("✅ Bajarildi", "⏰ 1 soatdan keyin") if len(items) == 1 else (f"✅ {title[:30]}", "⏰ 1 soat")
        rows.append([
            InlineKeyboardButton(text=done, callback_data=f"todo:done:{kind}:{record_id}"),
            InlineKeyboardButton(text=later, callback_data=f"todo:later:{kind}:{record_id}"),
        ])
    return rows


def call_buttons(enabled: bool, username: str | None) -> InlineKeyboardMarkup:
    switch = ("O'chirish", "calls:off") if enabled else ("✅ Yoqish", "calls:on")
    rows = [[InlineKeyboardButton(text=switch[0], callback_data=switch[1]),
             InlineKeyboardButton(text="📞 Sinov qo'ng'irog'i", callback_data="calls:test")]]
    if username:
        rows.insert(0, [InlineKeyboardButton(text="1. Akkauntga yozish", url=f"https://t.me/{username}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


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
    rows = _rows(reply.confirmations)
    if not rows and len(reply.screens) == 1:  # bir nechta loyiha bo'lsa, qaysinisi ekani noaniq
        app = app_button(webapp_url, next(iter(reply.screens)))
        rows += app.inline_keyboard if app else []
    rows += _undo_rows(reply.confirmations)
    await send_text(bot, chat_id, reply.text, InlineKeyboardMarkup(inline_keyboard=rows) if rows else None)
    for text in reply.forwards:
        await send_text(bot, chat_id, text)
    for item in reply.attachments:
        await send_attachment(bot, chat_id, item)
