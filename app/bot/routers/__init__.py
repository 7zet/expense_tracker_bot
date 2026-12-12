from aiogram import Router

from app.bot.routers import (
    admin,
    budgets,
    dashboard,
    delete_me,
    drafts,
    export,
    input_forward,
    input_photo,
    input_text,
    input_voice,
    invites,
    new_space,
    ping,
    privacy,
    rates,
    recurring,
    reports,
    settings,
    space_settings,
    spaces,
    start,
    transactions,
)


def build_root_router() -> Router:
    root = Router(name="root")
    root.include_routers(
        start.router,
        settings.router,
        spaces.router,
        new_space.router,
        space_settings.router,
        invites.router,
        ping.router,
        admin.router,
        privacy.router,
        delete_me.router,
        reports.router,
        budgets.router,
        recurring.router,
        export.router,
        rates.router,
        dashboard.router,
        transactions.router,
        drafts.router,
        input_forward.router,  # forwarded notifications: before photo/voice/text
        input_photo.router,
        input_voice.router,
        input_text.router,  # catch-all for free text: must stay last
    )
    return root


__all__ = ["build_root_router"]
