"""Mini App entry points in the bot: chat menu button and /dashboard."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram import Bot
from aiogram.types import MenuButtonDefault, MenuButtonWebApp
from aiogram.utils.i18n import I18n

from app.bot.commands import set_menu_button
from app.bot.routers import dashboard


def fake_bot() -> MagicMock:
    bot = MagicMock(spec=Bot)
    bot.set_chat_menu_button = AsyncMock()
    return bot


async def test_menu_button_opens_public_webapp(i18n: I18n) -> None:
    bot = fake_bot()
    assert await set_menu_button(bot, i18n, "https://expense.example.com") is True
    button = bot.set_chat_menu_button.await_args.kwargs["menu_button"]
    assert isinstance(button, MenuButtonWebApp)
    assert button.web_app.url == "https://expense.example.com"
    assert button.text == "Panel"  # default language (uz)


@pytest.mark.parametrize("url", ["", "https://localhost", "http://expense.example.com"])
async def test_menu_button_reset_without_public_https(i18n: I18n, url: str) -> None:
    bot = fake_bot()
    assert await set_menu_button(bot, i18n, url) is False
    assert isinstance(bot.set_chat_menu_button.await_args.kwargs["menu_button"], MenuButtonDefault)


@pytest.mark.parametrize(
    ("url", "has_button"),
    [("https://expense.example.com", True), ("https://localhost", False)],
)
async def test_dashboard_command(
    monkeypatch: pytest.MonkeyPatch, locale: str, url: str, has_button: bool
) -> None:
    monkeypatch.setattr(dashboard, "get_settings", lambda: SimpleNamespace(webapp_url=url))
    message = MagicMock()
    message.answer = AsyncMock()

    await dashboard.cmd_dashboard(message)

    kwargs = message.answer.await_args.kwargs
    markup = kwargs.get("reply_markup")
    if has_button:
        button = markup.inline_keyboard[0][0]
        assert button.web_app.url == url
        assert button.text.startswith("📊")
    else:
        assert markup is None
        text = message.answer.await_args.args[0]
        assert "/month" in text or "/oy" in text
