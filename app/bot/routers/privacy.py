"""/privacy: what is stored and which external services receive data (CLAUDE.md §2.8).

Keep this text accurate to the *current* behaviour — it is a promise to the user.
"""

from __future__ import annotations

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message
from aiogram.utils.i18n import gettext as _

from app.ai.parser import AIParser

router = Router(name="privacy")


def privacy_text(ai_enabled: bool) -> str:
    sections = [
        _("🔐 <b>Privacy</b>"),
        _(
            "<b>What I store</b>\n"
            "• Your Telegram id, name, username, language and time zone.\n"
            "• Your spaces, their members, categories and records.\n"
            "• What you sent to create a record: the message text, or for a photo only the data "
            "read from it (amount, place, date, receipt items) and its caption. Unconfirmed "
            "drafts expire after 24 hours."
        ),
        _(
            "<b>Photos and voice</b>\n"
            "Photos are read in memory and discarded right after processing — the image itself "
            "is never saved. Voice messages are not supported yet; when they are, audio files "
            "will also be deleted right after transcription."
        ),
        _(
            "<b>External services</b>\n"
            "• <b>Google Gemini</b> reads photos (with captions) and messages that are not in the "
            "simple <i>what</i> + <i>amount</i> format, together with the names of your spaces "
            "and categories. On the Gemini free tier Google may use submitted data to improve "
            "its products.\n"
            "• Simple messages like <i>taksi 25k</i> are understood on our server, without any "
            "AI service.\n"
            "• Exchange rates come from the Central Bank of Uzbekistan; no personal data is sent "
            "there.\n"
            "• Voice input is planned: Uzbek voice will be transcribed on our own server, "
            "English voice by Groq."
        ),
        _("🤖 AI features on this bot are <b>on</b>.")
        if ai_enabled
        else _("🤖 AI features on this bot are <b>off</b> — nothing is sent to Google Gemini."),
        _(
            "<b>Your control</b>\n"
            "• To keep everything on our server, type records in the simple format and don't "
            "send photos.\n"
            "• Records you delete (/last → 🗑 Delete) disappear from lists and reports.\n"
            "• A command to delete all of your data is planned."
        ),
    ]
    return "\n\n".join(sections)


@router.message(Command("privacy"))
async def cmd_privacy(message: Message, ai_parser: AIParser) -> None:
    await message.answer(privacy_text(ai_parser.provider is not None))
