"""/settings: language and timezone."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from aiogram.utils.i18n import I18n
from aiogram.utils.i18n import gettext as _
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.callbacks import LanguageCallback, LanguageOrigin, SettingsAction, SettingsCallback
from app.bot.filters import TextButton
from app.bot.keyboards import BTN_SETTINGS, language_keyboard, main_keyboard
from app.bot.routers.start import LANGUAGE_PROMPT
from app.bot.texts import LANGUAGE_NAMES, timezone_label
from app.models import User
from app.services import UserService

router = Router(name="settings")


def settings_view(user: User) -> tuple[str, InlineKeyboardMarkup]:
    text = _("⚙️ <b>Settings</b>\n\n🌐 Language: {language}\n🕐 Time zone: {timezone}").format(
        language=LANGUAGE_NAMES[user.language], timezone=timezone_label(user.timezone)
    )
    text += "\n\n" + _("🗑 Delete your account and data: /delete_me")
    builder = InlineKeyboardBuilder()
    builder.button(
        text=_("🌐 Change language"),
        callback_data=SettingsCallback(action=SettingsAction.LANGUAGE),
    )
    return text, builder.as_markup()


@router.message(Command("settings"))
@router.message(TextButton(BTN_SETTINGS))
async def cmd_settings(message: Message, user: User) -> None:
    text, markup = settings_view(user)
    await message.answer(text, reply_markup=markup)


@router.callback_query(SettingsCallback.filter(F.action == SettingsAction.LANGUAGE))
async def on_change_language(callback: CallbackQuery) -> None:
    if isinstance(callback.message, Message):
        await callback.message.edit_text(
            _(LANGUAGE_PROMPT),
            reply_markup=language_keyboard(LanguageOrigin.SETTINGS),
        )
    await callback.answer()


@router.callback_query(LanguageCallback.filter(F.origin == LanguageOrigin.SETTINGS))
async def on_settings_language(
    callback: CallbackQuery,
    callback_data: LanguageCallback,
    user: User,
    session: AsyncSession,
    i18n: I18n,
) -> None:
    await UserService(session).set_language(user, callback_data.code)
    with i18n.use_locale(callback_data.code.value):
        if isinstance(callback.message, Message):
            text, markup = settings_view(user)
            await callback.message.edit_text(text, reply_markup=markup)
            # A new message is the only way to refresh the reply keyboard labels.
            await callback.message.answer(
                _("✅ Language changed: {language}").format(
                    language=LANGUAGE_NAMES[callback_data.code]
                ),
                reply_markup=main_keyboard(),
            )
        await callback.answer()
