"""FastAPI dependencies: settings, DB session, initData auth, current user, FX.

Transactions: the session is opened per request and closed (= rolled back) at the end; routes
that change data call `commit()` themselves, so the response is sent only after the commit
succeeded. Services only `flush()` (docs/DECISIONS.md).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Annotated, Final

from fastapi import Depends, Request, Security
from fastapi.security import APIKeyHeader
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.ai.rate_limit import API_SCOPE, Limit, RateLimiter
from app.api.errors import ApiError
from app.api.init_data import WebAppInitData, validate_init_data
from app.config import Settings, get_settings
from app.models import User
from app.services import UserService
from app.services.fx import FxContext, FxService

AUTH_SCHEME: Final = "tma"
API_WINDOW_SEC: Final = 60

# `Authorization: tma <initData>` — the raw `Telegram.WebApp.initData` string.
authorization_header = APIKeyHeader(
    name="Authorization",
    scheme_name="TelegramInitData",
    description="`tma <Telegram.WebApp.initData>`",
    auto_error=False,
)


def get_api_settings() -> Settings:
    return get_settings()


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    async with factory() as session:
        yield session


def get_init_data(
    authorization: Annotated[str | None, Security(authorization_header)],
    settings: Annotated[Settings, Depends(get_api_settings)],
) -> WebAppInitData:
    raw: str | None = None
    if authorization:
        scheme, _, value = authorization.partition(" ")
        if scheme.lower() == AUTH_SCHEME:
            raw = value.strip()
    return validate_init_data(
        raw,
        bot_token=settings.bot_token.get_secret_value(),
        max_age=timedelta(seconds=settings.webapp_auth_max_age_sec),
    )


async def get_throttled_init_data(
    request: Request,
    init_data: Annotated[WebAppInitData, Depends(get_init_data)],
    settings: Annotated[Settings, Depends(get_api_settings)],
) -> WebAppInitData:
    """Per-user limit, counted after the signature check and before any database query."""
    redis: Redis | None = getattr(request.app.state, "redis", None)
    if redis is not None:
        limit = Limit(settings.api_rate_limit_per_minute, API_WINDOW_SEC)
        limiter = RateLimiter(redis, [limit], scope=API_SCOPE)
        if not await limiter.hit_or_open(init_data.user.id):
            raise ApiError(429, "rate_limited", "too many requests, try again in a minute")
    return init_data


async def get_current_user(
    init_data: Annotated[WebAppInitData, Depends(get_throttled_init_data)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> User:
    """The user behind the *signed* Telegram id. Unknown or not yet onboarded → 403."""
    user = await UserService(session).get_by_tg_id(init_data.user.id)
    if user is None:
        raise ApiError(403, "user_not_registered", "open the bot and press /start first")
    if user.active_space_id is None:
        raise ApiError(403, "user_not_onboarded", "finish /start in the bot first")
    return user


def get_fx(
    request: Request, session: Annotated[AsyncSession, Depends(get_session)]
) -> FxService | None:
    context: FxContext | None = getattr(request.app.state, "fx", None)
    return context.service(session) if context is not None else None


SessionDep = Annotated[AsyncSession, Depends(get_session)]
UserDep = Annotated[User, Depends(get_current_user)]
FxDep = Annotated[FxService | None, Depends(get_fx)]
