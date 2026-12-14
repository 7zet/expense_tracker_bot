"""Agent sikli: model -> tool'lar -> model -> yakuniy javob."""

import asyncio
import json
import logging
import time
from collections.abc import Sequence
from dataclasses import replace
from typing import Any
from weakref import WeakValueDictionary

from jsonschema import Draft202012Validator

from agent.prompt import RULES, dynamic_context
from agent.tools import TOOLS
from agent.types import Confirmation, Image, Reply, Run, Tool
from llm.base import Assistant, LLMError, LLMProvider, Message, ToolCall, ToolResult, ToolSpec, User
from services import pending, records, users
from services.context import Ctx
from services.errors import Ambiguous, ServiceError
from services.text import normalize, reading

log = logging.getLogger(__name__)

MAX_ITERATIONS = 10
MAX_ROWS = 50
MANY_TOOLS = 30  # bundan ko'p bo'lsa, kam ishlatiladigan bo'limlarnikini model kerak bo'lganda o'zi topadi
HIDDEN = frozenset({"user_id", "created_at", "updated_at", "name_key"})
YES = frozenset({"ha", "xa", "tasdiqlayman"})
DELETE_YES = YES | {"ha ochir", "xa ochir", "ochir"}
SAVE_YES = YES | {"ha saqla", "xa saqla", "saqla", "togri", "ha togri", "ok", "da", "yes"}
NO = frozenset({"yoq", "bekor", "bekor qil"})
DELETE_NO = NO | {"yoq ochirma", "ochirma"}
SAVE_NO = NO | {"yoq saqlama", "saqlama"}
EDIT_HINT = "Nimani o'zgartiramiz? Masalan: \"54 ming edi\", \"kecha bo'lgan\" yoki \"ikkinchisini olib tashla\"."
PRESSED = {  # tugma bosilgani tarixda shunday ko'rinadi
    "delete": "Ha, o'chir", "keep": "Yo'q", "save": "✅ Saqlash", "edit": "✏️ Tahrirlash",
    "drop": "❌ Bekor", "undo": "↩️ Bekor qilish",
}


# Tarixda ham qoladi: rasmning o'zi saqlanmaydi, lekin model u bo'lganini biladi
IMAGE_NOTE = "[rasm yuborildi]"
VOICE_NOTE = "[ovozdan yozildi]"


class AgentFailure(Exception):
    """Sikl yakuniga yetmadi. Matni foydalanuvchiga ko'rsatiladi."""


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
    def __init__(self, llm: LLMProvider, *, tools: Sequence[Tool] = TOOLS):
        self._llm = llm
        self._all = tools
        self._validators = {t.name: Draft202012Validator(t.schema) for t in tools}
        self._locks: WeakValueDictionary[int, asyncio.Lock] = WeakValueDictionary()

    def _tools(self, ctx: Ctx) -> dict[str, Tool]:
        """Faqat foydalanuvchi yoqqan bo'limlarniki."""
        return {t.name: t for t in self._all if not t.module or ctx.has(t.module)}

    async def handle(
        self, ctx: Ctx, text: str, *, image: Image | None = None, voice: bool = False
    ) -> Reply:
        """Bitta foydalanuvchi xabari. Doim bo'sh bo'lmagan javob qaytaradi.
        image bo'lsa text uning izohi (bo'sh bo'lishi mumkin); voice: matn ovozdan olingan."""
        answer = "" if image else text
        hint = reading(text)
        if image:
            text = f"{IMAGE_NOTE} {text}".strip()
        elif voice:
            text = f"{VOICE_NOTE} {text}"
        lock = self._locks.setdefault(ctx.user_id, asyncio.Lock())
        async with lock:
            reply = await self._answer_confirmation(ctx, answer)
            if reply is None:
                message = f"{text}\n\n[o'qilishi: {hint}]" if hint else text
                reply = await self._run(ctx, message, image)
            # Alohida yuborilgan matnlar ham tarixga kiradi: "yumshoqroq yoz" desa tushunsin
            await users.save_exchange(ctx, text, "\n\n".join([reply.text, *reply.forwards]))
            return reply

    async def decide(self, ctx: Ctx, action: str, token: str) -> Reply:
        """Tugma bosilganda. Natija tarixga yoziladi, keyingi suhbat undan xabardor bo'ladi."""
        lock = self._locks.setdefault(ctx.user_id, asyncio.Lock())
        async with lock:
            reply = await self._settle(ctx, action, token)
            await users.save_exchange(ctx, PRESSED[action], reply.text)
            return reply

    async def _settle(self, ctx: Ctx, action: str, token: str) -> Reply:
        match action:
            case "delete":
                try:
                    return Reply(f"🗑 O'chirildi. {await records.confirm_delete(ctx, token)}")
                except ServiceError as error:
                    return Reply(f"O'chirilmadi: {error}")
            case "keep":
                await records.cancel_delete(ctx, token)
                return Reply("Xo'p, o'chirmadim.")
            case "save":
                return await self._save_card(ctx, token)
            case "drop":
                found = await pending.drop_card(ctx, token)
                return Reply("Xo'p, saqlamadim." if found else "Bu karta allaqachon hal qilingan.")
            case "edit":
                found = any(card["token"] == token for card in await pending.list_cards(ctx))
                return Reply(EDIT_HINT if found else "Bu karta allaqachon hal qilingan yoki yangilangan.")
            case "undo":
                try:
                    return Reply(f"↩️ Bekor qilindi:\n{await pending.undo(ctx, token)}")
                except ServiceError as error:
                    return Reply(f"Bekor qilinmadi: {error}.")
        raise ValueError(action)

    async def _save_card(self, ctx: Ctx, token: str) -> Reply:
        try:
            saved = await pending.confirm_card(ctx, token)
        except ServiceError as error:
            # Masalan loyiha o'chirilgan: bu karta endi hech qachon saqlanmaydi, osilib qolmasin
            await pending.drop_card(ctx, token)
            return Reply(f"Saqlanmadi: {error}.")
        lines = [f"✅ {line}" for line in saved["lines"]]
        return Reply(
            "\n".join([*lines, *saved["balances"]]), screens={f"/projects/{p}" for p in saved["projects"]}
        )

    async def _answer_confirmation(self, ctx: Ctx, text: str) -> Reply | None:
        """Tasdiqni model emas, foydalanuvchining aniq javobi beradi: tugma yoki yozilgan "ha".

        O'chirish so'rovi boshqa har qanday xabarda bekor bo'ladi, aks holda keyingi savolga berilgan
        "ha" yozuvni o'chirib yuborishi mumkin. Pul kartasi esa tugma bosilguncha turadi, lekin yozilgan
        "ha" faqat eng oxirgi javobda ko'rsatilgan kartaga tegishli."""
        deletes = await records.pending_deletes(ctx)
        last = await users.last_exchange_at(ctx)
        cards = [card for card in await pending.list_cards(ctx) if card["created_at"] == last]
        answer = normalize(text)
        replies = []
        for item in deletes:
            if answer in DELETE_YES:
                replies.append(await self._settle(ctx, "delete", item["token"]))
            else:
                await records.cancel_delete(ctx, item["token"])
        if deletes and answer in DELETE_NO:
            replies.append(Reply("Xo'p, o'chirmadim."))
        for card in cards:
            if answer in SAVE_YES:
                replies.append(await self._settle(ctx, "save", card["token"]))
            elif answer in SAVE_NO:
                replies.append(await self._settle(ctx, "drop", card["token"]))
        if not replies:
            return None
        return Reply("\n".join(r.text for r in replies), screens=set().union(*(r.screens for r in replies)))

    async def _run(self, ctx: Ctx, text: str, image: Image | None) -> Reply:
        run = Run(ctx)
        saved: list[str] = []
        try:
            run.reply.text = await self._loop(run, text, image, saved)
        except AgentFailure as error:
            run.reply.text = str(error)
        except LLMError as error:
            log.exception("ai xatosi user=%s", ctx.user_id)
            run.reply.text = str(error)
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
        await self._attach_buttons(replace(ctx, journal=None), run)
        run.reply.text = run.reply.text.strip()
        return run.reply

    async def _attach_buttons(self, ctx: Ctx, run: Run) -> None:
        """Javob ostiga pul kartasi, o'chirish savoli va "Bekor qilish" tugmasini qo'shadi.
        Sikl xato bilan uzilgan bo'lsa ham: tayyorlangan karta yo'qolmaydi."""
        reply = run.reply
        if reply.confirmations:
            items = "\n".join(f"• {c.description}" for c in reply.confirmations)
            reply.text += f"\n\n🗑 O'chirilsinmi?\n{items}"
        cards = [card for card in run.cards.values() if card]
        if run.operations:
            cards.append(await pending.save_card(ctx, run.operations))
        for number, card in enumerate(cards, 1):
            title = f"💰 {number}-karta. Saqlaymizmi?" if len(cards) > 1 else "💰 Saqlaymizmi?"
            reply.text += f"\n\n{title}\n{card['description']}"
            reply.confirmations.append(Confirmation(card["token"], card["description"], "card"))
        try:
            undo = await pending.save_undo(ctx, run.journal)
        except Exception:
            log.exception("bekor qilish tugmasi tayyorlanmadi user=%s", ctx.user_id)  # yozuvning o'zi saqlangan
            return
        if undo:
            reply.confirmations.append(Confirmation(undo["token"], undo["description"], "undo"))

    async def _loop(self, run: Run, text: str, image: Image | None, saved: list[str]) -> str:
        ctx = run.ctx
        settings = await users.get_settings(ctx)
        context = dynamic_context(
            ctx, settings["name"], language=settings["language"],
            cards=await pending.list_cards(ctx) if ctx.has("finance") else [],
        )
        tools = self._tools(ctx)
        specs = [
            ToolSpec(t.name, t.description, t.schema, deferred=t.rare and len(tools) > MANY_TOOLS)
            for t in tools.values()
        ]
        messages: list[Message] = []
        for exchange in await users.get_history(ctx):
            messages += [User(exchange["user"]), Assistant(exchange["assistant"])]
        messages.append(User(text, image))

        for step in range(1, MAX_ITERATIONS + 1):
            turn = await self._llm.complete(rules=RULES, context=context, tools=specs, messages=messages)
            log.info("ai user=%s step=%s stop=%s %s", ctx.user_id, step, turn.stop, turn.usage)
            if turn.stop == "refusal":
                raise AgentFailure("Bu so'rovga yordam bera olmayman. Boshqacha yozib ko'ring.")
            if turn.stop == "length":
                # Oxirgi tool chaqiruvi chala bo'lishi mumkin, shuning uchun bajarilmaydi
                raise AgentFailure("Javob juda uzun chiqib uzilib qoldi. So'rovni bo'lib yozib ko'ring.")
            messages.append(turn)
            if turn.calls:
                messages.append([await self._execute(run, tools, call, saved) for call in turn.calls])
            elif turn.stop == "done":
                if turn.text or run.operations or any(run.cards.values()):
                    return turn.text  # karta bo'lsa, matnsiz ham javob bo'sh emas
                return "✅ Tayyor." if saved else "Tushunmadim, boshqacha yozib ko'ring."
        raise AgentFailure("Bu so'rov juda ko'p qadam talab qildi. Uni bo'lib yozib ko'ring.")

    async def _execute(self, run: Run, tools: dict[str, Tool], call: ToolCall, saved: list[str]) -> ToolResult:
        started = time.monotonic()
        tool = tools.get(call.name)
        failed = True
        if tool is None:
            content = f"Bunday tool yo'q: {call.name}"
        elif error := next(iter(self._validators[call.name].iter_errors(call.input)), None):
            content = f"Noto'g'ri argument {'.'.join(map(str, error.path))}: {error.message}"
        else:
            run.ctx = replace(run.ctx, journal=[])  # xato bo'lsa, o'zgarishlar ham jurnalga kirmaydi
            try:
                result = await tool.handler(run, **call.input)
                content = serialize(result)
                run.reply.screens |= _screens(call.name, call.input, result)
                failed = False
                if tool.saved and run.ctx.journal:
                    saved.append(tool.saved)
                run.journal += run.ctx.journal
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
        return ToolResult(call.id, content, failed)
