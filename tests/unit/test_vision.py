"""Phase 5 (photos): image rules, image-result validation, AIParser.parse_image, Gemini image
call with the SDK mocked, receipt items on cards, /privacy text."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from zoneinfo import ZoneInfo

import pytest
from aiogram.utils.i18n import I18n
from google.genai import types

from app.ai.context import render_parse_image_prompt
from app.ai.fake import FailingProvider, FakeProvider
from app.ai.parser import AIParser, ParseStatus
from app.ai.schemas import (
    ImageInput,
    LineItem,
    LLMImageParseResult,
    LLMImageTransaction,
    LLMLineItem,
)
from app.ai.validation import MAX_LINE_ITEMS, validate_image_result, validate_items
from app.bot.cards import MAX_CARD_ITEMS, draft_card, items_block, saved_card
from app.bot.routers.input_photo import photo_status_message
from app.bot.routers.privacy import privacy_text
from app.domain.enums import Language, SpaceType, TransactionKind
from app.domain.images import (
    JPEG,
    PNG,
    WEBP,
    is_allowed_image_mime,
    is_too_large,
    sniff_image_type,
)
from app.models import Draft, Space
from app.services import DraftPayload, DraftView
from tests.unit.test_ai import make_request
from tests.unit.test_gemini import make_client, provider, response

JPEG_BYTES = b"\xff\xd8\xff\xe0" + b"\x00" * 32
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
WEBP_BYTES = b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"\x00" * 32


def image() -> ImageInput:
    return ImageInput(data=JPEG_BYTES, mime_type=JPEG)


def itx(**overrides: Any) -> LLMImageTransaction:
    data: dict[str, Any] = {"kind": "expense", "amount": "45000", "currency": "UZS"}
    data.update(overrides)
    return LLMImageTransaction.model_validate(data)


def result(*items: LLMImageTransaction, is_payment: bool = True) -> LLMImageParseResult:
    return LLMImageParseResult(is_payment=is_payment, transactions=list(items))


class Limiter:
    def __init__(self, allowed: bool) -> None:
        self.allowed = allowed
        self.hits = 0

    async def hit(self, user_id: int) -> bool:
        self.hits += 1
        return self.allowed


# ------------------------------------------------------------------------- domain
@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (JPEG_BYTES, JPEG),
        (PNG_BYTES, PNG),
        (WEBP_BYTES, WEBP),
        (b"GIF89a" + b"\x00" * 10, None),
        (b"%PDF-1.7", None),
        (b"RIFF\x00\x00\x00\x00WAVE", None),
        (b"", None),
    ],
)
def test_sniff_image_type(data: bytes, expected: str | None) -> None:
    assert sniff_image_type(data) == expected


@pytest.mark.parametrize(
    ("mime", "ok"),
    [
        ("image/jpeg", True),
        ("IMAGE/PNG", True),
        ("image/webp; charset=binary", True),
        ("image/gif", False),
        ("image/heic", False),
        ("application/pdf", False),
        (None, False),
    ],
)
def test_allowed_image_mime(mime: str | None, ok: bool) -> None:
    assert is_allowed_image_mime(mime) is ok


def test_is_too_large() -> None:
    assert is_too_large(11, 10)
    assert not is_too_large(10, 10)
    assert not is_too_large(None, 10)


def test_image_input_repr_hides_bytes() -> None:
    assert repr(image()) == f"ImageInput(mime_type='image/jpeg', size={len(JPEG_BYTES)})"


# ------------------------------------------------------------------------- validation
def test_validate_image_valid_with_items() -> None:
    parsed = validate_image_result(
        result(
            itx(
                merchant="Korzinka",
                occurred_at="2026-12-09T18:40",
                items=[
                    LLMLineItem(name="Non", quantity="2", amount="8000"),
                    LLMLineItem(name="Sut  1L", quantity="1,0", amount="12 000"),
                    LLMLineItem(name="Tuxum", quantity="abc", amount="-5"),
                    LLMLineItem(name="   "),
                ],
            )
        ),
        make_request(""),
    )
    assert len(parsed) == 1
    tx = parsed[0]
    assert tx.amount == Decimal("45000")
    assert tx.merchant == "Korzinka"
    assert tx.occurred_at == datetime(2026, 12, 9, 18, 40, tzinfo=ZoneInfo("Asia/Tashkent"))
    assert tx.items == (
        LineItem(name="Non", quantity=Decimal(2), amount=Decimal(8000)),
        LineItem(name="Sut 1L", quantity=Decimal(1), amount=Decimal(12000)),
        LineItem(name="Tuxum"),
    )


def test_validate_image_not_a_payment_ignores_items() -> None:
    assert validate_image_result(result(itx(), is_payment=False), make_request("")) == []


def test_validate_image_partial_and_invalid_fields() -> None:
    parsed = validate_image_result(
        result(
            itx(amount="unreadable"),  # dropped
            itx(currency="XYZ"),  # dropped
            itx(amount="120000.00", space_id=999, category_id=12345, occurred_at="2099-01-01"),
            itx(kind="income", amount="1 500 000", merchant=None),
        ),
        make_request(""),
    )
    assert len(parsed) == 2
    partial, income = parsed
    assert partial.amount == Decimal("120000")
    assert partial.space_id is None
    assert partial.confidence.space == 0
    assert partial.category_id is None
    assert partial.occurred_at is None
    assert partial.items == ()
    assert income.kind is TransactionKind.INCOME
    assert income.amount == Decimal("1500000")


def test_validate_items_limits() -> None:
    items = [LLMLineItem(name="x" * 200, amount="1") for _ in range(MAX_LINE_ITEMS + 5)]
    validated = validate_items(items, "UZS")
    assert len(validated) == MAX_LINE_ITEMS
    assert len(validated[0].name) == 64
    assert validate_items([LLMLineItem(name="big", quantity="1e9")], "UZS")[0].quantity is None
    usd = validate_items([LLMLineItem(name="coffee", quantity="0.5", amount="3.499")], "USD")
    assert usd[0].quantity == Decimal("0.5")
    assert usd[0].amount == Decimal("3.50")


# ------------------------------------------------------------------------- AIParser
async def test_parse_image_without_provider() -> None:
    outcome = await AIParser(None, None).parse_image(make_request(""), image(), user_id=1)
    assert outcome.status is ParseStatus.AI_UNAVAILABLE


async def test_parse_image_rate_limited() -> None:
    fake = FakeProvider(image_result=result(itx()))
    limiter = Limiter(allowed=False)
    outcome = await AIParser(fake, limiter).parse_image(  # type: ignore[arg-type]
        make_request(""), image(), user_id=1
    )
    assert outcome.status is ParseStatus.RATE_LIMITED
    assert fake.calls == 0
    assert limiter.hits == 1


async def test_parse_image_provider_error() -> None:
    outcome = await AIParser(FailingProvider(), None).parse_image(
        make_request(""), image(), user_id=1
    )
    assert outcome.status is ParseStatus.AI_ERROR


async def test_parse_image_not_a_payment_keeps_raw_result() -> None:
    raw = result(is_payment=False)
    outcome = await AIParser(FakeProvider(image_result=raw), None).parse_image(
        make_request(""), image(), user_id=1
    )
    assert outcome.status is ParseStatus.NOT_UNDERSTOOD
    assert outcome.raw_image_result is raw


async def test_parse_image_multiple_and_caption_context() -> None:
    fake = FakeProvider(image_result=lambda req, img: result(itx(), itx(amount="9000")))
    limiter = Limiter(allowed=True)
    outcome = await AIParser(fake, limiter).parse_image(  # type: ignore[arg-type]
        make_request("uy uchun"), image(), user_id=1
    )
    assert outcome.status is ParseStatus.OK
    assert outcome.used_llm
    assert [t.amount for t in outcome.transactions] == [Decimal(45000), Decimal(9000)]
    assert fake.requests[0].text == "uy uchun"
    assert fake.images[0].data == JPEG_BYTES
    assert limiter.hits == 1


async def test_parse_image_never_uses_fast_path() -> None:
    # A caption like "taksi 25k" is context for the image, not a record of its own.
    fake = FakeProvider(image_result=result(itx()))
    outcome = await AIParser(fake, None).parse_image(make_request("taksi 25k"), image(), user_id=1)
    assert fake.calls == 1
    assert outcome.transactions[0].amount == Decimal(45000)


async def test_fake_provider_default_image_result() -> None:
    assert (await FakeProvider().parse_image(make_request(""), image())).is_payment is False


def test_image_prompt_renders_context() -> None:
    prompt = render_parse_image_prompt(make_request("uy uchun"))
    assert "2026-12-10" in prompt
    assert "Asia/Tashkent" in prompt
    assert '"name": "Uy"' in prompt
    assert "family budget" in prompt
    assert "$ → USD" in prompt
    assert "$context" not in prompt
    assert "$today" not in prompt


# ------------------------------------------------------------------------- Gemini (SDK mocked)
GOOD_IMAGE = json.dumps(
    {
        "is_payment": True,
        "transactions": [
            {
                "kind": "expense",
                "amount": "45000",
                "currency": "UZS",
                "merchant": "Korzinka",
                "items": [{"name": "Non", "quantity": "2", "amount": "8000"}],
            }
        ],
    }
)


async def test_gemini_parse_image_sends_bytes_caption_and_schema() -> None:
    client = make_client(response(GOOD_IMAGE))
    gemini, _sleeps = provider(client)

    parsed = await gemini.parse_image(make_request("uy uchun"), image())

    assert parsed.is_payment
    assert parsed.transactions[0].items[0].name == "Non"
    kwargs = client.aio.models.generate_content.await_args.kwargs
    image_part, text_part = kwargs["contents"]
    assert isinstance(image_part, types.Part)
    assert image_part.inline_data is not None
    assert image_part.inline_data.data == JPEG_BYTES
    assert image_part.inline_data.mime_type == "image/jpeg"
    assert text_part.text == "User caption: uy uchun"
    config: types.GenerateContentConfig = kwargs["config"]
    assert config.response_json_schema == LLMImageParseResult.model_json_schema()
    assert config.response_mime_type == "application/json"
    assert "receipt" in str(config.system_instruction)


async def test_gemini_parse_image_without_caption_and_retry() -> None:
    from google.genai import errors as genai_errors

    from tests.unit.test_gemini import api_error

    client = make_client(api_error(genai_errors.ServerError, 503), response(GOOD_IMAGE))
    gemini, sleeps = provider(client)
    await gemini.parse_image(make_request(""), image())
    assert len(sleeps) == 1
    assert client.aio.models.generate_content.await_args.kwargs["contents"][1].text == "No caption."


async def test_gemini_parse_image_bad_response() -> None:
    from app.ai.provider import LLMBadResponseError

    gemini, _ = provider(make_client(response('{"transactions": []}')))  # no is_payment
    with pytest.raises(LLMBadResponseError):
        await gemini.parse_image(make_request(""), image())


# ------------------------------------------------------------------------- cards
def view_with_items(items: list[LineItem]) -> DraftView:
    space = Space(id=1, name="Shaxsiy", type=SpaceType.PERSONAL, base_currency="UZS")
    payload = DraftPayload(
        kind=TransactionKind.EXPENSE,
        amount=Decimal(45000),
        currency="UZS",
        merchant="Korzinka",
        occurred_at=datetime(2026, 12, 10, 8, 0, tzinfo=UTC),
        space_id=1,
        items=items,
    )
    return DraftView(draft=Draft(id=7), payload=payload, space=space, category=None)


NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
TZ = ZoneInfo("Asia/Tashkent")


def test_card_shows_items_collapsed(locale: str) -> None:
    view = view_with_items(
        [
            LineItem(name="Non", quantity=Decimal(2), amount=Decimal(8000)),
            LineItem(name="<Sut>", quantity=Decimal(1), amount=Decimal(12000)),
            LineItem(name="Tuxum"),
        ]
    )
    card = draft_card(view, Language(locale), TZ, NOW)
    header = "🧾 Chekdagi pozitsiyalar: 3 ta" if locale == "uz" else "🧾 Items on the receipt: 3"
    som = "so'm" if locale == "uz" else "UZS"
    assert (
        f"{header}\n<blockquote expandable>Non ×2 — 8 000 {som}\n"
        f"&lt;Sut&gt; — 12 000 {som}\nTuxum</blockquote>"
    ) in card
    assert "<blockquote expandable>" in saved_card(view, Language(locale), TZ, NOW)


def test_card_items_capped(en: I18n) -> None:
    view = view_with_items([LineItem(name=f"item {n}") for n in range(MAX_CARD_ITEMS + 7)])
    block = items_block(view.payload)
    assert block is not None
    assert "item 29" in block
    assert "item 30" not in block
    assert "… and 7 more</blockquote>" in block
    assert "Items on the receipt: 37" in block


def test_card_without_items(en: I18n) -> None:
    view = view_with_items([])
    assert items_block(view.payload) is None
    assert "blockquote" not in draft_card(view, Language.EN, TZ, NOW)


def test_old_payload_without_items_still_loads() -> None:
    payload = DraftPayload.model_validate(
        {
            "kind": "expense",
            "amount": "1000",
            "currency": "UZS",
            "occurred_at": "2026-12-10T08:00:00Z",
            "space_id": 1,
        }
    )
    assert payload.items == []


# ------------------------------------------------------------------------- texts
def test_photo_status_messages(locale: str) -> None:
    for status in ParseStatus:
        if status is ParseStatus.OK:
            continue
        assert photo_status_message(status)
    off = photo_status_message(ParseStatus.AI_UNAVAILABLE)
    assert "AI" in off
    assert "<i>taksi 25k</i>" in off


def test_privacy_text_both_locales(locale: str) -> None:
    on, off = privacy_text(True), privacy_text(False)
    assert "Gemini" in on
    assert "Groq" in on
    assert "Google" in on
    if locale == "uz":
        assert "Maxfiylik" in on
        assert "bepul tarifida Google" in on
        assert "darhol o'chiriladi" in on
        assert "<b>yoqilgan</b>" in on
        assert "<b>o'chirilgan</b>" in off
    else:
        assert "<b>Privacy</b>" in on
        assert "free tier Google may use submitted data" in on
        assert "discarded right after processing" in on
        assert "<b>on</b>" in on
        assert "<b>off</b>" in off
    assert "/delete_me" in on
    assert "/export" in on or "/eksport" in on


async def test_cmd_privacy_reports_ai_state(en: I18n) -> None:
    from app.bot.routers import privacy

    message = MagicMock()
    message.answer = AsyncMock()
    await privacy.cmd_privacy(message, AIParser(FakeProvider(), None))
    assert "AI features on this bot are <b>on</b>" in message.answer.await_args.args[0]
    await privacy.cmd_privacy(message, AIParser(None, None))
    assert "<b>off</b>" in message.answer.await_args.args[0]
