"""Pure Phase 4 rules: invite tokens, the SpaceHint suggestion rule, trip dates, descriptions."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest

from app.domain.invites import (
    INVITE_PREFIX,
    START_PARAM_MAX_LENGTH,
    TOKEN_LENGTH,
    generate_token,
    invite_link,
    is_invite_param,
    parse_invite_param,
    start_param,
)
from app.domain.spaces import normalize_description, parse_trip_date, trip_bounds
from app.domain.suggestion import HintCount, hint_rule

TOKEN = "A" * 30 + "_-"


# ----------------------------------------------------------------------------- invites
def test_token_fits_telegram_start_param() -> None:
    tokens = {generate_token() for _ in range(200)}
    assert len(tokens) == 200  # random, no collisions in practice
    for token in tokens:
        assert len(token) == TOKEN_LENGTH
        param = start_param(token)
        assert len(param) <= START_PARAM_MAX_LENGTH
        assert re.fullmatch(r"[A-Za-z0-9_-]+", param)
        assert parse_invite_param(param) == token


def test_invite_link() -> None:
    assert invite_link("expensespacebot", TOKEN) == (
        f"https://t.me/expensespacebot?start=inv_{TOKEN}"
    )


@pytest.mark.parametrize(
    "param",
    [
        None,
        "",
        "inv_",
        "inv_short",
        f"inv_{TOKEN}x",  # one character too long for a token
        f"inv_{TOKEN[:-1]}!",  # character outside the alphabet
        f"inv_{TOKEN[:-1]}=",
        f"xyz_{TOKEN}",
        TOKEN,
        "inv_" + "A" * 70,  # oversized start param
        f"INV_{TOKEN}",
    ],
)
def test_malformed_invite_params_are_rejected(param: str | None) -> None:
    assert parse_invite_param(param) is None


def test_is_invite_param_explains_broken_links() -> None:
    assert is_invite_param(f"{INVITE_PREFIX}broken")
    assert not is_invite_param("ref_abc")
    assert not is_invite_param(None)


# ----------------------------------------------------------------------------- hint rule
@pytest.mark.parametrize(
    ("hints", "expected"),
    [
        ([HintCount(1, 3)], 1),  # exactly 3 hits, 100 %
        ([HintCount(1, 2)], None),  # fewer than 3 hits
        ([HintCount(1, 4), HintCount(2, 1)], 1),  # 80 % exactly
        ([HintCount(1, 3), HintCount(2, 1)], None),  # 75 %
        ([HintCount(1, 7), HintCount(2, 2)], None),  # 77.8 %
        ([HintCount(1, 8), HintCount(2, 2)], 1),  # 80 %
        ([HintCount(1, 2), HintCount(2, 9)], 2),
        ([], None),
    ],
)
def test_hint_rule_thresholds(hints: list[HintCount], expected: int | None) -> None:
    best = hint_rule(hints, [1, 2, 3])
    assert (best.space_id if best else None) == expected


def test_hint_rule_ignores_spaces_that_are_no_longer_candidates() -> None:
    # Space 9 (archived trip / left / viewer-only) is neither suggested nor in the share.
    hints = [HintCount(9, 10), HintCount(1, 3, category_id=5)]
    best = hint_rule(hints, [1, 2])
    assert best is not None
    assert best.space_id == 1
    assert best.category_id == 5
    assert hint_rule([HintCount(9, 10)], [1, 2]) is None


def test_hint_rule_ignores_zero_hits() -> None:
    assert hint_rule([HintCount(1, 0), HintCount(2, 0)], [1, 2]) is None


# ----------------------------------------------------------------------------- trip dates
TODAY = date(2026, 12, 11)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("bugun", TODAY),
        ("today", TODAY),
        ("ertaga", date(2026, 12, 12)),
        ("Tomorrow", date(2026, 12, 12)),
        ("20.12", date(2026, 12, 20)),
        ("05.01", date(2027, 1, 5)),  # half a year back → next year
        ("01.12", date(2026, 12, 1)),  # a few days back stays this year
        ("20.12.2026", date(2026, 12, 20)),
        ("3/1/27", date(2027, 1, 3)),
        ("2027-02-10", date(2027, 2, 10)),
        ("2030-01-01", None),  # too far ahead
        ("2024-01-01", None),  # too far back
        ("31.02", None),
        ("soon", None),
        ("", None),
    ],
)
def test_parse_trip_date(text: str, expected: date | None) -> None:
    assert parse_trip_date(text, TODAY) == expected


def test_trip_bounds_are_local_midnights() -> None:
    tz = ZoneInfo("Asia/Tashkent")  # UTC+5
    starts_at, ends_at = trip_bounds(date(2026, 12, 20), date(2026, 12, 25), tz)
    assert starts_at == datetime(2026, 12, 19, 19, 0, tzinfo=UTC)
    assert ends_at == datetime(2026, 12, 25, 19, 0, tzinfo=UTC)  # midnight after the last day


def test_trip_bounds_validation() -> None:
    tz = ZoneInfo("Asia/Tashkent")
    with pytest.raises(ValueError, match="before"):
        trip_bounds(date(2026, 12, 20), date(2026, 12, 19), tz)
    with pytest.raises(ValueError, match="long"):
        trip_bounds(date(2026, 1, 1), date(2027, 6, 1), tz)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("  Family   budget ", "Family budget"),
        ("-", None),
        ("—", None),
        ("   ", None),
        (None, None),
        ("x" * 400, "x" * 300),
    ],
)
def test_normalize_description(text: str | None, expected: str | None) -> None:
    assert normalize_description(text) == expected
