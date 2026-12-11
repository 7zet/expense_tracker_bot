"""Fixture-driven tests for bank / card notification parsers.

Every `tests/fixtures/bank_messages/<source>/<name>.txt` (a real, anonymized notification) with
its expected `<name>.json` becomes one test case — adding a sample adds a test. The format is
described in tests/fixtures/bank_messages/README.md.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.bank_parsers import BankParserRegistry, default_registry
from tests.bank_helpers import (
    BankFixture,
    TestBankParser,
    check_fixture,
    load_fixtures,
)

FIXTURES = load_fixtures()
NO_SAMPLES = (
    "no bank notification samples yet: add real anonymized ones to "
    "tests/fixtures/bank_messages/<source>/ (see the README there)"
)


@pytest.mark.parametrize(
    "fixture",
    [pytest.param(f, id=f.id) for f in FIXTURES]
    or [pytest.param(None, marks=pytest.mark.skip(reason=NO_SAMPLES), id="no-samples")],
)
def test_bank_fixture(fixture: BankFixture) -> None:
    check_fixture(fixture, default_registry())


# --------------------------------------------------------------- the harness itself (synthetic)
def _write(root: Path, source: str, name: str, text: str, expected: dict[str, object]) -> None:
    folder = root / source
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.txt").write_text(text, encoding="utf-8")
    (folder / f"{name}.json").write_text(json.dumps(expected), encoding="utf-8")


def test_harness_loads_and_checks_synthetic_samples(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "testbank",
        "debit",
        "TESTBANK DEBIT 45000.00 UZS AT DUMMY SHOP CARD 9999 8888 7777 1234\n"
        "Balance: 1000000.00 UZS",
        {
            "parser": "testbank",
            "origin": {"type": "user", "username": "testbank_bot", "is_bot": True},
            "transactions": [
                {
                    "kind": "expense",
                    "amount": "45000",
                    "currency": "UZS",
                    "merchant": "DUMMY SHOP",
                    "card_last4": "1234",
                }
            ],
        },
    )
    _write(tmp_path, "testbank", "code", "TESTBANK CODE 000000", {"parser": "testbank"})
    _write(tmp_path, "unknown", "fallback", "Some unknown text 5 UZS", {"parser": None})
    fixtures = load_fixtures(tmp_path)
    assert [f.id for f in fixtures] == ["testbank/code", "testbank/debit", "unknown/fallback"]
    assert fixtures[1].origin is not None
    assert fixtures[1].origin.is_bot

    registry = BankParserRegistry([TestBankParser()])
    for fixture in fixtures:
        check_fixture(fixture, registry)


def test_harness_fails_on_a_wrong_expectation(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "testbank",
        "wrong",
        "TESTBANK CREDIT 10 USD",
        {
            "parser": "testbank",
            "transactions": [{"kind": "expense", "amount": "10", "currency": "USD"}],
        },
    )
    _write(tmp_path, "testbank", "nomatch", "TESTBANK DEBIT 1 UZS", {"parser": None})
    registry = BankParserRegistry([TestBankParser()])
    for fixture in load_fixtures(tmp_path):
        with pytest.raises(AssertionError):
            check_fixture(fixture, registry)


def test_harness_requires_an_expected_json(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "lonely.txt").write_text("x", encoding="utf-8")
    with pytest.raises(FileNotFoundError):
        load_fixtures(tmp_path)
