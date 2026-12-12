from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from aiogram.utils.i18n import I18n

from app.ai.schemas import FieldConfidence
from app.bot.cards import draft_card, report_text, saved_card
from app.bot.formatting import (
    format_minor,
    format_money,
    format_number,
    format_percent,
    format_when,
)
from app.domain.enums import Language, Source, SpaceType, TransactionKind
from app.domain.periods import Period, PeriodRange
from app.services import DraftPayload, Report
from app.services.drafts import DraftView

TZ = ZoneInfo("Asia/Tashkent")
NOW = datetime(2026, 12, 10, 10, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("45000", "45 000"),
        ("45000.00", "45 000"),
        ("1234.50", "1 234.50"),
        ("3", "3"),
        ("1500000", "1 500 000"),
        ("-2500", "-2 500"),
    ],
)
def test_format_number(value: str, expected: str) -> None:
    assert format_number(Decimal(value)) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [("12.5", "+12.5%"), ("-5.0", "−5%"), ("0.0", "0%"), ("110.0", "+110%")],
)
def test_format_percent(value: str, expected: str) -> None:
    assert format_percent(Decimal(value)) == expected


def test_money_labels(locale: str) -> None:
    uzs = "so'm" if locale == "uz" else "UZS"
    assert format_money(Decimal("45000"), "UZS") == f"45 000 {uzs}"
    assert format_minor(350, "USD") == "3.50 USD"


def test_format_when(en: I18n) -> None:
    assert format_when(NOW - timedelta(hours=1), TZ, NOW) == "Today 14:00"
    assert format_when(NOW - timedelta(days=1), TZ, NOW) == "Yesterday 15:00"
    assert format_when(NOW - timedelta(days=5), TZ, NOW) == "05.12.2026 15:00"


def _view(**payload: Any) -> DraftView:
    data: dict[str, Any] = {
        "kind": TransactionKind.EXPENSE,
        "amount": Decimal("45000"),
        "currency": "UZS",
        "merchant": "Evos <b>",
        "occurred_at": NOW,
        "space_id": 1,
    }
    data.update(payload)
    space = SimpleNamespace(id=1, name="Uy", type=SpaceType.TEAM, base_currency="UZS")
    category = SimpleNamespace(
        emoji="🍔", name=lambda lang: "Kafe va restoran" if lang is Language.UZ else "Cafes"
    )
    return DraftView(
        draft=SimpleNamespace(id=5, source=Source.TEXT),  # type: ignore[arg-type]
        payload=DraftPayload(**data),
        space=space,  # type: ignore[arg-type]
        category=category if payload.get("category_id") else None,  # type: ignore[arg-type]
    )


def test_draft_card_format(i18n: I18n) -> None:
    with i18n.context(), i18n.use_locale("uz"):
        text = draft_card(_view(category_id=3), Language.UZ, TZ, NOW)
    assert text.splitlines()[:3] == [
        "💸 <b>45 000 so'm</b> — 🍔 Kafe va restoran",
        "📍 Evos &lt;b&gt; · 🕐 Bugun 15:00",
        "📂 Space: Uy (Jamoa)",
    ]
    assert "❓" not in text


def test_low_confidence_marks_and_rate_pending(en: I18n) -> None:
    view = _view(
        currency="USD",
        amount=Decimal("3.5"),
        confidence=FieldConfidence(amount=0.3, merchant=0.4),
        note="coffee",
        transcript="kofe uch yarim dollar",
    )
    text = draft_card(view, Language.EN, TZ, NOW)
    assert "💸 <b>3.50 USD</b> ❓ — No category ❓" in text
    assert "📍 Evos &lt;b&gt; ❓" in text
    assert "📝 coffee" in text
    assert '🎤 "kofe uch yarim dollar"' in text
    assert "⏳ Rate pending — the amount will be converted to UZS later." in text
    assert text.endswith("❓ marks a field I'm not sure about — please check it.")
    saved = saved_card(view, Language.EN, TZ, NOW)
    assert saved.startswith("✅ <b>Saved</b>")
    assert "❓" not in saved


def test_income_icon(en: I18n) -> None:
    text = draft_card(_view(kind=TransactionKind.INCOME), Language.EN, TZ, NOW)
    assert text.startswith("💰")


def test_empty_report(en: I18n) -> None:
    space = SimpleNamespace(name="Personal", base_currency="UZS")
    rng = PeriodRange(NOW, NOW)
    report = Report(Period.TODAY, space, rng, rng, 0, 0, 0, 0)  # type: ignore[arg-type]
    text = report_text(report, Language.EN, TZ)
    assert "📊 <b>Today</b> · Personal" in text
    assert "No records for this period yet." in text
