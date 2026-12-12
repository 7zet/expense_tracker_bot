"""Forwarded messages = bank / card notifications (CLAUDE.md §2.2 item 4).

Registered before the photo, voice and free-text routers, so a forwarded text never reaches
the "what + amount" text parser. Forwarded photos / image documents are left to the photo
router (the image is the receipt; the caption is context there).

Flow: sanitize → duplicate guard → registered bank parsers → LLM fallback → drafts → cards.
With a `forward_batcher` (the bot), cards are delivered after commit and a burst of forwards is
shown as one summary card; without one (tests, batching disabled) cards are sent right away.
"""

from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from aiogram.utils.i18n import I18n
from aiogram.utils.i18n import gettext as _
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.parser import AIParser, ParseStatus
from app.bank_parsers import BankParserRegistry, default_registry, origin_from_message
from app.bot.callbacks import BatchAction, ForwardBatchCallback
from app.bot.cards import batch_review_text, batch_saved_card
from app.bot.delivery import MessageTarget, deliver_draft_cards
from app.bot.forward_batch import ForwardBatcher
from app.bot.notify import AfterCommit, defer
from app.bot.routers.common import card_context, edit_callback_message, fx_service
from app.bot.routers.drafts import notify_members, warn_budgets
from app.bot.routers.input_text import send_draft_cards, simple_format_hint, status_message
from app.models import User
from app.services import BankInputService, ForwardBatchService, ForwardStatus
from app.services.errors import NoWritableSpaceError
from app.services.fx import FxContext

router = Router(name="input_forward")

# Parsers shipped with the bot (none until real samples exist); tests inject their own.
DEFAULT_REGISTRY = default_registry()


def ai_off_text() -> str:
    return (
        _(
            "📨 I don't know this notification format yet, and reading unknown formats needs "
            "the AI features, which are switched off on this bot right now. You can type the "
            "record instead."
        )
        + "\n"
        + simple_format_hint()
    )


def not_a_payment_text() -> str:
    return _(
        "🤷 I couldn't find a completed payment in this message. Codes, declined operations, "
        "balance messages and ads are skipped. See /howto_forward."
    )


def duplicate_text(status: ForwardStatus) -> str:
    if status is ForwardStatus.DUPLICATE_SAVED:
        return _("🔁 This notification is already saved as a record (see /last).")
    return _(
        "🔁 You've already forwarded this notification — its card is above, waiting for "
        "your confirmation."
    )


def forward_status_message(status: ForwardStatus) -> str:
    if status in (ForwardStatus.DUPLICATE_PENDING, ForwardStatus.DUPLICATE_SAVED):
        return duplicate_text(status)
    if status is ForwardStatus.AI_UNAVAILABLE:
        return ai_off_text()
    if status in (ForwardStatus.NOT_UNDERSTOOD, ForwardStatus.EMPTY):
        return not_a_payment_text()
    return status_message(ParseStatus(status.value))


def howto_forward_text() -> str:
    return "\n\n".join(
        [
            _("📨 <b>How to forward card notifications</b>"),
            _(
                "<b>From a bank or card bot in Telegram</b>\n"
                "1. Open the chat with the bot that sends you payment notifications.\n"
                "2. Long-press a notification (on a computer: right-click) → <b>Forward</b> → "
                "choose this bot.\n"
                "3. To send several at once, tap <b>Select</b>, mark the messages and forward "
                "them together — I'll show one summary with <b>✅ Save all</b>."
            ),
            _(
                "<b>From SMS</b>\n"
                "Copy the SMS text and send it here, or use an app that forwards SMS to "
                "Telegram and forward its message to me."
            ),
            _(
                "Every notification becomes a draft card — nothing is saved until you confirm "
                "it. Forwarding the same notification twice won't create a second record. "
                "Codes, declined operations and ads are skipped."
            ),
            _(
                "🔐 <b>Privacy</b>: card numbers are masked right away (only the last 4 digits "
                "are kept) and balances are removed — they are never stored or sent anywhere. "
                "Formats I don't know yet are read by Google Gemini (see /privacy)."
            ),
        ]
    )


@router.message(Command("howto_forward"))
async def cmd_howto_forward(message: Message) -> None:
    await message.answer(howto_forward_text())


@router.message(F.forward_origin, F.text | F.caption, ~F.photo, ~F.document)
async def on_forward(
    message: Message,
    user: User,
    session: AsyncSession,
    ai_parser: AIParser,
    fx: FxContext | None = None,
    bank_parsers: BankParserRegistry | None = None,
    forward_batcher: ForwardBatcher | None = None,
    after_commit: AfterCommit | None = None,
) -> None:
    if user.active_space_id is None:
        await message.answer(_("Please send /start first to set things up."))
        return
    text = message.text or message.caption or ""
    origin = origin_from_message(message.forward_origin)
    token = f"{message.chat.id}:{message.message_id}"
    batcher = forward_batcher
    if batcher is not None:
        await batcher.begin(user.id, token)
    try:
        result = await BankInputService(
            session, ai_parser, fx=fx_service(session, fx)
        ).handle_forward(user, text, origin, bank_parsers or DEFAULT_REGISTRY)
    except NoWritableSpaceError:
        if batcher is not None:
            await batcher.abort(user.id, token)
        await message.answer(
            _("🔒 You can only view your spaces — there is nowhere to add a record.")
        )
        return
    except BaseException:
        if batcher is not None:
            await batcher.abort(user.id, token)
        raise

    if result.status is not ForwardStatus.OK:
        await message.answer(forward_status_message(result.status))
    if batcher is None:
        if result.drafts:
            await send_draft_cards(message, result.drafts, user, session, fx)
        return
    draft_ids = [view.id for view in result.drafts]
    chat_id = message.chat.id
    await defer(after_commit, lambda: batcher.finish(user.id, token, chat_id, draft_ids))


# ------------------------------------------------------------------------------ batch card
def batch_closed_text() -> str:
    return _("These records have already been handled or have expired.")


@router.callback_query(ForwardBatchCallback.filter(F.action == BatchAction.SAVE_ALL))
async def on_batch_save_all(
    callback: CallbackQuery,
    callback_data: ForwardBatchCallback,
    user: User,
    session: AsyncSession,
    fx: FxContext | None = None,
    bot: Bot | None = None,
    i18n: I18n | None = None,
    after_commit: AfterCommit | None = None,
) -> None:
    result = await ForwardBatchService(session, fx=fx_service(session, fx)).save_all(
        user, callback_data.batch_id
    )
    not_saved = result.expired + result.failed
    if not result.saved and not not_saved:
        await edit_callback_message(callback, batch_closed_text())
        await callback.answer(batch_closed_text(), show_alert=True)
        return
    await edit_callback_message(
        callback, batch_saved_card(result.saved, not_saved, *card_context(user))
    )
    await callback.answer(_("✅ Saved") if result.saved else None)
    for saved in result.saved:
        await notify_members(session, saved, user, bot, i18n, after_commit)
    await warn_budgets(session, list(result.saved), user, bot, i18n, after_commit)


@router.callback_query(ForwardBatchCallback.filter(F.action == BatchAction.REVIEW))
async def on_batch_review(
    callback: CallbackQuery,
    callback_data: ForwardBatchCallback,
    user: User,
    session: AsyncSession,
    fx: FxContext | None = None,
) -> None:
    views = await ForwardBatchService(session, fx=fx_service(session, fx)).batch_views(
        user, callback_data.batch_id
    )
    if not views:
        await edit_callback_message(callback, batch_closed_text())
        await callback.answer(batch_closed_text(), show_alert=True)
        return
    await edit_callback_message(callback, batch_review_text(len(views)))
    if isinstance(callback.message, Message):
        await deliver_draft_cards(
            MessageTarget(callback.message), views, user, session, fx, header=False
        )
    await callback.answer()
