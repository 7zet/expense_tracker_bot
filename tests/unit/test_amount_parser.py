"""Table-driven tests for the deterministic fast-path parser (uz + en)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.domain.amount_parser import (
    ParsedAmount,
    normalize_text,
    parse_amount,
    parse_simple_message,
)
from app.domain.enums import TransactionKind

E = TransactionKind.EXPENSE
I = TransactionKind.INCOME  # noqa: E741

PARSED = [
    # --- Uzbek, multipliers
    ("taksi 25k", "25000", None, "taksi", E),
    ("Taksi 25K", "25000", None, "taksi", E),
    ("obed 45 ming", "45000", None, "obed", E),
    ("obed 45ming", "45000", None, "obed", E),
    ("obed 45,5 ming", "45500", None, "obed", E),
    ("1.5 mln oylik", "1500000", None, "oylik", I),
    ("1,5 mln", "1500000", None, "", E),
    ("oylik 8 mln tushdi", "8000000", None, "oylik tushdi", I),
    ("ijara 3 mln so'm", "3000000", "UZS", "ijara", E),
    ("ijara 3 mln so‘m", "3000000", "UZS", "ijara", E),  # typographic apostrophe
    ("mashina 1.2 mlrd", "1200000000", None, "mashina", E),
    ("uy 2 milliard", "2000000000", None, "uy", E),
    ("telefon 4 million", "4000000", None, "telefon", E),
    ("benzin 200 ming so'm", "200000", "UZS", "benzin", E),
    ("45 ming so'm obed", "45000", "UZS", "obed", E),
    ("yo'l kira 5k", "5000", None, "yo'l kira", E),
    ("25k taksi", "25000", None, "taksi", E),
    ("2.5k", "2500", None, "", E),
    ("maosh 6 mln", "6000000", None, "maosh", I),
    ("avans 2 mln", "2000000", None, "avans", I),
    # --- plain numbers and digit groups
    ("non 8000", "8000", None, "non", E),
    ("non 8000.", "8000", None, "non", E),
    ("45 000", "45000", None, "", E),
    ("1 500 000 so'm", "1500000", "UZS", "", E),
    ("45.000", "45000", None, "", E),
    ("1,500", "1500", None, "", E),
    ("bozor 1.234.567", "1234567", None, "bozor", E),
    ("sum 5000", "5000", "UZS", "", E),
    ("kafe 120000 sum", "120000", "UZS", "kafe", E),
    ("dorixona 35000 uzs", "35000", "UZS", "dorixona", E),
    # --- foreign currencies
    ("kofe 3$", "3", "USD", "kofe", E),
    ("kofe 3,50$", "3.50", "USD", "kofe", E),
    ("$12.50 lunch", "12.50", "USD", "lunch", E),
    ("coffee 3.5 usd", "3.5", "USD", "coffee", E),
    ("dinner 40 eur", "40", "EUR", "dinner", E),
    ("€ 20 museum", "20", "EUR", "museum", E),
    ("5000 rub taxi", "5000", "RUB", "taxi", E),
    ("book 700₽", "700", "RUB", "book", E),
    ("gift 50 dollars", "50", "USD", "gift", E),
    ("rent 1,250.50 usd", "1250.50", "USD", "rent", E),
    ("100k$ shopping", "100000", "USD", "shopping", E),
    ("usd 100", "100", "USD", "", E),
    # --- English
    ("salary 2000$", "2000", "USD", "salary", I),
    ("taxi to work 30k", "30000", None, "taxi to work", E),
    ("groceries 150 thousand", "150000", None, "groceries", E),
    ("freelance income 500 usd", "500", "USD", "freelance income", I),
    ("Coca-Cola 12k", "12000", None, "coca-cola", E),
]

NOT_CONFIDENT = [
    "",
    "taksi",
    "2 ta non 8000",  # two numbers
    "kofe 3$ 4$",
    "taksi 25ta",  # unknown suffix
    "abc 12abc",
    "taksi 0",
    "taksi -5",
    "k 25",  # multiplier without a number before it
    "bugun obed qildim qirq besh ming evosda",  # number words → LLM
    "taxi 20k, lunch 50k",  # two transactions → LLM
    "uchta kofe va bitta somsa jami juda ko'p pul ketdi 50k",  # too long
    "kofe 3$ eur",  # conflicting currencies
    "$ 5 €",
    "obed 🍔 45k",
    "taksi\n25k",
    "taksi dushanba 25k",  # a day the fast path can't resolve → LLM, never silently "now"
    "taxi last friday 25k",
    "kecha bugun 25k",
]


@pytest.mark.parametrize(("text", "amount", "currency", "description", "kind"), PARSED)
def test_parses_simple_messages(
    text: str, amount: str, currency: str | None, description: str, kind: TransactionKind
) -> None:
    result = parse_simple_message(text)
    assert result is not None, text
    assert result.amount == Decimal(amount)
    assert isinstance(result.amount, Decimal)
    assert result.currency == currency
    assert result.description == description
    assert result.kind is kind


@pytest.mark.parametrize("text", NOT_CONFIDENT)
def test_returns_none_when_not_confident(text: str) -> None:
    assert parse_simple_message(text) is None


def test_integral_amounts_have_no_exponent() -> None:
    result = parse_simple_message("taksi 25k")
    assert result is not None
    assert str(result.amount) == "25000"


def test_too_long_message_is_rejected() -> None:
    assert parse_simple_message("a" * 79 + " 5k") is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("25k", ParsedAmount(Decimal("25000"), None)),
        ("45 000", ParsedAmount(Decimal("45000"), None)),
        ("3.5$", ParsedAmount(Decimal("3.5"), "USD")),
        ("1,5 mln so'm", ParsedAmount(Decimal("1500000"), "UZS")),
        ("taksi 5", None),
        ("kecha 25k", None),
        ("abc", None),
    ],
)
def test_parse_amount(text: str, expected: ParsedAmount | None) -> None:
    assert parse_amount(text) == expected


def test_normalize_text() -> None:
    assert normalize_text("  so‘m   ʻok  ") == "so'm 'ok"


@pytest.mark.parametrize(
    ("text", "description", "days_ago"),
    [
        ("taksi kecha 25k", "taksi", 1),
        ("kechagi obed 45 ming", "obed", 1),
        ("spent 12.5 usd on netflix yesterday", "netflix", 1),
        ("oylik 8 mln tushdi bugun", "oylik tushdi", 0),
        ("kecha 25k", "", 1),
        ("gift for mom 50k", "gift for mom", None),
        ("taksi 25k", "taksi", None),
    ],
)
def test_day_words(text: str, description: str, days_ago: int | None) -> None:
    result = parse_simple_message(text)
    assert result is not None
    assert (result.description, result.days_ago) == (description, days_ago)
