"""Synthetic bank parsers and helpers for tests.

The message formats here are **made up** and deliberately unlike any real bank, card system or
notification bot ("TESTBANK ..."). Real parsers are written only from real anonymized samples
(tests/fixtures/bank_messages/, see its README).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Final

from app.bank_parsers import (
    BankParserRegistry,
    BankTransaction,
    ForwardOrigin,
    sanitize_bank_text,
)
from app.domain.enums import TransactionKind

FIXTURES_DIR: Final = Path(__file__).resolve().parent / "fixtures" / "bank_messages"

# "TESTBANK DEBIT 45000.00 UZS AT DUMMY SHOP CARD ****1234"
_FAKE: Final = re.compile(
    r"^TESTBANK (?P<dir>DEBIT|CREDIT) (?P<amount>\d+(?:\.\d+)?) (?P<ccy>[A-Z]{3})"
    r"(?: AT (?P<merchant>.+?))?(?: CARD \*{4}(?P<last4>\d{4}))?$"
)


class TestBankParser:
    """Understands one line per operation in the fake TESTBANK format."""

    __test__ = False  # not a pytest test class
    name = "testbank"

    def can_parse(self, text: str, origin: ForwardOrigin | None) -> bool:
        return text.startswith("TESTBANK ")

    def parse(self, text: str, origin: ForwardOrigin | None) -> list[BankTransaction]:
        result = []
        for line in text.splitlines():
            if line.startswith("TESTBANK CODE"):
                continue  # a fake "OTP" message: definitely no transaction
            match = _FAKE.match(line.strip())
            if match is None:
                raise ValueError("unknown TESTBANK line")
            result.append(
                BankTransaction(
                    kind=TransactionKind.EXPENSE
                    if match["dir"] == "DEBIT"
                    else TransactionKind.INCOME,
                    amount=Decimal(match["amount"]),
                    currency=match["ccy"],
                    merchant=match["merchant"],
                    card_last4=match["last4"],
                )
            )
        return result


class BrokenParser:
    """Claims every message and then crashes (the registry must survive it)."""

    name = "broken"

    def can_parse(self, text: str, origin: ForwardOrigin | None) -> bool:
        return True

    def parse(self, text: str, origin: ForwardOrigin | None) -> list[BankTransaction]:
        raise RuntimeError("format changed")


def test_registry() -> BankParserRegistry:
    return BankParserRegistry([TestBankParser()])


test_registry.__test__ = False  # type: ignore[attr-defined]


# --------------------------------------------------------------------------- fixture harness
@dataclass(frozen=True, slots=True)
class BankFixture:
    """One sample: `<source>/<name>.txt` + the expected result `<source>/<name>.json`."""

    source: str
    name: str
    text: str
    expected: dict[str, Any]

    @property
    def id(self) -> str:
        return f"{self.source}/{self.name}"

    @property
    def origin(self) -> ForwardOrigin | None:
        raw = self.expected.get("origin")
        return ForwardOrigin.model_validate(raw) if raw else None


def load_fixtures(root: Path = FIXTURES_DIR) -> list[BankFixture]:
    fixtures = []
    for path in sorted(root.glob("*/*.txt")):
        expected_path = path.with_suffix(".json")
        if not expected_path.is_file():
            raise FileNotFoundError(f"{path} has no expected result {expected_path.name}")
        fixtures.append(
            BankFixture(
                source=path.parent.name,
                name=path.stem,
                text=path.read_text(encoding="utf-8"),
                expected=json.loads(expected_path.read_text(encoding="utf-8")),
            )
        )
    return fixtures


def _dump(item: BankTransaction) -> dict[str, Any]:
    data = item.model_dump(mode="json", exclude_none=True)
    data["amount"] = str(item.amount.normalize())
    return data


def _expected(item: dict[str, Any]) -> dict[str, Any]:
    data = BankTransaction.model_validate(item)
    return _dump(data)


_LONG_DIGITS: Final = re.compile(r"\d{12,}")
_BALANCE_WORDS: Final = re.compile(r"(?i)balan[cs]|баланс|остат|qoldiq")


def check_fixture(fixture: BankFixture, registry: BankParserRegistry) -> None:
    """The sanitized sample is clean, the expected parser matches, results are equal."""
    sanitized = sanitize_bank_text(fixture.text)
    assert not _LONG_DIGITS.search(sanitized), "a card-like number survived sanitizing"
    assert not _BALANCE_WORDS.search(sanitized), "a balance survived sanitizing"
    match = registry.dispatch(sanitized, fixture.origin)
    expected_parser = fixture.expected.get("parser")
    if expected_parser is None:
        assert match is None, f"{match and match.parser} matched; expected the LLM fallback"
        return
    assert match is not None, f"no parser matched; expected {expected_parser!r}"
    assert match.parser == expected_parser
    assert [_dump(t) for t in match.transactions] == [
        _expected(t) for t in fixture.expected.get("transactions", [])
    ]
