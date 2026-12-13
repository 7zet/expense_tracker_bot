"""Agent sikli: Claude -> tool'lar -> Claude -> yakuniy javob."""

import asyncio
import base64
import json
import logging
import time
from collections.abc import Sequence
from typing import Any
from weakref import WeakValueDictionary

import anthropic
from jsonschema import Draft202012Validator

from agent.prompt import RULES, dynamic_context
from agent.tools import TOOLS
from agent.types import Image, Reply, Run, Tool
from services import records, users
from services.context import Ctx
from services.errors import Ambiguous, ServiceError
from services.text import normalize

log = logging.getLogger(__name__)

MAX_ITERATIONS = 10
MAX_TOKENS = 16_000
MAX_ROWS = 50
CACHE = {"type": "ephemeral"}
HIDDEN = frozenset({"user_id", "created_at", "updated_at", "name_key"})
YES = frozenset({"ha", "xa", "ha ochir", "xa ochir", "ochir", "tasdiqlayman"})
NO = frozenset({"yoq", "yoq ochirma", "ochirma", "bekor", "bekor qil"})


# Tarixda ham qoladi: rasmning o'zi saqlanmaydi, lekin model u bo'lganini biladi
IMAGE_NOTE = "[rasm yuborildi]"
VOICE_NOTE = "[ovozdan yozildi]"


class AgentFailure(Exception):
    """Sikl yakuniga yetmadi. Matni foydalanuvchiga ko'rsatiladi."""


def make_client(api_key: str) -> anthropic.AsyncAnthropic:
    return anthropic.AsyncAnthropic(api_key=api_key, timeout=90.0, max_retries=2)


def _with_image(text: str, image: Image) -> list[dict]:
    data = base64.standard_b64encode(image.data).decode()
    source = {"type": "base64", "media_type": image.media_type, "data": data}
    return [{"type": "image", "source": source}, {"type": "text", "text": text}]


def _compact(value: Any) -> Any:
    """Modelga keraksiz ustun va bo'sh maydonlarni olib tashlaydi (token tejaydi)."""
    if isinstance(value, dict):
        return {k: _compact(v) for k, v in value.items() if v is not None and k not in HIDDEN}
    if isinstance(value, list):
        return [_compact(v) for v in value]
    return value


def _screens(name: str, values: dict, result: Any) -> set[str]:
    """Tool qaysi ilova ekraniga tegishli: bitta loyiha sahifasi yoki qarzlar."""
    if name == "get_debts":
        return {"/finance?tab=debts"}
    project = result.get("project") if isinstance(result, dict) else None
    project_id = project["id"] if isinstance(project, dict) else values.get("project_id")
    return {f"/projects/{project_id}"} if project_id else set()


def serialize(result: Any) -> str:
    if isinstance(result, list) and len(result) > MAX_ROWS:
        result = {
            "jami": len(result),
            "eslatma": f"faqat oxirgi {MAX_ROWS} tasi ko'rsatildi, aniqroq filtr bering",
            "natija": result[-MAX_ROWS:],
        }
    return json.dumps(_compact(result), ensure_ascii=False)


class Agent:
    def __init__(self, client: Any, model: str, *, effort: str = "medium", tools: Sequence[Tool] = TOOLS):
        self._client = client
        self._model = model
        self._effort = effort
        self._tools = {t.name: t for t in tools}
        self._definitions = [t.definition() for t in tools]
        self._validators = {t.name: Draft202012Validator(t.schema) for t in tools}
        self._locks: WeakValueDictionary[int, asyncio.Lock] = WeakValueDictionary()

    async def handle(
        self, ctx: Ctx, text: str, *, image: Image | None = None, voice: bool = False
    ) -> Reply:
        """Bitta foydalanuvchi xabari. Doim bo'sh bo'lmagan javob qaytaradi.
        image bo'lsa text uning izohi (bo'sh bo'lishi mumkin); voice: matn ovozdan olingan."""
        if image:
            text = f"{IMAGE_NOTE} {text}".strip()
        elif voice:
            text = f"{VOICE_NOTE} {text}"
        lock = self._locks.setdefault(ctx.user_id, asyncio.Lock())
        async with lock:
            answer = "" if image else text.removeprefix(VOICE_NOTE)
            reply = await self._answer_confirmation(ctx, answer)
            if reply is None:
                reply = await self._run(ctx, text, image)
            # Alohida yuborilgan matnlar ham tarixga kiradi: "yumshoqroq yoz" desa tushunsin
            await users.save_exchange(ctx, text, "\n\n".join([reply.text, *reply.forwards]))
            return reply

    async def decide(self, ctx: Ctx, token: str, approved: bool) -> str:
        """O'chirish tugmasi bosilganda. Natija tarixga yoziladi, keyingi suhbat undan xabardor bo'ladi."""
        lock = self._locks.setdefault(ctx.user_id, asyncio.Lock())
        async with lock:
            text = await self._settle(ctx, token) if approved else "Xo'p, o'chirmadim."
            if not approved:
                await records.cancel_delete(ctx, token)
            await users.save_exchange(ctx, "Ha, o'chir" if approved else "Yo'q", text)
            return text

    async def _settle(self, ctx: Ctx, token: str) -> str:
        try:
            return f"🗑 O'chirildi. {await records.confirm_delete(ctx, token)}"
        except ServiceError as error:
            return f"O'chirilmadi: {error}"

    async def _answer_confirmation(self, ctx: Ctx, text: str) -> Reply | None:
        """O'chirishni model emas, foydalanuvchining shu zahoti bergan aniq javobi tasdiqlaydi.
        Boshqa har qanday xabar so'rovni bekor qiladi, aks holda keyingi savolga berilgan "ha"
        adashib yozuvni o'chirib yuborishi mumkin."""
        pending = await records.pending_deletes(ctx)
        if not pending:
            return None
        answer = normalize(text)
        if answer not in YES:
            for item in pending:
                await records.cancel_delete(ctx, item["token"])
            return Reply("Xo'p, o'chirmadim.") if answer in NO else None
        return Reply("\n".join([await self._settle(ctx, item["token"]) for item in pending]))

    async def _run(self, ctx: Ctx, text: str, image: Image | None) -> Reply:
        run = Run(ctx)
        saved: list[str] = []
        try:
            run.reply.text = await self._loop(run, text, image, saved)
        except AgentFailure as error:
            run.reply.text = str(error)
        except anthropic.APIError as error:
            log.exception("claude xatosi user=%s", ctx.user_id)
            run.reply.text = _api_error_text(error)
        except Exception:
            log.exception("agent xatosi user=%s", ctx.user_id)
            run.reply.text = "Kutilmagan xato yuz berdi. Birozdan keyin qayta urinib ko'ring."
        else:
            saved.clear()
        if saved:
            run.reply.text += (
                f"\n\n⚠️ Uzilishdan oldin saqlangani: {', '.join(saved)}. "
                "Qayta yozishdan oldin \"oxirgi yozuvlarni ko'rsat\" deb tekshiring."
            )
        if run.reply.confirmations:
            items = "\n".join(f"• {c.description}" for c in run.reply.confirmations)
            run.reply.text += f"\n\n🗑 O'chirilsinmi?\n{items}"
        run.reply.text = run.reply.text.strip()
        return run.reply

    async def _loop(self, run: Run, text: str, image: Image | None, saved: list[str]) -> str:
        ctx = run.ctx
        settings = await users.get_settings(ctx)
        # Birinchi blok hamma uchun bir xil: tools bilan birga keshlanadi. Ikkinchisi o'zgaruvchan.
        system = [
            {"type": "text", "text": RULES, "cache_control": CACHE},
            {"type": "text", "text": dynamic_context(ctx, settings["name"])},
        ]
        messages: list[dict] = []
        for exchange in await users.get_history(ctx):
            messages.append({"role": "user", "content": exchange["user"]})
            messages.append({"role": "assistant", "content": exchange["assistant"]})
        messages.append({"role": "user", "content": _with_image(text, image) if image else text})

        for step in range(1, MAX_ITERATIONS + 1):
            response = await self._client.messages.create(
                model=self._model,
                max_tokens=MAX_TOKENS,
                system=system,
                tools=self._definitions,
                messages=messages,
                output_config={"effort": self._effort},
                cache_control=CACHE,  # sikl ichida o'sib boruvchi suhbat uchun
            )
            usage = response.usage
            log.info(
                "claude user=%s step=%s stop=%s in=%s cache_read=%s cache_write=%s out=%s",
                ctx.user_id, step, response.stop_reason, usage.input_tokens,
                usage.cache_read_input_tokens, usage.cache_creation_input_tokens, usage.output_tokens,
            )
            if response.stop_reason == "refusal":
                raise AgentFailure("Bu so'rovga yordam bera olmayman. Boshqacha yozib ko'ring.")
            if response.stop_reason not in ("tool_use", "end_turn", "stop_sequence"):
                # max_tokens: oxirgi tool chaqiruvi chala bo'lishi mumkin, shuning uchun bajarilmaydi
                raise AgentFailure("Javob juda uzun chiqib uzilib qoldi. So'rovni bo'lib yozib ko'ring.")
            calls = [b for b in response.content if b.type == "tool_use"]
            if not calls:
                answer = "".join(b.text for b in response.content if b.type == "text").strip()
                if answer:
                    return answer
                return "✅ Tayyor." if saved else "Tushunmadim, boshqacha yozib ko'ring."
            # Thinking bloklari ham o'zgarishsiz qaytariladi, barcha natijalar bitta xabarda
            messages.append({"role": "assistant", "content": response.content})
            results = [await self._execute(run, call, saved) for call in calls]
            messages.append({"role": "user", "content": results})
        raise AgentFailure("Bu so'rov juda ko'p qadam talab qildi. Uni bo'lib yozib ko'ring.")

    async def _execute(self, run: Run, call: Any, saved: list[str]) -> dict:
        started = time.monotonic()
        tool = self._tools.get(call.name)
        failed = True
        if tool is None:
            content = f"Bunday tool yo'q: {call.name}"
        elif error := next(iter(self._validators[call.name].iter_errors(call.input)), None):
            content = f"Noto'g'ri argument {'.'.join(map(str, error.path))}: {error.message}"
        else:
            try:
                result = await tool.handler(run, **call.input)
                content = serialize(result)
                run.reply.screens |= _screens(call.name, call.input, result)
                failed = False
                if tool.saved:
                    saved.append(tool.saved)
            except Ambiguous as error:
                content = json.dumps(
                    {"xato": str(error), "nomzodlar": _compact(error.candidates)}, ensure_ascii=False
                )
            except ServiceError as error:
                content = str(error)
            except Exception:
                log.exception("tool xatosi user=%s tool=%s", run.ctx.user_id, call.name)
                content = "Ichki xato: amal bajarilmadi"
        log.info(
            "tool user=%s name=%s ok=%s ms=%d",
            run.ctx.user_id, call.name, not failed, (time.monotonic() - started) * 1000,
        )
        log.debug("tool name=%s input=%s result=%s", call.name, call.input, content)
        return {"type": "tool_result", "tool_use_id": call.id, "content": content, "is_error": failed}


def _api_error_text(error: anthropic.APIError) -> str:
    if isinstance(error, anthropic.AuthenticationError | anthropic.PermissionDeniedError):
        return "Claude API kaliti ishlamayapti. Bot egasi sozlamalarni tekshirishi kerak."
    if isinstance(error, anthropic.RateLimitError):
        return "Hozir so'rovlar ko'p, bir daqiqadan keyin qayta yozing."
    if isinstance(error, anthropic.APIConnectionError):
        return "AI xizmatiga ulanib bo'lmadi. Birozdan keyin qayta yozing."
    return "AI xizmatida vaqtinchalik xato. Birozdan keyin qayta yozing."
