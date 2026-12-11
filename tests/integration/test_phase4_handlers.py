"""Phase 4 handlers: /newspace, space settings, invites & deep links, notifications, trip job."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram.exceptions import TelegramForbiddenError
from aiogram.filters import CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.methods import SendMessage
from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.i18n import I18n
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.parser import AIParser
from app.bot.callbacks import (
    DraftAction,
    DraftCallback,
    InviteAction,
    InviteCallback,
    LanguageCallback,
    LanguageOrigin,
    MemberAction,
    MemberCallback,
    NewSpaceCallback,
    NewSpaceStep,
    SpaceAction,
    SpaceCallback,
)
from app.bot.notify import AfterCommit
from app.bot.routers import drafts as drafts_router
from app.bot.routers import input_text, invites, new_space, space_settings, spaces, start
from app.bot.states import NewSpaceStates
from app.domain.enums import Language, Role, SpaceType
from app.models import Invite, Membership, Space, User
from app.services import InviteService, SpaceService
from app.workers import jobs
from tests.integration.factories import make_onboarded_user, make_user
from tests.integration.test_phase2_handlers import buttons, make_callback, make_message

pytestmark = pytest.mark.integration


@pytest.fixture
def en_ctx(i18n: I18n) -> Iterator[I18n]:
    with i18n.context(), i18n.use_locale("en"):
        yield i18n


@pytest.fixture
def state() -> FSMContext:
    return FSMContext(storage=MemoryStorage(), key=StorageKey(bot_id=1, chat_id=1, user_id=1))


def make_bot(*, fail_for: set[int] | None = None) -> MagicMock:
    bot = MagicMock()
    failing = fail_for or set()

    async def send_message(chat_id: int, text: str, **kwargs: Any) -> None:
        if chat_id in failing:
            raise TelegramForbiddenError(
                method=SendMessage(chat_id=chat_id, text=text), message="bot was blocked"
            )

    bot.send_message = AsyncMock(side_effect=send_message)
    bot.me = AsyncMock(return_value=SimpleNamespace(username="testbot"))
    bot.edit_message_text = AsyncMock()
    return bot


def sent_to(bot: MagicMock) -> dict[int, str]:
    return {c.args[0]: c.args[1] for c in bot.send_message.await_args_list}


def last_text(target: MagicMock) -> str:
    return str(target.await_args.args[0])


def last_markup(target: MagicMock) -> InlineKeyboardMarkup:
    return target.await_args.kwargs["reply_markup"]  # type: ignore[no-any-return]


async def shared_space(
    session: AsyncSession, roles: dict[str, Role], *, space_type: SpaceType = SpaceType.TEAM
) -> tuple[Space, User, dict[str, User]]:
    owner = await make_onboarded_user(session, language_code="en", first_name="Owner")
    space = await SpaceService(session).create(owner, name="Home", space_type=space_type)
    users = {}
    for name, role in roles.items():
        users[name] = await make_onboarded_user(session, language_code="en", first_name=name)
        session.add(Membership(space_id=space.id, user_id=users[name].id, role=role))
    await session.flush()
    return space, owner, users


# ============================================================================ /newspace
async def test_newspace_trip_wizard(
    db_session: AsyncSession, en_ctx: I18n, state: FSMContext
) -> None:
    user = await make_onboarded_user(db_session, language_code="en")
    message = make_message("/newspace")
    await new_space.cmd_newspace(message, user, state)
    assert await state.get_state() == NewSpaceStates.type.state
    assert buttons(last_markup(message.answer)) == [
        "👨‍👩‍👧 Team",
        "✈️ Trip",
        "💼 Project",
        "✖️ Cancel",
    ]

    callback = make_callback()
    await new_space.on_type(callback, NewSpaceCallback(step=NewSpaceStep.TYPE, value="trip"), state)
    assert "Send a name" in last_text(callback.message.edit_text)

    await new_space.on_name(make_message("  Samarqand   2026 "), state)
    callback = make_callback()
    await new_space.on_currency(
        callback, NewSpaceCallback(step=NewSpaceStep.CURRENCY, value="USD"), state
    )
    assert "When does the trip start?" in last_text(callback.message.edit_text)

    bad = make_message("someday")
    await new_space.on_start_date(bad, user, state)
    assert "didn't understand" in last_text(bad.answer)
    await new_space.on_start_date(make_message("ertaga"), user, state)
    past = make_message("bugun")
    await new_space.on_end_date(past, user, state)
    assert "can't be before" in last_text(past.answer)
    end = (datetime.now(UTC) + timedelta(days=5)).strftime("%d.%m.%Y")
    await new_space.on_end_date(make_message(end), user, state)
    assert await state.get_state() == NewSpaceStates.description.state

    done = make_message("Trip with friends")
    await new_space.on_description(done, user, db_session, state)
    assert await state.get_state() is None
    text = last_text(done.answer)
    assert "Space <b>Samarqand 2026</b> is created" in text
    assert "🔗 Invite links" in buttons(last_markup(done.answer))

    space = await db_session.get(Space, user.active_space_id)
    assert space is not None
    assert (space.type, space.base_currency, space.description) == (
        SpaceType.TRIP,
        "USD",
        "Trip with friends",
    )
    assert space.starts_at is not None
    assert space.ends_at is not None
    assert space.ends_at - space.starts_at == timedelta(days=5)


async def test_newspace_team_skip_description(
    db_session: AsyncSession, en_ctx: I18n, state: FSMContext
) -> None:
    user = await make_onboarded_user(db_session, language_code="en")
    await new_space.on_new_from_list(make_callback(), state)
    await new_space.on_type(
        make_callback(), NewSpaceCallback(step=NewSpaceStep.TYPE, value="team"), state
    )
    too_long = make_message("x" * 65)
    await new_space.on_name(too_long, state)
    assert "doesn't fit" in last_text(too_long.answer)
    await new_space.on_name(make_message("Uy"), state)
    callback = make_callback()
    await new_space.on_currency(
        callback, NewSpaceCallback(step=NewSpaceStep.CURRENCY, value="UZS"), state
    )
    assert "Describe the space" in last_text(callback.message.edit_text)
    callback = make_callback()
    await new_space.on_skip_description(callback, user, db_session, state)
    space = await db_session.get(Space, user.active_space_id)
    assert space is not None
    assert space.type is SpaceType.TEAM
    assert space.description is None


async def test_newspace_rejects_personal_and_cancel(
    db_session: AsyncSession, en_ctx: I18n, state: FSMContext
) -> None:
    await state.set_state(NewSpaceStates.type)
    callback = make_callback()
    await new_space.on_type(
        callback, NewSpaceCallback(step=NewSpaceStep.TYPE, value="personal"), state
    )
    assert await state.get_state() == NewSpaceStates.type.state
    await new_space.on_cancel(callback, state)
    assert await state.get_state() is None
    stale = make_callback()
    await new_space.on_stale_step(stale)
    assert stale.answer.await_args.kwargs["show_alert"]


async def test_newspace_needs_onboarding(
    db_session: AsyncSession, en_ctx: I18n, state: FSMContext
) -> None:
    message = make_message("/newspace")
    await new_space.cmd_newspace(message, await make_user(db_session), state)
    assert "/start" in last_text(message.answer)


# ============================================================================ settings screen
async def test_spaces_list_has_settings_and_new_buttons(
    db_session: AsyncSession, en_ctx: I18n
) -> None:
    _space, owner, _u = await shared_space(db_session, {})
    message = make_message()
    await spaces.cmd_spaces(message, owner, db_session)
    labels = buttons(last_markup(message.answer))
    assert labels.count("⚙️") == 2
    assert "➕ New space" in labels
    assert "🗄 Archived spaces" in labels


@pytest.mark.parametrize(
    ("who", "expected", "absent"),
    [
        (
            "owner",
            [
                "✏️ Rename",
                "📝 Description",
                "👥 Members",
                "🔗 Invite links",
                "👑 Transfer ownership",
                "🗄 Archive",
                "🗑 Delete",
                "🔕 Mute notifications",
            ],
            ["🚪 Leave the space"],
        ),
        (
            "admin",
            ["✏️ Rename", "📝 Description", "🔗 Invite links", "🚪 Leave the space"],
            ["🗑 Delete", "🗄 Archive", "👑 Transfer ownership"],
        ),
        (
            "viewer",
            ["👥 Members", "🚪 Leave the space", "🔕 Mute notifications"],
            ["✏️ Rename", "🔗 Invite links", "🗑 Delete", "📝 Description"],
        ),
    ],
)
async def test_settings_buttons_by_role(
    db_session: AsyncSession, en_ctx: I18n, who: str, expected: list[str], absent: list[str]
) -> None:
    space, owner, u = await shared_space(db_session, {"admin": Role.ADMIN, "viewer": Role.VIEWER})
    u["owner"] = owner
    callback = make_callback()
    await space_settings.on_settings(
        callback, SpaceCallback(action=SpaceAction.SETTINGS, space_id=space.id), u[who], db_session
    )
    labels = buttons(last_markup(callback.message.edit_text))
    assert set(expected) <= set(labels)
    assert not set(absent) & set(labels)
    assert "👥 Members: 3" in last_text(callback.message.edit_text)


async def test_settings_of_foreign_space_is_refused(db_session: AsyncSession, en_ctx: I18n) -> None:
    space, _owner, _u = await shared_space(db_session, {})
    stranger = await make_onboarded_user(db_session, language_code="en")
    callback = make_callback()
    await space_settings.on_settings(
        callback,
        SpaceCallback(action=SpaceAction.SETTINGS, space_id=space.id),
        stranger,
        db_session,
    )
    assert callback.answer.await_args.kwargs["show_alert"]
    callback.message.edit_text.assert_not_awaited()


async def test_rename_via_fsm(db_session: AsyncSession, en_ctx: I18n, state: FSMContext) -> None:
    space, owner, u = await shared_space(db_session, {"m": Role.MEMBER})
    denied = make_callback()
    await space_settings.on_edit_field(
        denied,
        SpaceCallback(action=SpaceAction.RENAME, space_id=space.id),
        u["m"],
        db_session,
        state,
    )
    assert denied.answer.await_args.kwargs["show_alert"]
    assert await state.get_state() is None

    callback = make_callback()
    await space_settings.on_edit_field(
        callback,
        SpaceCallback(action=SpaceAction.RENAME, space_id=space.id),
        owner,
        db_session,
        state,
    )
    bot = make_bot()
    await space_settings.on_edit_value(make_message("Oila"), owner, db_session, state, bot)
    assert space.name == "Oila"
    assert "⚙️ <b>Oila</b>" in bot.edit_message_text.await_args.args[0]

    await space_settings.on_edit_field(
        make_callback(),
        SpaceCallback(action=SpaceAction.DESCRIPTION, space_id=space.id),
        owner,
        db_session,
        state,
    )
    await space_settings.on_edit_value(make_message("Rent and food"), owner, db_session, state, bot)
    assert space.description == "Rent and food"


async def test_members_and_role_change(db_session: AsyncSession, en_ctx: I18n) -> None:
    space, owner, u = await shared_space(db_session, {"Mona": Role.MEMBER})
    callback = make_callback()
    await space_settings.on_members(
        callback, SpaceCallback(action=SpaceAction.MEMBERS, space_id=space.id), owner, db_session
    )
    text = last_text(callback.message.edit_text)
    assert "👑 Owner (you) — owner" in text
    assert "👤 Mona — member" in text
    assert "👤 Mona" in buttons(last_markup(callback.message.edit_text))

    bot = make_bot()
    callback = make_callback()
    await space_settings.on_member_role(
        callback,
        MemberCallback(
            action=MemberAction.ROLE, space_id=space.id, user_id=u["Mona"].id, role="admin"
        ),
        owner,
        db_session,
        bot,
        en_ctx,
    )
    assert "Role changed: admin" in callback.answer.await_args.args[0]
    assert "is now: admin" in sent_to(bot)[u["Mona"].tg_id]


async def test_remove_member_flow(db_session: AsyncSession, en_ctx: I18n) -> None:
    space, owner, u = await shared_space(db_session, {"Mona": Role.MEMBER})
    data = MemberCallback(action=MemberAction.REMOVE, space_id=space.id, user_id=u["Mona"].id)
    callback = make_callback()
    await space_settings.on_member_remove(callback, data, owner, db_session)
    assert "Remove <b>Mona</b>" in last_text(callback.message.edit_text)

    bot = make_bot()
    hooks = AfterCommit()
    await space_settings.on_member_remove_confirm(
        make_callback(),
        MemberCallback(action=MemberAction.REMOVE_CONFIRM, space_id=space.id, user_id=u["Mona"].id),
        owner,
        db_session,
        bot,
        en_ctx,
        hooks,
    )
    bot.send_message.assert_not_awaited()  # deferred until commit
    await hooks.run()
    assert "removed from <b>Home</b>" in sent_to(bot)[u["Mona"].tg_id]
    assert await db_session.get(Membership, (space.id, u["Mona"].id)) is None


async def test_leave_flow(db_session: AsyncSession, en_ctx: I18n) -> None:
    space, owner, u = await shared_space(db_session, {"Mona": Role.MEMBER})
    owner_try = make_callback()
    await space_settings.on_leave(
        owner_try, SpaceCallback(action=SpaceAction.LEAVE, space_id=space.id), owner, db_session
    )
    assert "Transfer the ownership" in owner_try.answer.await_args.args[0]

    callback = make_callback()
    await space_settings.on_leave_confirm(
        callback,
        SpaceCallback(action=SpaceAction.LEAVE_CONFIRM, space_id=space.id),
        u["Mona"],
        db_session,
    )
    assert "You left Home" in callback.answer.await_args.args[0]
    assert "Home" not in last_text(callback.message.edit_text)


async def test_transfer_flow(db_session: AsyncSession, en_ctx: I18n) -> None:
    space, owner, u = await shared_space(db_session, {"Mona": Role.MEMBER})
    callback = make_callback()
    await space_settings.on_transfer(
        callback, SpaceCallback(action=SpaceAction.TRANSFER, space_id=space.id), owner, db_session
    )
    assert buttons(last_markup(callback.message.edit_text))[0] == "👤 Mona"
    await space_settings.on_transfer_pick(
        make_callback(),
        MemberCallback(action=MemberAction.TRANSFER, space_id=space.id, user_id=u["Mona"].id),
        owner,
        db_session,
    )
    bot = make_bot()
    await space_settings.on_transfer_confirm(
        make_callback(),
        MemberCallback(
            action=MemberAction.TRANSFER_CONFIRM, space_id=space.id, user_id=u["Mona"].id
        ),
        owner,
        db_session,
        bot,
        en_ctx,
    )
    assert space.owner_id == u["Mona"].id
    assert "You are now the owner of <b>Home</b>" in sent_to(bot)[u["Mona"].tg_id]


async def test_transfer_with_nobody(db_session: AsyncSession, en_ctx: I18n) -> None:
    space, owner, _u = await shared_space(db_session, {})
    callback = make_callback()
    await space_settings.on_transfer(
        callback, SpaceCallback(action=SpaceAction.TRANSFER, space_id=space.id), owner, db_session
    )
    assert "nobody to transfer" in callback.answer.await_args.args[0]


async def test_archive_and_delete_flow(db_session: AsyncSession, en_ctx: I18n) -> None:
    space, owner, u = await shared_space(db_session, {"Mona": Role.MEMBER})
    callback = make_callback()
    await space_settings.on_archive(
        callback, SpaceCallback(action=SpaceAction.ARCHIVE, space_id=space.id), owner, db_session
    )
    assert "Archive <b>Home</b>?" in last_text(callback.message.edit_text)
    callback = make_callback()
    await space_settings.on_archive_confirm(
        callback,
        SpaceCallback(action=SpaceAction.ARCHIVE_CONFIRM, space_id=space.id),
        owner,
        db_session,
    )
    assert space.is_archived
    assert "This space is archived" in last_text(callback.message.edit_text)

    archived = make_callback()
    await spaces.on_archived(archived, owner, db_session)
    assert "⚙️ Home" in buttons(last_markup(archived.message.edit_text))

    callback = make_callback()
    await space_settings.on_delete(
        callback, SpaceCallback(action=SpaceAction.DELETE, space_id=space.id), owner, db_session
    )
    assert "for all 2 member(s), together with its 0 record(s)" in last_text(
        callback.message.edit_text
    )
    bot = make_bot()
    space_id = space.id
    await space_settings.on_delete_confirm(
        make_callback(),
        SpaceCallback(action=SpaceAction.DELETE_CONFIRM, space_id=space_id),
        owner,
        db_session,
        bot,
        en_ctx,
    )
    assert "deleted the space <b>Home</b>" in sent_to(bot)[u["Mona"].tg_id]
    db_session.expire_all()
    assert await db_session.get(Space, space_id) is None


async def test_member_cannot_delete(db_session: AsyncSession, en_ctx: I18n) -> None:
    space, _owner, u = await shared_space(db_session, {"Mona": Role.ADMIN})
    for handler in (space_settings.on_delete, space_settings.on_archive):
        callback = make_callback()
        await handler(
            callback,
            SpaceCallback(action=SpaceAction.DELETE, space_id=space.id),
            u["Mona"],
            db_session,
        )
        assert "permission" in callback.answer.await_args.args[0]


# ============================================================================ invites
async def test_invite_wizard_and_revoke(db_session: AsyncSession, en_ctx: I18n) -> None:
    space, owner, _u = await shared_space(db_session, {})
    bot = make_bot()
    callback = make_callback()
    await invites.on_invites(
        callback,
        SpaceCallback(action=SpaceAction.INVITES, space_id=space.id),
        owner,
        db_session,
        bot,
    )
    assert "No active invite links." in last_text(callback.message.edit_text)

    steps = [
        InviteCallback(action=InviteAction.NEW, space_id=space.id),
        InviteCallback(action=InviteAction.NEW, space_id=space.id, role="member"),
        InviteCallback(action=InviteAction.NEW, space_id=space.id, role="member", days=7),
    ]
    expected = [
        ["🛡 admin", "👤 member", "👁 viewer", "⬅️ Back"],
        ["1 d", "7 d", "30 d", "⬅️ Back"],
        ["1", "5", "10", "50", "⬅️ Back"],
    ]
    for step, labels in zip(steps, expected, strict=True):
        callback = make_callback()
        await invites.on_new_invite(callback, step, owner, db_session, bot)
        assert buttons(last_markup(callback.message.edit_text)) == labels

    callback = make_callback()
    await invites.on_new_invite(
        callback,
        InviteCallback(action=InviteAction.NEW, space_id=space.id, role="member", days=7, uses=10),
        owner,
        db_session,
        bot,
    )
    text = last_text(callback.message.edit_text)
    match = re.search(r"https://t\.me/(\w+)\?start=inv_([A-Za-z0-9_-]{32})", text)
    assert match is not None
    invite = (await db_session.scalars(select(Invite).where(Invite.space_id == space.id))).one()
    assert match[2] == invite.token
    assert (invite.role, invite.max_uses) == (Role.MEMBER, 10)
    share = last_markup(callback.message.edit_text).inline_keyboard[0][0]
    assert share.url is not None
    assert share.url.startswith("https://t.me/share/url?url=")

    callback = make_callback()
    await invites.on_revoke(
        callback,
        InviteCallback(action=InviteAction.REVOKE, space_id=space.id, invite_id=invite.id),
        owner,
        db_session,
        bot,
    )
    assert invite.revoked_at is not None
    assert "No active invite links." in last_text(callback.message.edit_text)


async def test_member_cannot_open_invites(db_session: AsyncSession, en_ctx: I18n) -> None:
    space, _owner, u = await shared_space(db_session, {"m": Role.MEMBER})
    callback = make_callback()
    await invites.on_invites(
        callback,
        SpaceCallback(action=SpaceAction.INVITES, space_id=space.id),
        u["m"],
        db_session,
        make_bot(),
    )
    assert "permission" in callback.answer.await_args.args[0]


async def test_deep_link_join_existing_user(db_session: AsyncSession, en_ctx: I18n) -> None:
    space, owner, u = await shared_space(db_session, {"Adam": Role.ADMIN})
    invite = await InviteService(db_session).create(owner, space.id)
    joiner = await make_onboarded_user(db_session, language_code="en", first_name="Zed")
    bot = make_bot(fail_for={u["Adam"].tg_id})  # one admin blocked the bot
    hooks = AfterCommit()
    message = make_message()

    await start.cmd_start(
        message,
        joiner,
        db_session,
        en_ctx,
        CommandObject(command="start", args=f"inv_{invite.token}"),
        None,
        bot,
        hooks,
    )
    assert "You joined <b>Home</b> as member" in last_text(message.answer)
    await hooks.run()
    assert "👋 Zed joined <b>Home</b> as member." in sent_to(bot)[owner.tg_id]
    assert joiner.active_space_id == space.id

    again = make_message()
    await start.cmd_start(
        again,
        joiner,
        db_session,
        en_ctx,
        CommandObject(command="start", args=f"inv_{invite.token}"),
    )
    assert "already a member of <b>Home</b>" in last_text(again.answer)


@pytest.mark.parametrize("param", ["inv_broken", "inv_" + "A" * 60])
async def test_deep_link_malformed(db_session: AsyncSession, en_ctx: I18n, param: str) -> None:
    user = await make_onboarded_user(db_session, language_code="en")
    message = make_message()
    await start.cmd_start(
        message, user, db_session, en_ctx, CommandObject(command="start", args=param)
    )
    assert "invite link is not valid" in last_text(message.answer)


async def test_deep_link_new_user_onboards_then_joins(
    db_session: AsyncSession, en_ctx: I18n, state: FSMContext
) -> None:
    space, owner, _u = await shared_space(db_session, {})
    invite = await InviteService(db_session).create(owner, space.id, role=Role.VIEWER)
    newbie = await make_user(db_session, language_code="en", first_name="Newbie")
    bot = make_bot()
    message = make_message()

    await start.cmd_start(
        message,
        newbie,
        db_session,
        en_ctx,
        CommandObject(command="start", args=f"inv_{invite.token}"),
        state,
        bot,
    )
    assert "Please choose your language" in last_text(message.answer)
    assert await db_session.get(Membership, (space.id, newbie.id)) is None

    callback = make_callback()
    await start.on_start_language(
        callback,
        LanguageCallback(code=Language.UZ, origin=LanguageOrigin.START),
        newbie,
        db_session,
        en_ctx,
        state,
        bot,
    )
    texts = [c.args[0] for c in callback.message.answer.await_args_list]
    assert any("Shaxsiy" in t for t in texts)  # welcome with the personal space
    assert "Siz <b>Home</b> ga kuzatuvchi sifatida qo'shildingiz" in texts[-1]
    membership = await db_session.get(Membership, (space.id, newbie.id))
    assert membership is not None
    assert membership.role is Role.VIEWER
    assert newbie.active_space_id == space.id
    assert "Newbie joined" in sent_to(bot)[owner.tg_id]  # owner gets it in English
    assert "pending_invite" not in await state.get_data()


# ============================================================================ notifications
async def save_in(
    session: AsyncSession, user: User, text: str, bot: MagicMock, i18n: I18n, hooks: AfterCommit
) -> MagicMock:
    message = make_message(text)
    await input_text.on_text(message, user, session, AIParser(None, None))
    draft_id = int(
        last_markup(message.answer).inline_keyboard[0][0].callback_data.split(":")[-1]  # type: ignore[union-attr]
    )
    callback = make_callback()
    await drafts_router.on_save(
        callback,
        DraftCallback(action=DraftAction.SAVE, draft_id=draft_id),
        user,
        session,
        None,
        bot,
        i18n,
        hooks,
    )
    return callback


async def test_save_notifies_other_members(db_session: AsyncSession, en_ctx: I18n) -> None:
    space, owner, u = await shared_space(
        db_session, {"Mona": Role.MEMBER, "Vera": Role.VIEWER, "Muted": Role.MEMBER}
    )
    await SpaceService(db_session).set_muted(u["Muted"], space.id, True)
    u["Vera"].language = Language.UZ
    await SpaceService(db_session).set_active(u["Mona"], space.id)
    bot = make_bot(fail_for={u["Vera"].tg_id})  # Vera blocked the bot: the save still works
    hooks = AfterCommit()

    callback = await save_in(db_session, u["Mona"], "taksi 25k", bot, en_ctx, hooks)

    assert callback.answer.await_args.args[0] == "✅ Saved"
    await hooks.run()
    sent = sent_to(bot)
    assert set(sent) == {owner.tg_id, u["Vera"].tg_id}  # not Mona herself, not the muted one
    assert "👥 <b>Home</b> · Mona added a record:" in sent[owner.tg_id]
    assert "25 000 UZS" in sent[owner.tg_id]
    assert "yozuv qo'shdi" in sent[u["Vera"].tg_id]  # in the recipient's language
    mute = bot.send_message.await_args_list[0].kwargs["reply_markup"].inline_keyboard[0][0]
    assert (
        mute.callback_data == SpaceCallback(action=SpaceAction.MUTE_HERE, space_id=space.id).pack()
    )


async def test_personal_and_project_spaces_do_not_notify(
    db_session: AsyncSession, en_ctx: I18n
) -> None:
    _space, owner, _u = await shared_space(
        db_session, {"Mona": Role.MEMBER}, space_type=SpaceType.PROJECT
    )
    bot = make_bot()
    hooks = AfterCommit()
    await save_in(db_session, owner, "taksi 25k", bot, en_ctx, hooks)  # personal (active)
    await hooks.run()
    bot.send_message.assert_not_awaited()


async def test_mute_from_notification(db_session: AsyncSession, en_ctx: I18n) -> None:
    space, _owner, u = await shared_space(db_session, {"Mona": Role.MEMBER})
    callback = make_callback()
    await space_settings.on_mute(
        callback,
        SpaceCallback(action=SpaceAction.MUTE_HERE, space_id=space.id),
        u["Mona"],
        db_session,
    )
    assert await SpaceService(db_session).is_muted(u["Mona"], space.id)
    assert callback.answer.await_args.kwargs["show_alert"]
    callback.message.edit_reply_markup.assert_awaited_once()

    callback = make_callback()
    await space_settings.on_mute(
        callback, SpaceCallback(action=SpaceAction.UNMUTE, space_id=space.id), u["Mona"], db_session
    )
    assert not await SpaceService(db_session).is_muted(u["Mona"], space.id)
    assert "🔕 Mute notifications" in buttons(last_markup(callback.message.edit_text))


async def test_last_shows_who_added(db_session: AsyncSession, en_ctx: I18n) -> None:
    from app.bot.routers import transactions

    space, owner, u = await shared_space(db_session, {"Mona": Role.MEMBER})
    await SpaceService(db_session).set_active(u["Mona"], space.id)
    await save_in(db_session, u["Mona"], "taksi 25k", make_bot(), en_ctx, AfterCommit())
    await SpaceService(db_session).set_active(owner, space.id)
    message = make_message("/last")
    await transactions.cmd_last(message, owner, db_session)
    assert "👤 Mona" in last_text(message.answer)


# ============================================================================ trip job
async def test_trip_job_archives_and_sends_summary(db_session: AsyncSession, i18n: I18n) -> None:
    space, owner, u = await shared_space(
        db_session, {"Mona": Role.MEMBER}, space_type=SpaceType.TRIP
    )
    u["Mona"].language = Language.UZ
    space.starts_at = datetime.now(UTC) - timedelta(days=3)
    space.ends_at = datetime.now(UTC) - timedelta(minutes=1)
    await db_session.flush()

    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        yield db_session

    bot = make_bot(fail_for={u["Mona"].tg_id})
    ctx: dict[str, Any] = {"session_factory": factory, "bot": bot, "i18n": i18n}
    result = await jobs.archive_finished_trips(ctx)

    assert result == {"archived": 1, "delivered": 1}
    assert space.is_archived
    sent = sent_to(bot)
    assert "🏁 <b>The trip is over: Home</b>" in sent[owner.tg_id]
    assert "Sayohat tugadi" in sent[u["Mona"].tg_id]
    assert "No records were added to this trip." in sent[owner.tg_id]

    again = await jobs.archive_finished_trips(ctx)
    assert again == {"archived": 0, "delivered": 0}
