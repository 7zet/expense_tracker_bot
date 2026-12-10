from aiogram import Router

from app.bot.routers import ping


def build_root_router() -> Router:
    root = Router(name="root")
    root.include_router(ping.router)
    return root


__all__ = ["build_root_router"]
