"""Invite links: create (role → expiry → max uses), list active, revoke; join via deep link."""

from __future__ import annotations

from datetime import timedelta
from html import escape
from urllib.parse import quote

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from aiogram.utils.i18n import I18n
from aiogram.utils.i18n import gettext as _
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.callbacks import InviteAction, InviteCallback, SpaceAction, SpaceCallback
from app.bot.formatting import format_date
from app.bot.i18n import N_
from app.bot.keyboards import main_keyboard
from app.bot.keyboards.drafts import BTN_BACK
from app.bot.notify import AfterCommit, defer, send_localized
from app.bot.routers.common import edit_callback_message
from app.bot.routers.space_settings import back_to_settings, explain
from app.bot.texts import role_icon, role_label, user_display_name
from app.config import get_settings
from app.domain.enums import Role
from app.domain.invites import EXPIRY_CHOICES_DAYS, MAX_USES_CHOICES, invite_link
from app.domain.permissions import ASSIGNABLE_ROLES, can_grant_role
from app.models import Invite, Space, User
from app.services.drafts import user_tz
from app.services.errors import (
    AlreadyMemberError,
    InviteExpiredError,
    InviteNotFoundError,
    InviteRevokedError,
    InviteUsedUpError,
    PermissionDeniedError,
    ServiceError,
)
from app.services.invites import InviteService

router = Router(name="invites")

EXPECTED = (ServiceError, PermissionDeniedError)
BTN_NEW_INVITE = N_("➕ New invite link")


async def bot_username(bot: Bot) -> str:
    """BOT_USERNAME from the config, else asked from Telegram (cached by aiogram)."""
    return get_settings().bot_username or (await bot.me()).username or ""


def _invite_cb(space_id: int, **kwargs: object) -> str:
    return InviteCallback(space_id=space_id, **kwargs).pack()


def share_url(link: str, text: str) -> str:
    """Telegram's share dialog with the link pre-filled."""
    return f"https://t.me/share/url?url={quote(link, safe='')}&text={quote(text)}"


def invite_line(invite: Invite, link: str, user: User) -> str:
    return _("{icon} {role} · used {uses}/{max} · until {date}\n<code>{link}</code>").format(
        icon=role_icon(invite.role),
        role=role_label(invite.role),
        uses=invite.uses,
        max=invite.max_uses,
        date=format_date(invite.expires_at, user_tz(user)),
        link=escape(link),
    )


def invites_view(
    space: Space, invites: list[Invite], username: str, user: User
) -> tuple[str, InlineKeyboardMarkup]:
    lines = [_("🔗 <b>Invite links · {space}</b>").format(space=escape(space.name)), ""]
    b = InlineKeyboardBuilder()
    if not invites:
        lines.append(_("No active invite links."))
    for number, invite in enumerate(invites, start=1):
        lines.append(f"{number}. " + invite_line(invite, invite_link(username, invite.token), user))
        b.button(
            text=_("❌ Revoke #{number}").format(number=number),
            callback_data=InviteCallback(
                action=InviteAction.REVOKE, space_id=space.id, invite_id=invite.id
            ),
        )
    b.adjust(3)
    b.row(
        InlineKeyboardButton(
            text=_(BTN_NEW_INVITE), callback_data=_invite_cb(space.id, action=InviteAction.NEW)
        )
    )
    b.row(back_to_settings(space.id))
    return "\n".join(lines), b.as_markup()


async def show_invites(
    callback: CallbackQuery, session: AsyncSession, user: User, bot: Bot, space_id: int
) -> None:
    try:
        space, invites = await InviteService(session).list_active(user, space_id)
    except EXPECTED as exc:
        await explain(callback, exc)
        return
    await edit_callback_message(
        callback, *invites_view(space, invites, await bot_username(bot), user)
    )
    await callback.answer()


@router.callback_query(SpaceCallback.filter(F.action == SpaceAction.INVITES))
async def on_invites(
    callback: CallbackQuery,
    callback_data: SpaceCallback,
    user: User,
    session: AsyncSession,
    bot: Bot,
) -> None:
    await show_invites(callback, session, user, bot, callback_data.space_id)


def _back_to_invites(space_id: int) -> InlineKeyboardButton:
    return InlineKeyboardButton(
        text=_(BTN_BACK),
        callback_data=SpaceCallback(action=SpaceAction.INVITES, space_id=space_id).pack(),
    )


def wizard_step(
    space: Space, actor_role: Role, data: InviteCallback
) -> tuple[str, InlineKeyboardMarkup] | None:
    """The next question of the new-invite wizard; None when every choice is made."""
    b = InlineKeyboardBuilder()
    sid = space.id
    if not data.role:
        text = _("🔗 New invite to <b>{space}</b>\n\nWhich role will people get?").format(
            space=escape(space.name)
        )
        for role in ASSIGNABLE_ROLES:
            if can_grant_role(actor_role, role):
                b.button(
                    text=f"{role_icon(role)} {role_label(role)}",
                    callback_data=InviteCallback(
                        action=InviteAction.NEW, space_id=sid, role=role.value
                    ),
                )
        b.adjust(3)
    elif not data.days:
        text = _("⏳ How long is the link valid?")
        for days in EXPIRY_CHOICES_DAYS:
            b.button(
                text=_("{days} d").format(days=days),
                callback_data=InviteCallback(
                    action=InviteAction.NEW, space_id=sid, role=data.role, days=days
                ),
            )
        b.adjust(3)
    elif not data.uses:
        text = _("👥 How many people can join with it?")
        for uses in MAX_USES_CHOICES:
            b.button(
                text=str(uses),
                callback_data=InviteCallback(
                    action=InviteAction.NEW, space_id=sid, role=data.role, days=data.days, uses=uses
                ),
            )
        b.adjust(4)
    else:
        return None
    b.row(_back_to_invites(sid))
    return text, b.as_markup()


@router.callback_query(InviteCallback.filter(F.action == InviteAction.NEW))
async def on_new_invite(
    callback: CallbackQuery,
    callback_data: InviteCallback,
    user: User,
    session: AsyncSession,
    bot: Bot,
) -> None:
    service = InviteService(session)
    try:
        space, actor_role = await service.spaces.get_for_member(user, callback_data.space_id)
        step = wizard_step(space, actor_role, callback_data)
        if step is None:
            invite = await service.create(
                user,
                space.id,
                role=Role(callback_data.role),
                expires_in=timedelta(days=callback_data.days),
                max_uses=callback_data.uses,
            )
    except ValueError:
        await callback.answer()
        return
    except EXPECTED as exc:
        await explain(callback, exc)
        return
    if step is not None:
        await edit_callback_message(callback, *step)
        await callback.answer()
        return
    username = await bot_username(bot)
    link = invite_link(username, invite.token)
    text = _(
        "✅ <b>Invite link to {space}</b>\n"
        "{icon} Role: {role} · valid {days} d · up to {uses} people\n\n"
        "<code>{link}</code>\n\n"
        "Send this link to the people you want to invite. Anyone who opens it can join, so share "
        "it privately. You can revoke it any time in 🔗 Invite links."
    ).format(
        space=escape(space.name),
        icon=role_icon(invite.role),
        role=role_label(invite.role),
        days=callback_data.days,
        uses=invite.max_uses,
        link=escape(link),
    )
    share_text = _("Join my space «{space}» in @{bot}").format(space=space.name, bot=username)
    markup = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=_("📤 Share the link"),
                    url=share_url(link, share_text),
                )
            ],
            [_back_to_invites(space.id)],
        ]
    )
    await edit_callback_message(callback, text, markup)
    await callback.answer()


@router.callback_query(InviteCallback.filter(F.action == InviteAction.REVOKE))
async def on_revoke(
    callback: CallbackQuery,
    callback_data: InviteCallback,
    user: User,
    session: AsyncSession,
    bot: Bot,
) -> None:
    try:
        await InviteService(session).revoke(user, callback_data.invite_id)
    except EXPECTED as exc:
        await explain(callback, exc)
        return
    await show_invites(callback, session, user, bot, callback_data.space_id)


# ------------------------------------------------------------------------------ joining
def invite_error_text(exc: Exception) -> str:
    if isinstance(exc, AlreadyMemberError):
        return _("👌 You are already a member of <b>{space}</b>. Switch to it in /spaces.").format(
            space=escape(exc.space_name)
        )
    if isinstance(exc, InviteExpiredError):
        return _("⌛ This invite link has expired. Ask for a new one.")
    if isinstance(exc, InviteRevokedError):
        return _("🚫 This invite link was revoked. Ask for a new one.")
    if isinstance(exc, InviteUsedUpError):
        return _("👥 This invite link has already been used by as many people as allowed.")
    return _("🤷 This invite link is not valid. Check that you copied the whole link.")


async def join_by_invite(
    message: Message,
    user: User,
    session: AsyncSession,
    token: str | None,
    *,
    bot: Bot | None,
    i18n: I18n | None,
    after_commit: AfterCommit | None = None,
) -> bool:
    """Accept an invite and tell the user (and the space's owner/admins). True on success."""
    if token is None:
        await message.answer(invite_error_text(InviteNotFoundError("malformed")))
        return False
    try:
        result = await InviteService(session).accept(user, token)
    except EXPECTED as exc:
        await message.answer(invite_error_text(exc), reply_markup=main_keyboard())
        return False
    space_name, role = result.space.name, result.role
    await message.answer(
        _(
            "🎉 You joined <b>{space}</b> as {role}.\n"
            "It is now your active space: records you send go there. Switch spaces in /spaces."
        ).format(space=escape(space_name), role=role_label(role)),
        reply_markup=main_keyboard(),
    )
    if bot is not None and i18n is not None and result.notify:
        newcomer = user_display_name(user)

        def render(_recipient: User) -> tuple[str, InlineKeyboardMarkup | None]:
            return _("👋 {name} joined <b>{space}</b> as {role}.").format(
                name=newcomer, space=escape(space_name), role=role_label(role)
            ), None

        recipients = result.notify
        await defer(after_commit, lambda: send_localized(bot, i18n, recipients, render))
    return True


__all__ = ["join_by_invite", "router"]
