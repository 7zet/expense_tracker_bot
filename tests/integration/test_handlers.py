"""Handler flows against the real test DB, with Telegram objects mocked."""

from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message, ReplyKeyboardMarkup
from aiogram.utils.i18n import I18n
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.callbacks import (
    LanguageCallback,
    LanguageOrigin,
    SpaceAction,
    SpaceCallback,
)
from app.bot.routers import settings as settings_router
from app.bot.routers import spaces as spaces_router
from app.bot.routers import start as start_router
from app.domain.enums import Language, SpaceType
from app.services import SpaceService
from tests.integration.factories import make_user

pytestmark = pytest.mark.integration


@pytest.fixture
def ctx(i18n: I18n) -> Iterator[I18n]:
    """Active i18n context, like UserLocaleMiddleware provides (starts in uz)."""
    with i18n.context(), i18n.use_locale("uz"):
        yield i18n


def make_message() -> MagicMock:
    message = MagicMock(spec=Message)
    message.answer = AsyncMock()
    message.edit_text = AsyncMock()
    return message


def make_callback() -> MagicMock:
    callback = MagicMock(spec=CallbackQuery)
    callback.message = make_message()
    callback.answer = AsyncMock()
    return callback


async def test_start_new_user_asks_language(db_session: AsyncSession, ctx: I18n) -> None:
    user = await make_user(db_session)
    message = make_message()

    await start_router.cmd_start(message, user, db_session, ctx)

    text = message.answer.await_args.args[0]
    assert "Iltimos, tilni tanlang:" in text
    assert "Please choose your language:" in text
    markup = message.answer.await_args.kwargs["reply_markup"]
    assert isinstance(markup, InlineKeyboardMarkup)
    assert user.active_space_id is None  # nothing is created before the language choice


async def test_language_choice_creates_personal_space(db_session: AsyncSession, ctx: I18n) -> None:
    user = await make_user(db_session, first_name="Ann")
    callback = make_callback()

    await start_router.on_start_language(
        callback,
        LanguageCallback(code=Language.EN, origin=LanguageOrigin.START),
        user,
        db_session,
        ctx,
    )

    assert user.language is Language.EN
    views = await SpaceService(db_session).list_for_user(user)
    assert len(views) == 1
    assert views[0].space.type is SpaceType.PERSONAL
    assert views[0].space.name == "Personal"  # named in the chosen language
    assert views[0].is_active

    callback.message.edit_text.assert_awaited_once_with("Language: 🇬🇧 English")
    welcome = callback.message.answer.await_args
    assert "Hi, Ann!" in welcome.args[0]
    assert "Active space: <b>Personal</b>" in welcome.args[0]
    assert isinstance(welcome.kwargs["reply_markup"], ReplyKeyboardMarkup)
    callback.answer.assert_awaited_once()

    # /start again: straight to the welcome (now in English, as the middleware would set it)
    message = make_message()
    with ctx.use_locale("en"):
        await start_router.cmd_start(message, user, db_session, ctx)
    assert "Hi, Ann!" in message.answer.await_args.args[0]


async def test_uzbek_choice_names_space_in_uzbek(db_session: AsyncSession, ctx: I18n) -> None:
    user = await make_user(db_session, language_code="en")
    callback = make_callback()
    await start_router.on_start_language(
        callback,
        LanguageCallback(code=Language.UZ, origin=LanguageOrigin.START),
        user,
        db_session,
        ctx,
    )
    space = await SpaceService(db_session).get_active(user)
    assert space is not None
    assert space.name == "Shaxsiy"
    assert "Salom" in callback.message.answer.await_args.args[0]


async def test_settings_shows_language_and_timezone(db_session: AsyncSession, ctx: I18n) -> None:
    user = await make_user(db_session)
    message = make_message()
    await settings_router.cmd_settings(message, user)
    text = message.answer.await_args.args[0]
    assert "Sozlamalar" in text
    assert "O'zbekcha" in text
    assert "Asia/Tashkent (UTC+05:00)" in text


async def test_settings_change_language(db_session: AsyncSession, ctx: I18n) -> None:
    user = await make_user(db_session)
    callback = make_callback()

    await settings_router.on_change_language(callback)
    assert callback.message.edit_text.await_args.args[0] == "Iltimos, tilni tanlang:"

    callback = make_callback()
    await settings_router.on_settings_language(
        callback,
        LanguageCallback(code=Language.EN, origin=LanguageOrigin.SETTINGS),
        user,
        db_session,
        ctx,
    )
    assert user.language is Language.EN
    assert "Settings" in callback.message.edit_text.await_args.args[0]
    reply = callback.message.answer.await_args
    assert reply.args[0] == "✅ Language changed: 🇬🇧 English"
    labels = [b.text for row in reply.kwargs["reply_markup"].keyboard for b in row]
    assert labels == ["📂 Spaces", "⚙️ Settings"]


async def test_spaces_list_and_switch(db_session: AsyncSession, ctx: I18n) -> None:
    user = await make_user(db_session)
    service = SpaceService(db_session)
    personal, _ = await service.ensure_personal_space(user, name="Shaxsiy")
    team = await service.create(user, name="Uy <oila>", space_type=SpaceType.TEAM)

    message = make_message()
    await spaces_router.cmd_spaces(message, user, db_session)
    text = message.answer.await_args.args[0]
    assert "✅ <b>Shaxsiy</b> · Shaxsiy · egasi" in text
    assert "▫️ <b>Uy &lt;oila&gt;</b> · Jamoa · egasi" in text

    callback = make_callback()
    await spaces_router.on_activate_space(
        callback, SpaceCallback(action=SpaceAction.ACTIVATE, space_id=team.id), user, db_session
    )
    assert user.active_space_id == team.id
    assert "✅ <b>Uy &lt;oila&gt;</b>" in callback.message.edit_text.await_args.args[0]
    callback.answer.assert_awaited_once_with("Faol space: Uy <oila>")

    # tapping the active one again is a no-op
    callback = make_callback()
    await spaces_router.on_activate_space(
        callback, SpaceCallback(action=SpaceAction.ACTIVATE, space_id=team.id), user, db_session
    )
    callback.message.edit_text.assert_not_awaited()
    assert personal.id != user.active_space_id


async def test_switch_to_foreign_space_is_refused(db_session: AsyncSession, ctx: I18n) -> None:
    user = await make_user(db_session)
    other = await make_user(db_session)
    await SpaceService(db_session).ensure_personal_space(user, name="P")
    foreign, _ = await SpaceService(db_session).ensure_personal_space(other, name="P")
    active_before = user.active_space_id

    callback = make_callback()
    await spaces_router.on_activate_space(
        callback,
        SpaceCallback(action=SpaceAction.ACTIVATE, space_id=foreign.id),
        user,
        db_session,
    )
    assert user.active_space_id == active_before
    callback.answer.assert_awaited_once_with("Bu space mavjud emas.", show_alert=True)
