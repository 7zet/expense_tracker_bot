"""/delete_me: delete the account after two confirmations (CLAUDE.md §2.8)."""

from __future__ import annotations

from html import escape
from typing import Any

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message, ReplyKeyboardRemove
from aiogram.utils.i18n import gettext as _
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.callbacks import DeleteMeCallback, DeleteMeStep
from app.bot.commands import DELETE_ME_COMMAND
from app.bot.keyboards.drafts import BTN_CANCEL
from app.bot.notify import AfterCommit, defer
from app.bot.routers.common import edit_callback_message
from app.bot.user_keys import clear_user_keys
from app.models import Space, User
from app.services import AccountService, DeletionPlan
from app.services.account import AccountDeletionBlockedError

router = Router(name="delete_me")

MAX_NAMES = 20


def _names(spaces: list[Space]) -> str:
    lines = [f"• {escape(s.name)}" for s in spaces[:MAX_NAMES]]
    if hidden := len(spaces) - len(lines):
        lines.append(_("… and {count} more").format(count=hidden))
    return "\n".join(lines)


def blocked_text(spaces: list[Space]) -> str:
    return (
        _(
            "✋ You own shared spaces with other members. Transfer the ownership or delete each "
            "of them first (/spaces → ⚙️), then send /delete_me again:"
        )
        + "\n"
        + _names(spaces)
    )


def plan_text(plan: DeletionPlan) -> str:
    sections = [
        _("🗑 <b>Delete your account?</b>"),
        _("These spaces will be deleted with all their records:") + "\n" + _names(plan.deleted)
        if plan.deleted
        else "",
        _("You will leave these spaces:") + "\n" + _names(plan.left) if plan.left else "",
        _(
            "Records you added there stay for the other members, but without your name: {count}"
        ).format(count=plan.kept_records)
        if plan.kept_records
        else "",
        _(
            "Your messages, transcripts, drafts, recurring records, invite links, settings and "
            "profile will be deleted too.\n\n"
            "To keep a copy of your records, use /export first."
        ),
    ]
    return "\n\n".join(section for section in sections if section)


def _keyboard(label: str, step: DeleteMeStep) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text=_(BTN_CANCEL), callback_data=DeleteMeCallback(step=DeleteMeStep.CANCEL))
    b.button(text=label, callback_data=DeleteMeCallback(step=step))
    b.adjust(1)
    return b.as_markup()


@router.message(Command(DELETE_ME_COMMAND))
async def cmd_delete_me(
    message: Message, user: User, session: AsyncSession, state: FSMContext
) -> None:
    await state.clear()
    plan = await AccountService(session).plan(user)
    if plan.is_blocked:
        await message.answer(blocked_text(plan.blocking))
        return
    await message.answer(
        plan_text(plan), reply_markup=_keyboard(_("🗑 Delete my data"), DeleteMeStep.ASK)
    )


@router.callback_query(DeleteMeCallback.filter(F.step == DeleteMeStep.CANCEL))
async def on_cancel(callback: CallbackQuery) -> None:
    await edit_callback_message(callback, _("👍 Nothing was deleted."))
    await callback.answer()


@router.callback_query(DeleteMeCallback.filter(F.step == DeleteMeStep.ASK))
async def on_ask(callback: CallbackQuery, user: User, session: AsyncSession) -> None:
    plan = await AccountService(session).plan(user)
    if plan.is_blocked:
        await edit_callback_message(callback, blocked_text(plan.blocking))
    else:
        await edit_callback_message(
            callback,
            _("⚠️ <b>Are you sure?</b>\n\nThis can't be undone: nobody can restore the data."),
            _keyboard(_("🗑 Yes, delete everything"), DeleteMeStep.CONFIRM),
        )
    await callback.answer()


@router.callback_query(DeleteMeCallback.filter(F.step == DeleteMeStep.CONFIRM))
async def on_confirm(
    callback: CallbackQuery,
    user: User,
    session: AsyncSession,
    state: FSMContext,
    bot: Bot | None = None,
    redis: Any = None,
    after_commit: AfterCommit | None = None,
) -> None:
    user_id, tg_id = user.id, user.tg_id
    try:
        await AccountService(session).delete(user)
    except AccountDeletionBlockedError as exc:
        await edit_callback_message(callback, blocked_text(exc.spaces))
        await callback.answer()
        return
    await callback.answer()
    # Rendered now (the locale is active), sent only once the deletion is committed.
    text = _(
        "✅ <b>Your data has been deleted.</b>\n\n"
        "If you ever come back, send /start — you'll begin from scratch."
    )

    async def finish() -> None:
        await state.clear()
        if redis is not None:
            await clear_user_keys(redis, user_id)
        await edit_callback_message(callback, "🗑")
        if bot is not None:
            await bot.send_message(tg_id, text, reply_markup=ReplyKeyboardRemove())

    await defer(after_commit, finish)
