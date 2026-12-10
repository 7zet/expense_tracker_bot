"""Small helpers to create test data through the services (no raw SQL)."""

from __future__ import annotations

from itertools import count

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User
from app.services import TelegramProfile, UserService

_tg_ids = count(10_000_000)


async def make_user(
    session: AsyncSession, *, language_code: str | None = "uz", first_name: str = "Ali"
) -> User:
    user, _created = await UserService(session).get_or_create(
        TelegramProfile(
            tg_id=next(_tg_ids), username=None, first_name=first_name, language_code=language_code
        )
    )
    return user


async def make_onboarded_user(
    session: AsyncSession, *, language_code: str = "uz", first_name: str = "Ali"
) -> User:
    """A user with a personal space (active), like after /start."""
    from app.services import SpaceService

    user = await make_user(session, language_code=language_code, first_name=first_name)
    await SpaceService(session).ensure_personal_space(user, name="Shaxsiy")
    return user
