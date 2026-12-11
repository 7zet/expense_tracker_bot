from aiogram import Router

from app.bot.routers import (
    drafts,
    input_text,
    ping,
    rates,
    reports,
    settings,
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
        ping.router,
        reports.router,
        rates.router,
        transactions.router,
        drafts.router,
        input_text.router,  # catch-all for free text: must stay last
    )
    return root


__all__ = ["build_root_router"]
