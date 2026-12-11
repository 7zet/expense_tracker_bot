"""Mini App endpoints, mounted under /api. Every route needs a valid Telegram initData."""

from fastapi import APIRouter

from app.api.errors import ERROR_RESPONSES
from app.api.routes import me, spaces, transactions


def build_api_router() -> APIRouter:
    router = APIRouter(prefix="/api", responses=ERROR_RESPONSES)
    router.include_router(me.router)
    router.include_router(spaces.router)
    router.include_router(transactions.router)
    return router


__all__ = ["build_api_router"]
