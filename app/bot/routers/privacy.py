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
            "• Your spaces, their members, categories, budgets, recurring rules and records.\n"
            "• What you sent to create a record: the message text, the text of a voice message "
            "(its transcript), or for a photo only the data read from it (amount, place, date, "
            "receipt items) and its caption, for a forwarded bank notification its cleaned text "
            "(see below). Unconfirmed drafts expire after 24 hours."
        ),
        _(
            "<b>Forwarded bank notifications</b>\n"
            "Card numbers are masked right away — only the last 4 digits are kept — and "
            "balances are removed, before anything is stored, checked for duplicates or sent "
            "anywhere. Notification formats I know are read on our server; other formats are "
            "read by Google Gemini."
        ),
        _(
            "<b>Photos and voice</b>\n"
            "Photos are read in memory and discarded right after processing — the image itself "
            "is never saved. Voice messages and video notes are turned into text, and the audio "
            "file is deleted right after that — only the transcript is kept."
        ),
        _(
            "<b>External services</b>\n"
            "• <b>Google Gemini</b> reads photos (with captions), forwarded notifications in "
            "formats I don't know yet and messages that are not in the simple <i>what</i> + "
            "<i>amount</i> format, together with the names of your spaces and categories. On "
            "the Gemini free tier Google may use submitted data to improve its products.\n"
            "• Simple messages like <i>taksi 25k</i> are understood on our server, without any "
            "AI service.\n"
            "• Exchange rates come from the Central Bank of Uzbekistan; no personal data is sent "
            "there.\n"
            "• <b>Voice</b>: Uzbek voice messages are transcribed on our own server with "
            "open-source speech models (only if those are not available, they go to Groq). "
            "English voice messages are transcribed by <b>Groq</b>. The transcript is then read "
            "like a text message."
        ),
        _("🤖 AI features on this bot are <b>on</b>.")
        if ai_enabled
        else _("🤖 AI features on this bot are <b>off</b> — nothing is sent to Google Gemini."),
        _(
            "<b>Your control</b>\n"
            "• To keep everything on our server, type records in the simple format and don't "
            "send photos or English voice messages.\n"
            "• Records you delete (/last → 🗑 Delete) disappear from lists and reports.\n"
            "• /export sends you a space's records as a CSV file.\n"
            "• /delete_me deletes your account: your personal space, the spaces only you are in, "
            "your messages, transcripts, drafts, recurring records and profile. Records you added "
            "to other people's shared spaces stay there without your name."
        ),
    ]
    return "\n\n".join(sections)


@router.message(Command("privacy"))
async def cmd_privacy(message: Message, ai_parser: AIParser) -> None:
    await message.answer(privacy_text(ai_parser.provider is not None))
