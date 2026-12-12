"""Rate limits and hostile input against real Redis / Postgres."""

from __future__ import annotations

import base64
from collections.abc import AsyncIterator
from typing import Any

import pytest
from aiogram.utils.i18n import I18n
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.fake import FakeProvider
from app.ai.parser import AIParser
from app.ai.schemas import LLMTransaction
from app.api.deps import get_api_settings, get_session
from app.api.main import create_app
from app.bot.middlewares import ThrottleMiddleware
from app.config import Settings
from app.models import RawInput
from app.services import TextInputService
from tests.integration.factories import make_onboarded_user
from tests.integration.test_api import TOKEN, auth, save
from tests.unit.test_security import _update

pytestmark = pytest.mark.integration

LIMIT = 3


@pytest.fixture
async def api(db_session: AsyncSession, redis: Redis) -> AsyncIterator[AsyncClient]:
    app = create_app(docs=False)
    app.state.redis = redis

    async def session_override() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[get_api_settings] = lambda: Settings(
        _env_file=None, bot_token=TOKEN, api_rate_limit_per_minute=LIMIT
    )
    # Answer like a real server instead of raising into the test.
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as http:
        yield http


def assert_error(response: Any, status: int, code: str) -> None:
    assert response.status_code == status, response.text
    assert set(response.json()) == {"code", "message"}
    assert response.json()["code"] == code


# --------------------------------------------------------------------------- API limit
async def test_api_limit_is_per_user(api: AsyncClient, db_session: AsyncSession) -> None:
    ali, vali = await make_onboarded_user(db_session), await make_onboarded_user(db_session)
    for _ in range(LIMIT):
        assert (await api.get("/api/me", headers=auth(ali))).status_code == 200
    blocked = await api.get("/api/me", headers=auth(ali))
    assert_error(blocked, 429, "rate_limited")
    assert blocked.headers["Retry-After"] == "60"
    assert (await api.get("/api/me", headers=auth(vali))).status_code == 200


async def test_forged_init_data_uses_up_nobodys_limit(
    api: AsyncClient, db_session: AsyncSession, redis: Redis
) -> None:
    user = await make_onboarded_user(db_session)
    forged = auth(user, token="654321:someone-else")
    for _ in range(LIMIT + 1):
        assert_error(await api.get("/api/me", headers=forged), 401, "init_data_invalid")
    assert await redis.keys("*") == []


# --------------------------------------------------------------------------- hostile input
async def test_non_ascii_hash_is_a_401(api: AsyncClient) -> None:
    headers = {"Authorization": "tma user=%7B%7D&auth_date=1&hash=%D1%84"}
    assert_error(await api.get("/api/me", headers=headers), 401, "init_data_invalid")


BIG = 2**63


def _cursor(raw: str) -> str:
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


@pytest.mark.parametrize(
    "path",
    [
        f"/api/spaces/{BIG}",
        "/api/spaces/abc",
        f"/api/transactions?category_id={BIG}",
        f"/api/transactions?member_id={BIG}",
        "/api/transactions?date_from=0001-01-01",
        "/api/transactions?date_to=9999-12-31",
        "/api/transactions?cursor=" + _cursor(f"2026-12-12T00:00:00+00:00|{BIG}"),
        "/api/transactions?cursor=" + _cursor("0001-01-01T00:00:00+14:00|5"),
    ],
)
async def test_out_of_range_input_is_a_422(
    api: AsyncClient, db_session: AsyncSession, path: str
) -> None:
    user = await make_onboarded_user(db_session)
    assert_error(await api.get(path, headers=auth(user)), 422, "invalid_input")


async def test_summary_of_year_one_is_a_422(api: AsyncClient, db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    path = f"/api/spaces/{user.active_space_id}/summary?date_from=0001-01-01&date_to=0001-01-02"
    assert_error(await api.get(path, headers=auth(user)), 422, "invalid_input")


async def test_patch_rejects_big_ids_and_cleans_notes(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    user = await make_onboarded_user(db_session)
    tx = await save(db_session, user)
    url, headers = f"/api/transactions/{tx}", auth(user)
    assert_error(
        await api.patch(url, headers=headers, json={"space_id": BIG}), 422, "invalid_input"
    )
    ok = await api.patch(url, headers=headers, json={"note": "a\x00b 8600123456781234"})
    assert ok.status_code == 200
    assert ok.json()["note"] == "ab ****1234"


async def test_validation_errors_do_not_echo_the_input(
    api: AsyncClient, db_session: AsyncSession
) -> None:
    user = await make_onboarded_user(db_session)
    response = await api.patch(
        "/api/transactions/1", headers=auth(user), json={"secret_field": "secret value"}
    )
    assert_error(response, 422, "invalid_input")
    assert "secret value" not in response.text


async def test_unknown_paths_and_docs_use_the_error_body(api: AsyncClient) -> None:
    for path in ("/api/nope", "/api/docs", "/api/openapi.json"):
        assert_error(await api.get(path), 404, "not_found")


# --------------------------------------------------------------------------- bot throttle
async def test_bot_throttle_drops_the_rest_and_says_so_once(redis: Redis, i18n: I18n) -> None:
    middleware = ThrottleMiddleware(redis, LIMIT, i18n)
    handled = 0

    async def handler(_event: Any, _data: dict[str, Any]) -> None:
        nonlocal handled
        handled += 1

    update, data = _update()
    for _ in range(LIMIT + 4):
        await middleware(handler, update, data)
    assert handled == LIMIT
    data["bot"].send_message.assert_awaited_once()
    assert "wait a minute" in data["bot"].send_message.await_args.args[1]


# --------------------------------------------------------------------------- stored text
async def test_typed_card_number_is_neither_stored_nor_sent(db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    provider = FakeProvider(
        [LLMTransaction(kind="expense", amount="50000", currency="UZS", merchant="\x00Ali")]
    )
    text = "8600 1234 5678 1234 kartaga 50 ming o'tkazdim, balans: 900 000"
    result = await TextInputService(db_session, AIParser(provider, None)).handle(user, text)
    assert result.drafts[0].payload.merchant == "Ali"  # NUL would be a database error
    stored = (
        await db_session.scalars(select(RawInput.text).where(RawInput.user_id == user.id))
    ).one()
    assert stored is not None
    for seen in (stored, provider.requests[0].text):
        assert "5678" not in seen
        assert "900 000" not in seen
        assert "50 ming" in seen
