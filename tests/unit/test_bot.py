from typing import Any
from unittest.mock import AsyncMock, MagicMock

from aiogram.fsm.storage.memory import MemoryStorage

from app.bot.main import create_dispatcher
from app.bot.middlewares.db import DbSessionMiddleware
from app.bot.routers.ping import ping


async def test_ping_answers_pong() -> None:
    message = MagicMock()
    message.answer = AsyncMock()
    session = AsyncMock()

    await ping(message, session)

    session.execute.assert_awaited_once()
    message.answer.assert_awaited_once()
    assert "pong" in message.answer.await_args.args[0]


async def test_db_middleware_injects_session_and_closes_it() -> None:
    session = AsyncMock()
    factory = MagicMock()
    factory.return_value.__aenter__ = AsyncMock(return_value=session)
    factory.return_value.__aexit__ = AsyncMock(return_value=None)
    seen: dict[str, Any] = {}

    async def handler(event: Any, data: dict[str, Any]) -> str:
        seen.update(data)
        return "handled"

    middleware = DbSessionMiddleware(factory)
    result = await middleware(handler, MagicMock(), {})

    assert result == "handled"
    assert seen["session"] is session
    factory.return_value.__aexit__.assert_awaited_once()


def test_dispatcher_wires_routers_and_middleware() -> None:
    dp = create_dispatcher(MemoryStorage(), MagicMock())
    assert "message" in dp.resolve_used_update_types()
    assert any(isinstance(m, DbSessionMiddleware) for m in dp.update.outer_middleware)
