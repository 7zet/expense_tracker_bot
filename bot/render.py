"""Servis natijalarini Telegram uchun oddiy matnga aylantiradi (Telegram'ga bog'liq emas)."""

from datetime import date
from itertools import groupby

from services.fields import EQUIPMENT_STATUSES
from services.text import MONTHS, WEEKDAYS, human_date, money

HELP = """\
Menga oddiy gapiring, men yozib boraman. Masalan:

• Bugun taksiga 45 ming, xotira kartaga 180 ming ketdi
• Aziz akaning to'yi 20-dekabr, 5 mln, 1.5 mln avans berdi
• Azizning to'yi montajga tushdi
• Kim menga qarz?
• Azizga qarz haqida xabar yozib ber
• Ertaga soat 10 da Sardorga qo'ng'iroq qilishni eslat
• Azizning to'yi qaysi diskda?
• Yo'q, 45 emas 54 ming edi
• Oxirgisini o'chir

Ovozli xabar ham yuborsangiz bo'ladi. Chek rasmini yuborsangiz, o'zim o'qib harajatga yozaman.

Tez buyruqlar:
/bugun - bugungi ishlar
/hafta - 7 kunlik jadval
/qarzlar - kim qancha qarz
/hisobot - shu oy hisoboti, grafik bilan
/excel - barcha ma'lumotlar Excel faylda
/texnika - texnika ro'yxati
/sozlamalar - sozlamalar
/reset - suhbat xotirasini tozalash
/yordam - shu qo'llanma"""


def welcome(name: str | None) -> str:
    hello = f"Salom, {name}! 👋" if name else "Salom! 👋"
    return (
        f"{hello} Men videograflar uchun yordamchiman: buyurtmalar, pullar, s'yomkalar, "
        "texnika va eslatmalaringizni yuritaman.\n\n"
        f"{HELP}\n\nSizni qanday chaqiray? Ismingizni yozib yuboring."
    )


def _day(value: str) -> str:
    d = date.fromisoformat(value)
    return f"{human_date(d)}, {WEEKDAYS[d.weekday()]}"


def _section(title: str, lines: list[str]) -> str:
    return "\n".join([title, *(f"• {line}" for line in lines)]) if lines else ""


def _join(*parts: str) -> str:
    return "\n\n".join(p for p in parts if p)


def shoot(p: dict) -> str:
    who = p["client_name"] + (f", {p['client_phone']}" if p["client_phone"] else "")
    return " | ".join(filter(None, (p["shoot_time"] or "vaqti yo'q", p["title"], p["location"], who)))


def due(days: int) -> str:
    if days < 0:
        return f"{-days} kun o'tib ketdi"
    return {0: "bugun", 1: "ertaga"}.get(days, f"{days} kun qoldi")


def deadline(p: dict) -> str:
    return f"{p['title']}: {human_date(p['deadline'])} ({due(p['days_left'])}), holati: {p['status']}"


def equipment_return(e: dict) -> str:
    holder = f", {e['holder']}" if e["holder"] else ""
    return f"{e['name']} ({e['status']}{holder}): {due(e['days_left'])}"


def today(data: dict) -> str:
    tasks = [
        t["title"] + (f" (muddati {human_date(t['due_date'])} edi)" if t["due_date"] < data["date"] else "")
        for t in data["tasks"]
    ]
    files = [f"{f['project_title']}: {f['disk']} dan o'chirsa bo'ladi" for f in data["files"]["to_delete"]]
    files += [f"{f['project_title']}: zaxira nusxasi yo'q ({f['disk']})" for f in data["files"]["no_backup"]]
    body = _join(
        _section("🎬 S'yomkalar", [shoot(p) for p in data["shoots"]]),
        _section("⏳ Deadline", [deadline(p) for p in data["deadlines"]]),
        _section("📝 Vazifalar", tasks),
        _section("⏰ Eslatmalar", [f"{r['remind_at'][11:]} {r['text']}" for r in data["reminders"]]),
        _section("🎥 Texnika qaytarish", [equipment_return(e) for e in data["returns"]]),
        _section("💾 Fayllar", files),
    )
    debts = f"💰 Qarzlar: {data['debt_count']} ta, {money(data['debt_total'])}" if data["debt_count"] else ""
    return _join(f"📅 {_day(data['date'])}", body or "Bugun rejada hech narsa yo'q.", debts)


def week(data: dict) -> str:
    days = [
        _section(f"📅 {_day(day)}", [shoot(p) for p in items])
        for day, items in groupby(data["shoots"], key=lambda p: p["shoot_date"])
    ]
    return _join(
        *(days or ["Yaqin 7 kunda s'yomka yo'q."]),
        _section("⏳ Deadline", [deadline(p) for p in data["deadlines"]]),
    )


def debts(data: dict) -> str:
    if not data["count"]:
        return "Hech kim qarz emas 🎉"
    lines = []
    for d in data["debts"]:
        days = d["days_since_delivery"]
        if days is None:
            state = d["status"]
        else:
            state = "bugun topshirilgan" if days == 0 else f"topshirilganiga {days} kun"
        lines.append(f"{d['client_name']}, {d['title']}: {money(d['debt'])} ({state})")
    return _join(
        f"💰 Jami qarz: {money(data['total'])}",
        "\n".join(f"• {line}" for line in lines),
        "Eslatma xabari kerak bo'lsa, masalan \"Azizga qarz xabari yoz\" deng.",
    )


def _change(now: int, before: int) -> str:
    if not before:
        return ""
    percent = round((now - before) * 100 / abs(before))
    return f" ({percent:+d}%)" if percent else " (o'zgarmagan)"


def summary(data: dict, previous: dict | None = None) -> str:
    """Davr hisoboti. previous berilsa, unga nisbatan o'zgarish ko'rsatiladi."""
    start, end = date.fromisoformat(data["start"]), date.fromisoformat(data["end"])
    compare = {k: _change(data[k], previous[k]) if previous else "" for k in ("income", "expense", "net")}
    period = human_date(start) if start == end else f"{human_date(start)} - {human_date(end)}"
    note = ""
    if previous and any(compare.values()):
        since, until = date.fromisoformat(previous["start"]), date.fromisoformat(previous["end"])
        note = f"Foizlar {MONTHS[since.month - 1]}ning {since.day}-{until.day} kunlariga nisbatan."
    return _join(
        f"📊 Hisobot: {period}",
        f"Kirim: {money(data['income'])}{compare['income']}\n"
        f"Chiqim: {money(data['expense'])}{compare['expense']}\n"
        f"Sof foyda: {money(data['net'])}{compare['net']}",
        _section("Harajatlar", [f"{c['category']}: {money(c['amount'])}" for c in data["expenses_by_category"]]),
        _section("Loyiha turlari", [
            f"{t['type']}: kirim {money(t['income'])}, foyda {money(t['profit'])}" for t in data["by_project_type"]
        ]),
        _section("Eng ko'p to'laganlar", [f"{c['name']}: {money(c['amount'])}" for c in data["top_clients"]]),
        note,
    )


def equipment(rows: list[dict]) -> str:
    if not rows:
        return "Texnika ro'yxati bo'sh. Masalan \"Sony A7 IV kameram bor\" deb yozing."
    parts = []
    for status in EQUIPMENT_STATUSES:
        lines = []
        for e in (r for r in rows if r["status"] == status):
            extra = [e["category"], e["holder"]]
            if e["return_date"]:
                extra.append(f"qaytarish {human_date(e['return_date'])}")
            lines.append(f"#{e['id']} {e['name']} ({', '.join(x for x in extra if x)})")
        parts.append(_section(status.capitalize(), lines))
    return _join("🎥 Texnika", *parts)


def settings(data: dict) -> str:
    brief = data["brief_time"] if data["brief_enabled"] else "o'chirilgan"
    return (
        "⚙️ Sozlamalar\n"
        f"• Ism: {data['name'] or 'kiritilmagan'}\n"
        f"• Vaqt zonasi: {data['tz']}\n"
        f"• Ertalabki brif: {brief}\n\n"
        "O'zgartirish uchun shunchaki yozing: \"brifni 7:30 da yubor\", \"ismim Ali\", \"brifni o'chir\"."
    )
