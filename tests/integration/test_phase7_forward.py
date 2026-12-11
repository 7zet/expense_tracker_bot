"""Phase 7: forwarded bank / card notifications against the real DB and Redis.

Every notification text is synthetic ("TESTBANK ...", generic English) — no real bank format.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from itertools import count
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram.types import InlineKeyboardMarkup, Message, MessageOriginUser
from aiogram.types import User as TgUser
from aiogram.utils.i18n import I18n
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.fake import FakeProvider
from app.ai.parser import AIParser
from app.ai.rate_limit import Limit, RateLimiter
from app.ai.schemas import LLMBankParseResult, LLMTransaction
from app.bank_parsers import BankParserRegistry
from app.bot.callbacks import BatchAction, ForwardBatchCallback
from app.bot.forward_batch import ForwardBatcher, ForwardDelivery, deliver_forward_batch
from app.bot.routers import build_root_router, input_forward
from app.domain.enums import DraftStatus, Role, Source, SpaceType
from app.models import Draft, Membership, RawInput, Transaction, User
from app.services import (
    BankInputService,
    DraftService,
    ForwardBatchService,
    SpaceService,
    TransactionService,
)
from tests.bank_helpers import BrokenParser, TestBankParser
from tests.integration.factories import make_onboarded_user, make_user
from tests.integration.test_phase2_handlers import buttons, make_callback, make_message

pytestmark = pytest.mark.integration

DEBIT = (
    "TESTBANK DEBIT 45000.00 UZS AT DUMMY SHOP CARD 9999 8888 7777 1234\nBalance: 5000000.00 UZS"
)
UNKNOWN = "Generic payment notice\nCard 9999 8888 7777 4321\nAmount: 12.50 USD\nBalance: 900.00 USD"
_ids = count(900_000)


def registry() -> BankParserRegistry:
    return BankParserRegistry([TestBankParser()])


def forwarded(text: str, *, sent: datetime | None = None) -> MagicMock:
    message = make_message(text)
    message.caption = None
    message.photo = None
    message.document = None
    message.message_id = next(_ids)
    message.forward_origin = MessageOriginUser(
        date=sent or datetime.now(UTC),
        sender_user=TgUser(id=1, is_bot=True, first_name="Test", username="testbank_bot"),
    )
    return message


async def forward(
    session: AsyncSession,
    user: User,
    text: str,
    parser: AIParser | None = None,
    **kwargs: Any,
) -> MagicMock:
    message = kwargs.pop("message", None) or forwarded(text)
    await input_forward.on_forward(
        message,
        user,
        session,
        parser or AIParser(None, None),
        bank_parsers=kwargs.pop("bank_parsers", registry()),
        **kwargs,
    )
    return message


def llm(*items: LLMTransaction, is_transaction: bool = True) -> FakeProvider:
    return FakeProvider(
        bank_result=LLMBankParseResult(is_transaction=is_transaction, transactions=list(items))
    )


def ltx(**overrides: Any) -> LLMTransaction:
    data: dict[str, Any] = {"kind": "expense", "amount": "12.50", "currency": "USD"}
    data.update(overrides)
    return LLMTransaction.model_validate(data)


async def drafts_of(session: AsyncSession, user: User) -> list[Draft]:
    return list(
        await session.scalars(select(Draft).where(Draft.user_id == user.id).order_by(Draft.id))
    )


async def raw_inputs_of(session: AsyncSession, user: User) -> list[RawInput]:
    return list(await session.scalars(select(RawInput).where(RawInput.user_id == user.id)))


def answers(message: MagicMock) -> list[str]:
    return [str(call.args[0]) for call in message.answer.await_args_list]


# ------------------------------------------------------------------------- parser hit
async def test_registered_parser_creates_a_card_without_llm(
    db_session: AsyncSession, en: I18n
) -> None:
    user = await make_onboarded_user(db_session)
    provider = FakeProvider()
    message = await forward(db_session, user, DEBIT, AIParser(provider, None))

    assert provider.calls == 0
    [draft] = await drafts_of(db_session, user)
    assert draft.source is Source.BANK_FORWARD
    assert draft.status is DraftStatus.PENDING
    assert draft.dedup_hash is not None
    assert len(draft.dedup_hash) == 64
    assert draft.payload["merchant"] == "DUMMY SHOP"
    assert draft.payload["amount"] == "45000.00"
    assert draft.chat_id == 42
    assert draft.message_id is not None
    card = message.answer.await_args
    assert "45 000" in card.args[0]
    assert "DUMMY SHOP" in card.args[0]
    assert "✅ Save" in buttons(card.kwargs["reply_markup"])

    [raw] = await raw_inputs_of(db_session, user)
    assert raw.source is Source.BANK_FORWARD
    assert raw.text == "TESTBANK DEBIT 45000.00 UZS AT DUMMY SHOP CARD ****1234"


async def test_origin_date_becomes_the_record_date(db_session: AsyncSession, en: I18n) -> None:
    user = await make_onboarded_user(db_session)
    sent = datetime.now(UTC).replace(microsecond=0) - timedelta(days=2)
    await forward(db_session, user, DEBIT, message=forwarded(DEBIT, sent=sent))
    [draft] = await drafts_of(db_session, user)
    assert datetime.fromisoformat(draft.payload["occurred_at"]) == sent


async def test_parser_says_no_transaction(db_session: AsyncSession, en: I18n) -> None:
    user = await make_onboarded_user(db_session)
    provider = FakeProvider()
    message = await forward(db_session, user, "TESTBANK CODE 000000", AIParser(provider, None))
    assert "couldn't find a completed payment" in answers(message)[0]
    assert provider.calls == 0  # a matching parser's "no" is final: no LLM call
    assert await drafts_of(db_session, user) == []
    assert len(await raw_inputs_of(db_session, user)) == 1


async def test_crashing_parser_falls_through_to_the_llm(db_session: AsyncSession, en: I18n) -> None:
    user = await make_onboarded_user(db_session)
    provider = llm(ltx(merchant="GENERIC SHOP"))
    await forward(
        db_session,
        user,
        UNKNOWN,
        AIParser(provider, None),
        bank_parsers=BankParserRegistry([BrokenParser()]),
    )
    assert provider.calls == 1
    [draft] = await drafts_of(db_session, user)
    assert draft.payload["currency"] == "USD"


# ------------------------------------------------------------------------- LLM fallback
async def test_unknown_format_goes_to_the_llm_sanitized(db_session: AsyncSession, en: I18n) -> None:
    user = await make_onboarded_user(db_session)
    provider = llm(ltx(merchant="GENERIC SHOP"))
    message = await forward(db_session, user, UNKNOWN, AIParser(provider, None))

    [request] = provider.requests
    assert "9999" not in request.text
    assert "8888" not in request.text
    assert "****4321" in request.text
    assert "900.00" not in request.text
    assert "Balance" not in request.text
    [draft] = await drafts_of(db_session, user)
    assert draft.source is Source.BANK_FORWARD
    assert draft.payload["merchant"] == "GENERIC SHOP"
    assert "12.50 USD" in message.answer.await_args.args[0]
    [raw] = await raw_inputs_of(db_session, user)
    assert raw.text == request.text


async def test_llm_says_not_a_transaction(db_session: AsyncSession, en: I18n) -> None:
    user = await make_onboarded_user(db_session)
    message = await forward(db_session, user, UNKNOWN, AIParser(llm(is_transaction=False), None))
    assert "couldn't find a completed payment" in answers(message)[0]
    assert await drafts_of(db_session, user) == []


async def test_no_llm_gives_a_friendly_hint(db_session: AsyncSession, en: I18n) -> None:
    user = await make_onboarded_user(db_session)
    message = await forward(db_session, user, UNKNOWN, AIParser(None, None))
    [text] = answers(message)
    assert "AI features" in text
    assert "<i>taksi 25k</i>" in text
    assert await drafts_of(db_session, user) == []
    assert await raw_inputs_of(db_session, user) == []
    # ...while a known format still works without any AI
    await forward(db_session, user, DEBIT, AIParser(None, None))
    assert len(await drafts_of(db_session, user)) == 1


async def test_rate_limit_is_shared_with_other_llm_input(
    db_session: AsyncSession, redis: Redis, en: I18n
) -> None:
    user = await make_onboarded_user(db_session)
    provider = llm(ltx())
    parser = AIParser(provider, RateLimiter(redis, [Limit(1, 60)]))
    await forward(db_session, user, UNKNOWN, parser)
    message = await forward(db_session, user, UNKNOWN + "\nRef 2", parser)
    assert "⏳" in answers(message)[0]
    assert provider.calls == 1
    # parser hits never touch the limit
    await forward(db_session, user, DEBIT, parser)
    assert len(await drafts_of(db_session, user)) == 2


async def test_empty_after_sanitizing_and_before_start(db_session: AsyncSession, en: I18n) -> None:
    user = await make_onboarded_user(db_session)
    message = await forward(db_session, user, "Balance: 100 UZS")
    assert "couldn't find" in answers(message)[0]
    newcomer = await make_user(db_session)
    message = await forward(db_session, newcomer, DEBIT)
    assert "/start" in answers(message)[0]


async def test_viewer_only_user(db_session: AsyncSession, en: I18n) -> None:
    from unittest.mock import patch

    from app.services.errors import NoWritableSpaceError

    user = await make_onboarded_user(db_session)
    with patch.object(
        BankInputService, "handle_forward", AsyncMock(side_effect=NoWritableSpaceError("x"))
    ):
        message = await forward(db_session, user, DEBIT)
    assert "🔒" in answers(message)[0]


# ------------------------------------------------------------------------- duplicates
async def test_same_notification_twice_is_a_duplicate(db_session: AsyncSession, en: I18n) -> None:
    user = await make_onboarded_user(db_session)
    provider = llm(ltx())
    parser = AIParser(provider, None)
    await forward(db_session, user, UNKNOWN, parser)
    # Same notification, different spacing/case and a different masked card middle part.
    again = UNKNOWN.replace("9999 8888 7777", "1111 2222 3333").upper().replace("\n", "\n\n")
    message = await forward(db_session, user, again, parser)
    assert "already forwarded this notification" in answers(message)[0]
    assert provider.calls == 1  # no second LLM call
    assert len(await drafts_of(db_session, user)) == 1

    other = await make_onboarded_user(db_session, first_name="Vali")
    await forward(db_session, other, UNKNOWN, parser)  # per user
    assert len(await drafts_of(db_session, other)) == 1


async def test_duplicate_rules_follow_the_draft_lifecycle(
    db_session: AsyncSession, en: I18n
) -> None:
    user = await make_onboarded_user(db_session)
    await forward(db_session, user, DEBIT)
    [draft] = await drafts_of(db_session, user)

    # cancelled → may be forwarded again
    await DraftService(db_session).cancel(user, draft.id)
    await forward(db_session, user, DEBIT)
    _first, second = await drafts_of(db_session, user)
    assert second.status is DraftStatus.PENDING

    # saved → "already saved"
    transactions = TransactionService(db_session)
    saved = await transactions.create_from_draft(user, second.id)
    message = await forward(db_session, user, DEBIT)
    assert "already saved as a record" in answers(message)[0]

    # undone → the earlier card is pending again → "card is above"
    await transactions.undo(user, saved.id)
    message = await forward(db_session, user, DEBIT)
    assert "already forwarded" in answers(message)[0]
    assert len(await drafts_of(db_session, user)) == 2

    # saved again, then deleted from /last → may be forwarded again
    saved = await transactions.create_from_draft(user, second.id)
    await transactions.delete(user, saved.id)
    await forward(db_session, user, DEBIT)
    assert len(await drafts_of(db_session, user)) == 3


async def test_expired_draft_is_not_a_duplicate(db_session: AsyncSession, en: I18n) -> None:
    user = await make_onboarded_user(db_session)
    await forward(db_session, user, DEBIT)
    [draft] = await drafts_of(db_session, user)
    draft.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    await db_session.flush()
    await forward(db_session, user, DEBIT)
    assert len(await drafts_of(db_session, user)) == 2


# ------------------------------------------------------------------------- batching (Redis)
class Collector:
    def __init__(self, error: Exception | None = None) -> None:
        self.calls: list[tuple[int, int, list[list[int]]]] = []
        self.error = error

    async def __call__(self, user_id: int, chat_id: int, groups: list[list[int]]) -> None:
        self.calls.append((user_id, chat_id, groups))
        if self.error is not None:
            raise self.error


async def no_sleep(_delay: float) -> None:
    await asyncio.sleep(0)


async def test_burst_is_delivered_once_with_every_message(redis: Redis) -> None:
    collector = Collector()
    batcher = ForwardBatcher(redis, window_sec=3, deliver=collector, sleep=no_sleep)
    await batcher.begin(7, "a")
    await batcher.begin(7, "b")
    await batcher.begin(7, "c")
    await batcher.finish(7, "a", 42, [1])
    await batcher.finish(7, "b", 42, None)  # e.g. a duplicate: no drafts
    await batcher.finish(7, "c", 42, [2, 3])
    await batcher.drain()
    assert collector.calls == [(7, 42, [[1], [2, 3]])]


async def test_message_still_in_flight_holds_the_batch(redis: Redis) -> None:
    collector = Collector()
    batcher = ForwardBatcher(redis, window_sec=3, deliver=collector, sleep=no_sleep)
    await batcher.begin(7, "a")
    await batcher.begin(7, "b")
    await batcher.finish(7, "a", 42, [1])
    await batcher.drain()
    assert collector.calls == []  # "b" is still being parsed
    await batcher.finish(7, "b", 42, [2])
    await batcher.drain()
    assert collector.calls == [(7, 42, [[1], [2]])]


async def test_newer_message_postpones_the_flush(redis: Redis) -> None:
    collector = Collector()
    batcher = ForwardBatcher(redis, window_sec=3, deliver=collector)
    await batcher.begin(7, "a")
    await batcher.finish(7, "a", 42, [1])
    seq_a = int(await redis.get("expense_tracker:fwd:7:seq") or 0)
    await batcher.begin(7, "b")
    assert await batcher.flush(7, seq_a) is False  # outdated: "b" arrived meanwhile
    await batcher.finish(7, "b", 42, [2])
    seq_b = int(await redis.get("expense_tracker:fwd:7:seq") or 0)
    assert await batcher.flush(7, seq_b) is True
    assert await batcher.flush(7, seq_b) is False  # taken exactly once
    assert collector.calls == [(7, 42, [[1], [2]])]
    for task in list(batcher._tasks):
        task.cancel()


async def test_stale_in_flight_mark_and_abort_do_not_block(redis: Redis) -> None:
    now = [1000.0]
    collector = Collector()
    batcher = ForwardBatcher(
        redis, window_sec=3, deliver=collector, sleep=no_sleep, clock=lambda: now[0]
    )
    await batcher.begin(7, "dead")  # a handler that never finished
    now[0] += 600
    await batcher.begin(7, "a")
    await batcher.finish(7, "a", 42, [1])
    await batcher.begin(7, "b")
    await batcher.abort(7, "b")
    await batcher.drain()
    assert collector.calls == [(7, 42, [[1]])]


async def test_users_are_batched_separately(redis: Redis) -> None:
    collector = Collector()
    batcher = ForwardBatcher(redis, window_sec=3, deliver=collector, sleep=no_sleep)
    await batcher.begin(1, "a")
    await batcher.begin(2, "a")
    await batcher.finish(1, "a", 11, [1])
    await batcher.finish(2, "a", 22, [2])
    await batcher.drain()
    assert sorted(collector.calls) == [(1, 11, [[1]]), (2, 22, [[2]])]


async def test_redis_down_delivers_right_away_and_errors_are_contained() -> None:
    broken = MagicMock()
    broken.pipeline.side_effect = RedisError("down")
    broken.eval = AsyncMock(side_effect=RedisError("down"))
    collector = Collector(error=RuntimeError("telegram down"))
    batcher = ForwardBatcher(broken, window_sec=3, deliver=collector, sleep=no_sleep)
    await batcher.begin(7, "a")  # logged, not raised
    await batcher.finish(7, "a", 42, [1])  # falls back to delivering now; its error is logged
    assert collector.calls == [(7, 42, [[1]])]
    assert await batcher.flush(7, 1) is False


async def test_handler_hands_drafts_to_the_batcher(
    db_session: AsyncSession, redis: Redis, en: I18n
) -> None:
    user = await make_onboarded_user(db_session)
    collector = Collector()
    batcher = ForwardBatcher(redis, window_sec=3, deliver=collector, sleep=no_sleep)
    message = await forward(db_session, user, DEBIT, forward_batcher=batcher)
    duplicate = await forward(db_session, user, DEBIT, forward_batcher=batcher)
    await batcher.drain()
    [draft] = await drafts_of(db_session, user)
    assert collector.calls == [(user.id, 42, [[draft.id]])]
    message.answer.assert_not_awaited()  # cards come from the batcher
    assert "already forwarded" in answers(duplicate)[0]


async def test_handler_error_aborts_the_in_flight_mark(
    db_session: AsyncSession, redis: Redis, en: I18n
) -> None:
    from unittest.mock import patch

    user = await make_onboarded_user(db_session)
    batcher = ForwardBatcher(redis, window_sec=3, deliver=Collector(), sleep=no_sleep)
    with (
        patch.object(BankInputService, "handle_forward", AsyncMock(side_effect=RuntimeError)),
        pytest.raises(RuntimeError),
    ):
        await forward(db_session, user, DEBIT, forward_batcher=batcher)
    await batcher.drain()
    assert await redis.zcard(f"expense_tracker:fwd:{user.id}:inflight") == 0


# ------------------------------------------------------------------------- batch delivery (DB)
class FakeTarget:
    has_placeholder = False

    def __init__(self) -> None:
        self.sent: list[tuple[str, InlineKeyboardMarkup | None]] = []
        self.ids = count(1)

    async def send(self, text: str, markup: InlineKeyboardMarkup | None) -> tuple[int, int]:
        self.sent.append((text, markup))
        return 42, next(self.ids)

    async def replace_placeholder(
        self, text: str, markup: InlineKeyboardMarkup | None
    ) -> tuple[int, int]:
        return await self.send(text, markup)


async def make_drafts(session: AsyncSession, user: User, *texts: str) -> list[list[int]]:
    service = BankInputService(session, AIParser(None, None))
    groups = []
    for text in texts:
        result = await service.handle_forward(user, text, None, registry())
        groups.append([d.id for d in result.drafts])
    return groups


async def test_single_message_gets_normal_cards(db_session: AsyncSession, en: I18n) -> None:
    user = await make_onboarded_user(db_session)
    groups = await make_drafts(
        db_session, user, "TESTBANK DEBIT 10 UZS AT A\nTESTBANK CREDIT 20 UZS AT B"
    )
    target = FakeTarget()
    await deliver_forward_batch(target, groups, user, db_session, None)
    texts = [text for text, _ in target.sent]
    assert texts[0].startswith("I found 2 records")
    assert "✅ Save" in buttons(target.sent[1][1])  # type: ignore[arg-type]
    drafts = await drafts_of(db_session, user)
    assert all(d.message_id is not None and d.batch_id is None for d in drafts)


async def test_several_messages_get_one_summary_card(db_session: AsyncSession, en: I18n) -> None:
    user = await make_onboarded_user(db_session)
    groups = await make_drafts(
        db_session,
        user,
        "TESTBANK DEBIT 10 UZS AT SHOP ONE",
        "TESTBANK DEBIT 20 UZS AT SHOP TWO",
        "TESTBANK CREDIT 30 USD AT PAYER",
    )
    cancelled = groups[2][0]
    await DraftService(db_session).cancel(user, cancelled)
    target = FakeTarget()
    await deliver_forward_batch(target, groups, user, db_session, None)

    [(text, markup)] = target.sent
    assert "2 records</b> from 2 forwarded messages" in text
    assert "SHOP ONE" in text
    assert "SHOP TWO" in text
    assert "PAYER" not in text
    assert markup is not None
    assert buttons(markup) == ["✅ Save all", "👀 Review one by one"]
    drafts = {d.id: d for d in await drafts_of(db_session, user)}
    batch_ids = {drafts[i].batch_id for group in groups[:2] for i in group}
    assert len(batch_ids) == 1
    assert None not in batch_ids
    assert drafts[cancelled].batch_id is None
    data = markup.inline_keyboard[0][0].callback_data or ""
    assert ForwardBatchCallback.unpack(data).batch_id == batch_ids.pop()

    nothing = FakeTarget()
    await deliver_forward_batch(nothing, [[cancelled]], user, db_session, None)
    assert nothing.sent == []


async def test_forward_delivery_opens_its_own_session(db_session: AsyncSession, i18n: I18n) -> None:
    user = await make_onboarded_user(db_session, language_code="en")
    groups = await make_drafts(db_session, user, "TESTBANK DEBIT 10 UZS AT A")

    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        yield db_session

    bot = MagicMock()
    bot.send_message = AsyncMock(
        return_value=SimpleNamespace(chat=SimpleNamespace(id=42), message_id=77)
    )
    delivery = ForwardDelivery(bot, factory, i18n)  # type: ignore[arg-type]
    await delivery(user.id, 42, groups)
    await delivery(10**12, 42, groups)  # unknown user: nothing happens
    bot.send_message.assert_awaited_once()
    assert "✅ Save" in buttons(bot.send_message.await_args.kwargs["reply_markup"])
    [draft] = await drafts_of(db_session, user)
    assert draft.message_id == 77


# ------------------------------------------------------------------------- summary card buttons
async def make_batch(session: AsyncSession, user: User, *texts: str) -> str:
    groups = await make_drafts(session, user, *texts)
    return await ForwardBatchService(session).create_batch(
        user, [i for group in groups for i in group]
    )


def batch_callback(action: BatchAction, batch_id: str) -> tuple[MagicMock, ForwardBatchCallback]:
    callback = make_callback()
    callback.message.answer = AsyncMock(
        side_effect=lambda *a, **k: SimpleNamespace(
            chat=SimpleNamespace(id=42), message_id=next(_ids)
        )
    )
    return callback, ForwardBatchCallback(action=action, batch_id=batch_id)


async def test_save_all(db_session: AsyncSession, en: I18n) -> None:
    user = await make_onboarded_user(db_session)
    batch_id = await make_batch(
        db_session, user, "TESTBANK DEBIT 10 UZS AT SHOP ONE", "TESTBANK DEBIT 20 UZS AT SHOP TWO"
    )
    first, second = await drafts_of(db_session, user)
    second.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    await db_session.flush()

    callback, data = batch_callback(BatchAction.SAVE_ALL, batch_id)
    await input_forward.on_batch_save_all(callback, data, user, db_session)
    text = callback.message.edit_text.await_args.args[0]
    assert "Saved 1 records" in text
    assert "SHOP ONE" in text
    assert "1 could not be saved" in text
    await db_session.refresh(first)
    assert first.status is DraftStatus.SAVED
    [record] = list(await db_session.scalars(select(Transaction)))
    assert record.source is Source.BANK_FORWARD
    assert record.merchant == "SHOP ONE"

    again, data = batch_callback(BatchAction.SAVE_ALL, batch_id)
    await input_forward.on_batch_save_all(again, data, user, db_session)
    assert again.answer.await_args.kwargs.get("show_alert") is True


async def test_save_all_respects_permissions(db_session: AsyncSession, en: I18n) -> None:
    owner = await make_onboarded_user(db_session)
    member = await make_onboarded_user(db_session, first_name="Vali")
    team = await SpaceService(db_session).create(owner, name="Uy", space_type=SpaceType.TEAM)
    db_session.add(Membership(space_id=team.id, user_id=member.id, role=Role.MEMBER))
    await db_session.flush()

    batch_id = await make_batch(
        db_session, member, "TESTBANK DEBIT 10 UZS AT SHOP ONE", "TESTBANK DEBIT 20 UZS AT SHOP TWO"
    )
    first, _second = await drafts_of(db_session, member)
    await DraftService(db_session).set_space(member, first.id, team.id)
    membership = await db_session.get(Membership, (team.id, member.id))
    assert membership is not None
    membership.role = Role.VIEWER  # demoted after the draft was made
    await db_session.flush()

    callback, data = batch_callback(BatchAction.SAVE_ALL, batch_id)
    await input_forward.on_batch_save_all(callback, data, member, db_session)
    text = callback.message.edit_text.await_args.args[0]
    assert "Saved 1 records" in text
    assert "SHOP TWO" in text
    assert "1 could not be saved" in text
    saved = list(await db_session.scalars(select(Transaction)))
    assert [t.merchant for t in saved] == ["SHOP TWO"]

    # someone else's batch id finds nothing
    stranger, data = batch_callback(BatchAction.SAVE_ALL, batch_id)
    await input_forward.on_batch_save_all(stranger, data, owner, db_session)
    assert stranger.answer.await_args.kwargs.get("show_alert") is True


async def test_review_one_by_one(db_session: AsyncSession, en: I18n) -> None:
    user = await make_onboarded_user(db_session)
    batch_id = await make_batch(
        db_session, user, "TESTBANK DEBIT 10 UZS AT SHOP ONE", "TESTBANK DEBIT 20 UZS AT SHOP TWO"
    )
    callback, data = batch_callback(BatchAction.REVIEW, batch_id)
    await input_forward.on_batch_review(callback, data, user, db_session)
    assert "Reviewing 2 records" in callback.message.edit_text.await_args.args[0]
    cards = callback.message.answer.await_args_list
    assert len(cards) == 2
    assert "SHOP ONE" in cards[0].args[0]
    assert "SHOP TWO" in cards[1].args[0]
    assert all(d.message_id is not None for d in await drafts_of(db_session, user))

    # after both are handled, the summary has nothing left to review
    for draft in await drafts_of(db_session, user):
        await DraftService(db_session).cancel(user, draft.id)
    again, data = batch_callback(BatchAction.REVIEW, batch_id)
    await input_forward.on_batch_review(again, data, user, db_session)
    assert again.answer.await_args.kwargs.get("show_alert") is True
    again.message.answer.assert_not_awaited()


# ------------------------------------------------------------------------- routing
def test_forward_router_runs_before_photo_voice_and_text() -> None:
    root = build_root_router()
    names = [r.name for r in root.sub_routers]
    for child in root.sub_routers:  # module-level routers: detach for other tests
        child._parent_router = None
    position = names.index("input_forward")
    assert position < names.index("input_photo")
    assert position < names.index("input_voice")
    assert position < names.index("input_text")


@pytest.mark.parametrize(
    ("update", "expected"),
    [
        ({"text": "TESTBANK DEBIT 1 UZS"}, True),
        (
            {
                "caption": "TESTBANK DEBIT 1 UZS",
                "audio": {"file_id": "a", "file_unique_id": "a", "duration": 1},
            },
            True,
        ),
        ({"text": "TESTBANK DEBIT 1 UZS", "forward": False}, False),
        (
            {
                "caption": "x",
                "photo": [{"file_id": "p", "file_unique_id": "p", "width": 1, "height": 1}],
            },
            False,
        ),
        ({"forward": True}, False),  # a forwarded sticker etc. without text
    ],
)
async def test_forward_filter(update: dict[str, Any], expected: bool) -> None:
    data = dict(update)
    is_forward = data.pop("forward", True)
    payload: dict[str, Any] = {
        "message_id": 1,
        "date": 0,
        "chat": {"id": 42, "type": "private"},
        **data,
    }
    if is_forward:
        payload["forward_origin"] = {
            "type": "user",
            "date": 0,
            "sender_user": {"id": 1, "is_bot": True, "first_name": "Test"},
        }
    message = Message.model_validate(payload)
    handler = next(
        h for h in input_forward.router.message.handlers if h.callback is input_forward.on_forward
    )
    matched, _ = await handler.check(message)
    assert matched is expected
