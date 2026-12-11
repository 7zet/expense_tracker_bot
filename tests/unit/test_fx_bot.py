"""FX in messages: conversion line on cards, /kurs text, cron schedule in Tashkent time."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram.types import Message
from aiogram.utils.i18n import I18n
from arq.cron import CronJob, next_cron
from arq.worker import get_kwargs

from app.bot.cards import draft_card, rates_text, saved_card, transaction_card
from app.bot.formatting import format_rate
from app.bot.routers import rates as rates_router
from app.domain.enums import Language, Role, TransactionKind
from app.domain.fx import CBU_TIMEZONE
from app.services.fx import Conversion, FxQuote, RateRow
from app.services.transactions import TransactionView
from app.workers import jobs
from tests.unit.test_cards import NOW, TZ, _view

D = date(2026, 12, 11)


def quote(
    currency: str, rate: str, day: date = D, *, stale: bool = False, source: str = "cbu"
) -> FxQuote:
    return FxQuote(currency, "UZS", Decimal(rate), day, source, stale)


@pytest.mark.parametrize(
    ("rate", "expected"),
    [
        ("12147.71", "12 147.71"),
        ("12147.7100000000", "12 147.71"),
        ("26.3", "26.30"),
        ("26.0000000000", "26.00"),  # KZT on 11.12.2026
        ("-0.51", "-0.51"),
        ("0.9207253804", "0.920725"),
        ("0.6610000000", "0.661"),
    ],
)
def test_format_rate(rate: str, expected: str) -> None:
    assert format_rate(Decimal(rate)) == expected


# ----------------------------------------------------------------------------- cards
def test_draft_card_shows_conversion(i18n: I18n) -> None:
    view = replace(
        _view(currency="USD", amount=Decimal("25")),
        conversion=Conversion(30369275, "UZS", quote("USD", "12147.71")),
    )
    with i18n.context(), i18n.use_locale("uz"):
        text = draft_card(view, Language.UZ, TZ, NOW)
        saved = saved_card(view, Language.UZ, TZ, NOW)
    assert "≈ <b>303 692.75 so'm</b> · 1 USD = 12 147.71 so'm" in text
    assert "Rate pending" not in text
    assert "kursi" not in text
    assert "≈ <b>303 692.75 so'm</b>" in saved


def test_stale_conversion_is_marked(locale: str) -> None:
    view = replace(
        _view(currency="USD", amount=Decimal("25")),
        conversion=Conversion(
            30303500, "UZS", quote("USD", "12121.40", date(2026, 12, 10), stale=True)
        ),
    )
    text = draft_card(view, Language(locale), TZ, NOW)
    assert "⚠️" in text
    assert "10.12.2026" in text


def test_transaction_card_uses_snapshot(en: I18n) -> None:
    tx = SimpleNamespace(
        kind=TransactionKind.EXPENSE,
        amount_minor=2500,
        currency="USD",
        merchant=None,
        note=None,
        occurred_at=NOW,
        base_amount_minor=30369275,
        fx_rate=Decimal("12147.71"),
        fx_date=D,
        fx_source="cbu",
        fx_stale=False,
        created_by=1,
        id=9,
    )
    space = SimpleNamespace(id=1, name="Uy", type=_view().space.type, base_currency="UZS")
    view = TransactionView(tx, space, None, Role.OWNER)  # type: ignore[arg-type]
    text = transaction_card(view, Language.EN, TZ, NOW)
    assert "≈ <b>303 692.75 UZS</b> · 1 USD = 12 147.71 UZS" in text
    pending = TransactionView(
        SimpleNamespace(**{**vars(tx), "base_amount_minor": None, "fx_rate": None}),  # type: ignore[arg-type]
        space,  # type: ignore[arg-type]
        None,
        Role.OWNER,
    )
    assert pending.conversion is None
    assert "Rate pending" in transaction_card(pending, Language.EN, TZ, NOW)


# ----------------------------------------------------------------------------- /kurs
def rows() -> list[RateRow]:
    return [
        RateRow("USD", quote("USD", "12147.71"), quote("USD", "12121.40", date(2026, 12, 10))),
        RateRow("RUB", quote("RUB", "147.47"), quote("RUB", "147.98", date(2026, 12, 10))),
        RateRow("KZT", quote("KZT", "26.36"), quote("KZT", "26.36", date(2026, 12, 10))),
        RateRow("CNY", quote("CNY", "1815.99", date(2026, 12, 10)), None),
        RateRow("GBP", None, None),
    ]


def test_rates_text_en(en: I18n) -> None:
    text = rates_text(rows())
    lines = text.splitlines()
    assert lines[0] == "💱 <b>Exchange rates</b> · 11.12.2026"
    assert "🇺🇸 <b>1 USD</b> = 12 147.71 UZS ▲ +26.31" in text
    assert "🇷🇺 <b>1 RUB</b> = 147.47 UZS ▼ −0.51" in text
    assert "🇰🇿 <b>1 KZT</b> = 26.36 UZS = 0" in text
    assert "🇨🇳 <b>1 CNY</b> = 1 815.99 UZS <i>(10.12.2026)</i>" in text
    assert "🇬🇧 <b>GBP</b> — no data" in text
    assert "▲/▼ — change since 10.12.2026" in text
    assert lines[-1] == "Source: Central Bank of Uzbekistan (cbu.uz)"
    assert "⚠️" not in text


def test_rates_text_uz_stale_and_fallback(i18n: I18n) -> None:
    data = [
        RateRow("USD", quote("USD", "12147.71", source="frankfurter", stale=True), None),
    ]
    with i18n.context(), i18n.use_locale("uz"):
        text = rates_text(data)
    assert text.startswith("💱 <b>Valyuta kurslari</b> · 11.12.2026")
    assert "12 147.71 so'm ⚠️" in text
    assert "Manba: Frankfurter (MB kurslarining nusxasi)" in text
    assert "oxirgi ma'lum kurslar" in text


def test_rates_text_nothing_known(en: I18n) -> None:
    assert "not available" in rates_text([RateRow("USD", None, None)])


async def test_cmd_rates_without_fx(en: I18n) -> None:
    message = MagicMock(spec=Message)
    message.answer = AsyncMock()
    await rates_router.cmd_rates(message, MagicMock(), None)
    assert "not available" in message.answer.await_args.args[0]


async def test_cmd_rates_with_fx(en: I18n) -> None:
    message = MagicMock(spec=Message)
    message.answer = AsyncMock()
    service = MagicMock()
    service.overview = AsyncMock(return_value=rows())
    fx = MagicMock()
    fx.service.return_value = service
    await rates_router.cmd_rates(message, MagicMock(), fx)
    service.overview.assert_awaited_once_with(("USD", "EUR", "RUB", "KZT", "CNY", "GBP"))
    assert "12 147.71" in message.answer.await_args.args[0]


# ----------------------------------------------------------------------------- cron
def fx_cron() -> CronJob:
    crons: list[CronJob] = jobs.WorkerSettings.cron_jobs
    [cron] = [c for c in crons if c.coroutine is jobs.fetch_fx_rates]
    return cron


def test_fx_cron_runs_four_times_a_day_in_tashkent() -> None:
    cron = fx_cron()
    assert cron.hour == {0, 9, 13, 18}
    assert cron.minute == 5
    assert cron.run_at_startup
    assert cron.unique
    assert jobs.fetch_fx_rates in jobs.WorkerSettings.functions
    assert jobs.backfill_fx_rates in jobs.WorkerSettings.functions
    # arq evaluates cron fields in the worker's time zone (system zone, i.e. UTC in Docker,
    # unless set): make sure ours is passed to the Worker.
    kwargs: dict[str, object] = dict(get_kwargs(jobs.WorkerSettings))  # type: ignore[arg-type]
    assert kwargs["timezone"] is CBU_TIMEZONE


@pytest.mark.parametrize(
    ("now_utc", "expected_utc"),
    [
        # 15:00 Tashkent → 18:05 Tashkent = 13:05 UTC
        (datetime(2026, 12, 11, 10, 0, tzinfo=UTC), datetime(2026, 12, 11, 13, 5, tzinfo=UTC)),
        # 18:30 Tashkent → 00:05 Tashkent next day = 19:05 UTC the same day
        (datetime(2026, 12, 11, 13, 30, tzinfo=UTC), datetime(2026, 12, 11, 19, 5, tzinfo=UTC)),
        # 00:10 Tashkent → 09:05 Tashkent = 04:05 UTC
        (datetime(2026, 12, 11, 19, 10, tzinfo=UTC), datetime(2026, 12, 12, 4, 5, tzinfo=UTC)),
        # 09:06 Tashkent → 13:05 Tashkent = 08:05 UTC
        (datetime(2026, 12, 12, 4, 6, tzinfo=UTC), datetime(2026, 12, 12, 8, 5, tzinfo=UTC)),
    ],
)
def test_fx_cron_next_runs(now_utc: datetime, expected_utc: datetime) -> None:
    cron = fx_cron()
    now = now_utc.astimezone(jobs.WorkerSettings.timezone)
    nxt = next_cron(
        now,
        month=cron.month,
        day=cron.day,
        weekday=cron.weekday,
        hour=cron.hour,
        minute=cron.minute,
        second=cron.second,
        microsecond=cron.microsecond,
    )
    assert nxt.astimezone(UTC).replace(microsecond=0) == expected_utc
