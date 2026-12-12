"""Sinov uchun namunaviy ma'lumot. Faqat ko'rsatilgan foydalanuvchiga qo'shiladi:

    python -m scripts.demo_data TELEGRAM_ID           qo'shish
    python -m scripts.demo_data TELEGRAM_ID remove    faqat shu skript qo'shganlarini o'chirish

Qo'shilgan ID'lar BACKUP_DIR yonidagi demo_ID.json faylda turadi, shuning uchun o'chirish
foydalanuvchining o'z yozuvlariga tegmaydi. Istisno: namunaviy loyihaga o'zi qo'shgan to'lov va
fayllar loyiha bilan birga o'chadi."""

import asyncio
import json
import random
import sys
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from config import load_config
from db import crud, queries
from db.database import Database
from services import assets, fields, finance, planner, projects, users
from services.context import Ctx

CLIENTS = {
    "Dr Avis": "+998 90 000 00 01", "Sklado": "+998 90 000 00 02", "Shirin Bakery": "+998 90 000 00 03",
    "Aziz aka": "+998 90 000 00 04", "Nodira opa": "+998 90 000 00 05", "Sardor": "+998 90 000 00 06",
    "Malika": "+998 90 000 00 07", "Jasur aka": "+998 90 000 00 08", "Dilshod": "+998 90 000 00 09",
    "Kamola opa": "+998 90 000 00 10",
}
SHOOT, EDIT, REVIEW, FIX = "s'yomka kutilmoqda", "montajda", "mijoz ko'ryapti", "tuzatish"
DONE, OFF = fields.DELIVERED, fields.CANCELLED
# mijoz, nomi, turi, narx mln, s'yomka (bugundan kun), soat, joy, deadline (kun), holat, topshirilgan (kun oldin),
# to'langan qismlar mln (birinchisi avans)
PROJECTS = [
    ("Nodira opa", "Nodira opa, qizining to'yi", "to'y", 7.0, -118, "16:00", "Oqsaroy to'yxonasi", -90, DONE, 92, (2, 5)),
    ("Sardor", "Sardor klip", "klip", 4.5, -95, "09:00", "Chorvoq", -75, DONE, 78, (1.5, 3)),
    ("Shirin Bakery", "Shirin Bakery ochilishi", "reklama", 3.0, -80, "11:00", "Yunusobod", -68, DONE, 70, (3,)),
    ("Jasur aka", "Jasur aka korporativ", "korporativ", 6.0, -62, "18:00", "Hilton", -45, DONE, 47, (2, 2, 2)),
    ("Dr Avis", "Dr Avis: oktabr Reels", "reklama", 5.0, -55, "10:00", "Dr Avis klinikasi", -35, DONE, 38, (2.5, 2.5)),
    ("Malika", "Malikaning tug'ilgan kuni", "tug'ilgan kun", 2.0, -41, "17:00", "Navro'z", -30, DONE, 33, (0.5, 1.5)),
    ("Dilshod", "Dilshodning to'yi", "to'y", 6.5, -36, "15:00", "Versal", -12, DONE, 14, (2, 1.5)),
    ("Sklado", "Sklado: ombor sharhi", "reklama", 4.0, -30, "12:00", "Sklado ombori", -15, DONE, 18, (2, 1)),
    ("Kamola opa", "Kamola opa, sunnat to'yi", "to'y", 4.0, -25, "11:00", "Chilonzor", -8, DONE, 9, (1, 1.5)),
    ("Dr Avis", "Dr Avis: noyabr Reels", "reklama", 5.0, -20, "10:00", "Dr Avis klinikasi", -3, DONE, 4, (2.5,)),
    ("Shirin Bakery", "Shirin Bakery: yangi tortlar", "reklama", 2.5, -10, "09:30", "Yunusobod", -2, FIX, None, (1,)),
    ("Aziz aka", "Aziz akaning to'yi", "to'y", 8.0, -7, "16:00", "Navro'z to'yxonasi", 1, EDIT, None, (3,)),
    ("Sklado", "Sklado: xavfsizlik videosi", "reklama", 3.5, -5, "10:00", "Sklado ombori", 1, EDIT, None, (1.5,)),
    ("Sardor", "Sardor: yangi klip", "klip", 5.0, -4, "08:00", "Amirsoy", 3, REVIEW, None, (2.5,)),
    ("Dr Avis", "Dr Avis: dekabr Reels", "reklama", 6.0, 1, "10:00", "Dr Avis klinikasi", 12, SHOOT, None, (3,)),
    ("Malika", "Malika fotosessiya", "boshqa", 1.2, 1, "15:00", "Botanika bog'i", 6, SHOOT, None, ()),
    ("Jasur aka", "Jasur aka: yangi yil kechasi", "korporativ", 7.5, 6, "19:00", "Hyatt", 16, "yangi", None, (2,)),
    ("Nodira opa", "Nodira opa, o'g'lining to'yi", "to'y", 7.5, 14, "16:00", "Oqsaroy to'yxonasi", 35, "yangi", None, (2.5,)),
    ("Shirin Bakery", "Shirin Bakery: bayram menyusi", "reklama", 2.5, 9, "11:00", "Yunusobod", 13, "yangi", None, ()),
    ("Dilshod", "Dilshod klip", "klip", 3.0, -15, "12:00", "Samarqand", None, OFF, None, (0.5,)),
]
EQUIPMENT = [
    ("Sony FX30", "kamera", {"price": 24_000_000, "serial": "TEST-001"}),
    ("Tamron 28-75 mm", "linza", {"price": 9_500_000}),
    ("DJI Mic Mini", "mikrofon", {"price": 1_900_000}),
    ("Amaran Ace 25", "yorug'lik", {"price": 1_400_000}),
    ("FeelWorld 568", "boshqa", {"price": 1_800_000, "notes": "monitor"}),
    ("SD karta V90 128 GB", "xotira karta", {"price": 1_600_000}),
    ("Godox LED 120", "yorug'lik", {"status": "ijaraga berilgan", "holder": "Bekzod", "days": 1}),
    ("DJI Mavic 3", "dron", {"status": "ijaraga olingan", "holder": "RentPro", "days": 2}),
    ("DJI RS 3", "stabilizator", {"status": "ta'mirda", "holder": "Servis markazi"}),
]
EXPENSES = [  # toifa, izoh, eng kam va eng ko'p ming so'm
    ("transport", "taksi", 20, 80), ("transport", "benzin", 150, 300), ("ovqat", "tushlik", 35, 120),
    ("obuna/dastur", "Adobe Creative Cloud", 650, 700), ("aloqa", "internet", 120, 180),
    ("texnika", "kabel va adapter", 80, 400), ("ijara", "studiya ijarasi", 300, 900),
    ("reklama", "Instagram reklama", 200, 600), ("boshqa", "yordamchiga", 200, 500),
]
TEMPLATES = {
    "Narxlar": "To'y: 6 mln so'mdan\nReklama: 2.5 mln so'mdan\nKlip: 4 mln so'mdan",
    "Tasdiq": "Assalomu alaykum, {mijoz}! {sana} kungi s'yomka tasdiqlandi. Kelishilgan summa {summa}, qolgan to'lov {qarz}.",
}
TASKS = [("Batareyalarni tekshirish", 0, 12), ("Sklado logosini so'rash", 0, 12), ("Musiqa tanlash", 1, 11),
         ("Dr Avis uchun ssenariy", 1, 14), ("Portfolioni yangilash", 5, None), ("Diskni tozalash", -2, None)]
REMINDERS = [("Dr Avis administratoriga qo'ng'iroq", 1, "09:00"), ("Dronni RentPro'ga qaytarish", 2, "11:00"),
             ("Nodira opa bilan uchrashuv", 4, "14:00")]
ORDER = ("expense", "task", "file", "project", "client", "equipment", "template", "reminder")


async def add(ctx: Ctx, ids: dict[str, list[int]]) -> None:
    rnd = random.Random(7)
    mln = 1_000_000

    def day(offset: int) -> str:
        return (ctx.today + timedelta(days=offset)).isoformat()

    def past(days: int) -> Ctx:
        return replace(ctx, now=ctx.now - timedelta(days=days))

    project_ids = []
    for client, title, kind, price, shoot, hour, place, deadline, status, delivered, paid in PROJECTS:
        booked = max(-shoot, 0) + 12
        result = await projects.create_project(
            past(booked), type=kind, client_name=client, client_phone=CLIENTS[client], title=title,
            price=int(price * mln), shoot_date=day(shoot), shoot_time=hour, location=place,
            deadline=day(deadline) if deadline is not None else None,
            advance=int(paid[0] * mln) if paid else None, advance_method="karta" if paid else None,
        )
        pid = result["project"]["id"]
        project_ids.append(pid)
        ids["project"].append(pid)
        if result["client_created"]:
            ids["client"].append(result["project"]["client_id"])
        for i, part in enumerate(paid[1:]):
            days = max((delivered or 1) - i * 3, 0)
            await finance.add_payment(past(days), pid, int(part * mln), method=rnd.choice(("naqd", "o'tkazma")))
        steps = {SHOOT: [(SHOOT, 3)], "yangi": [], OFF: [(OFF, 16)]}.get(status) or (
            [] if status == "yangi" else [(EDIT, max(-shoot - 2, 0))])
        if status in (REVIEW, FIX):
            steps.append((status, 1))
        if status == DONE:
            steps.append((DONE, delivered))
        for step, days in steps:
            await projects.set_project_status(past(days), pid, step)
        if status != OFF and shoot < 0:
            spent = await finance.add_expense(past(-shoot), rnd.randrange(80, 350, 10) * 1000, "transport",
                                              description="s'yomkaga borish", project_id=pid)
            ids["expense"].append(spent["id"])
            if status != DONE or delivered < 60:
                file = await assets.add_file_record(
                    past(-shoot), pid, rnd.choice(("Samsung T7 #1", "Samsung T7 #2")),
                    path=f"/{title}", size_gb=rnd.randrange(60, 400), has_backup=status == DONE)
                ids["file"].append(file["id"])
    for days in range(0, 120, 3):
        category, about, low, high = rnd.choice(EXPENSES)
        row = await finance.add_expense(past(days), rnd.randrange(low, high, 5) * 1000, category, description=about)
        ids["expense"].append(row["id"])
    for name, category, extra in EQUIPMENT:
        values = {k: v for k, v in extra.items() if k != "days"}
        if "days" in extra:
            values["return_date"] = day(extra["days"])
        ids["equipment"].append((await assets.add_equipment(ctx, name, category, **values))["id"])
    for name, body in TEMPLATES.items():
        saved = await planner.save_template(ctx, name, body)
        if saved["created"]:
            ids["template"].append(saved["id"])
    for title, offset, project in TASKS:
        pid = project_ids[project] if project is not None else None
        ids["task"].append((await planner.add_task(ctx, title, due_date=day(offset), project_id=pid))["id"])
    for text, offset, hour in REMINDERS:
        ids["reminder"].append((await planner.set_reminder(ctx, text, f"{day(offset)} {hour}"))["id"])


async def remove(ctx: Ctx, ids: dict[str, list[int]]) -> int:
    count = 0
    async with ctx.transaction() as conn:
        for pid in ids["project"]:
            await queries.delete_project_children(conn, ctx.user_id, pid)
        for kind in ORDER:
            for record_id in ids[kind]:
                if kind == "client" and await queries.list_projects(conn, ctx.user_id, client_id=record_id):
                    continue  # foydalanuvchi bu mijozga o'z loyihasini qo'shgan
                count += await crud.delete(conn, fields.KINDS[kind].table, ctx.user_id, record_id)
    return count


async def main(args: list[str]) -> None:
    if not args or not args[0].isdigit() or args[1:] not in ([], ["remove"]):
        sys.exit("Ishlatish: python -m scripts.demo_data TELEGRAM_ID [remove]")
    config, user_id = load_config(), int(args[0])
    manifest: Path = config.backup_dir.parent / f"demo_{user_id}.json"
    async with Database(config.database_url) as db:
        found = [c for c, _ in await users.all_contexts(db, datetime.now(UTC)) if c.user_id == user_id]
        if not found:
            sys.exit("Bunday foydalanuvchi yo'q. Avval botga /start yozsin")
        ctx = found[0]
        if args[1:]:
            if not manifest.exists():
                sys.exit("Bu foydalanuvchida namunaviy ma'lumot yo'q")
            print(f"O'chirildi: {await remove(ctx, json.loads(manifest.read_text()))} ta yozuv")
            manifest.unlink()
            return
        if manifest.exists():
            sys.exit("Namunaviy ma'lumot allaqachon qo'shilgan. Avval: remove")
        ids: dict[str, list[int]] = {kind: [] for kind in ORDER}
        try:
            await add(ctx, ids)
            manifest.write_text(json.dumps(ids))
        except BaseException:
            await remove(ctx, ids)
            raise
        print(", ".join(f"{fields.KINDS[k].label.lower()}: {len(v)}" for k, v in ids.items()))


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
