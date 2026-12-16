"""Qo'ng'iroq kutubxonasi bilan birga: Telegram va ovoz dvigateli soxta, py-tgcalls haqiqiy."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

pytest.importorskip("pytgcalls", reason="uv run --group calls pytest")

from telethon.errors import UserPrivacyRestrictedError

from calls.account import Account
from calls.dialer import Dialer


async def test_refused_call_does_not_break_the_next_one(tmp_path, monkeypatch):
    from pytgcalls import PyTgCalls

    dialer = Dialer(Account(api_id=1, api_hash="x", session=tmp_path / "s"))
    phone = dialer._calls = PyTgCalls(dialer._client)
    phone._is_running = True
    given = []

    async def init_exchange(chat_id, dh, g_a_hash):
        given.append(g_a_hash)
        return b"h" * 32

    binding = phone._binding = MagicMock()
    for name in ("create_p2p_call", "set_stream_sources", "stop"):
        setattr(binding, name, AsyncMock())
    binding.calls = AsyncMock(return_value={})
    binding.init_exchange = init_exchange
    app = phone._app = MagicMock()
    app.get_dhc = AsyncMock(return_value=SimpleNamespace(g=3, p=b"p" * 256, random=b"r" * 256))
    app.resolve_peer = AsyncMock()
    app.request_call = AsyncMock(side_effect=UserPrivacyRestrictedError(None))
    monkeypatch.setattr(phone, "resolve_chat_id", AsyncMock(return_value=7), raising=False)

    assert await dialer.ring(7, b"\0\0") == "forbidden"
    assert await dialer.ring(7, b"\0\0") == "forbidden"
    assert given == [None, None]  # ikkinchisi ham yangi kalitdan boshlanadi
