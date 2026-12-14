"""AI provayderini almashtirish: haqiqiy OpenAI SDK, soxta tarmoq."""

import json

import anthropic
import httpx2
import openai
import pytest

from agent.loop import Agent
from agent.types import Image
from config import load_config
from llm.base import LLMError
from llm.claude import ClaudeProvider
from llm.gpt import OpenAIEmbedder, OpenAIProvider
from services import finance, planner


def reply(*output, **extra):
    return {
        "id": "r", "object": "response", "created_at": 1, "model": "m", "status": "completed", "output": list(output),
        "parallel_tool_calls": True, "tool_choice": "auto", "tools": [],
        "usage": {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2,
                  "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0}}, **extra,
    }


def text(value, kind="output_text"):
    part = {"type": kind, "text": value, "annotations": []} if kind == "output_text" else {"type": kind, "refusal": value}
    return {"type": "message", "id": "m", "role": "assistant", "status": "completed", "content": [part]}


def call(name, arguments, n=0):
    return {"type": "function_call", "id": f"f{n}", "call_id": f"c{n}", "name": name, "status": "completed",
            "arguments": arguments if isinstance(arguments, str) else json.dumps(arguments)}


def client(*script):
    bodies, script = [], list(script)

    def server(request):
        bodies.append(json.loads(request.content))
        step = script.pop(0)
        status, payload = step if isinstance(step, tuple) else (200, step)
        return httpx2.Response(status, json=payload)

    http = openai.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(server))
    return openai.AsyncOpenAI(api_key="test", http_client=http, max_retries=0), bodies


def gpt(*script):
    sdk, bodies = client(*script)
    return Agent(OpenAIProvider(sdk, "gpt-test")), bodies


async def test_whole_order_flow_on_openai(ctx):
    reasoning = {"type": "reasoning", "id": "rs", "summary": [], "encrypted_content": "sir"}
    a, bodies = gpt(
        reply(reasoning, call("add_task", {"title": "Albom"}),
              call("add_expense", {"amount": 45_000, "category": "transport"}, 1), call("add_task", "{chala", 2)),
        reply(text("Tekshiring")),
    )
    answer = await a.handle(ctx, "x")
    assert [c.kind for c in answer.confirmations] == ["card", "undo"] and len(await planner.list_tasks(ctx)) == 1
    await a.handle(ctx, "ha")
    assert (await finance.get_summary(ctx, ctx.today, ctx.today))["expense"] == 45_000
    first, second = bodies
    assert first["store"] is False and first["reasoning"] == {"effort": "medium"} and first["input"][0]["role"] == "developer"
    assert {t["type"] for t in first["tools"]} == {"function"} and len(first["tools"]) > 30
    kinds = [item.get("type", item.get("role")) for item in second["input"]]
    assert kinds == ["developer", "user", "reasoning", *["function_call"] * 3, *["function_call_output"] * 3]
    assert second["input"][2]["encrypted_content"] == "sir"
    assert second["input"][-1]["output"].startswith("XATO: ") and second["input"][-1]["call_id"] == "c2"


async def test_openai_history_and_image(ctx):
    a, bodies = gpt(reply(text("Salom")), reply(text("Chek")))
    await a.handle(ctx, "salom")
    await a.handle(ctx, "", image=Image(b"x", "image/png"))
    _, user, assistant, photo = bodies[1]["input"]
    assert (user["content"], assistant) == ("salom", {"role": "assistant", "content": "Salom"})
    assert photo["content"][0]["image_url"] == "data:image/png;base64,eA=="


@pytest.mark.parametrize("step,expected", [
    (reply(text("yo'q", "refusal")), "yordam bera olmayman"),
    (reply(status="incomplete", incomplete_details={"reason": "max_output_tokens"}), "uzilib"),
    (reply(status="failed"), "vaqtinchalik"),
    ((401, {"error": {"message": "x"}}), "kaliti"),
    ((429, {"error": {"message": "x"}}), "ko'p"),
    ((429, {"error": {"message": "x", "code": "insufficient_quota"}}), "mablag'"),
    ((500, {"error": {"message": "x"}}), "vaqtinchalik"),
])
async def test_openai_failures_are_explained(ctx, step, expected):
    a, _ = gpt(step)
    assert expected in (await a.handle(ctx, "x")).text


async def test_embedder_keeps_order():
    rows = [{"object": "embedding", "index": n, "embedding": [float(n)]} for n in (1, 0)]
    sdk, bodies = client({"object": "list", "data": rows, "model": "m", "usage": {"prompt_tokens": 1, "total_tokens": 1}},
                         (500, {"error": {"message": "x"}}))
    embedder = OpenAIEmbedder(sdk, "e", 1)
    assert await embedder.embed(["a", "b"]) == [[0.0], [1.0]] and bodies[0]["dimensions"] == 1
    with pytest.raises(LLMError):
        await embedder.embed(["a"])


def test_provider_comes_from_env(monkeypatch):
    monkeypatch.setattr("config.load_dotenv", lambda: None)
    for name in ("LLM_PROVIDER", "LLM_MODEL", "CLAUDE_MODEL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "a")
    monkeypatch.setenv("OPENAI_API_KEY", "o")

    def found(**env):
        with monkeypatch.context() as m:
            for name, value in env.items():
                m.setenv(name, value)
            c = load_config()
            return c.llm_provider, c.llm_model, c.llm_key

    assert found() == ("anthropic", "claude-sonnet-5-5", "a")
    assert found(CLAUDE_MODEL="eski") == ("anthropic", "eski", "a")  # eski .env o'zgarmasdan ishlaydi
    assert found(CLAUDE_MODEL="eski", LLM_MODEL="yangi")[1] == "yangi"
    assert found(CLAUDE_MODEL="eski", LLM_PROVIDER="OpenAI", LLM_MODEL="gpt") == ("openai", "gpt", "o")
    assert found(CLAUDE_MODEL="eski", LLM_PROVIDER="openai")[1] == ""  # Claude modeli OpenAI'ga ketmaydi
    with pytest.raises(SystemExit):
        found(LLM_PROVIDER="boshqa")


async def test_empty_claude_balance_is_named(ctx):
    http = anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(lambda _: httpx2.Response(400, json={
        "type": "error", "error": {"type": "invalid_request_error", "message": "Your credit balance is too low"}})))
    sdk = anthropic.AsyncAnthropic(api_key="test", http_client=http, max_retries=0)
    assert "mablag' tugagan" in (await Agent(ClaudeProvider(sdk, "m")).handle(ctx, "x")).text
