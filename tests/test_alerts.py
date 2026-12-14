"""Xatolar haqida bot egasiga xabar."""

import asyncio
import logging

from aiogram import Bot

from bot import alerts
from bot.alerts import PERIOD, OwnerAlerts, owner_alerts
from tests.test_bot import FakeTelegram


def fail(log, user, error=ValueError):
    try:
        raise error(f"maxfiy matn {user}")
    except error:
        log.exception("agent xatosi user=%s", user)


async def settle():
    for _ in range(10):
        await asyncio.sleep(0)


async def test_owner_hears_once_per_hour_without_details(monkeypatch):
    now = 0.0
    monkeypatch.setattr(alerts, "OwnerAlerts", lambda service: OwnerAlerts(service, clock=lambda: now))
    telegram = FakeTelegram()
    log = logging.getLogger("agent.loop")
    async with owner_alerts(Bot("1:test", session=telegram), 7, "bot"):
        for user in (1, 2, 3):
            fail(log, user)
        fail(log, 1, KeyError)
        log.warning("shunchaki ogohlantirish")
        logging.getLogger("aiogram.dispatcher").error("tarmoq uzildi")
        await settle()
        first, second = telegram.texts
        assert "agent xatosi" in first and "ValueError" in first and "tests/test_alerts.py:" in first
        assert "maxfiy" not in first and "KeyError" in second
        assert telegram.named("SendMessage")[0].chat_id == 7
        now = PERIOD + 1.0
        fail(log, 1)
        await settle()
        assert "yana 2 marta" in telegram.texts[-1] and len(telegram.texts) == 3
    fail(log, 1, OSError)
    await settle()
    assert len(telegram.texts) == 3


async def test_no_owner_means_no_alerts():
    before = list(logging.getLogger().handlers)
    async with owner_alerts(Bot("1:test", session=FakeTelegram()), None, "bot"):
        assert logging.getLogger().handlers == before


async def test_undelivered_alert_does_not_stop_the_next_one():
    class Blocked(FakeTelegram):
        async def make_request(self, bot, method, timeout=None):
            await super().make_request(bot, method, timeout)
            if len(self.calls) == 1:
                raise OSError("uzildi")

    telegram = Blocked()
    async with owner_alerts(Bot("1:test", session=telegram), 7, "bot"):
        for error in (ValueError, KeyError):
            fail(logging.getLogger("x"), 1, error)
        await settle()
    assert len(telegram.calls) == 2
