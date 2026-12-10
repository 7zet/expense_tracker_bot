from aiogram import Router

from app.bot.routers import ping, settings, spaces, start


def build_root_router() -> Router:
    root = Router(name="root")
    root.include_routers(start.router, settings.router, spaces.router, ping.router)
    return root


__all__ = ["build_root_router"]
