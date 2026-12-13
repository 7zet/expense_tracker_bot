"""Har bir so'rovning umumiy qismi: kim so'rayapti, juda ko'p so'rayaptimi, takror emasmi."""

import base64
import binascii
import hashlib
import json
from collections import OrderedDict, deque
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from aiogram import Bot
from fastapi import Depends, Header, Query, Request
from fastapi.encoders import jsonable_encoder

from api.auth import AuthError, read_session, session_key
from config import Config
from db import queries
from db.database import Connection, Database
from services.context import Ctx, utc_iso
from services.errors import InvalidInput
from services.users import open_context

KEEP_KEYS = timedelta(days=2)


class Forbidden(Exception):
    pass


class TooMany(Exception):
    pass


class RateLimit:
    """Oxirgi daqiqadagi so'rovlar soni. Xotirada: API bitta jarayonda ishlaydi."""

    def __init__(self, limit: int, keys: int = 10_000):
        self._limit, self._keys = limit, keys
        self._hits: OrderedDict[Any, deque[float]] = OrderedDict()

    def check(self, key: Any, now: datetime) -> None:
        moment = now.timestamp()
        hits = self._hits.setdefault(key, deque())
        self._hits.move_to_end(key)
        while len(self._hits) > self._keys:
            self._hits.popitem(last=False)
        while hits and hits[0] <= moment - 60:
            hits.popleft()
        if len(hits) >= self._limit:
            raise TooMany
        hits.append(moment)


@dataclass
class State:
    db: Database
    bot: Bot
    config: Config
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)

    def __post_init__(self) -> None:
        self.key = session_key(self.config.session_secret, self.config.telegram_token)
        self.user_limit = RateLimit(240)
        self.heavy_limit = RateLimit(10)  # fayl va xabar yuborish
        self.auth_limit = RateLimit(30)

    def ensure_allowed(self, user_id: int) -> None:
        if self.config.allowed_users and user_id not in self.config.allowed_users:
            raise Forbidden


def get_state(request: Request) -> State:
    return request.app.state.api


StateDep = Annotated[State, Depends(get_state)]


async def get_ctx(state: StateDep, authorization: Annotated[str, Header(include_in_schema=False)] = "") -> Ctx:
    """user_id faqat imzolangan sessiyadan olinadi. Ruxsat har safar qayta tekshiriladi:
    ro'yxatdan chiqarilgan odamning eski sessiyasi ham ishlamaydi."""
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer":
        raise AuthError("Avval ilovani botdan oching")
    now = state.clock()
    user_id = read_session(token, state.key, now)
    state.ensure_allowed(user_id)
    state.user_limit.check(user_id, now)
    ctx = await open_context(state.db, user_id, now, default_tz=state.config.default_tz)
    return replace(ctx, source="ilova")


CtxDep = Annotated[Ctx, Depends(get_ctx)]


async def heavy(state: StateDep, ctx: CtxDep) -> None:
    state.heavy_limit.check(ctx.user_id, ctx.now)


class _Bound:
    """Servislar shu tranzaksiya ichida ishlaydi: yozuv va saqlangan javob yo birga
    yoziladi, yo hech biri."""

    def __init__(self, conn: Connection):
        self._conn = conn

    @asynccontextmanager
    async def read(self) -> AsyncIterator[Connection]:
        yield self._conn

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[Connection]:
        async with self._conn.transaction():
            yield self._conn


class Once:
    """Idempotency-Key: tugma ikki marta bosilsa yoki javob yo'lda yo'qolsa, ikkinchi yozuv yaratilmaydi."""

    def __init__(self, ctx: Ctx, key: str, request: str):
        self._ctx, self._key, self._request = ctx, key, request

    async def __call__(self, work: Callable[[Ctx], Awaitable[Any]]) -> Any:
        ctx = self._ctx
        # ctx.transaction() foydalanuvchini qulflaydi: parallel takror so'rov birinchisini kutadi
        async with ctx.transaction() as conn:
            saved = await queries.get_saved_response(conn, ctx.user_id, self._key)
            if saved:
                if saved["request"] != self._request:
                    raise InvalidInput("Bu so'rov kaliti boshqa amal uchun ishlatilgan")
                return saved["response"]["body"]
            body = jsonable_encoder(await work(replace(ctx, db=_Bound(conn))))
            await queries.save_response(
                conn, ctx.user_id, self._key, self._request, {"body": body}, ctx.stamp,
                utc_iso(ctx.now - KEEP_KEYS),
            )
            return body


async def get_once(
    request: Request, ctx: CtxDep,
    idempotency_key: Annotated[str, Header(min_length=8, max_length=100)],
) -> Once:
    digest = hashlib.sha256(await request.body()).hexdigest()
    return Once(ctx, idempotency_key, f"{request.method} {request.url.path} {digest}")


OnceDep = Annotated[Once, Depends(get_once)]

# --- sahifalash ---

CursorQuery = Annotated[str | None, Query(max_length=300)]
LimitQuery = Annotated[int, Query(ge=1, le=200)]


def encode_cursor(value: Any) -> str | None:
    if value is None:
        return None
    return base64.urlsafe_b64encode(json.dumps(value, ensure_ascii=False).encode()).decode()


def decode_cursor(cursor: str | None, *types: type) -> tuple | None:
    if not cursor:
        return None
    try:
        value = json.loads(base64.urlsafe_b64decode(cursor.encode()))
    except (ValueError, binascii.Error):
        value = None
    if not isinstance(value, list) or [type(v) for v in value] != list(types):
        raise InvalidInput("Sahifa belgisi noto'g'ri")
    return tuple(value)


def paginate(rows: list[dict], cursor: str | None, limit: int) -> dict:
    """Servis butun ro'yxatni tartiblab beradi, bu yerda oxirgi ko'rilgan yozuvdan davom etiladi."""
    start = 0
    if after := decode_cursor(cursor, int):
        places = [i for i, r in enumerate(rows) if r["id"] == after[0]]
        if not places:
            raise InvalidInput("Ro'yxat o'zgardi, boshidan yuklang")
        start = places[0] + 1
    page = rows[start : start + limit]
    more = start + limit < len(rows)
    return {"items": page, "next_cursor": encode_cursor([page[-1]["id"]]) if more else None}
