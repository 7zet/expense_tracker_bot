from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram import Bot
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand
from aiogram.types import User as TgUser
from aiogram.utils.i18n import I18n

from app.bot.callbacks import (
    DraftAction,
    DraftCallback,
    DraftPickCallback,
    LanguageCallback,
    LanguageOrigin,
    PickKind,
    SettingsAction,
    SettingsCallback,
    SpaceAction,
    SpaceCallback,
    TxAction,
    TxCallback,
    TxCategoryCallback,
)
from app.bot.commands import COMMANDS, set_bot_commands
from app.bot.filters import TextButton
from app.bot.keyboards import BTN_SETTINGS, BTN_SPACES, language_keyboard, main_keyboard
from app.bot.main import create_dispatcher
from app.bot.middlewares import DbSessionMiddleware, UserLocaleMiddleware, UserMiddleware
from app.bot.routers.ping import ping
from app.bot.routers.start import language_prompt
from app.bot.texts import role_label, space_type_label, timezone_label, welcome_text
from app.domain.enums import Language, Role, SpaceType


async def test_ping_answers_pong(en: I18n) -> None:
    message = MagicMock()
    message.answer = AsyncMock()
    session = AsyncMock()

    await ping(message, session)

    session.execute.assert_awaited_once()
    message.answer.assert_awaited_once()
    assert "pong" in message.answer.await_args.args[0]


def _factory(session: Any) -> MagicMock:
    factory = MagicMock()
    factory.return_value.__aenter__ = AsyncMock(return_value=session)
    factory.return_value.__aexit__ = AsyncMock(return_value=None)
    return factory


async def test_db_middleware_injects_session_and_commits() -> None:
    session = AsyncMock()
    factory = _factory(session)
    seen: dict[str, Any] = {}

    async def handler(event: Any, data: dict[str, Any]) -> str:
        seen.update(data)
        return "handled"

    result = await DbSessionMiddleware(factory)(handler, MagicMock(), {})

    assert result == "handled"
    assert seen["session"] is session
    session.commit.assert_awaited_once()
    session.rollback.assert_not_awaited()
    factory.return_value.__aexit__.assert_awaited_once()


async def test_db_middleware_rolls_back_on_error() -> None:
    session = AsyncMock()

    async def handler(event: Any, data: dict[str, Any]) -> None:
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        await DbSessionMiddleware(_factory(session))(handler, MagicMock(), {})
    session.rollback.assert_awaited_once()
    session.commit.assert_not_awaited()


async def test_user_middleware_skips_without_user() -> None:
    handler = AsyncMock(return_value="ok")
    data: dict[str, Any] = {"session": AsyncMock()}
    assert await UserMiddleware()(handler, MagicMock(), data) == "ok"
    assert "user" not in data


async def test_user_middleware_skips_bots() -> None:
    handler = AsyncMock(return_value="ok")
    bot_user = TgUser(id=1, is_bot=True, first_name="b")
    data: dict[str, Any] = {"session": AsyncMock(), "event_from_user": bot_user}
    await UserMiddleware()(handler, MagicMock(), data)
    assert "user" not in data


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ({"user": MagicMock(language=Language.EN)}, "en"),
        ({"user": MagicMock(language=Language.UZ)}, "uz"),
        ({"event_from_user": TgUser(id=1, is_bot=False, first_name="a", language_code="en")}, "en"),
        ({"event_from_user": TgUser(id=1, is_bot=False, first_name="a", language_code="ru")}, "uz"),
        ({}, "uz"),
    ],
)
async def test_locale_middleware(i18n: I18n, data: dict[str, Any], expected: str) -> None:
    assert await UserLocaleMiddleware(i18n).get_locale(MagicMock(), data) == expected


def test_dispatcher_wires_routers_and_middlewares(i18n: I18n) -> None:
    dp = create_dispatcher(MemoryStorage(), MagicMock(), i18n)
    assert {"message", "callback_query"} <= set(dp.resolve_used_update_types())
    kinds = [type(m) for m in dp.update.outer_middleware]
    ours = [k for k in kinds if k in (DbSessionMiddleware, UserMiddleware, UserLocaleMiddleware)]
    assert ours == [DbSessionMiddleware, UserMiddleware, UserLocaleMiddleware]


async def test_set_bot_commands_per_language(i18n: I18n) -> None:
    bot = MagicMock(spec=Bot)
    bot.set_my_commands = AsyncMock()

    registered = await set_bot_commands(bot, i18n)

    assert registered == ["uz", "en", ""]
    calls = {c.kwargs.get("language_code"): c.args[0] for c in bot.set_my_commands.await_args_list}
    assert set(calls) == {"uz", "en", None}
    for commands in calls.values():
        assert len(commands) == len(COMMANDS)
        assert all(isinstance(c, BotCommand) and c.description for c in commands)
    assert [c.command for c in calls["en"]] == [name for name, _ in COMMANDS]
    assert [c.command for c in calls["uz"]] == [
        "start",
        "bugun",
        "hafta",
        "oy",
        "last",
        "byudjet",
        "takroriy",
        "eksport",
        "panel",
        "kurs",
        "spaces",
        "newspace",
        "howto_forward",
        "settings",
        "privacy",
    ]
    assert calls["uz"][-2].description == "Sozlamalar"
    assert calls["en"][-2].description == "Settings"
    assert calls["uz"][-1].description == "Maxfiylik: nima saqlanadi va kimga yuboriladi"
    assert calls["en"][-1].description == "Privacy: what is stored and shared"
    assert calls["en"][1].description == "Today's report"
    assert calls["uz"][1].description == "Bugungi hisobot"
    assert calls[None] == calls["uz"]


def test_report_commands_cover_every_alias() -> None:
    from app.bot.commands import (
        ALIASES,
        BUDGET_COMMANDS,
        DASHBOARD_COMMANDS,
        EXPORT_COMMANDS,
        RATES_COMMANDS,
        RECURRING_COMMANDS,
        REPORT_COMMANDS,
    )

    names = (
        {name for names in REPORT_COMMANDS.values() for name in names}
        | set(RATES_COMMANDS)
        | set(DASHBOARD_COMMANDS)
        | set(BUDGET_COMMANDS)
        | set(RECURRING_COMMANDS)
        | set(EXPORT_COMMANDS)
    )
    for aliases in ALIASES.values():
        assert set(aliases.values()) <= names
        assert set(aliases) <= names


@pytest.mark.parametrize(
    ("text", "msgid", "expected"),
    [
        ("⚙️ Settings", BTN_SETTINGS, True),
        ("⚙️ Sozlamalar", BTN_SETTINGS, True),
        ("📂 Spacelar", BTN_SPACES, True),
        ("📂 Spacelar", BTN_SETTINGS, False),
        ("settings", BTN_SETTINGS, False),
        (None, BTN_SETTINGS, False),
    ],
)
async def test_text_button_matches_any_locale(
    i18n: I18n, text: str | None, msgid: str, expected: bool
) -> None:
    message = MagicMock(text=text)
    assert await TextButton(msgid)(message, i18n) is expected


def test_callback_payloads_round_trip_and_fit() -> None:
    big = 2**62
    samples = [
        DraftCallback(action=DraftAction.CATEGORY, draft_id=big),
        DraftPickCallback(kind=PickKind.CATEGORY, draft_id=big, value=big),
        TxCallback(action=TxAction.DELETE_CONFIRM, tx_id=big),
        TxCategoryCallback(tx_id=big, category_id=big),
        LanguageCallback(code=Language.UZ, origin=LanguageOrigin.SETTINGS),
        SettingsCallback(action=SettingsAction.LANGUAGE),
        SpaceCallback(action=SpaceAction.ACTIVATE, space_id=2**62),
    ]
    for sample in samples:
        packed = sample.pack()
        assert len(packed.encode()) <= 64
        assert type(sample).unpack(packed) == sample


def test_keyboards(locale: str) -> None:
    labels = [b.text for row in main_keyboard().keyboard for b in row]
    assert labels == (
        ["📂 Spacelar", "⚙️ Sozlamalar"] if locale == "uz" else ["📂 Spaces", "⚙️ Settings"]
    )
    buttons = [b for row in language_keyboard(LanguageOrigin.START).inline_keyboard for b in row]
    assert [b.text for b in buttons] == ["🇺🇿 O'zbekcha", "🇬🇧 English"]
    assert buttons[1].callback_data == "lang:en:start"


def test_language_prompt_is_bilingual(i18n: I18n) -> None:
    prompt = language_prompt(i18n)
    assert "Iltimos, tilni tanlang:" in prompt
    assert "Please choose your language:" in prompt


def test_labels_are_translated(locale: str) -> None:
    for space_type in SpaceType:
        assert space_type_label(space_type)
    for role in Role:
        assert role_label(role)
    assert space_type_label(SpaceType.TEAM) == ("Jamoa" if locale == "uz" else "Team")


def test_welcome_mentions_four_input_ways_and_escapes(locale: str) -> None:
    text = welcome_text("<Ali>", "Uy & oila")
    assert "&lt;Ali&gt;" in text
    assert "Uy &amp; oila" in text
    for emoji in ("✍️", "🎤", "📸", "↪️"):
        assert emoji in text


def test_timezone_label() -> None:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    assert timezone_label("Asia/Tashkent", now) == "Asia/Tashkent (UTC+05:00)"
    assert timezone_label("Not/AZone", now) == "Not/AZone"
