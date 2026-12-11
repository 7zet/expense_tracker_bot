from aiogram import Router

from app.bot.routers import (
    drafts,
    input_text,
    invites,
    new_space,
    ping,
    rates,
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
        reports.router,
        rates.router,
        transactions.router,
        drafts.router,
        input_text.router,  # catch-all for free text: must stay last
    )
    return root


__all__ = ["build_root_router"]
