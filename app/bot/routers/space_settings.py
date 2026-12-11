"""Space settings (inline): rename, description, members & roles, leave, transfer ownership,
archive, delete, notification mute. Every rule is enforced by SpaceService; this module only
decides which buttons to show and how to explain refusals."""

from __future__ import annotations

from datetime import timedelta
from html import escape

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from aiogram.utils.i18n import I18n
from aiogram.utils.i18n import gettext as _
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.callbacks import MemberAction, MemberCallback, SpaceAction, SpaceCallback
from app.bot.formatting import currency_label, format_date
from app.bot.i18n import N_
from app.bot.keyboards.drafts import BTN_BACK
from app.bot.notify import AfterCommit, defer, send_localized
from app.bot.routers.common import edit_callback_message
from app.bot.routers.spaces import spaces_view
from app.bot.states import SpaceEditField, SpaceEditStates
from app.bot.texts import role_icon, role_label, space_type_label, user_display_name
from app.domain.enums import Role, SpaceType
from app.domain.permissions import (
    ASSIGNABLE_ROLES,
    Action,
    can_grant_role,
    can_manage_member,
    is_allowed,
)
from app.models import Space, User
from app.repositories import TransactionRepository
from app.services import SpaceService
from app.services.drafts import user_tz
from app.services.errors import (
    InvalidSpaceNameError,
    MemberNotManageableError,
    OwnerCannotLeaveError,
    PermissionDeniedError,
    ServiceError,
    SpaceArchivedError,
)
from app.services.spaces import NOTIFYING_SPACE_TYPES, MemberView

router = Router(name="space_settings")

EXPECTED = (ServiceError, PermissionDeniedError)

BTN_RENAME = N_("✏️ Rename")
BTN_DESCRIPTION = N_("📝 Description")
BTN_MEMBERS = N_("👥 Members")
BTN_INVITES = N_("🔗 Invite links")
BTN_CURRENCY = N_("💱 Base currency")
BTN_MUTE = N_("🔕 Mute notifications")
BTN_UNMUTE = N_("🔔 Turn notifications on")
BTN_TRANSFER = N_("👑 Transfer ownership")
BTN_LEAVE = N_("🚪 Leave the space")
BTN_ARCHIVE = N_("🗄 Archive")
BTN_DELETE = N_("🗑 Delete")
BTN_REMOVE = N_("🚫 Remove from the space")

_MAKE_ROLE = {
    Role.ADMIN: N_("Make admin"),
    Role.MEMBER: N_("Make member"),
    Role.VIEWER: N_("Make viewer"),
}


def _space_button(text: str, action: SpaceAction, space_id: int) -> InlineKeyboardButton:
    return InlineKeyboardButton(
        text=text, callback_data=SpaceCallback(action=action, space_id=space_id).pack()
    )


def back_to_settings(space_id: int) -> InlineKeyboardButton:
    return _space_button(_(BTN_BACK), SpaceAction.SETTINGS, space_id)


def back_markup(space_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[back_to_settings(space_id)]])


# ------------------------------------------------------------------------------ settings screen
def settings_text(
    space: Space, role: Role, members: int, muted: bool, user: User, *, is_active: bool
) -> str:
    tz = user_tz(user)
    lines = [
        f"⚙️ <b>{escape(space.name)}</b>",
        _("Type: {type} · your role: {role}").format(
            type=space_type_label(space.type), role=role_label(role)
        ),
        _("💱 Base currency: {currency}").format(currency=currency_label(space.base_currency)),
    ]
    if space.type is not SpaceType.PERSONAL:
        lines.append(_("👥 Members: {count}").format(count=members))
    if space.starts_at and space.ends_at:
        last_day = space.ends_at - timedelta(seconds=1)
        lines.append(
            _("📅 Dates: {start} – {end}").format(
                start=format_date(space.starts_at, tz), end=format_date(last_day, tz)
            )
        )
    if space.description:
        lines.append(_("📝 {description}").format(description=escape(space.description)))
    elif space.type is not SpaceType.PERSONAL:
        lines.append(
            _("📝 No description yet — add one, it helps me pick the right space for a record.")
        )
    if space.type in NOTIFYING_SPACE_TYPES and not space.is_archived:
        lines.append(
            _("🔕 Notifications about new records: off")
            if muted
            else _("🔔 Notifications about new records: on")
        )
    if space.is_archived:
        lines += ["", _("🗄 This space is archived: records are kept, new ones can't be added.")]
    elif is_active:
        lines += ["", _("✅ This is your active space.")]
    return "\n".join(lines)


def settings_keyboard(space: Space, role: Role, muted: bool) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    sid, kind, live = space.id, space.type, not space.is_archived

    def add(label: str, action: SpaceAction) -> None:
        b.row(_space_button(_(label), action, sid))

    if live and is_allowed(role, Action.RENAME_SPACE, kind):
        add(BTN_RENAME, SpaceAction.RENAME)
    if live and is_allowed(role, Action.EDIT_DESCRIPTION, kind):
        add(BTN_DESCRIPTION, SpaceAction.DESCRIPTION)
    if kind is not SpaceType.PERSONAL:
        add(BTN_MEMBERS, SpaceAction.MEMBERS)
    if live and is_allowed(role, Action.MANAGE_INVITES, kind):
        add(BTN_INVITES, SpaceAction.INVITES)
    if live and is_allowed(role, Action.CHANGE_BASE_CURRENCY, kind):
        add(BTN_CURRENCY, SpaceAction.CURRENCY)
    if live and kind in NOTIFYING_SPACE_TYPES and is_allowed(role, Action.MUTE_NOTIFICATIONS, kind):
        add(BTN_UNMUTE if muted else BTN_MUTE, SpaceAction.UNMUTE if muted else SpaceAction.MUTE)
    if is_allowed(role, Action.TRANSFER_OWNERSHIP, kind):
        add(BTN_TRANSFER, SpaceAction.TRANSFER)
    if role is not Role.OWNER and is_allowed(role, Action.LEAVE_SPACE, kind):
        add(BTN_LEAVE, SpaceAction.LEAVE)
    if live and is_allowed(role, Action.ARCHIVE_SPACE, kind):
        add(BTN_ARCHIVE, SpaceAction.ARCHIVE)
    if is_allowed(role, Action.DELETE_SPACE, kind):
        add(BTN_DELETE, SpaceAction.DELETE)
    back = SpaceAction.ARCHIVED if space.is_archived else SpaceAction.LIST
    b.row(_space_button(_(BTN_BACK), back, 0))
    return b.as_markup()


async def settings_view(
    session: AsyncSession, user: User, space_id: int
) -> tuple[str, InlineKeyboardMarkup]:
    service = SpaceService(session)
    space, role = await service.get_for_member(user, space_id)
    muted = await service.is_muted(user, space.id)
    count = await service.member_count(space.id)
    text = settings_text(
        space, role, count, muted, user, is_active=space.id == user.active_space_id
    )
    return text, settings_keyboard(space, role, muted)


async def explain(callback: CallbackQuery, exc: Exception) -> None:
    if isinstance(exc, PermissionDeniedError):
        text = _("🔒 You don't have permission to do that.")
    elif isinstance(exc, SpaceArchivedError):
        text = _("This space is archived.")
    elif isinstance(exc, OwnerCannotLeaveError):
        text = _(
            "👑 You own this space. Transfer the ownership to another member first, "
            "or delete the space."
        )
    elif isinstance(exc, MemberNotManageableError):
        text = _("🔒 You can't change this member.")
    else:
        text = _("This space is not available.")
    await callback.answer(text, show_alert=True)


async def show_settings(
    callback: CallbackQuery, session: AsyncSession, user: User, space_id: int
) -> None:
    try:
        text, markup = await settings_view(session, user, space_id)
    except EXPECTED as exc:
        await explain(callback, exc)
        return
    await edit_callback_message(callback, text, markup)
    await callback.answer()


@router.callback_query(SpaceCallback.filter(F.action == SpaceAction.SETTINGS))
async def on_settings(
    callback: CallbackQuery, callback_data: SpaceCallback, user: User, session: AsyncSession
) -> None:
    await show_settings(callback, session, user, callback_data.space_id)


# ------------------------------------------------------------------------------ rename / describe
def edit_prompt(field: SpaceEditField) -> str:
    if field is SpaceEditField.NAME:
        return _("✏️ Send the new name (up to 64 characters).")
    return _(
        "📝 Send a short description, e.g. <i>Family budget: rent, groceries, utilities</i> "
        "(or <b>-</b> to remove it). I use it to suggest the right space for a record."
    )


@router.callback_query(
    SpaceCallback.filter(F.action.in_({SpaceAction.RENAME, SpaceAction.DESCRIPTION}))
)
async def on_edit_field(
    callback: CallbackQuery,
    callback_data: SpaceCallback,
    user: User,
    session: AsyncSession,
    state: FSMContext,
) -> None:
    field = (
        SpaceEditField.NAME
        if callback_data.action is SpaceAction.RENAME
        else SpaceEditField.DESCRIPTION
    )
    action = Action.RENAME_SPACE if field is SpaceEditField.NAME else Action.EDIT_DESCRIPTION
    try:
        space, role = await SpaceService(session).get_for_member(user, callback_data.space_id)
        if not is_allowed(role, action, space.type):
            raise PermissionDeniedError(role, action, space.type)
        SpaceService.unarchived_or_raise(space)
    except EXPECTED as exc:
        await explain(callback, exc)
        return
    message = callback.message
    await state.set_state(SpaceEditStates.value)
    await state.set_data(
        {
            "space_id": space.id,
            "field": field.value,
            "chat_id": message.chat.id if isinstance(message, Message) else None,
            "message_id": message.message_id if isinstance(message, Message) else None,
        }
    )
    if isinstance(message, Message):
        await message.answer(edit_prompt(field) + "\n" + _("/cancel — stop editing"))
    await callback.answer()


@router.message(StateFilter(SpaceEditStates.value), F.text, ~F.text.startswith("/"))
async def on_edit_value(
    message: Message, user: User, session: AsyncSession, state: FSMContext, bot: Bot
) -> None:
    data = await state.get_data()
    field = SpaceEditField(data["field"])
    service = SpaceService(session)
    try:
        if field is SpaceEditField.NAME:
            await service.rename(user, int(data["space_id"]), message.text or "")
        else:
            await service.set_description(user, int(data["space_id"]), message.text)
    except InvalidSpaceNameError:
        await message.answer(_("🤔 That name doesn't fit.") + "\n" + edit_prompt(field))
        return
    except EXPECTED:
        await state.clear()
        await message.answer(_("This space can no longer be changed."))
        return
    await state.clear()
    text, markup = await settings_view(session, user, int(data["space_id"]))
    if data.get("chat_id") and data.get("message_id"):
        try:
            await bot.edit_message_text(
                text, chat_id=data["chat_id"], message_id=data["message_id"], reply_markup=markup
            )
        except TelegramBadRequest:
            await message.answer(text, reply_markup=markup)
            return
    await message.answer(_("✅ Updated."))


# ------------------------------------------------------------------------------ mute
@router.callback_query(
    SpaceCallback.filter(
        F.action.in_({SpaceAction.MUTE, SpaceAction.UNMUTE, SpaceAction.MUTE_HERE})
    )
)
async def on_mute(
    callback: CallbackQuery, callback_data: SpaceCallback, user: User, session: AsyncSession
) -> None:
    muted = callback_data.action is not SpaceAction.UNMUTE
    try:
        await SpaceService(session).set_muted(user, callback_data.space_id, muted)
    except EXPECTED as exc:
        await explain(callback, exc)
        return
    notice = (
        _("🔕 Notifications from this space are off. Turn them back on in /spaces → ⚙️.")
        if muted
        else _("🔔 Notifications are on.")
    )
    if callback_data.action is SpaceAction.MUTE_HERE:
        if isinstance(callback.message, Message):
            await callback.message.edit_reply_markup(reply_markup=None)
        await callback.answer(notice, show_alert=True)
        return
    await show_settings(callback, session, user, callback_data.space_id)


# ------------------------------------------------------------------------------ members
def members_view(
    space: Space, role: Role, members: list[MemberView], user: User
) -> tuple[str, InlineKeyboardMarkup]:
    lines = [_("👥 <b>Members of {space}</b>").format(space=escape(space.name)), ""]
    b = InlineKeyboardBuilder()
    for member in members:
        me = _(" (you)") if member.user.id == user.id else ""
        lines.append(
            f"{role_icon(member.role)} {user_display_name(member.user)}{me} — "
            f"{role_label(member.role)}"
        )
        if member.user.id != user.id and can_manage_member(role, member.role):
            b.row(
                InlineKeyboardButton(
                    text=f"{role_icon(member.role)} {member.user.first_name or member.user.id}",
                    callback_data=MemberCallback(
                        action=MemberAction.OPEN, space_id=space.id, user_id=member.user.id
                    ).pack(),
                )
            )
    if is_allowed(role, Action.CHANGE_ROLES, space.type) and len(members) > 1:
        lines += ["", _("Tap a member to change their role or remove them.")]
    b.row(back_to_settings(space.id))
    return "\n".join(lines), b.as_markup()


@router.callback_query(SpaceCallback.filter(F.action == SpaceAction.MEMBERS))
async def on_members(
    callback: CallbackQuery, callback_data: SpaceCallback, user: User, session: AsyncSession
) -> None:
    try:
        space, role, members = await SpaceService(session).list_members(
            user, callback_data.space_id
        )
    except EXPECTED as exc:
        await explain(callback, exc)
        return
    await edit_callback_message(callback, *members_view(space, role, members, user))
    await callback.answer()


def member_view(space: Space, role: Role, member: MemberView) -> tuple[str, InlineKeyboardMarkup]:
    text = _("{icon} <b>{name}</b>\nRole: {role} · in {space}").format(
        icon=role_icon(member.role),
        name=user_display_name(member.user),
        role=role_label(member.role),
        space=escape(space.name),
    )
    b = InlineKeyboardBuilder()
    live = not space.is_archived
    if live and is_allowed(role, Action.CHANGE_ROLES, space.type):
        for new_role in ASSIGNABLE_ROLES:
            if new_role is not member.role and can_grant_role(role, new_role):
                b.row(
                    InlineKeyboardButton(
                        text=f"{role_icon(new_role)} {_(_MAKE_ROLE[new_role])}",
                        callback_data=MemberCallback(
                            action=MemberAction.ROLE,
                            space_id=space.id,
                            user_id=member.user.id,
                            role=new_role.value,
                        ).pack(),
                    )
                )
    if is_allowed(role, Action.REMOVE_MEMBERS, space.type):
        b.row(
            InlineKeyboardButton(
                text=_(BTN_REMOVE),
                callback_data=MemberCallback(
                    action=MemberAction.REMOVE, space_id=space.id, user_id=member.user.id
                ).pack(),
            )
        )
    b.row(_space_button(_(BTN_BACK), SpaceAction.MEMBERS, space.id))
    return text, b.as_markup()


@router.callback_query(MemberCallback.filter(F.action == MemberAction.OPEN))
async def on_member(
    callback: CallbackQuery, callback_data: MemberCallback, user: User, session: AsyncSession
) -> None:
    try:
        space, role, member = await SpaceService(session).get_member(
            user, callback_data.space_id, callback_data.user_id
        )
    except EXPECTED as exc:
        await explain(callback, exc)
        return
    await edit_callback_message(callback, *member_view(space, role, member))
    await callback.answer()


@router.callback_query(MemberCallback.filter(F.action == MemberAction.ROLE))
async def on_member_role(
    callback: CallbackQuery,
    callback_data: MemberCallback,
    user: User,
    session: AsyncSession,
    bot: Bot,
    i18n: I18n,
    after_commit: AfterCommit | None = None,
) -> None:
    service = SpaceService(session)
    try:
        new_role = Role(callback_data.role)
        await service.change_role(user, callback_data.space_id, callback_data.user_id, new_role)
        space, role, member = await service.get_member(
            user, callback_data.space_id, callback_data.user_id
        )
    except ValueError:
        await callback.answer()
        return
    except EXPECTED as exc:
        await explain(callback, exc)
        return
    name = space.name

    def render(_recipient: User) -> tuple[str, InlineKeyboardMarkup | None]:
        return _("🔑 Your role in <b>{space}</b> is now: {role}.").format(
            space=escape(name), role=role_label(new_role)
        ), None

    await defer(after_commit, lambda: send_localized(bot, i18n, [member.user], render))
    await edit_callback_message(callback, *member_view(space, role, member))
    await callback.answer(_("✅ Role changed: {role}").format(role=role_label(new_role)))


def confirm_markup(yes_text: str, yes: str, back: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=yes_text, callback_data=yes)],
            [InlineKeyboardButton(text=_(BTN_BACK), callback_data=back)],
        ]
    )


@router.callback_query(MemberCallback.filter(F.action == MemberAction.REMOVE))
async def on_member_remove(
    callback: CallbackQuery, callback_data: MemberCallback, user: User, session: AsyncSession
) -> None:
    try:
        space, _role, member = await SpaceService(session).get_member(
            user, callback_data.space_id, callback_data.user_id
        )
    except EXPECTED as exc:
        await explain(callback, exc)
        return
    text = _(
        "🚫 Remove <b>{name}</b> from <b>{space}</b>?\n"
        "Their records stay in the space. They can come back only with a new invite."
    ).format(name=user_display_name(member.user), space=escape(space.name))
    yes = MemberCallback(
        action=MemberAction.REMOVE_CONFIRM, space_id=space.id, user_id=member.user.id
    ).pack()
    back = MemberCallback(action=MemberAction.OPEN, space_id=space.id, user_id=member.user.id)
    await edit_callback_message(
        callback, text, confirm_markup(_("🚫 Yes, remove"), yes, back.pack())
    )
    await callback.answer()


@router.callback_query(MemberCallback.filter(F.action == MemberAction.REMOVE_CONFIRM))
async def on_member_remove_confirm(
    callback: CallbackQuery,
    callback_data: MemberCallback,
    user: User,
    session: AsyncSession,
    bot: Bot,
    i18n: I18n,
    after_commit: AfterCommit | None = None,
) -> None:
    service = SpaceService(session)
    try:
        removed = await service.remove_member(user, callback_data.space_id, callback_data.user_id)
        space, role, members = await service.list_members(user, callback_data.space_id)
    except EXPECTED as exc:
        await explain(callback, exc)
        return
    name = space.name

    def render(_recipient: User) -> tuple[str, InlineKeyboardMarkup | None]:
        return _("🚪 You were removed from <b>{space}</b>.").format(space=escape(name)), None

    await defer(after_commit, lambda: send_localized(bot, i18n, [removed.user], render))
    await edit_callback_message(callback, *members_view(space, role, members, user))
    await callback.answer(_("Removed: {name}").format(name=removed.user.first_name or ""))


# ------------------------------------------------------------------------------ transfer
@router.callback_query(SpaceCallback.filter(F.action == SpaceAction.TRANSFER))
async def on_transfer(
    callback: CallbackQuery, callback_data: SpaceCallback, user: User, session: AsyncSession
) -> None:
    try:
        space, role, members = await SpaceService(session).list_members(
            user, callback_data.space_id
        )
        if not is_allowed(role, Action.TRANSFER_OWNERSHIP, space.type):
            raise PermissionDeniedError(role, Action.TRANSFER_OWNERSHIP, space.type)
    except EXPECTED as exc:
        await explain(callback, exc)
        return
    others = [m for m in members if m.user.id != user.id]
    if not others:
        await callback.answer(
            _("There is nobody to transfer the space to yet. Invite someone first."),
            show_alert=True,
        )
        return
    b = InlineKeyboardBuilder()
    for member in others:
        b.row(
            InlineKeyboardButton(
                text=f"{role_icon(member.role)} {member.user.first_name or member.user.id}",
                callback_data=MemberCallback(
                    action=MemberAction.TRANSFER, space_id=space.id, user_id=member.user.id
                ).pack(),
            )
        )
    b.row(back_to_settings(space.id))
    await edit_callback_message(
        callback,
        _("👑 Who should become the owner of <b>{space}</b>?").format(space=escape(space.name)),
        b.as_markup(),
    )
    await callback.answer()


@router.callback_query(MemberCallback.filter(F.action == MemberAction.TRANSFER))
async def on_transfer_pick(
    callback: CallbackQuery, callback_data: MemberCallback, user: User, session: AsyncSession
) -> None:
    try:
        space, _role, member = await SpaceService(session).get_member(
            user, callback_data.space_id, callback_data.user_id
        )
    except EXPECTED as exc:
        await explain(callback, exc)
        return
    text = _(
        "👑 Make <b>{name}</b> the owner of <b>{space}</b>?\n"
        "You will become an admin. Only the new owner can undo this."
    ).format(name=user_display_name(member.user), space=escape(space.name))
    yes = MemberCallback(
        action=MemberAction.TRANSFER_CONFIRM, space_id=space.id, user_id=member.user.id
    ).pack()
    back = SpaceCallback(action=SpaceAction.TRANSFER, space_id=space.id).pack()
    await edit_callback_message(callback, text, confirm_markup(_("👑 Yes, transfer"), yes, back))
    await callback.answer()


@router.callback_query(MemberCallback.filter(F.action == MemberAction.TRANSFER_CONFIRM))
async def on_transfer_confirm(
    callback: CallbackQuery,
    callback_data: MemberCallback,
    user: User,
    session: AsyncSession,
    bot: Bot,
    i18n: I18n,
    after_commit: AfterCommit | None = None,
) -> None:
    service = SpaceService(session)
    try:
        member = await service.transfer_ownership(
            user, callback_data.space_id, callback_data.user_id
        )
        space, _role = await service.get_for_member(user, callback_data.space_id)
        text, markup = await settings_view(session, user, callback_data.space_id)
    except EXPECTED as exc:
        await explain(callback, exc)
        return
    name = space.name

    def render(_recipient: User) -> tuple[str, InlineKeyboardMarkup | None]:
        return _("👑 You are now the owner of <b>{space}</b>.").format(space=escape(name)), None

    await defer(after_commit, lambda: send_localized(bot, i18n, [member.user], render))
    await edit_callback_message(callback, text, markup)
    await callback.answer(_("👑 Ownership transferred."))


# ------------------------------------------------------------------------------ leave
@router.callback_query(SpaceCallback.filter(F.action == SpaceAction.LEAVE))
async def on_leave(
    callback: CallbackQuery, callback_data: SpaceCallback, user: User, session: AsyncSession
) -> None:
    try:
        space, role = await SpaceService(session).get_for_member(user, callback_data.space_id)
        if role is Role.OWNER:
            raise OwnerCannotLeaveError("owner")
    except EXPECTED as exc:
        await explain(callback, exc)
        return
    text = _(
        "🚪 Leave <b>{space}</b>?\nYour records stay in the space. To come back you'll need a new "
        "invite."
    ).format(space=escape(space.name))
    yes = SpaceCallback(action=SpaceAction.LEAVE_CONFIRM, space_id=space.id).pack()
    back = SpaceCallback(action=SpaceAction.SETTINGS, space_id=space.id).pack()
    await edit_callback_message(callback, text, confirm_markup(_("🚪 Yes, leave"), yes, back))
    await callback.answer()


@router.callback_query(SpaceCallback.filter(F.action == SpaceAction.LEAVE_CONFIRM))
async def on_leave_confirm(
    callback: CallbackQuery, callback_data: SpaceCallback, user: User, session: AsyncSession
) -> None:
    try:
        space = await SpaceService(session).leave(user, callback_data.space_id)
    except EXPECTED as exc:
        await explain(callback, exc)
        return
    text, markup = spaces_view(await SpaceService(session).list_for_user(user))
    await edit_callback_message(callback, text, markup)
    await callback.answer(_("🚪 You left {space}.").format(space=space.name), show_alert=True)


# ------------------------------------------------------------------------------ archive / delete
@router.callback_query(SpaceCallback.filter(F.action == SpaceAction.ARCHIVE))
async def on_archive(
    callback: CallbackQuery, callback_data: SpaceCallback, user: User, session: AsyncSession
) -> None:
    try:
        space, role = await SpaceService(session).get_for_member(user, callback_data.space_id)
        if not is_allowed(role, Action.ARCHIVE_SPACE, space.type):
            raise PermissionDeniedError(role, Action.ARCHIVE_SPACE, space.type)
    except EXPECTED as exc:
        await explain(callback, exc)
        return
    text = _(
        "🗄 Archive <b>{space}</b>?\n"
        "All records are kept, but nobody can add new ones. Members whose active space it is "
        "move back to their personal space."
    ).format(space=escape(space.name))
    yes = SpaceCallback(action=SpaceAction.ARCHIVE_CONFIRM, space_id=space.id).pack()
    back = SpaceCallback(action=SpaceAction.SETTINGS, space_id=space.id).pack()
    await edit_callback_message(callback, text, confirm_markup(_("🗄 Yes, archive"), yes, back))
    await callback.answer()


@router.callback_query(SpaceCallback.filter(F.action == SpaceAction.ARCHIVE_CONFIRM))
async def on_archive_confirm(
    callback: CallbackQuery, callback_data: SpaceCallback, user: User, session: AsyncSession
) -> None:
    try:
        await SpaceService(session).archive(user, callback_data.space_id)
    except EXPECTED as exc:
        await explain(callback, exc)
        return
    await show_settings(callback, session, user, callback_data.space_id)


@router.callback_query(SpaceCallback.filter(F.action == SpaceAction.DELETE))
async def on_delete(
    callback: CallbackQuery, callback_data: SpaceCallback, user: User, session: AsyncSession
) -> None:
    service = SpaceService(session)
    try:
        space, role = await service.get_for_member(user, callback_data.space_id)
        if not is_allowed(role, Action.DELETE_SPACE, space.type):
            raise PermissionDeniedError(role, Action.DELETE_SPACE, space.type)
    except EXPECTED as exc:
        await explain(callback, exc)
        return
    records = await TransactionRepository(session).count_for_space(space.id)
    members = await service.member_count(space.id)
    text = _(
        "🗑 <b>Delete {space} for good?</b>\n"
        "This removes the space for all {members} member(s), together with its {records} "
        "record(s), categories and invite links. It can't be undone.\n\n"
        "To keep the history, archive the space instead."
    ).format(space=escape(space.name), members=members, records=records)
    yes = SpaceCallback(action=SpaceAction.DELETE_CONFIRM, space_id=space.id).pack()
    back = SpaceCallback(action=SpaceAction.SETTINGS, space_id=space.id).pack()
    await edit_callback_message(
        callback, text, confirm_markup(_("🗑 Yes, delete everything"), yes, back)
    )
    await callback.answer()


@router.callback_query(SpaceCallback.filter(F.action == SpaceAction.DELETE_CONFIRM))
async def on_delete_confirm(
    callback: CallbackQuery,
    callback_data: SpaceCallback,
    user: User,
    session: AsyncSession,
    bot: Bot,
    i18n: I18n,
    after_commit: AfterCommit | None = None,
) -> None:
    service = SpaceService(session)
    try:
        deleted = await service.delete(user, callback_data.space_id)
    except EXPECTED as exc:
        await explain(callback, exc)
        return
    owner = user_display_name(user)

    def render(_recipient: User) -> tuple[str, InlineKeyboardMarkup | None]:
        return _("🗑 {owner} deleted the space <b>{space}</b>.").format(
            owner=owner, space=escape(deleted.name)
        ), None

    await defer(after_commit, lambda: send_localized(bot, i18n, deleted.members, render))
    await edit_callback_message(callback, *spaces_view(await service.list_for_user(user)))
    await callback.answer(_("🗑 Deleted: {space}").format(space=deleted.name), show_alert=True)


__all__ = ["router", "settings_view", "show_settings"]
