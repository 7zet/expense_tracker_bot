"""Graceful shutdown: release every resource even when one of them fails to close."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, Final

from app.logging import get_logger

log = get_logger(__name__)

CLOSE_TIMEOUT_SEC: Final = 5.0

Closer = Callable[[], Awaitable[Any]]


async def close_all(
    *resources: tuple[str, Closer | None], timeout_sec: float = CLOSE_TIMEOUT_SEC
) -> list[str]:
    """Close in the given order; returns the names that failed (logged, never raised)."""
    failed = []
    for name, close in resources:
        if close is None:
            continue
        try:
            async with asyncio.timeout(timeout_sec):
                await close()
        except Exception as exc:
            log.warning("shutdown.close_failed", resource=name, error=type(exc).__name__)
            failed.append(name)
    return failed
