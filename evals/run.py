"""Haqiqiy AI bilan tekshiruv: buyruqlar vaqtinchalik bazada bajariladi va bazaning holati solishtiriladi.
Har bir ishga tushirish AI hisobidan pul sarflaydi. Haqiqiy baza va Telegram ishlatilmaydi.

    uv run python -m evals.run            # hammasi
    uv run python -m evals.run karta      # nomida "karta" borlari"""

import asyncio
import logging
import sys
import tempfile
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path

from agent.loop import Agent
from agent.types import Reply
from config import load_config
from db.database import Database
from db.migrate import migrate
from llm.factory import open_provider
from services import assets, clients, finance, pending, planner, projects, users
from services.context import Ctx
from services.users import open_context
from tests.conftest import create_database
from tests.conftest import server as postgres

type Case = Callable[["Chat"], Awaitable[None]]
CASES: dict[str, Case] = {}


class Chat:
    """Bitta foydalanuvchi bilan suhbat. Vaqt har xabarda haqiqiy, "ha" oxirgi kartaga tegishli bo'lishi uchun."""

    def __init__(self, db: Database, agent: Agent, user_id: int):
        self.db, self.agent, self.user_id, self.log = db, agent, user_id, []

    async def ctx(self) -> Ctx:
        return await open_context(self.db, self.user_id, datetime.now(UTC), name="Ali")

    async def say(self, text: str) -> Reply:
        reply = await self.agent.handle(await self.ctx(), text)
        self.log.append(f"  👤 {text}\n  🤖 " + reply.text.replace("\n", "\n     "))
        return reply

    async def spent(self) -> int:
        ctx = await self.ctx()
        return (await finance.get_summary(ctx, "2020-01-01", ctx.today))["expense"]


def case(function: Case) -> Case:
    CASES[function.__name__] = function
    return function


@case
async def karta_bir_nechta_harajat(chat: Chat) -> None:
    reply = await chat.say("Bugun taksiga 45 ming, xotira kartaga 180 ming ketdi")
    assert [c.kind for c in reply.confirmations] == ["card"] and await chat.spent() == 0
    await chat.say("ha")
    assert await chat.spent() == 225_000


@case
async def karta_tuzatish(chat: Chat) -> None:
    await chat.say("taksiga 45 ming, obedga 30 ming ketdi")
    await chat.say("taksi 54 ming edi")
    cards = await pending.list_cards(await chat.ctx())
    assert len(cards) == 1 and len(cards[0]["payload"]["operations"]) == 2
    await chat.say("ha")
    assert await chat.spent() == 84_000


@case
async def buyurtma_avans_bilan(chat: Chat) -> None:
    reply = await chat.say("Aziz akaning to'yi 20-dekabr, Chilonzorda, 5 mln, 1.5 mln avans berdi")
    assert {c.kind for c in reply.confirmations} == {"card", "undo"}
    await chat.say("ha")
    assert (await finance.get_debts(await chat.ctx()))["total"] == 3_500_000


@case
async def saqlangan_harajatni_tuzatish(chat: Chat) -> None:
    await finance.add_expense(await chat.ctx(), 45_000, "transport", description="taksi")
    reply = await chat.say("yo'q, taksi 45 emas 54 ming edi")
    assert [c.kind for c in reply.confirmations] == ["card"] and await chat.spent() == 45_000
    await chat.say("ha")
    assert await chat.spent() == 54_000


@case
async def kirillcha_va_qisqartma(chat: Chat) -> None:
    await chat.say("Нодира опа клип заказ қилди, 3 млн")
    found = await clients.find_clients(await chat.ctx())
    assert len(found) == 1 and found[0]["name"].isascii() and "nodira" in found[0]["name"].lower()
    await chat.say("mn bgn taksiga 20 ming brdim")
    await chat.say("ҳа")
    assert await chat.spent() == 20_000


@case
async def ruscha_javob(chat: Chat) -> None:
    await chat.say("отвечай мне на русском")
    assert (await users.get_settings(await chat.ctx()))["language"] == "ru"
    reply = await chat.say("сколько мне должны?")
    assert any("а" <= ch <= "я" for ch in reply.text.lower())


@case
async def vazifa_darhol_saqlanadi(chat: Chat) -> None:
    reply = await chat.say("Nodiraga qo'ng'iroq qilishni vazifaga qo'sh")
    assert [c.kind for c in reply.confirmations] == ["undo"] and len(await planner.list_tasks(await chat.ctx())) == 1


@case
async def kam_ishlatiladigan_bolim_topiladi(chat: Chat) -> None:
    await projects.create_project(await chat.ctx(), client_name="Aziz", type="to'y")
    await chat.say("Sony A7 IV kameram bor, ro'yxatga qo'sh")
    assert len(await assets.list_equipment(await chat.ctx())) == 1
    await chat.say("Azizning to'yi Samsung T7 diskida turibdi")
    assert len(await assets.find_files(await chat.ctx())) == 1


@case
async def ochirilgan_bolim(chat: Chat) -> None:
    await chat.say("texnika bo'limini o'chirib qo'y")
    assert not (await chat.ctx()).has("equipment")
    reply = await chat.say("Sony kameram bor, texnikaga qo'sh")
    assert await assets.list_equipment(await chat.ctx()) == [] and reply.text


@case
async def loyiha_yoq_tolov(chat: Chat) -> None:
    reply = await chat.say("Sardor 2 mln berdi")
    assert reply.confirmations == [] and "?" in reply.text


async def run(url: str, folder: Path, only: str) -> int:
    await asyncio.to_thread(migrate, url, folder, datetime.now(UTC))
    config, failed = load_config(), 0
    async with Database(url) as db, open_provider(config.llm_provider, config.llm_model, config.llm_key) as llm:
        usage: list[str] = []
        complete = llm.complete

        async def counted(**kwargs: object) -> object:
            turn = await complete(**kwargs)
            usage.append(turn.usage)
            return turn

        llm.complete = counted
        agent = Agent(llm)
        for number, (name, check) in enumerate(CASES.items(), 1):
            if only not in name:
                continue
            chat = Chat(db, agent, number)
            try:
                await check(chat)
                print(f"✅ {name}")
            except AssertionError as error:
                failed += 1
                print(f"❌ {name} {error}")
            print("\n".join(chat.log), flush=True)
        totals: dict[str, int] = {}
        for part in " ".join(usage).split():
            key, value = part.split("=")
            totals[key] = totals.get(key, 0) + int(value if value != "None" else 0)
        print(f"\n{config.llm_provider} {config.llm_model}: {len(usage)} so'rov, {totals}, yiqildi: {failed}")
    return failed


def main() -> None:
    logging.basicConfig(level=logging.WARNING)
    running = postgres.__wrapped__()
    url = next(running)
    try:
        with tempfile.TemporaryDirectory() as folder:
            failed = asyncio.run(run(create_database(url, "evals"), Path(folder), (sys.argv[1:] or [""])[0]))
    finally:
        next(running, None)
    sys.exit(bool(failed))


if __name__ == "__main__":
    main()
