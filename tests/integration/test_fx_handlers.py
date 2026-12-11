"""Handlers with FX: card previews and saved snapshot, /kurs, base-currency setting in /spaces."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from aiogram.utils.i18n import I18n
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.parser import AIParser
from app.bot.callbacks import (
    DraftAction,
    DraftCallback,
    SpaceAction,
    SpaceCallback,
    SpaceCurrencyCallback,
)
from app.bot.routers import drafts as drafts_router
from app.bot.routers import input_text, rates, spaces
from app.domain.enums import Role, SpaceType
from app.domain.fx import FxSource
from app.services import SpaceService
from app.services.fx import FxCache, FxContext
from tests.fx_helpers import CBU_POINTS, FakeSource
from tests.integration.factories import make_onboarded_user, make_user
from tests.integration.test_drafts_transactions import add_member
from tests.integration.test_phase2_handlers import buttons, last_draft, make_callback, make_message

pytestmark = pytest.mark.integration


@pytest.fixture
def en_ctx(i18n: I18n) -> Iterator[I18n]:
    with i18n.context(), i18n.use_locale("en"):
        yield i18n


def fx_context(redis: Redis | None = None) -> FxContext:
    return FxContext(
        sources=[
            FakeSource(FxSource.CBU, CBU_POINTS),
            FakeSource(FxSource.FRANKFURTER, CBU_POINTS),
        ],
        cache=FxCache(redis) if redis is not None else None,
    )


async def test_foreign_currency_card_preview_and_saved_snapshot(
    db_session: AsyncSession, en_ctx: I18n, redis: Redis
) -> None:
    user = await make_onboarded_user(db_session, language_code="en")
    fx = fx_context(redis)
    message = make_message("coffee 3$")
    await input_text.on_text(message, user, db_session, AIParser(None, None), fx)
    card = message.answer.await_args.args[0]
    assert "<b>3 USD</b>" in card
    assert "≈ <b>36 443.13 UZS</b> · 1 USD = 12 147.71 UZS" in card
    assert "Rate pending" not in card

    draft = await last_draft(db_session, user)
    callback = make_callback()
    await drafts_router.on_save(
        callback, DraftCallback(action=DraftAction.SAVE, draft_id=draft.id), user, db_session, fx
    )
    saved = callback.message.edit_text.await_args.args[0]
    assert saved.startswith("✅ <b>Saved</b>")
    assert "≈ <b>" in saved


async def test_without_fx_context_card_says_pending(db_session: AsyncSession, en_ctx: I18n) -> None:
    user = await make_onboarded_user(db_session, language_code="en")
    message = make_message("coffee 3$")
    await input_text.on_text(message, user, db_session, AIParser(None, None))
    assert "Rate pending" in message.answer.await_args.args[0]


async def test_kurs_command(db_session: AsyncSession, en_ctx: I18n, redis: Redis) -> None:
    message = make_message("/kurs")
    await rates.cmd_rates(message, db_session, fx_context(redis))
    text = message.answer.await_args.args[0]
    assert "💱 <b>Exchange rates</b>" in text
    assert "🇺🇸 <b>1 USD</b> = " in text
    assert "Central Bank of Uzbekistan" in text


# ----------------------------------------------------------------------------- base currency
async def test_spaces_view_offers_base_currency(db_session: AsyncSession, en_ctx: I18n) -> None:
    user = await make_onboarded_user(db_session, language_code="en")
    message = make_message("/spaces")
    await spaces.cmd_spaces(message, user, db_session)
    text = message.answer.await_args.args[0]
    assert "· UZS" in text
    labels = buttons(message.answer.await_args.kwargs["reply_markup"])
    assert "💱 Base currency of Shaxsiy: UZS" in labels


async def test_member_sees_no_currency_button(db_session: AsyncSession, en_ctx: I18n) -> None:
    owner = await make_onboarded_user(db_session)
    team = await SpaceService(db_session).create(owner, name="Uy", space_type=SpaceType.TEAM)
    member = await make_onboarded_user(db_session, language_code="en")
    await add_member(db_session, team.id, member, Role.MEMBER)
    await SpaceService(db_session).set_active(member, team.id)
    message = make_message("/spaces")
    await spaces.cmd_spaces(message, member, db_session)
    labels = buttons(message.answer.await_args.kwargs["reply_markup"])
    assert not any(label.startswith("💱") for label in labels)

    callback = make_callback()
    await spaces.on_currency(
        callback, SpaceCallback(action=SpaceAction.CURRENCY, space_id=team.id), member, db_session
    )
    assert "Only the owner or an admin" in callback.answer.await_args.args[0]
    callback = make_callback()
    await spaces.on_currency(
        callback, SpaceCallback(action=SpaceAction.CURRENCY, space_id=999_999), member, db_session
    )
    assert "not available" in callback.answer.await_args.args[0]


async def test_pick_base_currency(db_session: AsyncSession, en_ctx: I18n) -> None:
    user = await make_onboarded_user(db_session, language_code="en")
    space_id = user.active_space_id or 0
    callback = make_callback()
    await spaces.on_currency(
        callback, SpaceCallback(action=SpaceAction.CURRENCY, space_id=space_id), user, db_session
    )
    text, markup = (
        callback.message.edit_text.await_args.args[0],
        (callback.message.edit_text.await_args.kwargs["reply_markup"]),
    )
    assert "Choose the base currency" in text
    labels = buttons(markup)
    assert labels[0] == "✅ UZS"
    assert "USD" in labels
    assert labels[-1] == "⬅️ Back"

    callback = make_callback()
    await spaces.on_pick_currency(
        callback, SpaceCurrencyCallback(space_id=space_id, currency="USD"), user, db_session
    )
    assert callback.answer.await_args.args[0] == "💱 Base currency: USD"
    space = await SpaceService(db_session).get_active(user)
    assert space is not None
    assert space.base_currency == "USD"

    callback = make_callback()
    await spaces.on_list_spaces(callback, user, db_session)
    assert "Your spaces" in callback.message.edit_text.await_args.args[0]


async def test_locked_base_currency_is_explained(db_session: AsyncSession, en_ctx: I18n) -> None:
    user = await make_onboarded_user(db_session, language_code="en")
    await input_text.on_text(make_message("taksi 25k"), user, db_session, AIParser(None, None))
    draft = await last_draft(db_session, user)
    await drafts_router.on_save(
        make_callback(),
        DraftCallback(action=DraftAction.SAVE, draft_id=draft.id),
        user,
        db_session,
    )
    space_id = user.active_space_id or 0
    for handler, data in (
        (spaces.on_currency, SpaceCallback(action=SpaceAction.CURRENCY, space_id=space_id)),
        (spaces.on_pick_currency, SpaceCurrencyCallback(space_id=space_id, currency="USD")),
    ):
        callback = make_callback()
        await handler(callback, data, user, db_session)
        text = callback.message.edit_text.await_args.args[0]
        assert "can't be changed any more" in text
        assert "1 record(s)" in text
    space = await SpaceService(db_session).get_active(user)
    assert space is not None
    assert space.base_currency == "UZS"


async def test_other_user_cannot_pick(db_session: AsyncSession, en_ctx: I18n) -> None:
    owner = await make_onboarded_user(db_session)
    stranger = await make_user(db_session, language_code="en")
    callback = make_callback()
    await spaces.on_pick_currency(
        callback,
        SpaceCurrencyCallback(space_id=owner.active_space_id or 0, currency="USD"),
        stranger,
        db_session,
    )
    assert "not available" in callback.answer.await_args.args[0]
