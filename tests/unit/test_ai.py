"""AI layer: post-validation, AIParser routing, FakeProvider, prompt rendering."""

from __future__ import annotations

import dataclasses
import re
from datetime import date
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from app.ai.context import render_parse_text_prompt
from app.ai.fake import FailingProvider, FakeProvider
from app.ai.parser import AIParser, ParseStatus, fast_parse
from app.ai.prompts import load_prompt
from app.ai.schemas import (
    CategoryContext,
    LLMConfidence,
    LLMParseResult,
    LLMTransaction,
    ParseRequest,
    SpaceContext,
)
from app.ai.validation import MAX_TRANSACTIONS_PER_MESSAGE, validate_llm_result
from app.domain.enums import Language, SpaceType, TransactionKind
from app.domain.money import SUPPORTED_CURRENCIES

E = TransactionKind.EXPENSE
I = TransactionKind.INCOME  # noqa: E741


def make_request(text: str = "bugun evosda obed qildim qirq besh ming") -> ParseRequest:
    return ParseRequest(
        text=text,
        today=date(2026, 12, 10),
        timezone="Asia/Tashkent",
        language=Language.UZ,
        default_currency="UZS",
        spaces=(
            SpaceContext(1, "Shaxsiy", SpaceType.PERSONAL, "UZS"),
            SpaceContext(2, "Uy", SpaceType.TEAM, "UZS", "family budget"),
        ),
        categories=(
            CategoryContext(10, 1, "Kafe va restoran", E),
            CategoryContext(11, 1, "Oylik maosh", I),
            CategoryContext(20, 2, "Kafe va restoran", E),
        ),
        allowed_currencies=tuple(sorted(SUPPORTED_CURRENCIES)),
    )


def tx(**overrides: object) -> LLMTransaction:
    data: dict[str, object] = {"kind": "expense", "amount": "45000", "currency": "UZS"}
    data.update(overrides)
    return LLMTransaction.model_validate(data)


def validate(*items: LLMTransaction) -> list:  # type: ignore[type-arg]
    return validate_llm_result(LLMParseResult(transactions=list(items)), make_request())


# ------------------------------------------------------------------------- validation
def test_valid_transaction_passes() -> None:
    [parsed] = validate(tx(merchant=" Evos ", note="obed", category_id=10, space_id=1))
    assert parsed.amount == Decimal("45000.00")
    assert parsed.currency == "UZS"
    assert parsed.merchant == "Evos"
    assert parsed.category_id == 10
    assert parsed.space_id == 1
    assert parsed.kind is E


@pytest.mark.parametrize("amount", ["-45000", "0", "0.001", "abc", "", "NaN", "Infinity", "1e20"])
def test_invalid_amounts_are_dropped(amount: str) -> None:
    assert validate(tx(amount=amount)) == []


@pytest.mark.parametrize("currency", ["XYZ", "BTC", "dollars", ""])
def test_unknown_currency_is_dropped(currency: str) -> None:
    assert validate(tx(currency=currency)) == []


def test_currency_is_normalized() -> None:
    [parsed] = validate(tx(currency=" usd ", amount="3.456"))
    assert parsed.currency == "USD"
    assert parsed.amount == Decimal("3.46")  # rounded to the minor unit


@pytest.mark.parametrize(
    ("raw", "expected"), [("1,500,000", "1500000.00"), ("3,5", "3.50"), ("45 000", "45000.00")]
)
def test_amount_formats(raw: str, expected: str) -> None:
    [parsed] = validate(tx(amount=raw))
    assert parsed.amount == Decimal(expected)


def test_foreign_space_id_is_dropped() -> None:
    [parsed] = validate(tx(space_id=999, category_id=10))
    assert parsed.space_id is None
    assert parsed.confidence.space == 0.0
    assert parsed.category_id == 10  # checked against the first (default) space


def test_category_from_another_space_is_dropped() -> None:
    [parsed] = validate(tx(space_id=1, category_id=20))
    assert parsed.category_id is None
    assert parsed.confidence.category == 0.0


def test_category_kind_must_match() -> None:
    [parsed] = validate(tx(kind="expense", category_id=11))
    assert parsed.category_id is None


def test_unknown_category_is_dropped() -> None:
    [parsed] = validate(tx(category_id=12345))
    assert parsed.category_id is None


def test_category_in_chosen_space() -> None:
    [parsed] = validate(tx(space_id=2, category_id=20))
    assert (parsed.space_id, parsed.category_id) == (2, 20)


def test_occurred_at_validation() -> None:
    tz = ZoneInfo("Asia/Tashkent")
    [a, b, c, d] = validate(
        tx(occurred_at="2026-12-09T13:20"),
        tx(occurred_at="2026-12-08"),
        tx(occurred_at="2027-01-01"),  # future
        tx(occurred_at="yesterday"),  # garbage
    )
    assert a.occurred_at is not None
    assert a.occurred_at.astimezone(tz).hour == 13
    assert b.occurred_at is not None
    assert b.occurred_at.astimezone(tz).date() == date(2026, 12, 8)
    assert c.occurred_at is None
    assert d.occurred_at is None


def test_confidence_is_clamped_and_text_trimmed() -> None:
    [parsed] = validate(
        tx(confidence=LLMConfidence(amount=1.7, currency=-1), note="x" * 500, merchant="   ")
    )
    assert parsed.confidence.amount == 1.0
    assert parsed.confidence.currency == 0.0
    assert parsed.note is not None
    assert len(parsed.note) == 128
    assert parsed.merchant is None


def test_multiple_transactions_and_cap() -> None:
    items = [tx(amount=str(1000 * (n + 1))) for n in range(MAX_TRANSACTIONS_PER_MESSAGE + 5)]
    result = validate(*items)
    assert len(result) == MAX_TRANSACTIONS_PER_MESSAGE
    assert [p.amount for p in result[:2]] == [Decimal("1000.00"), Decimal("2000.00")]


def test_mixed_valid_and_invalid() -> None:
    result = validate(tx(amount="20000", note="taksi"), tx(amount="-5"), tx(currency="XXX"))
    assert [p.note for p in result] == ["taksi"]


# ------------------------------------------------------------------------- AIParser
class FakeLimiter:
    def __init__(self, allow: bool) -> None:
        self.allow = allow
        self.hits = 0

    async def hit(self, user_id: int) -> bool:
        self.hits += 1
        return self.allow


async def test_fast_path_skips_the_llm() -> None:
    provider = FakeProvider()
    outcome = await AIParser(provider, None).parse(make_request("taksi 25k"), user_id=1)
    assert outcome.status is ParseStatus.OK
    assert not outcome.used_llm
    assert provider.calls == 0
    [parsed] = outcome.transactions
    assert (parsed.amount, parsed.currency, parsed.merchant) == (
        Decimal("25000.00"),
        "UZS",
        "taksi",
    )


async def test_no_provider_means_ai_unavailable() -> None:
    outcome = await AIParser(None, None).parse(make_request(), user_id=1)
    assert outcome.status is ParseStatus.AI_UNAVAILABLE


async def test_llm_path_with_multiple_transactions() -> None:
    provider = FakeProvider([tx(note="taksi", amount="20000"), tx(note="obed", amount="50000")])
    limiter = FakeLimiter(allow=True)
    outcome = await AIParser(provider, limiter).parse(  # type: ignore[arg-type]
        make_request("taksi 20k, obed 50k"), user_id=1
    )
    assert outcome.status is ParseStatus.OK
    assert outcome.used_llm
    assert [p.note for p in outcome.transactions] == ["taksi", "obed"]
    assert limiter.hits == 1
    assert provider.requests[0].text == "taksi 20k, obed 50k"


async def test_rate_limited() -> None:
    provider = FakeProvider([tx()])
    outcome = await AIParser(provider, FakeLimiter(allow=False)).parse(  # type: ignore[arg-type]
        make_request(), user_id=1
    )
    assert outcome.status is ParseStatus.RATE_LIMITED
    assert provider.calls == 0


async def test_provider_error() -> None:
    outcome = await AIParser(FailingProvider(), None).parse(make_request(), user_id=1)
    assert outcome.status is ParseStatus.AI_ERROR


async def test_nothing_valid_means_not_understood() -> None:
    provider = FakeProvider([tx(amount="-1")])
    outcome = await AIParser(provider, None).parse(make_request(), user_id=1)
    assert outcome.status is ParseStatus.NOT_UNDERSTOOD


async def test_fake_provider_variants() -> None:
    request = make_request()
    assert (await FakeProvider().parse_text(request)).transactions == []
    result = LLMParseResult(transactions=[tx()])
    assert await FakeProvider(result).parse_text(request) is result
    assert len((await FakeProvider(lambda r: result).parse_text(request)).transactions) == 1


def test_fast_parse_respects_allowed_currencies() -> None:
    request = make_request("kofe 3$")
    narrowed = dataclasses.replace(request, allowed_currencies=("UZS",))
    assert fast_parse(request) is not None
    assert fast_parse(narrowed) is None


def test_fast_parse_dates() -> None:
    yesterday = fast_parse(make_request("taksi kecha 25k"))
    assert yesterday is not None
    assert yesterday.occurred_at is not None
    assert yesterday.occurred_at.isoformat() == "2026-12-09T12:00:00+05:00"
    today = fast_parse(make_request("taksi bugun 25k"))
    assert today is not None
    assert today.occurred_at is None  # = now


# ------------------------------------------------------------------------- prompt
def test_prompt_renders_context() -> None:
    prompt = render_parse_text_prompt(make_request())
    assert not re.search(r"\$[a-z_]+", prompt)  # every placeholder is filled
    assert '"$", dollar' in prompt
    assert '"name": "Uy"' in prompt
    assert '"description": "family budget"' in prompt
    assert "2026-12-10" in prompt
    assert "UZS" in prompt


def test_unknown_prompt() -> None:
    with pytest.raises(FileNotFoundError):
        load_prompt("does_not_exist.v1")
