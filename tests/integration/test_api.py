"""Mini App API against the real DB: initData auth, permissions, filters, pagination, summary."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from urllib.parse import urlencode

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.schemas import ParsedTransaction
from app.api.deps import get_api_settings, get_session
from app.api.init_data import sign
from app.api.main import create_app
from app.config import Settings
from app.domain.enums import Role, Source, SpaceType, TransactionKind
from app.domain.periods import Period
from app.models import Space, User
from app.services import ReportService, SpaceService, TransactionService
from app.services.drafts import user_tz
from tests.integration.factories import make_onboarded_user, make_user
from tests.integration.test_drafts_transactions import add_member, category_named

pytestmark = pytest.mark.integration

TOKEN = "123456:API-TEST-token"
MAX_AGE = 3600

Headers = Callable[..., dict[str, str]]


def init_data(tg_id: int, *, token: str = TOKEN, age: timedelta = timedelta(0)) -> str:
    fields = {
        "user": json.dumps({"id": tg_id, "first_name": "Ali"}),
        "auth_date": str(int((datetime.now(UTC) - age).timestamp())),
    }
    fields["hash"] = sign(fields, token)
    return urlencode(fields)


def auth(user: User, **kwargs: Any) -> dict[str, str]:
    return {"Authorization": f"tma {init_data(user.tg_id, **kwargs)}"}


@pytest.fixture
async def client(db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    app = create_app()

    async def session_override() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[get_api_settings] = lambda: Settings(
        _env_file=None,
        bot_token=TOKEN,
        webapp_auth_max_age_sec=MAX_AGE,
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield http


async def save(
    session: AsyncSession,
    user: User,
    *,
    amount: str = "10000",
    at: datetime | None = None,
    space_id: int | None = None,
    category: str | None = None,
    currency: str = "UZS",
    kind: TransactionKind = TransactionKind.EXPENSE,
    merchant: str | None = None,
) -> int:
    space = space_id or user.active_space_id or 0
    category_id = await category_named(session, space, category) if category else None
    service = TransactionService(session)
    view = await service.drafts.create(
        user,
        ParsedTransaction(
            kind=kind,
            amount=Decimal(amount),
            currency=currency,
            merchant=merchant,
            occurred_at=at or datetime.now(UTC) - timedelta(minutes=1),
            category_id=category_id,
        ),
        space_id=space,
        source=Source.TEXT,
    )
    return (await service.create_from_draft(user, view.id)).id


async def team_with(session: AsyncSession, owner: User, **roles: User) -> Space:
    team = await SpaceService(session).create(owner, name="Uy", space_type=SpaceType.TEAM)
    for role, member in roles.items():
        await add_member(session, team.id, member, Role(role))
    return team


# --------------------------------------------------------------------------- auth
async def test_me_with_valid_init_data(client: AsyncClient, db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session, language_code="en")
    response = await client.get("/api/me", headers=auth(user))
    assert response.status_code == 200
    body = response.json()
    assert body["id"] == user.id
    assert body["language"] == "en"
    assert body["active_space_id"] == user.active_space_id


@pytest.mark.parametrize(
    ("headers", "code"),
    [
        ({}, "init_data_missing"),
        ({"Authorization": "Bearer abc"}, "init_data_missing"),
        ({"Authorization": "tma "}, "init_data_missing"),
        ({"Authorization": "tma user=%7B%7D&auth_date=1&hash=00"}, "init_data_invalid"),
    ],
)
async def test_missing_or_garbage_init_data(
    client: AsyncClient, headers: dict[str, str], code: str
) -> None:
    response = await client.get("/api/me", headers=headers)
    assert response.status_code == 401
    assert response.json()["code"] == code
    assert response.headers["www-authenticate"] == "tma"


async def test_tampered_init_data(client: AsyncClient, db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    other = await make_onboarded_user(db_session)
    raw = init_data(user.tg_id).replace(str(user.tg_id), str(other.tg_id))
    response = await client.get("/api/me", headers={"Authorization": f"tma {raw}"})
    assert response.status_code == 401
    assert response.json()["code"] == "init_data_invalid"


async def test_expired_init_data(client: AsyncClient, db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    response = await client.get("/api/me", headers=auth(user, age=timedelta(seconds=MAX_AGE + 60)))
    assert response.status_code == 401
    assert response.json()["code"] == "init_data_expired"


async def test_wrong_bot_token(client: AsyncClient, db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    response = await client.get("/api/me", headers=auth(user, token="999:other-bot"))
    assert response.status_code == 401
    assert response.json()["code"] == "init_data_invalid"


async def test_unknown_and_unonboarded_users(client: AsyncClient, db_session: AsyncSession) -> None:
    stranger = {"Authorization": f"tma {init_data(987_654_321_012)}"}
    response = await client.get("/api/spaces", headers=stranger)
    assert response.status_code == 403
    assert response.json()["code"] == "user_not_registered"

    fresh = await make_user(db_session)  # no language choice / personal space yet
    response = await client.get("/api/spaces", headers=auth(fresh))
    assert response.status_code == 403
    assert response.json()["code"] == "user_not_onboarded"


async def test_openapi_documents_auth_and_errors(client: AsyncClient) -> None:
    schema = (await client.get("/api/openapi.json")).json()
    assert "TelegramInitData" in schema["components"]["securitySchemes"]
    get_me = schema["paths"]["/api/me"]["get"]
    assert get_me["operationId"] == "getMe"
    assert "401" in get_me["responses"]


# --------------------------------------------------------------------------- spaces
async def test_spaces_and_space_detail(client: AsyncClient, db_session: AsyncSession) -> None:
    owner = await make_onboarded_user(db_session)
    viewer = await make_onboarded_user(db_session, first_name="Vali")
    team = await team_with(db_session, owner, viewer=viewer)

    spaces = (await client.get("/api/spaces", headers=auth(viewer))).json()
    by_id = {s["id"]: s for s in spaces}
    assert by_id[viewer.active_space_id]["type"] == "personal"
    assert by_id[viewer.active_space_id]["is_active"] is True
    assert by_id[team.id]["role"] == "viewer"
    assert by_id[team.id]["permissions"] == {
        "add_record": False,
        "edit_any_record": False,
        "manage_members": False,
        "manage_categories": False,
    }

    detail = (await client.get(f"/api/spaces/{team.id}", headers=auth(owner))).json()
    assert detail["permissions"]["manage_members"] is True
    members = {m["user_id"]: m for m in detail["members"]}
    assert members[owner.id]["role"] == "owner"
    assert members[owner.id]["is_me"] is True
    assert members[viewer.id]["role"] == "viewer"
    assert members[viewer.id]["first_name"] == "Vali"

    categories = (
        await client.get(f"/api/spaces/{team.id}/categories", headers=auth(viewer))
    ).json()
    assert {c["kind"] for c in categories} == {"expense", "income"}


async def test_foreign_space_is_not_found(client: AsyncClient, db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    stranger = await make_onboarded_user(db_session)
    space_id = stranger.active_space_id
    for path in ("", "/categories", "/summary"):
        response = await client.get(f"/api/spaces/{space_id}{path}", headers=auth(user))
        assert response.status_code == 404, path
        assert response.json()["code"] == "not_found"
    response = await client.get(f"/api/transactions?space_id={space_id}", headers=auth(user))
    assert response.status_code == 404


# --------------------------------------------------------------------------- summary
async def test_summary_matches_report_service(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    user = await make_onboarded_user(db_session)
    space_id = user.active_space_id or 0
    await save(db_session, user, amount="25000", category="Transport", merchant="Taksi")
    await save(db_session, user, amount="45000", category="Groceries")
    await save(db_session, user, amount="5000", category="Groceries")
    await save(db_session, user, amount="8000000", kind=TransactionKind.INCOME, category="Salary")
    await save(db_session, user, amount="3", currency="USD")  # no FX service → rate pending

    response = await client.get(f"/api/spaces/{space_id}/summary", headers=auth(user))
    assert response.status_code == 200
    body = response.json()
    report = await ReportService(db_session).build(user, Period.MONTH, space_id=space_id)

    assert body["period"] == "month"
    assert body["currency"] == "UZS"
    assert body["expense_minor"] == str(report.expense_minor) == "7500000"
    assert body["income_minor"] == str(report.income_minor) == "800000000"
    assert body["pending_fx"] == report.pending_fx == 1
    assert body["count"] == report.count
    assert body["budget"] is None
    expenses = [(e["category"]["name_en"], e["total_minor"], e["count"]) for e in body["expenses"]]
    assert expenses == [("Groceries", "5000000", 2), ("Transport", "2500000", 1)]
    assert body["top_merchants"][0]["merchant"] == "Taksi"
    # The daily trend adds up to the totals and covers the month so far, day by day.
    assert sum(int(d["expense_minor"]) for d in body["daily"]) == report.expense_minor
    assert sum(int(d["income_minor"]) for d in body["daily"]) == report.income_minor
    today = datetime.now(user_tz(user)).date()
    assert body["daily"][0]["date"] == today.replace(day=1).isoformat()
    assert body["daily"][-1]["date"] == today.isoformat()


async def test_summary_periods_and_custom_range(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    user = await make_onboarded_user(db_session)
    space_id = user.active_space_id or 0
    tz = user_tz(user)
    today = datetime.now(tz).date()
    await save(db_session, user, amount="1000")
    old = datetime(2025, 3, 10, 12, 0, tzinfo=tz)
    await save(db_session, user, amount="7000", at=old)

    today_body = (
        await client.get(f"/api/spaces/{space_id}/summary?period=today", headers=auth(user))
    ).json()
    assert today_body["period"] == "today"
    assert today_body["expense_minor"] == "100000"
    assert len(today_body["daily"]) == 1

    custom = await client.get(
        f"/api/spaces/{space_id}/summary?date_from=2025-03-01&date_to=2025-03-31",
        headers=auth(user),
    )
    assert custom.status_code == 200
    body = custom.json()
    assert body["period"] == "custom"
    assert body["expense_minor"] == "700000"
    assert len(body["daily"]) == 31
    assert body["daily"][9] == {
        "date": "2025-03-10",
        "expense_minor": "700000",
        "income_minor": "0",
    }
    assert datetime.fromisoformat(body["previous_end"]) == datetime.fromisoformat(body["start"])

    half = await client.get(
        f"/api/spaces/{space_id}/summary?date_from={today.isoformat()}", headers=auth(user)
    )
    assert half.status_code == 422
    backwards = await client.get(
        f"/api/spaces/{space_id}/summary?date_from=2025-03-31&date_to=2025-03-01",
        headers=auth(user),
    )
    assert backwards.status_code == 422
    assert backwards.json()["code"] == "invalid_input"


# --------------------------------------------------------------------------- list / filters
async def test_transaction_filters(client: AsyncClient, db_session: AsyncSession) -> None:
    owner = await make_onboarded_user(db_session)
    member = await make_onboarded_user(db_session, first_name="Vali")
    team = await team_with(db_session, owner, member=member)
    tz = user_tz(owner)
    long_ago = datetime(2025, 1, 15, 12, 0, tzinfo=tz)
    a = await save(db_session, owner, space_id=team.id, category="Groceries", amount="100")
    b = await save(db_session, member, space_id=team.id, category="Transport", amount="200")
    c = await save(
        db_session, member, space_id=team.id, kind=TransactionKind.INCOME, category="Salary"
    )
    d = await save(db_session, owner, space_id=team.id, at=long_ago, category="Groceries")
    personal = await save(db_session, owner)

    async def ids(query: str, user: User = owner) -> list[int]:
        response = await client.get(f"/api/transactions?{query}", headers=auth(user))
        assert response.status_code == 200, response.text
        return [item["id"] for item in response.json()["items"]]

    assert set(await ids(f"space_id={team.id}")) == {a, b, c, d}
    assert set(await ids("")) == {a, b, c, d, personal}  # every space of the user
    assert set(await ids("", member)) == {a, b, c, d}  # not the owner's personal records
    food = await category_named(db_session, team.id, "Groceries")
    assert set(await ids(f"space_id={team.id}&category_id={food}")) == {a, d}
    assert set(await ids(f"space_id={team.id}&member_id={member.id}")) == {b, c}
    assert await ids(f"space_id={team.id}&kind=income") == [c]
    assert await ids(f"space_id={team.id}&date_from=2025-01-15&date_to=2025-01-15") == [d]
    assert d not in await ids(f"space_id={team.id}&date_from=2025-01-16")
    assert await ids(f"space_id={team.id}&date_to=2025-01-14") == []

    items = (await client.get(f"/api/transactions?space_id={team.id}", headers=auth(owner))).json()[
        "items"
    ]
    first = next(i for i in items if i["id"] == b)
    assert first["amount_minor"] == "20000"
    assert first["base_amount_minor"] == "20000"
    assert first["category"]["name_en"] == "Transport"
    assert first["author"]["first_name"] == "Vali"
    assert first["created_by_me"] is False
    assert first["can_edit"] is True  # owner may edit anyone's records
    mine = (await client.get("/api/transactions", headers=auth(owner))).json()["items"]
    assert next(i for i in mine if i["id"] == personal)["author"] is None  # personal space


async def test_pagination_is_stable(client: AsyncClient, db_session: AsyncSession) -> None:
    user = await make_onboarded_user(db_session)
    same_moment = datetime.now(UTC) - timedelta(hours=1)
    created = [await save(db_session, user, at=same_moment) for _ in range(3)]
    created += [await save(db_session, user, at=same_moment - timedelta(days=i)) for i in (1, 2)]

    seen: list[int] = []
    cursor: str | None = None
    pages = 0
    while True:
        query = "limit=2" + (f"&cursor={cursor}" if cursor else "")
        body = (await client.get(f"/api/transactions?{query}", headers=auth(user))).json()
        seen += [item["id"] for item in body["items"]]
        pages += 1
        cursor = body["next_cursor"]
        if cursor is None:
            break
    assert pages == 3
    assert seen == sorted(created[:3], reverse=True) + created[3:]

    bad = await client.get("/api/transactions?cursor=not-a-cursor", headers=auth(user))
    assert bad.status_code == 422
    too_many = await client.get("/api/transactions?limit=1000", headers=auth(user))
    assert too_many.status_code == 422


# --------------------------------------------------------------------------- edit / delete
async def test_viewer_can_neither_patch_nor_delete(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    owner = await make_onboarded_user(db_session)
    viewer = await make_onboarded_user(db_session)
    team = await team_with(db_session, owner, viewer=viewer)
    tx = await save(db_session, owner, space_id=team.id)

    item = (await client.get(f"/api/transactions?space_id={team.id}", headers=auth(viewer))).json()[
        "items"
    ][0]
    assert (item["can_edit"], item["can_delete"]) == (False, False)
    response = await client.patch(
        f"/api/transactions/{tx}", json={"note": "hi"}, headers=auth(viewer)
    )
    assert response.status_code == 403
    assert response.json()["code"] == "forbidden"
    response = await client.delete(f"/api/transactions/{tx}", headers=auth(viewer))
    assert response.status_code == 403


async def test_member_edits_own_records_only(client: AsyncClient, db_session: AsyncSession) -> None:
    owner = await make_onboarded_user(db_session)
    member = await make_onboarded_user(db_session)
    team = await team_with(db_session, owner, member=member)
    own = await save(db_session, member, space_id=team.id, category="Groceries")
    others = await save(db_session, owner, space_id=team.id)
    transport = await category_named(db_session, team.id, "Transport")

    response = await client.patch(
        f"/api/transactions/{own}",
        json={"note": "  tushlik  ", "category_id": transport},
        headers=auth(member),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["note"] == "tushlik"
    assert body["category"]["id"] == transport
    assert body["can_edit"] is True

    cleared = await client.patch(
        f"/api/transactions/{own}", json={"note": None}, headers=auth(member)
    )
    assert cleared.json()["note"] is None

    response = await client.patch(
        f"/api/transactions/{others}", json={"note": "x"}, headers=auth(member)
    )
    assert response.status_code == 403
    assert (
        await client.delete(f"/api/transactions/{others}", headers=auth(member))
    ).status_code == 403
    assert (
        await client.delete(f"/api/transactions/{own}", headers=auth(member))
    ).status_code == 204
    listed = (
        await client.get(f"/api/transactions?space_id={team.id}", headers=auth(member))
    ).json()["items"]
    assert [i["id"] for i in listed] == [others]
    # Already deleted → gone.
    assert (
        await client.delete(f"/api/transactions/{own}", headers=auth(member))
    ).status_code == 404


async def test_admin_edits_and_deletes_any_but_does_not_move_others(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    owner = await make_onboarded_user(db_session)
    admin = await make_onboarded_user(db_session)
    member = await make_onboarded_user(db_session)
    team = await team_with(db_session, owner, admin=admin, member=member)
    tx = await save(db_session, member, space_id=team.id)
    food = await category_named(db_session, team.id, "Groceries")

    response = await client.patch(
        f"/api/transactions/{tx}", json={"category_id": food}, headers=auth(admin)
    )
    assert response.status_code == 200
    assert response.json()["can_delete"] is True
    moved = await client.patch(
        f"/api/transactions/{tx}",
        json={"space_id": admin.active_space_id},
        headers=auth(admin),
    )
    assert moved.status_code == 403
    assert (await client.delete(f"/api/transactions/{tx}", headers=auth(admin))).status_code == 204


async def test_move_own_record_remaps_category(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    owner = await make_onboarded_user(db_session)
    member = await make_onboarded_user(db_session)
    viewer_space_owner = await make_onboarded_user(db_session)
    team = await team_with(db_session, owner, member=member)
    read_only = await team_with(db_session, viewer_space_owner, viewer=member)
    tx = await save(db_session, member, space_id=team.id, category="Groceries")

    refused = await client.patch(
        f"/api/transactions/{tx}", json={"space_id": read_only.id}, headers=auth(member)
    )
    assert refused.status_code == 403  # viewer there: may not add records

    response = await client.patch(
        f"/api/transactions/{tx}", json={"space_id": member.active_space_id}, headers=auth(member)
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["space_id"] == member.active_space_id
    personal_food = await category_named(db_session, member.active_space_id or 0, "Groceries")
    assert body["category"]["id"] == personal_food
    assert body["base_amount_minor"] == body["amount_minor"]


async def test_patch_validation_and_foreign_records(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    user = await make_onboarded_user(db_session)
    stranger = await make_onboarded_user(db_session)
    tx = await save(db_session, user)
    foreign = await save(db_session, stranger)
    foreign_category = await category_named(db_session, stranger.active_space_id or 0, "Groceries")

    for body in ({}, {"category_id": None}, {"space_id": None}, {"amount": "1"}):
        response = await client.patch(f"/api/transactions/{tx}", json=body, headers=auth(user))
        assert response.status_code == 422, body
    response = await client.patch(
        f"/api/transactions/{tx}", json={"category_id": foreign_category}, headers=auth(user)
    )
    assert response.status_code == 404
    response = await client.patch(
        f"/api/transactions/{foreign}", json={"note": "mine now"}, headers=auth(user)
    )
    assert response.status_code == 404
    assert (
        await client.delete(f"/api/transactions/{foreign}", headers=auth(user))
    ).status_code == 404


async def test_archived_space_is_read_only(client: AsyncClient, db_session: AsyncSession) -> None:
    owner = await make_onboarded_user(db_session)
    team = await team_with(db_session, owner)
    tx = await save(db_session, owner, space_id=team.id)
    await SpaceService(db_session).archive(owner, team.id)

    spaces = (await client.get("/api/spaces?include_archived=true", headers=auth(owner))).json()
    archived = next(s for s in spaces if s["id"] == team.id)
    assert archived["archived"] is True
    assert archived["permissions"]["add_record"] is False
    assert team.id not in [
        s["id"] for s in (await client.get("/api/spaces", headers=auth(owner))).json()
    ]

    item = (await client.get(f"/api/transactions?space_id={team.id}", headers=auth(owner))).json()[
        "items"
    ][0]
    assert item["can_edit"] is False
    response = await client.patch(
        f"/api/transactions/{tx}", json={"note": "x"}, headers=auth(owner)
    )
    assert response.status_code == 409
    assert response.json()["code"] == "space_archived"
