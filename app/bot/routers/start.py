"""/start: language choice → personal space → welcome + main keyboard.

`/start inv_<token>` (an invite deep link) joins a shared space. A brand-new user first picks
a language (the personal space is created as usual); the token waits in the FSM data and the
join happens right after.
"""

from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.filters import CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from aiogram.utils.i18n import I18n
from aiogram.utils.i18n import gettext as _
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.callbacks import LanguageCallback, LanguageOrigin
from app.bot.i18n import N_
from app.bot.keyboards import language_keyboard, main_keyboard
from app.bot.notify import AfterCommit
from app.bot.routers.invites import join_by_invite
from app.bot.texts import LANGUAGE_NAMES, PERSONAL_SPACE_NAME, welcome_text
from app.domain.enums import Language
from app.domain.invites import is_invite_param, parse_invite_param
from app.models import User
from app.services import SpaceService, UserService

router = Router(name="start")

PENDING_INVITE = "pending_invite"  # FSM data key: invite token waiting for onboarding

LANGUAGE_PROMPT = N_("Please choose your language:")


def language_prompt(i18n: I18n) -> str:
    """Shown before the user has picked a language, so it is written in every locale."""
    return "\n".join(i18n.gettext(LANGUAGE_PROMPT, locale=lang.value) for lang in Language)


@router.message(CommandStart())
async def cmd_start(
    message: Message,
    user: User,
    session: AsyncSession,
    i18n: I18n,
    command: CommandObject | None = None,
    state: FSMContext | None = None,
    bot: Bot | None = None,
    after_commit: AfterCommit | None = None,
) -> None:
    param = command.args if command else None
    if is_invite_param(param):
        token = parse_invite_param(param)
        if user.active_space_id is None and state is not None:
            # Onboard first (language → personal space), then join.
            await state.update_data({PENDING_INVITE: token or ""})
        elif user.active_space_id is not None:
            await join_by_invite(
                message, user, session, token, bot=bot, i18n=i18n, after_commit=after_commit
            )
            return
    if user.active_space_id is None:
        # Not onboarded yet: language first, the personal space is created right after.
        await message.answer(
            language_prompt(i18n), reply_markup=language_keyboard(LanguageOrigin.START)
        )
        return
    space = await SpaceService(session).get_active(user)
    await message.answer(
        welcome_text(user.first_name, space.name if space else ""),
        reply_markup=main_keyboard(),
    )


@router.callback_query(LanguageCallback.filter(F.origin == LanguageOrigin.START))
async def on_start_language(
    callback: CallbackQuery,
    callback_data: LanguageCallback,
    user: User,
    session: AsyncSession,
    i18n: I18n,
    state: FSMContext | None = None,
    bot: Bot | None = None,
    after_commit: AfterCommit | None = None,
) -> None:
    await UserService(session).set_language(user, callback_data.code)
    with i18n.use_locale(callback_data.code.value):
        space, _created = await SpaceService(session).ensure_personal_space(
            user, name=_(PERSONAL_SPACE_NAME)
        )
        if isinstance(callback.message, Message):
            await callback.message.edit_text(
                _("Language: {language}").format(language=LANGUAGE_NAMES[callback_data.code])
            )
            await callback.message.answer(
                welcome_text(user.first_name, space.name), reply_markup=main_keyboard()
            )
        data = await state.get_data() if state is not None else {}
        if PENDING_INVITE in data and state is not None:
            token = data[PENDING_INVITE] or None
            await state.set_data({k: v for k, v in data.items() if k != PENDING_INVITE})
            if isinstance(callback.message, Message):
                await join_by_invite(
                    callback.message,
                    user,
                    session,
                    token,
                    bot=bot,
                    i18n=i18n,
                    after_commit=after_commit,
                )
        await callback.answer()
