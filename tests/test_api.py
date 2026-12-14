"""Mini App API'si: haqiqiy Postgres, soxta Telegram."""

import asyncio
import csv
import hashlib
import hmac
import io
import json
from datetime import timedelta
from itertools import count
from pathlib import Path
from urllib.parse import urlencode

import httpx
import pytest
from aiogram import Bot

from api.app import create_app
from api.deps import State
from bot import render
from config import Config
from services import audit, fields, finance, overview, planner, projects, records, users
from tests.conftest import NOW
from tests.test_bot import FakeTelegram
from tests.test_records_isolation import fill

TOKEN = "123456:TEST"
KEYS = count(1)


def init_data(user_id=1, *, token=TOKEN, at=NOW, **changes):
    user = {"id": user_id, "first_name": "Videograf", "is_bot": False}
    data = {"query_id": "AA", "user": json.dumps(user), "auth_date": str(int(at.timestamp())), "signature": "x"}
    data.update(changes)
    check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    return urlencode({**data, "hash": hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()})


class App:
    def __init__(self, db, **config):
        self.telegram = FakeTelegram()
        self.now = NOW
        values = {
            "telegram_token": TOKEN, "anthropic_api_key": "", "openai_api_key": "",
            "transcribe_model": "", "database_url": db.url, "backup_dir": Path("."), "default_tz": "Asia/Tashkent",
            "allowed_users": frozenset(), "owner_id": None, **config,
        }
        self.state = State(db, Bot(TOKEN, session=self.telegram), Config(**values), clock=lambda: self.now)
        transport = httpx.ASGITransport(create_app(self.state), raise_app_exceptions=False)
        self.http = httpx.AsyncClient(transport=transport, base_url="https://ilova.test")

    async def login(self, user_id=1):
        reply = await self.http.post("/api/auth/telegram", json={"init_data": init_data(user_id, at=self.now)})
        assert reply.status_code == 200, reply.text
        return Client(self.http, reply.json()["token"])


class Client:
    def __init__(self, http, token):
        self._http = http
        self.headers = {"Authorization": f"Bearer {token}"}

    async def call(self, method, path, body=None, *, key=None, status=None, **params):
        headers = {**self.headers, "Idempotency-Key": key or f"kalit-{next(KEYS):06}"}
        reply = await self._http.request(method, f"/api{path}", json=body, headers=headers, params=params)
        assert status is None and reply.is_success or reply.status_code == status, (reply.status_code, reply.text)
        return reply.json()

    async def get(self, path, **kw):
        return await self.call("GET", path, **kw)

    async def post(self, path, body=None, **kw):
        return await self.call("POST", path, body or {}, **kw)

    async def patch(self, path, body, **kw):
        return await self.call("PATCH", path, body, **kw)


@pytest.fixture
async def app(db):
    made = App(db)
    async with made.http:
        yield made


@pytest.fixture
async def me(app, ctx):
    return await app.login()


# --- kirish ---


async def test_login_creates_user_and_session_expires(app):
    client = await app.login(77)
    me = await client.get("/me")
    assert me["id"] == 77 and me["settings"]["name"] == "Videograf" and me["today"] == "2026-12-12"
    assert me["options"]["project_statuses"] == list(fields.PROJECT_STATUSES)
    app.now = NOW + timedelta(hours=11, minutes=59)
    await client.get("/me")
    app.now = NOW + timedelta(hours=12)
    assert "eskirgan" in (await client.get("/me", status=401))["error"]["message"]


@pytest.mark.parametrize("raw", [
    "", "salom", "hash=1", init_data().replace("Videograf", "Boshqa"), init_data(token="1:BEGONA"),
    init_data(at=NOW - timedelta(hours=1, seconds=1)), init_data(at=NOW + timedelta(hours=1)),
    init_data().rsplit("&hash=", 1)[0], init_data() + "&user=%7B%22id%22%3A2%7D", init_data() + "&hash=",
    init_data(user="{}"), init_data(user="null"), init_data(user='{"id":"1"}'), init_data(auth_date="x"),
    init_data(user='{"id":5,"is_bot":true}'),
])
async def test_bad_telegram_data_is_rejected(app, raw):
    reply = await app.http.post("/api/auth/telegram", json={"init_data": raw})
    assert reply.status_code == 401 and reply.json()["error"]["code"] == "unauthorized"


async def test_allowlist_is_checked_on_login_and_on_every_request(db):
    app = App(db, allowed_users=frozenset({1}))
    reply = await app.http.post("/api/auth/telegram", json={"init_data": init_data(2)})
    assert reply.status_code == 403
    assert [c.user_id for c, _ in await users.all_contexts(db, NOW)] == []  # begona bazaga ham yozilmaydi
    client = await app.login(1)
    app.state.config = App(db, allowed_users=frozenset({9})).state.config
    assert (await client.get("/me", status=403))["error"]["code"] == "forbidden"


async def test_forged_sessions(app, me):
    import jwt

    claims = {"sub": "1", "aud": "videograf-ilova", "iat": NOW, "exp": NOW + timedelta(hours=1)}
    weak = "kalit" * 8
    for token in (
        "", "x", jwt.encode(claims, weak, algorithm="HS256"), jwt.encode(claims, None, algorithm="none"),
        jwt.encode({**claims, "aud": "boshqa"}, app.state.key, algorithm="HS256"),
        jwt.encode({"sub": "1", "aud": "videograf-ilova"}, app.state.key, algorithm="HS256"),
    ):
        await Client(app.http, token).get("/me", status=401)
    assert (await app.http.get("/api/me")).status_code == 401


def _routes(app):
    schema = create_app().openapi()
    return [(m.upper(), path) for path, ops in schema["paths"].items() for m in ops]


async def test_every_endpoint_needs_a_session(app):
    routes = _routes(app)
    assert len(routes) > 35
    for method, path in routes:
        if path == "/api/auth/telegram":
            continue
        url = path.replace("{token}", "x")
        for name in ("project_id", "client_id", "task_id", "reminder_id", "payment_id", "expense_id",
                     "equipment_id", "file_id", "template_id"):
            url = url.replace("{" + name + "}", "1")
        reply = await app.http.request(method, url, json={}, headers={"Idempotency-Key": "12345678"})
        assert reply.status_code == 401, (method, path, reply.text)


async def test_rate_limits(app, me, monkeypatch):
    app.state.user_limit._limit = 3
    for _ in range(3):
        await me.get("/me")
    await me.get("/me", status=429)
    other = await app.login(2)
    await other.get("/me")  # boshqa odamga ta'sir qilmaydi
    app.now += timedelta(seconds=61)
    await me.get("/me")
    app.state.auth_limit._limit = 0
    assert (await app.http.post("/api/auth/telegram", json={"init_data": ""})).status_code == 429


# --- boshqa odamning ma'lumoti ---

PATCHES = {
    "client": ("/clients/{}", {"name": "x"}), "project": ("/projects/{}", {"title": "x"}),
    "payment": ("/finance/payments/{}", {"amount": 5}), "expense": ("/finance/expenses/{}", {"amount": 5}),
    "equipment": ("/equipment/{}", {"name": "x"}), "file": ("/files/{}", {"disk": "x"}),
    "template": ("/templates/{}", {"body": "x"}), "task": ("/tasks/{}", {"title": "x"}),
}


async def test_other_user_cannot_touch_anything(app, ctx):
    ids = await fill(ctx)
    before = json.dumps([await records.get_recent(ctx, 50), await projects.get_project(ctx, ids["project"])])
    thief = await app.login(2)
    assert set(PATCHES) | {"reminder"} == set(fields.KINDS)
    for kind, (path, body) in PATCHES.items():
        await thief.patch(path.format(ids[kind]), body, status=404)
    for kind, record_id in ids.items():
        await thief.post("/deletes", {"kind": kind, "id": record_id}, status=404)
    pid = ids["project"]
    await thief.get(f"/projects/{pid}", status=404)
    await thief.get(f"/clients/{ids['client']}", status=404)
    await thief.post(f"/projects/{pid}/status", {"status": "montajda"}, status=404)
    await thief.post(f"/tasks/{ids['task']}/done", {"done": True}, status=404)
    await thief.post(f"/finance/debts/{pid}/message", {"send": True}, status=404)
    await thief.post(f"/templates/{ids['template']}/fill", {}, status=404)
    await thief.call("DELETE", f"/reminders/{ids['reminder']}", status=404)
    # Birovning yozuviga bog'lab ham bo'lmaydi
    await thief.post("/finance/payments", {"project_id": pid, "amount": 1}, status=404)
    await thief.post("/finance/expenses", {"amount": 1, "category": "ovqat", "project_id": pid}, status=404)
    await thief.post("/tasks", {"title": "x", "project_id": pid}, status=404)
    await thief.post("/files", {"project_id": pid, "disk": "T7"}, status=404)
    await thief.post("/projects", {"client_id": ids["client"], "type": "klip"}, status=404)
    mine = await thief.post("/templates", {"name": "Meniki", "body": "{mijoz}"})
    await thief.post(f"/templates/{mine['id']}/fill", {"project_id": pid}, status=404)
    token = (await records.request_delete(ctx, "expense", ids["expense"]))["token"]
    await thief.post(f"/deletes/{token}/confirm", status=404)
    assert app.telegram.texts == []
    assert before == json.dumps([await records.get_recent(ctx, 50), await projects.get_project(ctx, pid)])

    for path in ("/projects", "/clients", "/tasks", "/equipment", "/files", "/finance/records"):
        assert (await thief.get(path))["items"] == [], path
    assert (await thief.get("/finance/records", project_id=pid))["count"] == 0
    assert (await thief.get("/reminders")) == [] and (await thief.get("/finance/debts"))["total"] == 0
    today = await thief.get("/today")
    assert today["shoots"] == today["deadlines"] == today["tasks"] == [] and today["month"]["income"] == 0
    report = await thief.get("/reports", **{"from": "2026-12-01", "to": "2026-12-31"})
    assert report["current"]["income"] == 0 and report["by_project"] == []


# --- takror so'rov va bir vaqtda o'zgartirish ---


async def test_same_key_creates_one_record(me, ctx):
    body = {"amount": 45_000, "category": "transport"}
    replies = await asyncio.gather(*(me.post("/finance/expenses", body, key="bir-xil-kalit") for _ in range(5)))
    assert len({r["id"] for r in replies}) == 1
    assert (await finance.get_summary(ctx, ctx.today, ctx.today))["expense"] == 45_000
    await me.post("/finance/expenses", {**body, "amount": 1}, key="bir-xil-kalit", status=422)
    await me.post("/finance/expenses", body)  # yangi kalit: yangi yozuv
    assert (await finance.get_summary(ctx, ctx.today, ctx.today))["expense"] == 90_000


async def test_failed_request_can_be_repeated_with_the_same_key(me):
    bad = {"client_name": "Aziz", "type": "klip", "advance": -5}
    await me.post("/projects", bad, key="qayta-urinish", status=422)
    assert (await me.get("/clients"))["items"] == []  # mijoz ham yarim yo'lda qolmagan
    await me.post("/projects", {**bad, "advance": 5}, key="qayta-urinish")


async def test_key_is_required_and_per_user(app, me):
    reply = await app.http.post("/api/tasks", json={"title": "x"}, headers=me.headers)
    assert reply.status_code == 422
    other = await app.login(2)
    first = await me.post("/tasks", {"title": "Meniki"}, key="umumiy-kalit")
    second = await other.post("/tasks", {"title": "Meniki"}, key="umumiy-kalit")
    assert first["id"] != second["id"]


async def test_stale_edit_is_refused(me, ctx):
    ids = await fill(ctx)
    for kind, (path, body) in PATCHES.items():
        if kind == "project":
            old = (await me.get(f"/projects/{ids[kind]}"))["updated_at"]
        else:
            async with ctx.db.read() as conn:
                old = (await records.require(conn, ctx, kind, ids[kind]))["updated_at"]
        await records.update(ctx, kind, ids[kind], body)  # bot shu orada o'zgartirdi
        error = await me.patch(path.format(ids[kind]), {**body, "updated_at": old}, status=409)
        assert error["error"]["code"] == "conflict"
    project = await me.get(f"/projects/{ids['project']}")
    status = f"/projects/{ids['project']}/status"
    moved = await me.post(status, {"status": "montajda", "updated_at": project["updated_at"]})
    await me.post(status, {"status": "tuzatish", "updated_at": project["updated_at"]}, status=409)
    await me.post(status, {"status": "tuzatish", "updated_at": moved["updated_at"]})


# --- bot va ilova bir xil ---


async def test_numbers_match_the_bot(me, ctx):
    await fill(ctx)
    await finance.add_expense(ctx, 333_000, "ijara", spent_on="2026-11-20")
    month = await overview.get_month_report(ctx)
    start, end = month["current"]["start"], month["current"]["end"]
    report = await me.get("/reports", **{"from": start, "to": end})
    assert report["current"] == month["current"] == (await me.get("/today"))["month"]
    assert render.money(report["current"]["income"]) in render.summary(month["current"])
    assert sum(p["income"] for p in report["flow"]) == month["current"]["income"]
    assert sum(p["expense"] for p in report["flow"]) == month["current"]["expense"]
    page = await me.get("/finance/records", **{"from": start, "to": end})
    assert (page["income"], page["expense"]) == (month["current"]["income"], month["current"]["expense"])
    assert await me.get("/finance/debts") == await finance.get_debts(ctx)
    year = await me.get("/reports", **{"from": "2026-01-01", "to": "2026-12-31"})
    assert year["by"] == "month" and len(year["flow"]) == 12 and year["current"]["expense"] == 378_000


async def test_changes_are_seen_both_ways_and_logged(me, ctx):
    saved = await me.post("/projects", {
        "client_name": "Nodira", "type": "to'y", "price": 4_000_000, "advance": 1_000_000,
        "shoot_date": "2026-12-20", "shoot_time": "9:00"})
    pid = saved["project"]["id"]
    assert saved["project"]["shoot_time"] == "09:00" and saved["project"]["debt"] == 3_000_000
    assert (await projects.find_projects(ctx, "Nodira"))[0]["id"] == pid
    await me.post(f"/projects/{pid}/status", {"status": "topshirildi"})
    again = await me.post("/projects", {"client_name": "Sardor", "type": "klip", "shoot_date": "2026-12-20"})
    assert [c["id"] for c in again["conflicts"]] == [pid]
    await planner.add_task(ctx, "Botdan")
    assert (await me.get("/tasks"))["items"][0]["title"] == "Botdan"
    log = await audit.recent(ctx)
    assert (log[0]["source"], log[0]["kind"]) == ("bot", "task")
    assert {(r["source"], r["action"]) for r in log[1:]} == {("ilova", "qo'shildi"), ("ilova", "holati o'zgardi")}


async def test_similar_client_returns_candidates(me):
    await me.post("/clients", {"name": "Aziz Karimov", "phone": "+998 90 123 45 67"})
    error = (await me.post("/projects", {"client_name": "Aziz", "type": "klip"}, status=409))["error"]
    assert error["code"] == "ambiguous" and error["candidates"][0]["name"] == "Aziz Karimov"
    chosen = error["candidates"][0]["id"]
    await me.post("/projects", {"client_id": chosen, "type": "klip", "price": 100})
    await me.post("/projects", {"client_name": "Aziz", "new_client": True, "type": "klip"})
    clients = (await me.get("/clients"))["items"]
    assert [(c["name"], c["projects"], c["total_debt"]) for c in clients] == [("Aziz", 1, 0), ("Aziz Karimov", 1, 100)]


# --- ro'yxatlar ---


async def test_money_list_filters_and_pages(me, ctx):
    ids = await fill(ctx)
    for i in range(7):
        await finance.add_expense(ctx, 1000 + i, "ovqat", spent_on=f"2026-12-0{i % 3 + 1}")
    seen, cursor = [], None
    while True:
        page = await me.get("/finance/records", limit=2, **({"cursor": cursor} if cursor else {}))
        assert page["count"] == 9
        seen += page["items"]
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert len({(r["kind"], r["id"]) for r in seen}) == len(seen) == 9
    assert [r["day"] for r in seen] == sorted((r["day"] for r in seen), reverse=True)
    food = await me.get("/finance/records", category="ovqat", **{"from": "2026-12-02", "to": "2026-12-02"})
    assert food["count"] == 2 and food["income"] == 0
    mine = await me.get("/finance/records", project_id=ids["project"])
    assert {r["kind"] for r in mine["items"]} == {"payment", "expense"}
    assert mine["items"][0]["client_name"] == "Aziz"
    assert (await me.get("/finance/records", client_id=ids["client"]))["count"] == 2
    assert (await me.get("/finance/records", kind="payment"))["count"] == 1


async def test_list_pages(me):
    for i in range(5):
        await me.post("/tasks", {"title": f"v{i}"})
    first = await me.get("/tasks", limit=3)
    second = await me.get("/tasks", limit=3, cursor=first["next_cursor"])
    assert [t["title"] for t in first["items"] + second["items"]] == [f"v{i}" for i in range(5)]
    assert second["next_cursor"] is None
    for bad in ("x", "W10=", "Ilsi", "WyJhIl0="):
        await me.get("/tasks", cursor=bad, status=422)
        await me.get("/finance/records", cursor=bad, status=422)


async def test_calendar_and_done(me, ctx):
    ids = await fill(ctx)
    await records.update(ctx, "task", ids["task"], {"due_date": "2026-12-15"})
    done = await me.post(f"/tasks/{ids['task']}/done", {"done": True})
    assert done["done_at"]
    data = await me.get("/calendar", **{"from": "2026-12-01", "to": "2026-12-31"})
    assert [len(data[k]) for k in ("shoots", "deadlines", "tasks")] == [1, 1, 1]
    assert (await me.get("/tasks"))["items"] == [] and len((await me.get("/tasks", done=True))["items"]) == 1
    await me.get("/calendar", **{"from": "2026-01-01", "to": "2026-12-31"}, status=422)
    await me.get("/calendar", **{"from": "kecha", "to": "bugun"}, status=422)


# --- qolgan amallar ---


async def test_delete_tells_what_goes_with_it(me, ctx):
    ids = await fill(ctx)
    ask = await me.post("/deletes", {"kind": "project", "id": ids["project"]})
    assert "1 ta to'lov" in ask["description"]
    await me.get(f"/projects/{ids['project']}")  # hali o'chmagan
    await me.post(f"/deletes/{ask['token']}/confirm", key="ochirish-1")
    await me.post(f"/deletes/{ask['token']}/confirm", key="ochirish-1")  # takror bosish xato bermaydi
    await me.get(f"/projects/{ids['project']}", status=404)
    assert (await audit.recent(ctx))[0]["action"] == "o'chirildi"
    ask = await me.post("/deletes", {"kind": "task", "id": ids["task"]})
    await me.call("DELETE", f"/deletes/{ask['token']}")
    await me.post(f"/deletes/{ask['token']}/confirm", status=404)


async def test_debt_message_and_export_go_to_own_chat(app, me, ctx):
    ids = await fill(ctx)
    text = (await me.post(f"/finance/debts/{ids['project']}/message"))["text"]
    assert "4 000 000" in text and app.telegram.texts == []
    await me.post(f"/finance/debts/{ids['project']}/message", {"send": True})
    assert app.telegram.texts == [text]
    await finance.add_expense(ctx, 5, "boshqa", description="=HYPERLINK(1)")
    for name in ("xlsx", "csv", "json"):
        await me.post("/export", {"format": name})
    sent = app.telegram.named("SendDocument")
    assert [s.chat_id for s in sent] == [1, 1, 1]
    rows = list(csv.reader(io.StringIO(sent[1].document.data.decode("utf-8-sig"))))
    assert len(rows) == 4 and "'=HYPERLINK(1)" in rows[-1]
    data = json.loads(sent[2].document.data)
    assert {len(data[k]) for k in ("clients", "projects", "payments", "tasks", "templates", "reminders")} == {1}
    assert "user_id" not in sent[2].document.data.decode()


async def test_other_records(me):
    item = await me.post("/equipment", {
        "name": "DJI", "category": "dron", "status": "ijaraga berilgan", "holder": "Ali", "return_date": "2026-12-13"})
    assert (await me.get("/today"))["returns"][0]["days_left"] == 1
    item = await me.patch(f"/equipment/{item['id']}", {"status": "mavjud", "updated_at": item["updated_at"]})
    assert item["holder"] is None
    assert (await me.get("/equipment/checklist"))["equipment"][0]["name"] == "DJI"
    pid = (await me.post("/projects", {"client_name": "Ali", "type": "klip"}))["project"]["id"]
    file = await me.post("/files", {"project_id": pid, "disk": "T7", "size_gb": 12.5})
    assert (await me.patch(f"/files/{file['id']}", {"has_backup": True}))["has_backup"] is True
    assert (await me.get("/files"))["items"][0]["client_name"] == "Ali"
    template = await me.post("/templates", {"name": "Narx", "body": "Salom {mijoz}, {sana}"})
    await me.post("/templates", {"name": "narx", "body": "ustidan"}, status=422)
    assert await me.post(f"/templates/{template['id']}/fill", {"project_id": pid}) == {
        "text": "Salom Ali, {sana}", "missing": ["sana"]}
    reminder = await me.post("/reminders", {"text": "Dori", "remind_at": "2026-12-12 18:00"})
    assert (await me.get("/reminders"))[0]["remind_at"] == "2026-12-12 18:00"
    await me.call("DELETE", f"/reminders/{reminder['id']}")
    assert (await me.patch("/settings", {"brief_time": "7:15", "brief_enabled": False}))["brief_time"] == "07:15"
    changed = await me.patch("/settings", {"language": "ru", "modules": {"files": False}})
    assert changed["language"] == "ru" and changed["modules"]["files"] is False and changed["modules"]["finance"]
    for bad in ({"language": "fr"}, {"modules": {"yoq": False}}, {"modules": {"files": "yo'q"}}):
        await me.patch("/settings", bad, status=422)
    assert {m["key"] for m in (await me.get("/me"))["options"]["modules"]} == set(changed["modules"])


@pytest.mark.parametrize("body", [
    {"amount": "45000", "category": "ovqat"}, {"amount": 4.5, "category": "ovqat"}, {"amount": 0, "category": "ovqat"},
    {"amount": 5, "category": "yo'q"}, {"amount": 5, "category": "ovqat", "user_id": 2},
    {"amount": 5, "category": "ovqat", "spent_on": "2026-12-13"}, {"category": "ovqat"},
])
async def test_bad_values(me, body):
    error = (await me.post("/finance/expenses", body, status=422))["error"]
    assert error["code"] == "invalid_input" and error["message"]


async def test_unexpected_error_hides_details(app, me, monkeypatch):
    async def broken(*_, **__):
        raise RuntimeError("maxfiy tafsilot")

    monkeypatch.setattr(finance, "get_debts", broken)
    error = await me.get("/finance/debts", status=500)
    assert "maxfiy" not in json.dumps(error) and error["error"]["code"] == "internal"


# --- statik fayllar ---


async def test_webapp_files(db, tmp_path):
    (tmp_path / "dist" / "assets").mkdir(parents=True)
    (tmp_path / "dist" / "index.html").write_text("<html>ilova</html>")
    (tmp_path / "dist" / "assets" / "a.js").write_text("1")
    (tmp_path / "maxfiy.txt").write_text("parol")
    http = App(db, webapp_dir=tmp_path / "dist").http
    page = await http.get("/projects/12")
    assert "ilova" in page.text and "telegram.org" in page.headers["content-security-policy"]
    assert "immutable" in (await http.get("/assets/a.js")).headers["cache-control"]
    for path in ("/assets/yoq.js", "/api/yoq", "/api"):
        assert (await http.get(path)).status_code == 404, path
    for path in ("/..%2fmaxfiy.txt", "/%2e%2e/maxfiy.txt", "//etc/passwd"):
        assert "parol" not in (reply := await http.get(path)).text and "root:" not in reply.text
    assert (await http.get("/api/health")).json() == {"ok": True}
    assert (await http.get("/openapi.json")).text == page.text  # sxema tashqariga ochilmagan
