"""Tasdiq kutayotgan pul yozuvlari (karta) va saqlangan amalni qaytarib olish.

Holat bazada turadi: bot qayta ishga tushsa ham xabardagi tugmalar ishlaydi. Token faqat tugmada
bo'ladi, modelga berilmaydi: tasdiqni faqat foydalanuvchi bera oladi."""

import secrets
from datetime import timedelta
from typing import Any

from db import crud, queries
from db.database import Connection
from services import audit, fields, projects, records
from services.context import Ctx, utc_iso
from services.errors import Conflict, InvalidInput, NotFound
from services.text import human_date, money

CARD, UNDO = "card", "undo"
CARD_TTL = timedelta(days=30)
UNDO_TTL = timedelta(hours=24)
MONEY = ("payment", "expense")


def _token() -> str:
    return secrets.token_urlsafe(12)


# --- pul kartasi ---


def _detail(ctx: Ctx, kind: str, row: dict, project: dict | None) -> str:
    """Saqlashdan oldin tekshirish uchun hamma muhim maydon: summa, nimaga, sana, loyiha."""
    day = row["paid_on" if kind == "payment" else "spent_on"]
    parts = [money(row["amount"])]
    title = project["title"] if project else None
    if kind == "expense":
        about = row.get("description")
        parts.append(f"{about} ({row['category']})" if about else row["category"])
    else:
        parts.append(title)
    parts.append(human_date(day, year=day[:4] != str(ctx.today.year)))
    parts += [title, None] if kind == "expense" else [row.get("method"), row.get("notes")]
    return ", ".join(p for p in parts if p)


async def _check(conn: Connection, ctx: Ctx, operation: dict) -> dict:
    """Qiymatlarni tekshiradi va kartadagi qatorni tuzadi. Hech narsa saqlamaydi."""
    kind = operation["kind"]
    if kind not in MONEY:
        raise InvalidInput("Karta faqat to'lov va harajat uchun")
    label = fields.KINDS[kind].label

    async def project_of(row: dict) -> dict | None:
        return await projects.load(conn, ctx, row["project_id"]) if row.get("project_id") else None

    if operation["op"] == "add":
        values = {k: v for k, v in fields.clean(ctx, kind, operation["values"]).items() if v is not None}
        text = f"{label}: {_detail(ctx, kind, values, await project_of(values))}"
        return {"op": "add", "kind": kind, "values": values, "text": text}
    if not operation["changes"]:
        raise InvalidInput("O'zgartirish uchun hech narsa berilmadi")
    old = await records.require(conn, ctx, kind, operation["record_id"])
    changes = fields.clean(ctx, kind, operation["changes"], partial=True)
    new = {**old, **changes}
    before, after = [_detail(ctx, kind, row, await project_of(row)) for row in (old, new)]
    return {
        "op": "update", "kind": kind, "record_id": old["id"], "changes": changes,
        "expected": old["updated_at"], "text": f"{label} #{old['id']}: {before} → {after}",
    }


async def draft(ctx: Ctx, operation: dict, others: list[dict] | None = None) -> dict:
    """Bitta yozuvni kartaga tayyorlaydi. others: shu kartadagi oldingi yozuvlar (qarz hisobi uchun).
    Natija: operation va unga qo'shimcha loyiha hisobi."""
    async with ctx.db.read() as conn:
        checked = await _check(conn, ctx, operation)
        result: dict[str, Any] = {"operation": checked}
        if checked["op"] == "add" and checked["kind"] == "payment":
            project = await projects.load(conn, ctx, checked["values"]["project_id"])
            paid = project["paid"] + sum(
                o["values"]["amount"] for o in [*(others or []), checked]
                if o["op"] == "add" and o["kind"] == "payment" and o["values"]["project_id"] == project["id"]
            )
            if project["price"] is not None:
                result["debt_after"] = max(project["price"] - paid, 0)
                result["overpaid"] = max(paid - project["price"], 0)
    return result


def _describe(operations: list[dict]) -> str:
    if len(operations) == 1:
        return operations[0]["text"]
    return "\n".join(f"{i}. {o['text']}" for i, o in enumerate(operations, 1))


def _card_row(ctx: Ctx, operations: list[dict]) -> dict:
    return {
        "token": _token(), "description": _describe(operations), "payload": {"operations": operations},
        "created_at": ctx.stamp, "expires_at": utc_iso(ctx.now + CARD_TTL),
    }


async def save_card(ctx: Ctx, operations: list[dict]) -> dict:
    row = {**_card_row(ctx, operations), "action": CARD, "kind": "money", "record_id": None}
    async with ctx.transaction() as conn:
        await queries.drop_expired_pending(conn, ctx.stamp)
        await queries.add_pending(conn, ctx.user_id, row)
    return {"token": row["token"], "description": row["description"]}


async def list_cards(ctx: Ctx) -> list[dict]:
    async with ctx.db.read() as conn:
        return await queries.list_pending(conn, ctx.user_id, CARD, ctx.stamp)


async def revise_card(
    ctx: Ctx, card_id: int, item: int, *, changes: dict | None = None, remove: bool = False
) -> dict | None:
    """Kartadagi item-yozuvni o'zgartiradi yoki olib tashlaydi. None: kartada hech narsa qolmadi."""
    if bool(changes) == remove:
        raise InvalidInput("changes yoki remove dan bittasi kerak")
    async with ctx.transaction() as conn:
        card = next((c for c in await queries.list_pending(conn, ctx.user_id, CARD, ctx.stamp)
                     if c["id"] == card_id), None)
        if card is None:
            raise NotFound(f"Karta {card_id} topilmadi: u saqlangan yoki bekor qilingan")
        operations = card["payload"]["operations"]
        if not 1 <= item <= len(operations):
            raise InvalidInput(f"Kartada {len(operations)} ta yozuv bor")
        if remove:
            operations.pop(item - 1)
            if not operations:
                await queries.drop_pending(conn, ctx.user_id, CARD, card["token"])
                return None
        else:
            old = operations[item - 1]
            key = "values" if old["op"] == "add" else "changes"
            operations[item - 1] = await _check(conn, ctx, {**old, key: {**old[key], **changes}})
        row = _card_row(ctx, operations)
        await queries.replace_pending(conn, ctx.user_id, card_id, row)
    return {"token": row["token"], "description": row["description"]}


async def confirm_card(ctx: Ctx, token: str) -> dict:
    """Kartadagi hamma yozuvni bitta tranzaksiyada saqlaydi. Ikkinchi bosish NotFound beradi.
    Natija: saqlangan yozuvlar qatorlari va tegilgan loyihalar."""
    lines, touched = [], {}
    async with ctx.transaction() as conn:
        card = await queries.get_pending(conn, ctx.user_id, CARD, token, ctx.stamp)
        if card is None:
            raise NotFound("bu karta allaqachon hal qilingan yoki yangisi bilan almashgan")
        await queries.drop_pending(conn, ctx.user_id, CARD, token)
        for op in card["payload"]["operations"]:
            if op["op"] == "add":
                row = await records.insert(conn, ctx, op["kind"], op["values"])
            else:
                row = await records.change(
                    conn, ctx, op["kind"], op["record_id"], op["changes"], expected=op["expected"]
                )
            lines.append(records.describe(ctx, op["kind"], row))
            if row["project_id"]:
                touched[row["project_id"]] = touched.get(row["project_id"], False) or op["kind"] == "payment"
        balances = [
            balance for project_id, paid in touched.items()
            if paid and (balance := _balance(await projects.load(conn, ctx, project_id)))
        ]
    return {"lines": lines, "balances": balances, "projects": list(touched)}


def _balance(project: dict) -> str | None:
    if project["price"] is None:
        return None
    over = project["paid"] - project["price"]
    if over > 0:
        return f"⚠️ {project['title']}: narxdan {money(over)} ortiq to'langan"
    return f"{project['title']}: " + (f"qoldi {money(project['debt'])}" if project["debt"] else "to'liq to'langan")


async def drop_card(ctx: Ctx, token: str) -> bool:
    async with ctx.transaction() as conn:
        return await queries.drop_pending(conn, ctx.user_id, CARD, token)


# --- qaytarib olish ---


async def save_undo(ctx: Ctx, journal: list[dict]) -> dict | None:
    """journal: bitta xabarda qilingan o'zgarishlar (Ctx.journal). Hammasi bitta tugma bilan qaytadi."""
    entries = [e for e in journal if e["kind"] in fields.KINDS]
    if not entries:
        return None
    stamps, names = {}, []
    async with ctx.transaction() as conn:
        for kind, record_id in dict.fromkeys((e["kind"], e["id"]) for e in entries):
            row = await crud.get(conn, fields.KINDS[kind].table, ctx.user_id, record_id)
            stamps[f"{kind}:{record_id}"] = row["updated_at"] if row else None
            gone = next((e["before"] for e in entries if (e["kind"], e["id"]) == (kind, record_id)), None)
            names.append(records.describe(ctx, kind, row or gone))
        token = _token()
        await queries.drop_expired_pending(conn, ctx.stamp)
        await queries.add_pending(conn, ctx.user_id, {
            "token": token, "action": UNDO, "kind": "changes", "record_id": None,
            "description": "\n".join(names), "payload": {"entries": entries, "stamps": stamps},
            "created_at": ctx.stamp, "expires_at": utc_iso(ctx.now + UNDO_TTL),
        })
    return {"token": token, "description": "\n".join(names)}


async def undo(ctx: Ctx, token: str) -> str:
    """Yo hammasi qaytadi, yo hech biri. Yozuv keyin yana o'zgargan bo'lsa, tegilmaydi."""
    async with ctx.transaction() as conn:
        saved = await queries.get_pending(conn, ctx.user_id, UNDO, token, ctx.stamp)
        if saved is None:
            raise NotFound("muddati o'tgan yoki allaqachon bekor qilingan")
        await queries.drop_pending(conn, ctx.user_id, UNDO, token)
        for name, stamp in saved["payload"]["stamps"].items():
            kind, record_id = name.split(":")
            row = await crud.get(conn, fields.KINDS[kind].table, ctx.user_id, int(record_id))
            if (row["updated_at"] if row else None) != stamp:
                raise Conflict(f"{fields.KINDS[kind].label} #{record_id} keyin yana o'zgargan")
        for entry in reversed(saved["payload"]["entries"]):
            await _revert(conn, ctx, entry)
            await audit.log(conn, ctx, "bekor qilindi", entry["kind"], entry["id"], {"amal": entry["action"]})
    return saved["description"]


async def _revert(conn: Connection, ctx: Ctx, entry: dict) -> None:
    kind, record_id, before = entry["kind"], entry["id"], entry["before"]
    table = fields.KINDS[kind].table
    if entry["action"] == "qo'shildi":
        if kind == "project" and any((await queries.project_children(conn, ctx.user_id, record_id)).values()):
            raise Conflict(f"Loyiha #{record_id} ga keyin yozuvlar qo'shilgan")
        await records.remove(conn, ctx, kind, record_id)
    elif entry["action"] == "o'chirildi":
        await crud.insert(conn, table, ctx.user_id, {k: v for k, v in before.items() if k != "user_id"})
    else:
        await crud.update(conn, table, ctx.user_id, record_id, before)
        if history_id := entry.get("history_id"):
            await crud.delete(conn, "project_status_history", ctx.user_id, history_id)
