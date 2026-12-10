from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram.types import User as TgUser
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.middlewares import UserMiddleware
from app.domain.enums import Language
from app.services import TelegramProfile, UserService

pytestmark = pytest.mark.integration


async def test_get_or_create_registers_once(db_session: AsyncSession) -> None:
    service = UserService(db_session, default_timezone="Asia/Tashkent")
    profile = TelegramProfile(tg_id=555, username="ali", first_name="Ali", language_code="en")

    user, created = await service.get_or_create(profile)
    again, created_again = await service.get_or_create(profile)

    assert created is True
    assert created_again is False
    assert again.id == user.id
    assert user.language is Language.EN
    assert user.timezone == "Asia/Tashkent"
    assert user.active_space_id is None
    assert user.created_at.tzinfo is not None


async def test_get_or_create_refreshes_profile_fields(db_session: AsyncSession) -> None:
    service = UserService(db_session)
    await service.get_or_create(TelegramProfile(tg_id=556, username="old", first_name="A"))
    user, created = await service.get_or_create(
        TelegramProfile(tg_id=556, username="new", first_name="B", language_code="en")
    )
    assert created is False
    assert (user.username, user.first_name) == ("new", "B")
    # The stored language is the user's choice — a Telegram language change must not override it.
    assert user.language is Language.UZ


async def test_unknown_telegram_language_defaults_to_uz(db_session: AsyncSession) -> None:
    user, _ = await UserService(db_session).get_or_create(
        TelegramProfile(tg_id=557, language_code="ru")
    )
    assert user.language is Language.UZ


async def test_set_language(db_session: AsyncSession) -> None:
    service = UserService(db_session)
    user, _ = await service.get_or_create(TelegramProfile(tg_id=558))
    await service.set_language(user, Language.EN)
    user_id = user.id
    db_session.expire_all()
    reloaded = await service.users.get(user_id)
    assert reloaded is not None
    assert reloaded.language is Language.EN


async def test_user_middleware_registers_and_injects_user(db_session: AsyncSession) -> None:
    tg_user = TgUser(id=777, is_bot=False, first_name="Vali", username="vali", language_code="en")
    data: dict[str, Any] = {"session": db_session, "event_from_user": tg_user}
    handler = AsyncMock(return_value="ok")

    assert await UserMiddleware()(handler, MagicMock(), data) == "ok"
    assert data["user_created"] is True
    assert data["user"].tg_id == 777
    assert data["user"].language is Language.EN

    await UserMiddleware()(handler, MagicMock(), data)
    assert data["user_created"] is False
