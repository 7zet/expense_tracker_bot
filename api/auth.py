"""Telegram imzosini tekshirish va sessiya tokeni."""

import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qsl

import jwt

SESSION_TTL = timedelta(hours=12)
CLOCK_SKEW = timedelta(minutes=5)
AUDIENCE = "videograf-ilova"


class AuthError(Exception):
    """Matni foydalanuvchiga ko'rsatiladi."""


def verify_init_data(raw: str, bot_token: str, now: datetime, max_age: int) -> dict:
    """Imzo to'g'ri va eskirmagan bo'lsa, Telegram foydalanuvchisini qaytaradi.
    https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app"""
    bad = AuthError("Telegram ma'lumoti tasdiqlanmadi. Ilovani botdan qayta oching")
    try:
        pairs = parse_qsl(raw, keep_blank_values=True, strict_parsing=True)
    except ValueError:
        raise bad from None
    data = dict(pairs)
    given = data.pop("hash", "")
    if len(pairs) != len(data) + 1 or not bot_token:  # takrorlangan kalit yoki hash yo'q
        raise bad
    check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected.encode(), given.encode()):
        raise bad
    try:
        issued = datetime.fromtimestamp(int(data["auth_date"]), UTC)
        user = json.loads(data["user"])
        user_id = user["id"]
    except (KeyError, ValueError, TypeError, OverflowError, OSError):
        raise bad from None
    if not isinstance(user_id, int) or user.get("is_bot"):
        raise bad
    if not -CLOCK_SKEW <= now - issued <= timedelta(seconds=max_age):
        raise AuthError("Seans eskirgan. Ilovani yopib, botdan qayta oching")
    return user


def session_key(secret: str, bot_token: str) -> bytes:
    """API_SESSION_SECRET berilmasa, kalit bot tokenidan hosil qilinadi."""
    return hmac.new(b"sessiya", (secret or bot_token).encode(), hashlib.sha256).digest()


def make_session(user_id: int, key: bytes, now: datetime) -> tuple[str, datetime]:
    expires = now + SESSION_TTL
    claims = {"sub": str(user_id), "aud": AUDIENCE, "iat": now, "exp": expires}
    return jwt.encode(claims, key, algorithm="HS256"), expires


def read_session(token: str, key: bytes, now: datetime) -> int:
    try:
        claims = jwt.decode(
            token, key, algorithms=["HS256"], audience=AUDIENCE,
            options={"require": ["sub", "exp", "iat"], "verify_exp": False, "verify_iat": False},
        )
        user_id, expires = int(claims["sub"]), int(claims["exp"])
    except (jwt.PyJWTError, ValueError, TypeError):
        raise AuthError("Avval ilovani botdan oching") from None
    if now.timestamp() >= expires:  # muddat testlarda soxta soat bilan ham tekshiriladi
        raise AuthError("Seans eskirgan. Ilovani yopib, botdan qayta oching")
    return user_id
