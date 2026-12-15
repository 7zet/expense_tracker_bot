"""Servis natijalarini Telegram uchun oddiy matnga aylantiradi (Telegram'ga bog'liq emas)."""

from datetime import date
from itertools import groupby

from services import features
from services.fields import EQUIPMENT_STATUSES
from services.text import WEEKDAYS, human_date, money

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

Ovozli xabar ham yuborsangiz bo'ladi. Chek rasmini yuborsangiz, o'zim o'qiyman.
Pul yozuvini saqlashdan oldin ko'rsataman: tugma bilan yoki "ha" deb tasdiqlaysiz.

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


def _no_backup(f: dict) -> str:
    return f"{f['project_title']}: zaxira nusxasi yo'q ({f['disk']})"


def _to_delete(f: dict) -> str:
    return f"{f['project_title']}: {f['disk']} dan o'chirsa bo'ladi"


def _agenda(data: dict) -> str:
    tasks = [
        (f"{t['due_time']} " if t["due_time"] and t["due_date"] == data["date"] else "") + t["title"]
        + (f" (muddati {human_date(t['due_date'])} edi)" if t["due_date"] < data["date"] else "")
        for t in data["tasks"]
    ]
    files = [*map(_to_delete, data["files"]["to_delete"]), *map(_no_backup, data["files"]["no_backup"])]
    return _join(
        _section("🎬 S'yomkalar", [shoot(p) for p in data["shoots"]]),
        _section("⏳ Deadline", [deadline(p) for p in data["deadlines"]]),
        _section("📝 Vazifalar", tasks),
        _section("⏰ Eslatmalar", [f"{r['remind_at'][11:]} {r['text']}" for r in data["reminders"]]),
        _section("🎥 Texnika qaytarish", [equipment_return(e) for e in data["returns"]]),
        _section("💾 Fayllar", files),
    )


def _debt_line(data: dict) -> str:
    return f"💰 Qarzlar: {data['debt_count']} ta, {money(data['debt_total'])}" if data["debt_count"] else ""


def today(data: dict) -> str:
    return _join(
        f"📅 {_day(data['date'])}", _agenda(data) or "Bugun rejada hech narsa yo'q.", _debt_line(data)
    )


def brief(data: dict, name: str | None, at: str) -> str:
    """Kunlik brif. Bo'sh kunda juda qisqa."""
    hello = ("☀️ Xayrli tong" if at < "12:00" else "👋 Salom") + (f", {name}!" if name else "!")
    agenda = _agenda(data)
    if not agenda:
        return "\n".join(filter(None, (f"{hello} Bugun rejada hech narsa yo'q.", _debt_line(data))))
    return _join(f"{hello} Bugun {_day(data['date'])}.", agenda, _debt_line(data))


def reminder(data: dict) -> str:
    late = f" (vaqti {human_date(data['remind_at'][:10])}, {data['remind_at'][11:]} edi)" if data["late"] else ""
    return f"⏰ {data['text']}{late}"


def tasks_due(tasks: list[dict]) -> str:
    if len(tasks) == 1:
        return f"⏰ Vazifa vaqti keldi: {tasks[0]['title']}"
    return _section("⏰ Vaqti kelgan vazifalar", [t["title"] for t in tasks])


def overdue(tasks: list[dict]) -> str:
    return _section("⚠️ Muddati o'tgan vazifalar", [f"{t['title']} ({human_date(t['due_date'])})" for t in tasks])


def calls(enabled: bool, caller: dict | None) -> str:
    """Qo'ng'iroq sozlamasi. caller: qo'ng'iroq qiladigan akkaunt holati."""
    if caller is None:
        return "📞 Eslatma qo'ng'iroqlari hali sozlanmagan: bot egasi qo'ng'iroq akkauntini ulashi kerak."
    who = f"@{caller['username']}" if caller["username"] else caller["name"]
    return _join(
        "📞 Eslatma qo'ng'iroqlari: " + ("yoqilgan" if enabled else "o'chirilgan"),
        "" if caller["online"] else "⚠️ Qo'ng'iroq akkaunti hozir ulanmagan, qo'ng'iroqlar vaqtincha bormaydi.",
        f"Eslatma va vazifa vaqti kelganda sizga Telegram orqali {who} qo'ng'iroq qiladi. Muddati o'tgan vazifalar "
        "uchun kuniga bir marta, 11:00 da. 22:00 dan 08:00 gacha faqat xabar keladi.",
        f"Ulash uchun:\n1. {who} ga istalgan xabar yozing va uni kontaktga qo'shing.\n"
        "2. \"Yoqish\" ni bosing.\n3. \"Sinov qo'ng'irog'i\" bilan tekshiring.",
    )


def checklist(data: dict) -> str:
    return _join(
        _section("🎬 Ertaga s'yomka", [shoot(p) for p in data["shoots"]]),
        _section("🎥 Texnikangiz", [f"{e['name']} ({e['category']})" for e in data["equipment"]]),
        "\n".join(["✅ Tayyorgarlik", *(f"☐ {step}" for step in data["steps"])]),
    )


def alerts(data: dict) -> str:
    debts = [
        f"{d['client_name']}, {d['title']}: {money(d['debt'])}, topshirilganiga {d['days_since_delivery']} kun"
        for d in data["debts"]
    ]
    files = [*map(_to_delete, data["to_delete"]), *map(_no_backup, data["no_backup"])]
    # Ha/yo'q savoli berilmaydi: "ha" javobi kutilayotgan o'chirish tasdig'i bilan adashishi mumkin
    hint = f"Mijozga xabar kerak bo'lsa, \"{data['debts'][0]['client_name']}ga qarz xabari yoz\" deng." if debts else ""
    return _join(
        _section("⏳ Deadline", [deadline(p) for p in data["deadlines"]]),
        _section("🎥 Texnika qaytarish", [equipment_return(e) for e in data["returns"]]),
        _section("💾 Fayllar", files),
        _section("💰 To'lanmagan qarzlar", debts),
        hint,
    )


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


def summary(data: dict, previous: dict | None = None, *, title: str = "Hisobot") -> str:
    """Davr hisoboti. previous berilsa, unga nisbatan o'zgarish ko'rsatiladi."""
    start, end = date.fromisoformat(data["start"]), date.fromisoformat(data["end"])
    compare = {k: _change(data[k], previous[k]) if previous else "" for k in ("income", "expense", "net")}
    period = human_date(start) if start == end else f"{human_date(start)} - {human_date(end)}"
    note = ""
    if previous and any(compare.values()):
        since, until = date.fromisoformat(previous["start"]), date.fromisoformat(previous["end"])
        note = f"Foizlar {human_date(since)} - {human_date(until)} davriga nisbatan."
    return _join(
        f"📊 {title}: {period}",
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
    on, off = [[features.MODULES[k][0] for k, v in data["modules"].items() if v is state] for state in (True, False)]
    return (
        "⚙️ Sozlamalar\n"
        f"• Ism: {data['name'] or 'kiritilmagan'}\n"
        f"• Vaqt zonasi: {data['tz']}\n"
        f"• Ertalabki brif: {brief}\n"
        f"• Qo'ng'iroqlar: {'yoqilgan' if data['calls_enabled'] else 'yoqilmagan'} (/qongiroq)\n"
        f"• Javob tili: {features.LANGUAGES[data['language']]}\n"
        f"• Bo'limlar: {', '.join(on) or 'faqat asosiy'}\n"
        + (f"• O'chirilgan: {', '.join(off)}\n" if off else "") + "\n"
        "O'zgartirish uchun shunchaki yozing: \"brifni 7:30 da yubor\", \"ismim Ali\", \"menga ruscha yoz\", "
        "\"texnika bo'limini o'chir\"."
    )
