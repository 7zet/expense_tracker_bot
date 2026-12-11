"""Telegram Mini App initData validation (pure, no app)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

import pytest

from app.api.init_data import (
    InitDataError,
    InitDataErrorCode,
    data_check_string,
    sign,
    validate_init_data,
)
from app.domain.webapp import is_public_https_url

TOKEN = "123456:TEST-token"
NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
MAX_AGE = timedelta(hours=1)


def make_init_data(
    *,
    token: str = TOKEN,
    auth_date: datetime = NOW,
    user: dict[str, object] | None = None,
    extra: dict[str, str] | None = None,
) -> str:
    fields = {
        "query_id": "AAHdF6IQAAAAAN0XohDhrOrc",
        "user": json.dumps(user or {"id": 42, "first_name": "Ali", "language_code": "uz"}),
        "auth_date": str(int(auth_date.timestamp())),
        **(extra or {}),
    }
    fields["hash"] = sign(fields, token)
    return urlencode(fields)


def validate(raw: str | None, *, now: datetime = NOW) -> object:
    return validate_init_data(raw, bot_token=TOKEN, max_age=MAX_AGE, now=now)


def code_of(raw: str | None, *, now: datetime = NOW) -> InitDataErrorCode:
    with pytest.raises(InitDataError) as info:
        validate(raw, now=now)
    return info.value.code


def test_data_check_string_is_sorted_and_skips_hash() -> None:
    assert data_check_string({"b": "2", "hash": "x", "a": "1"}) == "a=1\nb=2"


def test_valid_init_data() -> None:
    data = validate_init_data(make_init_data(), bot_token=TOKEN, max_age=MAX_AGE, now=NOW)
    assert data.user.id == 42
    assert data.user.first_name == "Ali"
    assert data.user.language_code == "uz"
    assert data.auth_date == NOW


def test_signature_field_is_part_of_the_check_string() -> None:
    # Newer clients add `signature` (Ed25519); the bot-token hash covers it too.
    raw = make_init_data(extra={"signature": "abc"})
    assert validate(raw)


@pytest.mark.parametrize("raw", [None, ""])
def test_missing(raw: str | None) -> None:
    assert code_of(raw) is InitDataErrorCode.MISSING


def test_tampered_user_is_rejected() -> None:
    raw = make_init_data().replace("%22id%22%3A+42", "%22id%22%3A+43")
    assert "43" in raw
    assert code_of(raw) is InitDataErrorCode.INVALID


def test_wrong_bot_token() -> None:
    assert code_of(make_init_data(token="999:other")) is InitDataErrorCode.INVALID


def test_no_hash() -> None:
    raw = make_init_data()
    without = "&".join(p for p in raw.split("&") if not p.startswith("hash="))
    assert code_of(without) is InitDataErrorCode.INVALID


def test_expired() -> None:
    raw = make_init_data(auth_date=NOW - MAX_AGE - timedelta(seconds=1))
    assert code_of(raw) is InitDataErrorCode.EXPIRED


def test_just_within_max_age() -> None:
    assert validate(make_init_data(auth_date=NOW - MAX_AGE))


def test_auth_date_in_the_future() -> None:
    raw = make_init_data(auth_date=NOW + timedelta(hours=1))
    assert code_of(raw) is InitDataErrorCode.INVALID


@pytest.mark.parametrize(
    "user",
    [{"first_name": "no id"}, {"id": "42"}, {"id": -1}, {"id": True}],
)
def test_malformed_user(user: dict[str, object]) -> None:
    assert code_of(make_init_data(user=user)) is InitDataErrorCode.INVALID


def test_garbage_and_duplicates() -> None:
    assert code_of("%%%") is InitDataErrorCode.INVALID
    raw = make_init_data()
    assert code_of(raw + "&auth_date=1") is InitDataErrorCode.INVALID
    assert code_of("a" * 9000) is InitDataErrorCode.INVALID


def test_server_without_token() -> None:
    with pytest.raises(InitDataError):
        validate_init_data(make_init_data(), bot_token="", max_age=MAX_AGE, now=NOW)


@pytest.mark.parametrize(
    ("url", "public"),
    [
        ("https://expense.example.com", True),
        ("https://abc-def.trycloudflare.com/", True),
        ("https://expense.example.com/app?x=1", True),
        ("http://expense.example.com", False),
        ("https://localhost", False),
        ("https://localhost:8543", False),
        ("https://my.localhost", False),
        ("https://printer.local", False),
        ("https://127.0.0.1", False),
        ("https://192.168.1.10", False),
        ("https://[::1]", False),
        ("https://8.8.8.8", True),
        ("https://caddy", False),
        ("", False),
        ("not a url", False),
    ],
)
def test_public_https_url(url: str, public: bool) -> None:
    assert is_public_https_url(url) is public


def test_dev_init_data_script_signs_valid_data() -> None:
    import importlib.util
    from pathlib import Path

    script = Path(__file__).resolve().parents[2] / "scripts" / "dev_init_data.py"
    spec = importlib.util.spec_from_file_location("dev_init_data", script)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    raw = module.build_init_data(777, TOKEN, now=NOW)
    data = validate_init_data(raw, bot_token=TOKEN, max_age=MAX_AGE, now=NOW)
    assert data.user.id == 777
