"""Forwarded notifications: sanitizer, origin extraction, registry, LLM fallback pieces, texts.

All message texts here are synthetic and generic (see tests/bank_helpers.py) — no real bank
format is imitated.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from zoneinfo import ZoneInfo

import pytest
from aiogram.types import (
    Chat,
    MessageOriginChannel,
    MessageOriginChat,
    MessageOriginHiddenUser,
    MessageOriginUser,
)
from aiogram.types import User as TgUser
from aiogram.utils.i18n import I18n

from app.ai.context import render_parse_bank_prompt
from app.ai.fake import FailingProvider, FakeProvider
from app.ai.gemini import GeminiProvider
from app.ai.parser import AIParser, ParseStatus
from app.ai.provider import LLMProvider
from app.ai.schemas import LLMBankParseResult, ParsedTransaction
from app.bank_parsers import (
    BankParser,
    BankParserRegistry,
    BankTransaction,
    ForwardOrigin,
    OriginType,
    default_registry,
    notification_hash,
    origin_from_message,
    sanitize_bank_text,
)
from app.bank_parsers.sanitize import mask_card_numbers, normalize_for_hash, strip_balances
from app.bot.callbacks import BatchAction, ForwardBatchCallback
from app.bot.keyboards.drafts import batch_keyboard
from app.bot.routers.input_forward import (
    ai_off_text,
    duplicate_text,
    forward_status_message,
    howto_forward_text,
)
from app.bot.routers.privacy import privacy_text
from app.domain.enums import TransactionKind
from app.services.bank_input import ForwardStatus, bank_to_parsed, with_origin_date
from app.services.forward_batches import new_batch_id
from tests.bank_helpers import BrokenParser, TestBankParser
from tests.unit.test_ai import make_request, tx

TZ = ZoneInfo("Asia/Tashkent")
NOW = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)


# --------------------------------------------------------------------------- sanitizer: cards
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("card 1111 2222 3333 4444 ok", "card ****4444 ok"),
        ("card 1111-2222-3333-4444", "card ****4444"),
        ("card 1111222233334444, ok", "card ****4444, ok"),
        ("card 1111 222222 33333", "card ****3333"),
        ("card 1111 2222 3333 4444 555", "card ****4555"),
        ("card 111122******4444", "card ****4444"),
        ("card 1111 22** **** 4444", "card ****4444"),
        ("card 1111 **** **** 4444", "card ****4444"),
        ("card 1111 22XX XXXX 4444", "card ****4444"),
        ("card *4444", "card ****4444"),
        ("card ••4444", "card ****4444"),
        ("card ****4444", "card ****4444"),
        ("ref REF123456789012", "ref REF****9012"),
        ("phone 998001112233", "phone ****2233"),
    ],
)
def test_card_numbers_are_masked_to_last_four(text: str, expected: str) -> None:
    assert mask_card_numbers(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "amount 1 500 000 UZS",
        "amount 1 500 000.00 UZS",
        "amount 45000 date 11.12.2026 13:20",
        "year 2026 code 1234 room 12",
        "fee 2 000 000 000 UZS",  # groups of three are amounts, not cards
        "Box 1234",
        "card ** 45000",  # no 4-digit tail after the mask
    ],
)
def test_amounts_dates_and_short_numbers_survive(text: str) -> None:
    assert mask_card_numbers(text) == text


# --------------------------------------------------------------------------- sanitizer: balances
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Paid 45000 UZS\nBalance: 1 200 000.00 UZS", "Paid 45000 UZS"),
        ("Paid 45000 UZS. Balance: 1 200 000.00 UZS. Shop: TEST", "Paid 45000 UZS. Shop: TEST"),
        ("Paid 45000 UZS, balance 1 000 000 UZS", "Paid 45000 UZS"),
        ("Paid 45000; Остаток: 100 000 сум; Shop TEST", "Paid 45000; Shop TEST"),
        ("To'lov 45000\nQoldiq: 900 000 so'm", "To'lov 45000"),
        ("To'lov 45000\nBALANS: 900 000", "To'lov 45000"),
        ("To'lov 45000\nBalansingiz: 900 000", "To'lov 45000"),
        ("Оплата 45000\nБаланс: 900 000", "Оплата 45000"),
        ("Оплата 45000\nДоступно: 900 000", "Оплата 45000"),
        ("Paid 45000\nAvailable: 900 000", "Paid 45000"),
        ("Line one\n\nBalance: 5\n\nLine two", "Line one\n\nLine two"),
        ("Balance: 5", ""),
    ],
)
def test_balances_are_removed(text: str, expected: str) -> None:
    assert strip_balances(text) == expected


def test_sanitize_combines_both_and_normalizes_line_breaks() -> None:
    raw = "TESTBANK DEBIT 45000.00 UZS\r\nCard 1111 2222 3333 4444\r\nBalance: 1 000 UZS"
    assert sanitize_bank_text(raw) == "TESTBANK DEBIT 45000.00 UZS\nCard ****4444"


def test_hash_is_per_user_and_ignores_case_and_spacing() -> None:
    a = notification_hash(1, "Paid  45000 UZS\nShop TEST")
    assert a == notification_hash(1, "paid 45000 uzs shop test")
    assert a != notification_hash(2, "Paid 45000 UZS\nShop TEST")
    assert a != notification_hash(1, "Paid 45001 UZS\nShop TEST")
    assert len(a) == 64
    assert normalize_for_hash(" A\n b ") == "a b"


# --------------------------------------------------------------------------- origin
def test_origin_from_bot_user() -> None:
    sent = datetime(2026, 12, 11, 8, 20, tzinfo=UTC)
    origin = origin_from_message(
        MessageOriginUser(
            date=sent,
            sender_user=TgUser(
                id=7, is_bot=True, first_name="Test", last_name="Bot", username="TestBank_bot"
            ),
        )
    )
    assert origin == ForwardOrigin(
        type=OriginType.USER, id=7, name="Test Bot", username="TestBank_bot", is_bot=True, date=sent
    )
    assert origin.handle == "testbank_bot"


def test_origin_from_hidden_user_chat_and_channel() -> None:
    naive = datetime(2026, 12, 11, 8, 20)  # noqa: DTZ001 - Bot API dates may arrive naive
    hidden = origin_from_message(MessageOriginHiddenUser(date=naive, sender_user_name="Someone"))
    assert hidden is not None
    assert hidden.type is OriginType.HIDDEN_USER
    assert hidden.name == "Someone"
    assert hidden.id is None
    assert hidden.handle is None
    assert hidden.date == naive.replace(tzinfo=UTC)

    chat = Chat(id=-100, type="supergroup", title="Group", username="grp")
    assert origin_from_message(MessageOriginChat(date=naive, sender_chat=chat)) == ForwardOrigin(
        type=OriginType.CHAT, id=-100, name="Group", username="grp", date=naive.replace(tzinfo=UTC)
    )
    channel = Chat(id=-200, type="channel", title="News")
    origin = origin_from_message(MessageOriginChannel(date=naive, chat=channel, message_id=5))
    assert origin is not None
    assert (origin.type, origin.id, origin.name, origin.username) == (
        OriginType.CHANNEL,
        -200,
        "News",
        None,
    )


def test_origin_none_for_plain_messages() -> None:
    assert origin_from_message(None) is None
    assert origin_from_message(SimpleNamespace(type="weird")) is None


# --------------------------------------------------------------------------- registry
class _Never:
    name = "never"

    def can_parse(self, text: str, origin: ForwardOrigin | None) -> bool:
        return False

    def parse(self, text: str, origin: ForwardOrigin | None) -> list[BankTransaction]:
        raise AssertionError("must not be called")


class _ByOrigin:
    """Matches by the forward origin only (how a real parser may detect its bot)."""

    name = "by_origin"

    def can_parse(self, text: str, origin: ForwardOrigin | None) -> bool:
        return origin is not None and origin.handle == "testbank_bot"

    def parse(self, text: str, origin: ForwardOrigin | None) -> list[BankTransaction]:
        return []


def test_protocol_is_satisfied_by_test_parsers() -> None:
    assert isinstance(TestBankParser(), BankParser)
    assert isinstance(BrokenParser(), BankParser)


def test_default_registry_ships_no_parsers_until_real_samples_exist() -> None:
    assert len(default_registry()) == 0
    assert default_registry().dispatch("anything", None) is None


def test_first_matching_parser_wins() -> None:
    registry = BankParserRegistry([_Never(), TestBankParser(), _ByOrigin()])
    match = registry.dispatch("TESTBANK DEBIT 45000 UZS AT DUMMY SHOP CARD ****1234", None)
    assert match is not None
    assert match.parser == "testbank"
    assert match.transactions == [
        BankTransaction(
            kind=TransactionKind.EXPENSE,
            amount=Decimal(45000),
            currency="UZS",
            merchant="DUMMY SHOP",
            card_last4="1234",
        )
    ]


def test_origin_based_match_and_empty_result_is_definitive() -> None:
    registry = BankParserRegistry([_ByOrigin()])
    origin = ForwardOrigin(type=OriginType.USER, username="TestBank_Bot", is_bot=True)
    match = registry.dispatch("whatever", origin)
    assert match is not None
    assert match.parser == "by_origin"
    assert match.transactions == []
    assert registry.dispatch("whatever", None) is None


def test_crashing_parser_is_skipped() -> None:
    registry = BankParserRegistry([BrokenParser(), TestBankParser()])
    match = registry.dispatch("TESTBANK CREDIT 10 USD", None)
    assert match is not None
    assert match.parser == "testbank"
    assert BankParserRegistry([BrokenParser()]).dispatch("TESTBANK CREDIT 10 USD", None) is None


def test_parse_error_after_can_parse_falls_through() -> None:
    registry = BankParserRegistry([TestBankParser()])
    assert registry.dispatch("TESTBANK garbage", None) is None


def test_duplicate_parser_names_are_rejected() -> None:
    registry = BankParserRegistry([TestBankParser()])
    with pytest.raises(ValueError, match="already registered"):
        registry.register(TestBankParser())
    assert [p.name for p in registry.parsers] == ["testbank"]


# --------------------------------------------------------------------------- parser result checks
def bank_tx(**overrides: object) -> BankTransaction:
    data: dict[str, object] = {"kind": "expense", "amount": "45000", "currency": "UZS"}
    data.update(overrides)
    return BankTransaction.model_validate(data)


def test_bank_transaction_rejects_bad_values() -> None:
    with pytest.raises(ValueError, match="greater than 0"):
        bank_tx(amount="0")
    with pytest.raises(ValueError, match="pattern"):
        bank_tx(card_last4="12345")


def test_bank_to_parsed_validates_like_llm_output() -> None:
    parsed = bank_to_parsed(bank_tx(merchant="  DUMMY   SHOP "), tz=TZ, now=NOW)
    assert parsed is not None
    assert parsed.amount == Decimal("45000.00")
    assert parsed.merchant == "DUMMY SHOP"
    assert parsed.confidence.category == 0
    assert parsed.confidence.space == 0
    assert bank_to_parsed(bank_tx(currency="XXX"), tz=TZ, now=NOW) is None
    assert bank_to_parsed(bank_tx(amount="0.001"), tz=TZ, now=NOW) is None
    assert bank_to_parsed(bank_tx(currency="usd", amount="3.5"), tz=TZ, now=NOW) is not None


def test_bank_to_parsed_dates() -> None:
    naive = datetime(2026, 12, 11, 13, 20)  # noqa: DTZ001 - a parser may return local time
    parsed = bank_to_parsed(bank_tx(occurred_at=naive), tz=TZ, now=NOW)
    assert parsed is not None
    assert parsed.occurred_at == naive.replace(tzinfo=TZ)
    future = NOW + timedelta(hours=2)
    parsed = bank_to_parsed(bank_tx(occurred_at=future), tz=TZ, now=NOW)
    assert parsed is not None
    assert parsed.occurred_at is None


def test_origin_date_fills_a_missing_date_only() -> None:
    sent = NOW - timedelta(days=2)
    origin = ForwardOrigin(type=OriginType.USER, date=sent)
    base = ParsedTransaction(kind=TransactionKind.EXPENSE, amount=Decimal(1), currency="UZS")
    assert with_origin_date(base, origin, NOW).occurred_at == sent
    dated = base.model_copy(update={"occurred_at": NOW - timedelta(days=5)})
    assert with_origin_date(dated, origin, NOW).occurred_at == NOW - timedelta(days=5)
    assert with_origin_date(base, None, NOW).occurred_at is None
    future = ForwardOrigin(type=OriginType.USER, date=NOW + timedelta(days=1))
    assert with_origin_date(base, future, NOW).occurred_at is None


# --------------------------------------------------------------------------- LLM fallback
def test_bank_prompt_is_generic_and_rendered() -> None:
    prompt = render_parse_bank_prompt(make_request("TESTBANK whatever"))
    assert "is_transaction" in prompt
    assert "OTP" in prompt
    assert "balance" in prompt.lower()
    assert "$default_currency" not in prompt
    assert "UZS" in prompt
    assert "Shaxsiy" in prompt  # context JSON


async def test_ai_parser_bank_message_ok_and_not_a_transaction() -> None:
    provider = FakeProvider(
        bank_result=LLMBankParseResult(is_transaction=True, transactions=[tx(merchant="SHOP")])
    )
    outcome = await AIParser(provider, None).parse_bank_message(make_request("x"), user_id=1)
    assert outcome.status is ParseStatus.OK
    assert outcome.used_llm
    assert outcome.transactions[0].merchant == "SHOP"

    otp = FakeProvider(
        bank_result=LLMBankParseResult(is_transaction=False, transactions=[tx()])  # ignored
    )
    outcome = await AIParser(otp, None).parse_bank_message(make_request("x"), user_id=1)
    assert outcome.status is ParseStatus.NOT_UNDERSTOOD

    bad = FakeProvider(
        bank_result=LLMBankParseResult(is_transaction=True, transactions=[tx(currency="ZZZ")])
    )
    outcome = await AIParser(bad, None).parse_bank_message(make_request("x"), user_id=1)
    assert outcome.status is ParseStatus.NOT_UNDERSTOOD


async def test_ai_parser_bank_message_no_provider_error_and_limit() -> None:
    assert (
        await AIParser(None, None).parse_bank_message(make_request("x"), user_id=1)
    ).status is ParseStatus.AI_UNAVAILABLE
    assert (
        await AIParser(FailingProvider(), None).parse_bank_message(make_request("x"), user_id=1)
    ).status is ParseStatus.AI_ERROR

    limiter = MagicMock()
    limiter.hit = AsyncMock(return_value=False)
    provider = FakeProvider()
    outcome = await AIParser(provider, limiter).parse_bank_message(make_request("x"), user_id=9)
    assert outcome.status is ParseStatus.RATE_LIMITED
    assert provider.calls == 0
    limiter.hit.assert_awaited_once_with(9)


async def test_fake_provider_bank_responder() -> None:
    provider = FakeProvider(bank_result=lambda r: LLMBankParseResult(is_transaction=False))
    assert isinstance(provider, LLMProvider)
    assert (await provider.parse_bank_message(make_request("x"))).is_transaction is False
    assert (await FakeProvider().parse_bank_message(make_request("x"))).transactions == []


async def test_gemini_parse_bank_message_uses_schema_and_prompt() -> None:
    client = MagicMock()
    body = {
        "is_transaction": True,
        "transactions": [{"kind": "income", "amount": "10", "currency": "USD"}],
    }
    client.aio.models.generate_content = AsyncMock(
        return_value=SimpleNamespace(text=json.dumps(body))
    )
    gemini = GeminiProvider(api_key="", model="gemini-test", client=client)
    result = await gemini.parse_bank_message(make_request("TESTBANK CREDIT 10 USD"))
    assert result.is_transaction
    assert result.transactions[0].kind == "income"
    kwargs = client.aio.models.generate_content.await_args.kwargs
    assert kwargs["contents"] == "Forwarded notification:\nTESTBANK CREDIT 10 USD"
    assert kwargs["config"].response_json_schema == LLMBankParseResult.model_json_schema()
    assert "is_transaction" in str(kwargs["config"].system_instruction)


# --------------------------------------------------------------------------- texts and keyboards
def test_forward_texts_in_both_locales(locale: str) -> None:
    for status in ForwardStatus:
        if status is not ForwardStatus.OK:
            assert forward_status_message(status)
    assert duplicate_text(ForwardStatus.DUPLICATE_SAVED) != duplicate_text(
        ForwardStatus.DUPLICATE_PENDING
    )
    assert "<i>taksi 25k</i>" in ai_off_text()
    howto = howto_forward_text()
    assert "4" in howto
    assert "/privacy" in howto
    privacy = privacy_text(True)
    if locale == "uz":
        assert "Karta xabarnomalarini qanday uzatish" in howto
        assert "oxirgi 4 ta raqam" in privacy
    else:
        assert "How to forward card notifications" in howto
        assert "only the last 4 digits are kept" in privacy


async def test_cmd_howto_forward(en: I18n) -> None:
    from app.bot.routers import input_forward

    message = MagicMock()
    message.answer = AsyncMock()
    await input_forward.cmd_howto_forward(message)
    assert "Forward" in message.answer.await_args.args[0]


def test_batch_keyboard_and_callback_fit_telegram_limits(en: I18n) -> None:
    batch_id = new_batch_id()
    assert len(batch_id) == 12
    markup = batch_keyboard(batch_id)
    buttons = [b for row in markup.inline_keyboard for b in row]
    assert [b.text for b in buttons] == ["✅ Save all", "👀 Review one by one"]
    for button in buttons:
        assert button.callback_data is not None
        assert len(button.callback_data.encode()) <= 64
        parsed = ForwardBatchCallback.unpack(button.callback_data)
        assert parsed.batch_id == batch_id
    assert {ForwardBatchCallback.unpack(b.callback_data or "").action for b in buttons} == set(
        BatchAction
    )


def test_request_today_is_used_for_prompt() -> None:
    assert date(2026, 12, 10).isoformat() in render_parse_bank_prompt(make_request("x"))
