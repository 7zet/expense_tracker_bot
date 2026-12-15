import asyncio
import copy
import json

import anthropic
import httpx2
import pytest
from anthropic.types import Message
from jsonschema import Draft202012Validator

from agent import loop
from agent.loop import Agent, serialize
from agent.prompt import RULES, dynamic_context
from agent.tools import TOOLS
from agent.types import Attachment, Tool
from llm.claude import ClaudeProvider
from services import clients, finance, pending, planner, projects, records, users
from tests.conftest import later


def say(text, stop="end_turn"):
    return response([{"type": "text", "text": text}], stop)


def use(*calls, stop="tool_use"):
    """calls: (tool nomi, argumentlar)"""
    blocks = [{"type": "thinking", "thinking": "", "signature": "sig"}]
    blocks += [
        {"type": "tool_use", "id": f"toolu_{i}", "name": name, "input": args}
        for i, (name, args) in enumerate(calls)
    ]
    return response(blocks, stop)


def response(content, stop):
    return Message.model_validate({
        "id": "msg_1", "type": "message", "role": "assistant", "model": "test", "content": content,
        "stop_reason": stop, "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1},
    })


class FakeClient:
    """Navbatdagi javoblarni qaytaradi va har bir so'rov nusxasini saqlaydi."""

    def __init__(self, *script):
        self.script = list(script)
        self.requests = []
        self.messages = self

    async def create(self, **request):
        self.requests.append(copy.deepcopy(request))
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step

    def results(self, request=-1):
        return self.requests[request]["messages"][-1]["content"]


def agent(*script, **kw):
    client = FakeClient(*script)
    return Agent(ClaudeProvider(client, "test-model"), **kw), client


def connection_error():
    return anthropic.APIConnectionError(request=httpx2.Request("POST", "https://example.test"))


# --- sikl ---


async def test_tool_use_then_result_then_answer(ctx):
    a, client = agent(
        use(("add_expense", {"amount": 45_000, "category": "transport", "description": "taksi"}),
            ("add_expense", {"amount": 180_000, "category": "texnika", "description": "xotira karta"})),
        say("Tekshiring"),
    )
    reply = await a.handle(ctx, "Bugun taksiga 45 ming, xotira kartaga 180 ming ketdi")
    assert reply.text.startswith("Tekshiring\n\n💰 Saqlaymizmi?")
    assert (await finance.get_summary(ctx, ctx.today, ctx.today))["expense"] == 0  # tasdiqsiz saqlanmaydi
    await a.handle(ctx, "ha")
    assert (await finance.get_summary(ctx, ctx.today, ctx.today))["expense"] == 225_000
    user, assistant, results = client.requests[1]["messages"]
    assert user["content"].startswith("Bugun taksiga")
    assert [b.type for b in assistant["content"]] == ["thinking", "tool_use", "tool_use"]
    assert [(r["tool_use_id"], r["is_error"]) for r in results["content"]] == [
        ("toolu_0", False), ("toolu_1", False)]
    assert "45 000 so'm" in json.loads(results["content"][0]["content"])["yozuv"]


async def test_order_flow_from_spec(ctx):
    a, client = agent(
        use(("create_project", {"type": "to'y", "client_name": "Aziz aka", "shoot_date": "2026-12-20",
                                "location": "Chilonzor", "price": 5_000_000, "advance": 1_500_000})),
        say("✅"),
    )
    await a.handle(ctx, "Aziz akaning to'yi ...")
    result = json.loads(client.results()[0]["content"])
    assert result["avans"]["debt_after"] == 3_500_000 and result["project"]["debt"] == 5_000_000
    assert "qoldi 3 500 000 so'm" in (await a.handle(ctx, "ha")).text
    assert (await finance.get_debts(ctx))["total"] == 3_500_000


async def test_errors_go_back_to_model(ctx):
    await clients.add_client(ctx, "Aziz Karimov")
    a, client = agent(
        use(("add_expense", {"amount": "45 ming", "category": "transport"}),
            ("add_expense", {"amount": 1000, "category": "ovqat", "user_id": 2}),
            ("get_project", {"project_id": 99}),
            ("uchish", {}),
            ("create_project", {"type": "klip", "client_name": "Aziz"})),
        say("Qaysi Aziz?"),
    )
    assert (await a.handle(ctx, "x")).text == "Qaysi Aziz?"
    results = client.results()
    assert all(r["is_error"] for r in results)
    assert "#99 topilmadi" in results[2]["content"]
    assert json.loads(results[4]["content"])["nomzodlar"][0]["name"] == "Aziz Karimov"
    assert len(await records.get_recent(ctx)) == 1


async def test_crashing_tool_is_hidden_and_loop_continues(ctx):
    async def boom(run):
        raise RuntimeError("maxfiy yo'l /etc")

    a, client = agent(use(("boom", {})), say("Bo'lmadi"),
                      tools=[Tool("boom", "x", {"type": "object", "properties": {}}, boom)])
    assert (await a.handle(ctx, "x")).text == "Bo'lmadi"
    assert client.results()[0]["is_error"] and "maxfiy" not in client.results()[0]["content"]


async def test_stops_after_ten_iterations_and_reports_saved(ctx):
    a, client = agent(*[use(("add_task", {"title": "x"})) for _ in range(11)])
    reply = await a.handle(ctx, "x")
    assert len(client.requests) == loop.MAX_ITERATIONS
    assert "ko'p qadam" in reply.text and "vazifa" in reply.text


async def test_api_failure_after_write_says_what_was_saved(ctx):
    a, _ = agent(use(("add_task", {"title": "Montaj"}), ("add_expense", {"amount": 1000, "category": "ovqat"})),
                 connection_error())
    reply = await a.handle(ctx, "x")
    assert "ulanib bo'lmadi" in reply.text and "saqlangani: vazifa." in reply.text
    assert "1 000 so'm" in reply.text  # tayyorlangan pul kartasi ham yo'qolmaydi
    assert [c.kind for c in reply.confirmations] == ["card", "undo"]
    assert (await users.get_history(ctx))[0]["assistant"] == reply.text


async def test_truncated_tool_call_is_not_executed(ctx):
    a, _ = agent(use(("add_expense", {"amount": 1000, "category": "ovqat"}), stop="max_tokens"))
    assert "uzilib" in (await a.handle(ctx, "x")).text
    assert await records.get_recent(ctx) == []


async def test_refusal_and_empty_answer_never_silent(ctx):
    a, _ = agent(response([], "refusal"), response([], "end_turn"))
    assert (await a.handle(ctx, "x")).text
    assert (await a.handle(ctx, "x")).text


# --- suhbat, kesh, navbat ---


async def test_history_is_replayed(ctx):
    a, client = agent(say("Salom!"), say("Yaxshi"))
    await a.handle(ctx, "salom")
    await a.handle(ctx, "qalaysan")
    assert client.requests[1]["messages"] == [
        {"role": "user", "content": "salom"}, {"role": "assistant", "content": "Salom!"},
        {"role": "user", "content": "qalaysan"}]


async def test_cached_prefix_is_identical_for_all_users_and_days(ctx, other):
    a, client = agent(say("1"), say("2"))
    await a.handle(ctx, "x")
    await a.handle(later(other, days=3), "y")
    first, second = client.requests
    assert first["tools"] == second["tools"]
    assert first["system"][0] == second["system"][0]
    assert first["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert first["system"][1] != second["system"][1] and "cache_control" not in first["system"][1]


def test_prompt_context_has_date_weekday_time_and_name(ctx):
    text = dynamic_context(ctx, "Ali")
    for part in ("12-dekabr 2026, shanba", "15:00", "Ali", "2026-12-13 yakshanba (ertaga)"):
        assert part in text
    assert "2026" not in RULES


async def test_same_user_messages_run_one_at_a_time(ctx):
    active, peak = 0, 0

    async def slow(run):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.02)
        active -= 1

    a, _ = agent(use(("slow", {})), say("1"), use(("slow", {})), say("2"),
                 tools=[Tool("slow", "x", {"type": "object", "properties": {}}, slow)])
    await asyncio.gather(a.handle(ctx, "a"), a.handle(ctx, "b"))
    assert peak == 1 and len(await users.get_history(ctx)) == 2


# --- o'chirishni tasdiqlash ---


async def ask_delete(ctx, *more):
    e = await finance.add_expense(ctx, 45_000, "transport", description="taksi")
    a, client = agent(use(("delete_record", {"kind": "expense", "record_id": e["id"]})), say("Topdim."), *more)
    return a, client, await a.handle(ctx, "oxirgisini o'chir")


async def test_delete_asks_and_hides_token_from_model(ctx):
    _, client, reply = await ask_delete(ctx)
    assert "O'chirilsinmi?" in reply.text and "45 000 so'm" in reply.text
    assert reply.confirmations[0].token not in client.results()[0]["content"]
    assert len(await records.get_recent(ctx)) == 1


@pytest.mark.parametrize("answer,left", [("Ha", 0), ("ha, o‘chir!", 0), ("Yo'q", 1)])
async def test_typed_answer_decides_without_calling_claude(ctx, answer, left):
    a, client, _ = await ask_delete(ctx)
    assert (await a.handle(ctx, answer)).text
    assert len(client.requests) == 2
    assert len(await records.get_recent(ctx)) == left


async def test_other_message_drops_the_request(ctx):
    a, client, _ = await ask_delete(ctx, say("Yangi mijozmi?"), say("Xo'p"))
    await a.handle(ctx, "Sardor bilan gaplashdim")
    await a.handle(ctx, "ha")  # bu endi boshqa savolga javob
    assert len(client.requests) == 4
    assert len(await records.get_recent(ctx)) == 1


# --- tool'lar ---


async def test_forward_text_and_attachment_reach_reply(ctx):
    r = await projects.create_project(ctx, client_name="Aziz", type="to'y", price=2_000_000)

    async def chart(run):
        run.reply.attachments.append(Attachment("a.png", b"png"))

    chart_tool = Tool("chart", "x", {"type": "object", "properties": {}}, chart)
    a, _ = agent(use(("draft_debt_message", {"project_id": r["project"]["id"]}), ("chart", {})),
                 say("Tayyor"), tools=[*TOOLS, chart_tool])
    reply = await a.handle(ctx, "Azizga qarz xabari yoz")
    assert reply.text == "Tayyor" and "2 000 000 so'm" in reply.forwards[0]
    assert reply.attachments[0].filename == "a.png"
    assert "2 000 000 so'm" in (await users.get_history(ctx))[0]["assistant"]


def test_tool_schemas():
    assert len({t.name for t in TOOLS}) == len(TOOLS)
    for tool in TOOLS:
        Draft202012Validator.check_schema(tool.schema)
        assert tool.schema["additionalProperties"] is False
        assert "user_id" not in json.dumps([tool.description, tool.schema])
        assert all(p.get("description") for p in tool.schema["properties"].values())


async def test_every_tool_runs_with_every_argument(ctx):
    """Sxemadagi har bir argument servis funksiyasiga mos kelishini tekshiradi."""
    r = await projects.create_project(ctx, client_name="Aziz", type="to'y", price=9_000_000)
    pid, cid = r["project"]["id"], r["project"]["client_id"]
    task = await planner.add_task(ctx, "x")
    rem = await planner.set_reminder(ctx, "x", "2026-12-20 10:00")
    await finance.add_expense(ctx, 1000, "ovqat")
    card = await pending.save_card(ctx, [(await pending.draft(ctx, {
        "op": "add", "kind": "expense", "values": {"amount": n, "category": "ovqat", "spent_on": "2026-12-12"},
    }))["operation"] for n in (1, 2)])
    card_id = (await pending.list_cards(ctx))[0]["id"]
    assert card["token"]
    day, shoot = "2026-12-12", {"shoot_date": "2026-12-20", "shoot_time": "10:00", "location": "x",
                                "price": 5, "deadline": "2026-12-25", "notes": "x"}
    gear = {"serial": "1", "price": 5, "holder": "x", "return_date": "2026-12-20", "notes": "x"}
    calls = [
        ("create_project", {"type": "klip", "client_name": "Olim", "client_phone": "1", "new_client": True,
                            "title": "x", "advance": 1, "advance_method": "naqd", **shoot}),
        ("create_project", {"type": "klip", "client_id": cid}),
        ("find_projects", {"query": "aziz", "client_id": cid, "status": "yangi", "type": "to'y", "active_only": True}),
        ("get_project", {"project_id": pid}),
        ("update_project", {"project_id": pid, "title": "y", "type": "to'y", "client_id": cid, **shoot,
                            "price": 9_000_000, "notes": None}),
        ("set_project_status", {"project_id": pid, "status": "montajda", "changed_on": day}),
        ("add_client", {"name": "Z", "phone": "1", "notes": "x", "force_new": True}),
        ("find_clients", {"query": "z"}),
        ("get_client_history", {"client_id": cid}),
        ("add_payment", {"project_id": pid, "amount": 5, "paid_on": day, "method": "karta", "notes": "x"}),
        ("add_expense", {"amount": 5, "category": "ovqat", "description": "x", "spent_on": day, "project_id": pid}),
        ("edit_card", {"card_id": card_id, "item": 1, "changes": {"amount": 3}}),
        ("edit_card", {"card_id": card_id, "item": 2, "remove": True}),
        ("get_debts", {}),
        ("draft_debt_message", {"project_id": pid}),
        ("get_summary", {"start": day, "end": day}),
        ("make_report_chart", {"start": day, "end": day}),
        ("export_excel", {}),
        ("get_schedule", {"start": day, "end": "2026-12-30"}),
        ("get_deadlines", {"within_days": 30}),
        ("get_shoot_checklist", {"day": "2026-12-20"}),
        ("add_equipment", {"name": "Sony", "category": "kamera", "status": "ijaraga olingan", **gear}),
        ("update_equipment", {"equipment_id": 1, "name": "S", "category": "kamera", "status": "ta'mirda",
                              **gear, "serial": None}),
        ("list_equipment", {"query": "s", "status": "ta'mirda", "category": "kamera"}),
        ("add_file_record", {"project_id": pid, "disk": "T7", "path": "/x", "size_gb": 1.5,
                             "has_backup": True, "delete_after": day}),
        ("find_files", {"query": "T7", "project_id": pid}),
        ("save_template", {"name": "narx", "body": "{mijoz}"}),
        ("get_template", {"name": "narx", "project_id": pid}),
        ("list_templates", {}),
        ("add_task", {"title": "x", "due_date": day, "due_time": "10:00", "project_id": pid}),
        ("complete_task", {"task_id": task["id"], "done": True}),
        ("list_tasks", {"include_done": True, "due_until": day}),
        ("set_reminder", {"text": "x", "remind_at": "2026-12-13 10:00"}),
        ("list_reminders", {}),
        ("cancel_reminder", {"reminder_id": rem["id"]}),
        ("get_recent_records", {"limit": 3, "kind": "expense"}),
        ("update_record", {"kind": "expense", "record_id": 1, "changes": {"amount": 54_000}}),
        ("delete_record", {"kind": "expense", "record_id": 1}),
        ("update_settings", {"name": "A", "tz": "Asia/Tashkent", "brief_time": "09:00", "brief_enabled": True, "calls_enabled": True,
                             "language": "ru", "modules": {"files": False}}),
    ]
    used: dict[str, set] = {}
    for name, args in calls:
        used.setdefault(name, set()).update(args)
    assert used == {t.name: set(t.schema["properties"]) for t in TOOLS}

    a, client = agent(use(*calls), say("ok"))
    await a.handle(ctx, "x")
    failures = [(c[0], r["content"]) for c, r in zip(calls, client.results(), strict=True) if r["is_error"]]
    assert failures == []


def test_serialize_drops_noise_and_marks_truncation():
    assert serialize({"id": 1, "user_id": 5, "notes": None, "debt": 0}) == '{"id": 1, "debt": 0}'
    big = json.loads(serialize([{"id": i} for i in range(60)]))
    assert big["jami"] == 60 and len(big["natija"]) == 50 and big["natija"][-1]["id"] == 59


async def test_real_sdk_accepts_request_and_maps_errors(ctx):
    """Haqiqiy SDK, soxta tarmoq: so'rov formati va xato matnlari."""
    bodies, status = [], 200

    def server(request):
        bodies.append(json.loads(request.content))
        if status != 200:
            return httpx2.Response(status, json={"type": "error", "error": {"type": "x", "message": "x"}})
        return httpx2.Response(200, json=say("Salom").to_dict())

    http = anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(server))
    async with anthropic.AsyncAnthropic(api_key="test", http_client=http, max_retries=0) as client:
        a = Agent(ClaudeProvider(client, "claude-sonnet-5-5"))
        assert (await a.handle(ctx, "salom")).text == "Salom"
        body = bodies[0]
        assert body["model"] == "claude-sonnet-5-5" and body["output_config"] == {"effort": "medium"}
        assert body["cache_control"] == {"type": "ephemeral"} and len(body["tools"]) == len(TOOLS) + 1  # qidiruv tool'i bilan
        for status, expected in ((401, "kaliti"), (429, "ko'p"), (529, "vaqtinchalik")):
            assert expected in (await a.handle(ctx, "x")).text
