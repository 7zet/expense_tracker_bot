"""User use-cases: registration from a Telegram profile, preferences."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.domain.enums import DEFAULT_LANGUAGE, Language
from app.models import User
from app.repositories import UserRepository


@dataclass(frozen=True, slots=True)
class TelegramProfile:
    """The subset of a Telegram user we care about (decoupled from aiogram types)."""

    tg_id: int
    username: str | None = None
    first_name: str | None = None
    language_code: str | None = None


def guess_language(language_code: str | None) -> Language:
    """Map a Telegram `language_code` ("en", "en-US", "uz", ...) to a supported language."""
    if language_code:
        prefix = language_code.split("-")[0].split("_")[0].lower()
        for language in Language:
            if language.value == prefix:
                return language
    return DEFAULT_LANGUAGE


class UserService:
    def __init__(self, session: AsyncSession, *, default_timezone: str | None = None) -> None:
        self.session = session
        self.users = UserRepository(session)
        self.default_timezone = default_timezone or get_settings().default_timezone

    async def get_or_create(self, profile: TelegramProfile) -> tuple[User, bool]:
        """Return `(user, created)`. Safe against concurrent first updates from one user."""
        stmt = (
            insert(User)
            .values(
                tg_id=profile.tg_id,
                username=profile.username,
                first_name=profile.first_name,
                language=guess_language(profile.language_code),
                timezone=self.default_timezone,
            )
            .on_conflict_do_nothing(index_elements=[User.tg_id])
            .returning(User.id)
        )
        created = (await self.session.execute(stmt)).scalar_one_or_none() is not None
        user = await self.users.get_by_tg_id(profile.tg_id)
        if user is None:  # pragma: no cover - the row exists after the upsert
            raise RuntimeError(f"user tg_id={profile.tg_id} vanished after upsert")
        if not created:
            # Keep the Telegram profile fields fresh; only touch the row when they changed.
            if user.username != profile.username:
                user.username = profile.username
            if user.first_name != profile.first_name:
                user.first_name = profile.first_name
            await self.session.flush()
        return user, created

    async def get_by_tg_id(self, tg_id: int) -> User | None:
        return await self.users.get_by_tg_id(tg_id)

    async def set_language(self, user: User, language: Language) -> User:
        user.language = language
        await self.session.flush()
        return user
