"""Hisobot grafigi: kirim/chiqim ustunlari va harajat toifalari (PNG).

pyplot emas, Figure to'g'ridan-to'g'ri ishlatiladi: global holat yo'q, shuning uchun
alohida thread'da chizish xavfsiz."""

from datetime import date
from io import BytesIO

from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter, MaxNLocator

from services.text import MONTHS, compact_money, human_date

# Ranglar rang ajratishi sust odamlar uchun ham farqlanadi (tekshirilgan juftlik)
INCOME, EXPENSE = "#2a78d6", "#eb6834"
INK, MUTED, GRID, AXIS, SURFACE = "#191919", "#666666", "#e7e7e7", "#c2c2c2", "#ffffff"
DPI = 150
MIN_SLOTS = 8  # kam kunli davrda ustunlar haddan tashqari yo'g'on bo'lmasin


def _style(ax) -> None:
    ax.set_facecolor(SURFACE)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(AXIS)
    ax.tick_params(colors=MUTED, length=0, labelsize=10)
    ax.set_axisbelow(True)


def _label(period: str, monthly: bool) -> str:
    if monthly:
        name = MONTHS[int(period[5:7]) - 1]
        return f"{name if len(name) <= 4 else name[:3]}\n{period[:4]}"  # iyun va iyul farqlansin
    return str(int(period[8:10]))


def _peaks(flow: list[dict]) -> list[tuple[str, int, int]]:
    """Yoziladigan eng katta qiymatlar: (qator, o'rni, qiymat). Yozuv yonidagi
    ikkinchi rangli balandroq ustunga tushib qoladigan bo'lsa, yozilmaydi (o'q ko'rsatadi)."""
    found = []
    for key, other in (("income", "expense"), ("expense", "income")):
        values = [row[key] for row in flow]
        if not (best := max(values)):
            continue
        at = values.index(best)
        near = flow[max(0, at - 2): at + 3]
        if all(row[other] < best for row in near):
            found.append((key, at, best))
    return found


def _flow(ax, flow: list[dict], monthly: bool) -> None:
    width = 0.38
    shifts = {"income": -0.2, "expense": 0.2}
    for key, color, name in (("income", INCOME, "Kirim"), ("expense", EXPENSE, "Chiqim")):
        ax.bar([i + shifts[key] for i in range(len(flow))], [row[key] for row in flow], width,
               color=color, label=name)
    for key, at, value in _peaks(flow):
        ax.annotate(compact_money(value), (at + shifts[key], value), xytext=(0, 4), textcoords="offset points",
                    ha="center", fontsize=10, color=INK)
    step = max(1, -(-len(flow) // 16))
    ticks = range(0, len(flow), step)
    ax.set_xticks(ticks, [_label(flow[i]["period"], monthly) for i in ticks])
    pad = max(0, MIN_SLOTS - len(flow)) / 2
    ax.set_xlim(-0.6 - pad, len(flow) - 0.4 + pad)
    ax.set_ylim(0, max(max(row["income"], row["expense"]) for row in flow) * 1.15 or 1)
    ax.yaxis.set_major_locator(MaxNLocator(5))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: compact_money(int(v))))
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_title("Oylar bo'yicha" if monthly else "Kunlar bo'yicha", loc="left", fontsize=12, color=INK, pad=12)
    ax.legend(loc="lower right", bbox_to_anchor=(1, 1), ncols=2, frameon=False, fontsize=10,
              labelcolor=MUTED, handlelength=1, handleheight=1, borderaxespad=0.2)


def _categories(ax, rows: list[dict]) -> None:
    names, values = [r["category"] for r in rows], [r["amount"] for r in rows]
    ax.barh(range(len(rows)), values, 0.5, color=EXPENSE)
    for i, value in enumerate(values):
        ax.annotate(compact_money(value), (value, i), xytext=(6, 0), textcoords="offset points",
                    va="center", fontsize=10, color=INK)
    ax.set_yticks(range(len(rows)), names)
    ax.tick_params(axis="y", labelcolor=INK)
    ax.invert_yaxis()
    ax.set_xlim(0, max(values) * 1.15)
    ax.set_xticks([])
    ax.spines["bottom"].set_visible(False)
    ax.spines["left"].set(visible=True, color=AXIS)
    ax.set_title("Harajat toifalari", loc="left", fontsize=12, color=INK, pad=12)


def draw_report(flow: list[dict], summary: dict, *, monthly: bool) -> bytes:
    categories = summary["expenses_by_category"]
    heights = [3.6] + ([0.5 + 0.42 * len(categories)] if categories else [])
    figure = Figure(figsize=(9, sum(heights) + 2.1), dpi=DPI, facecolor=SURFACE, layout="constrained")
    axes = figure.subplots(len(heights), 1, height_ratios=heights, squeeze=False)[:, 0]
    figure.get_layout_engine().set(h_pad=0.15, w_pad=0.15, hspace=0.06)

    start, end = date.fromisoformat(summary["start"]), date.fromisoformat(summary["end"])
    period = human_date(end, year=True)
    if start != end:
        period = f"{human_date(start, year=start.year != end.year)} - {period}"
    figure.suptitle(
        f"Hisobot: {period}\nKirim {compact_money(summary['income'])}, "
        f"chiqim {compact_money(summary['expense'])}, sof foyda {compact_money(summary['net'])} so'm",
        x=0.02, ha="left", fontsize=14, color=INK, linespacing=1.6,
    )
    for ax in axes:
        _style(ax)
    _flow(axes[0], flow, monthly)
    if categories:
        _categories(axes[1], categories)
    buffer = BytesIO()
    figure.savefig(buffer, format="png")
    return buffer.getvalue()
