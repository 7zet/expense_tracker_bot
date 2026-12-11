"""Groups a burst of forwarded notifications into one summary card (CLAUDE.md §2.2 item 4).

When a user selects ten notifications in a bank bot and forwards them, Telegram delivers ten
separate messages within a second or two. Each one is parsed by its own update handler; this
module collects the resulting draft ids per user in Redis and delivers them once the burst is
over:

* ``begin(user, token)`` at the start of a forward handler — the message (token = chat id +
  message id) is in flight;
* ``finish(user, token, chat, draft_ids)`` after the handler's transaction is committed (or
  ``abort`` when it failed) — the drafts are queued and a flush is scheduled
  ``FORWARD_BATCH_WINDOW_SEC`` later;
* the flush runs only if nothing else arrived meanwhile (sequence number unchanged) and no
  message is still being parsed (in-flight set empty; entries older than
  ``INFLIGHT_MAX_AGE_SEC`` are ignored, so a handler that died without ``finish`` cannot block
  later bursts). Check-and-take is one Lua script, so two flushes never deliver the same drafts.

Delivery: drafts from a single message → the normal confirmation card(s); from several messages
→ one summary card with "✅ Save all" / "👀 Review one by one". Keys expire after
``KEY_TTL_SEC``. Redis errors fall back to delivering right away.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Sequence
from typing import Any, Final

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.utils.i18n import I18n
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.bot.cards import batch_summary_card
from app.bot.delivery import BotTarget, CardTarget, deliver_draft_cards
from app.bot.keyboards.drafts import batch_keyboard
from app.config import APP_SLUG
from app.logging import get_logger
from app.models import User
from app.services import ForwardBatchService
from app.services.drafts import user_tz, utcnow
from app.services.fx import FxContext

log = get_logger(__name__)

KEY_PREFIX: Final = f"{APP_SLUG}:fwd"
KEY_TTL_SEC: Final = 300
# Longer than the slowest parse (LLM: attempts × timeout); older in-flight marks are stale.
INFLIGHT_MAX_AGE_SEC: Final = 90

# KEYS: seq, inflight (sorted set token → start time), items.
# ARGV: expected seq, stale cutoff. Returns the queued items or nil.
_TAKE_SCRIPT: Final = """
if redis.call('GET', KEYS[1]) ~= ARGV[1] then return false end
redis.call('ZREMRANGEBYSCORE', KEYS[2], '-inf', ARGV[2])
if redis.call('ZCARD', KEYS[2]) > 0 then return false end
local items = redis.call('LRANGE', KEYS[3], 0, -1)
redis.call('DEL', KEYS[3])
return items
"""

# (user id, chat id, one list of draft ids per forwarded message)
Deliver = Callable[[int, int, list[list[int]]], Awaitable[None]]
Sleep = Callable[[float], Awaitable[Any]]


class ForwardBatcher:
    def __init__(
        self,
        redis: Any,
        *,
        window_sec: float,
        deliver: Deliver,
        sleep: Sleep = asyncio.sleep,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.redis = redis
        self.window_sec = window_sec
        self.deliver = deliver
        self._sleep = sleep
        self._clock = clock
        self._tasks: set[asyncio.Task[None]] = set()

    @staticmethod
    def _keys(user_id: int) -> tuple[str, str, str]:
        base = f"{KEY_PREFIX}:{user_id}"
        return f"{base}:seq", f"{base}:inflight", f"{base}:items"

    async def begin(self, user_id: int, token: str) -> None:
        seq, inflight, _items = self._keys(user_id)
        try:
            async with self.redis.pipeline(transaction=True) as pipe:
                pipe.incr(seq)
                pipe.zadd(inflight, {token: self._clock()})
                pipe.expire(seq, KEY_TTL_SEC)
                pipe.expire(inflight, KEY_TTL_SEC)
                await pipe.execute()
        except (RedisError, OSError) as exc:
            log.warning("forward_batch.redis_failed", step="begin", error=type(exc).__name__)

    async def finish(
        self, user_id: int, token: str, chat_id: int, draft_ids: Sequence[int] | None
    ) -> None:
        """The message is done. `draft_ids` empty/None: it produced no drafts."""
        seq, inflight, items = self._keys(user_id)
        try:
            async with self.redis.pipeline(transaction=True) as pipe:
                if draft_ids:
                    pipe.rpush(items, json.dumps({"chat_id": chat_id, "drafts": list(draft_ids)}))
                    pipe.expire(items, KEY_TTL_SEC)
                pipe.zrem(inflight, token)
                pipe.incr(seq)
                pipe.expire(seq, KEY_TTL_SEC)
                results = await pipe.execute()
        except (RedisError, OSError) as exc:
            log.warning("forward_batch.redis_failed", step="finish", error=type(exc).__name__)
            if draft_ids:
                await self._deliver(user_id, chat_id, [list(draft_ids)])
            return
        self._schedule(user_id, int(results[-2]))

    async def abort(self, user_id: int, token: str) -> None:
        """The handler failed: no drafts, but the burst must not wait for this message."""
        await self.finish(user_id, token, 0, None)

    def _schedule(self, user_id: int, seq: int) -> None:
        task = asyncio.create_task(self._flush_later(user_id, seq))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _flush_later(self, user_id: int, seq: int) -> None:
        await self._sleep(self.window_sec)
        await self.flush(user_id, seq)

    async def flush(self, user_id: int, seq: int) -> bool:
        """Deliver the queued drafts if the burst is over. True when something was delivered."""
        try:
            cutoff = self._clock() - INFLIGHT_MAX_AGE_SEC
            raw = await self.redis.eval(
                _TAKE_SCRIPT, 3, *self._keys(user_id), str(seq), repr(cutoff)
            )
        except (RedisError, OSError) as exc:
            log.warning("forward_batch.redis_failed", step="flush", error=type(exc).__name__)
            return False
        if not raw:
            return False
        entries = [json.loads(item) for item in raw]
        groups = [[int(i) for i in entry["drafts"]] for entry in entries]
        await self._deliver(user_id, int(entries[0]["chat_id"]), groups)
        return True

    async def _deliver(self, user_id: int, chat_id: int, groups: list[list[int]]) -> None:
        try:
            await self.deliver(user_id, chat_id, groups)
        except Exception as exc:  # a failed delivery must never kill the bot
            log.exception("forward_batch.deliver_failed", user_id=user_id, error=str(exc)[:200])

    async def drain(self) -> None:
        """Wait for scheduled flushes (graceful shutdown)."""
        if self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)


async def deliver_forward_batch(
    target: CardTarget,
    groups: list[list[int]],
    user: User,
    session: AsyncSession,
    fx: FxContext | None,
) -> None:
    """One message → its normal card(s); several → one summary card (batch)."""
    service = ForwardBatchService(session, fx=fx.service(session) if fx is not None else None)
    pending = [await service.pending_views(user, ids) for ids in groups]
    pending = [views for views in pending if views]
    views = [view for group in pending for view in group]
    if not views:
        return
    if len(pending) == 1:
        await deliver_draft_cards(target, views, user, session, fx)
        return
    batch_id = await service.create_batch(user, [v.id for v in views])
    text = batch_summary_card(views, len(pending), user.language, user_tz(user), utcnow())
    await target.send(text, batch_keyboard(batch_id))
    log.info("forward_batch.summary", user_id=user.id, drafts=len(views), messages=len(pending))


class ForwardDelivery:
    """The bot-side `Deliver`: own DB session, the user's locale, cards via the Bot API."""

    def __init__(
        self,
        bot: Bot,
        session_factory: async_sessionmaker[AsyncSession],
        i18n: I18n,
        fx: FxContext | None = None,
    ) -> None:
        self.bot = bot
        self.session_factory = session_factory
        self.i18n = i18n
        self.fx = fx

    async def __call__(self, user_id: int, chat_id: int, groups: list[list[int]]) -> None:
        async with self.session_factory() as session:
            user = await session.get(User, user_id)
            if user is None:
                return
            with self.i18n.context(), self.i18n.use_locale(user.language.value):
                try:
                    await deliver_forward_batch(
                        BotTarget(self.bot, chat_id), groups, user, session, self.fx
                    )
                except TelegramAPIError as exc:
                    log.info("forward_batch.send_failed", error=type(exc).__name__)
            await session.commit()
