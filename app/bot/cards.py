"""Message builders for confirmation cards, saved records, /last and reports (CLAUDE.md §2.3)."""

from __future__ import annotations

from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from html import escape
from typing import Final
from zoneinfo import ZoneInfo

from aiogram.utils.i18n import gettext as _

from app.bot.formatting import (
    currency_label,
    format_date,
    format_minor,
    format_money,
    format_percent,
    format_when,
)
from app.bot.i18n import N_
from app.bot.texts import space_type_label
from app.domain.enums import Language, TransactionKind
from app.domain.periods import Period
from app.models import Category, Space
from app.services import DraftView, Report, TransactionView

LOW_CONFIDENCE: Final = 0.6
UNSURE: Final = " ❓"
KIND_ICON: Final = {TransactionKind.EXPENSE: "💸", TransactionKind.INCOME: "💰"}

_PERIOD_TITLES: Final = {
    Period.TODAY: N_("Today"),
    Period.WEEK: N_("This week"),
    Period.MONTH: N_("This month"),
}
_PERIOD_COMPARISON: Final = {
    Period.TODAY: N_("vs. the same time yesterday"),
    Period.WEEK: N_("vs. the same days last week"),
    Period.MONTH: N_("vs. the same days last month"),
}


def _mark(confidence: float) -> str:
    return UNSURE if confidence < LOW_CONFIDENCE else ""


def category_label(category: Category | None, language: Language) -> str:
    if category is None:
        return _("No category")
    return f"{category.emoji} {escape(category.name(language))}"


def space_line(space: Space) -> str:
    return _("📂 Space: {name} ({type})").format(
        name=escape(space.name), type=space_type_label(space.type)
    )


def _rate_pending_line(currency: str, space: Space) -> str | None:
    if currency == space.base_currency:
        return None
    return _("⏳ Rate pending — the amount will be converted to {currency} later.").format(
        currency=currency_label(space.base_currency)
    )


# --------------------------------------------------------------------------- drafts
def draft_card(view: DraftView, language: Language, tz: ZoneInfo, now: datetime) -> str:
    p = view.payload
    conf = p.confidence
    amount = format_money(p.amount, p.currency)
    amount_mark = _mark(min(conf.amount, conf.currency))
    category = category_label(view.category, language)
    category_mark = UNSURE if view.category is None else _mark(min(conf.category, conf.kind))

    lines = [
        f"{KIND_ICON[p.kind]} <b>{amount}</b>{amount_mark} — {category}{category_mark}",
    ]
    details = []
    if p.merchant:
        details.append(f"📍 {escape(p.merchant)}{_mark(conf.merchant)}")
    details.append(f"🕐 {format_when(p.occurred_at, tz, now)}{_mark(conf.occurred_at)}")
    lines.append(" · ".join(details))
    lines.append(space_line(view.space) + _mark(conf.space))
    if p.note:
        lines.append(f"📝 {escape(p.note)}")
    if p.transcript:
        lines.append(f'🎤 "{escape(p.transcript)}"')
    if pending := _rate_pending_line(p.currency, view.space):
        lines.append(pending)
    if p.needs_clarification or UNSURE in "\n".join(lines):
        lines += ["", _("❓ marks a field I'm not sure about — please check it.")]
    return "\n".join(lines)


def saved_card(view: DraftView, language: Language, tz: ZoneInfo, now: datetime) -> str:
    return _("✅ <b>Saved</b>") + "\n" + _strip_hints(draft_card(view, language, tz, now))


def cancelled_card(view: DraftView, language: Language, tz: ZoneInfo, now: datetime) -> str:
    return _("❌ <b>Cancelled</b>") + "\n" + _strip_hints(draft_card(view, language, tz, now))


def expired_text() -> str:
    return _("⌛ This draft has expired. Please send it again.")


def _strip_hints(card: str) -> str:
    """Saved/cancelled cards keep the data but drop the 'please check' hint and ❓ marks."""
    hint = _("❓ marks a field I'm not sure about — please check it.")
    return card.replace("\n\n" + hint, "").replace(UNSURE, "")


# --------------------------------------------------------------------------- transactions
def transaction_card(view: TransactionView, language: Language, tz: ZoneInfo, now: datetime) -> str:
    t = view.transaction
    lines = [
        f"{KIND_ICON[t.kind]} <b>{format_minor(t.amount_minor, t.currency)}</b> — "
        f"{category_label(view.category, language)}",
    ]
    details = []
    if t.merchant:
        details.append(f"📍 {escape(t.merchant)}")
    details.append(f"🕐 {format_when(t.occurred_at, tz, now)}")
    lines.append(" · ".join(details))
    lines.append(space_line(view.space))
    if t.note:
        lines.append(f"📝 {escape(t.note)}")
    if view.rate_pending and (pending := _rate_pending_line(t.currency, view.space)):
        lines.append(pending)
    return "\n".join(lines)


def recent_list(
    views: list[TransactionView], space: Space, language: Language, tz: ZoneInfo, now: datetime
) -> str:
    if not views:
        return _(
            "🧾 No records in <b>{space}</b> yet. Send me something like <i>taksi 25k</i>."
        ).format(space=escape(space.name))
    lines = [_("🧾 <b>Last records</b> · {space}").format(space=escape(space.name)), ""]
    for number, view in enumerate(views, start=1):
        t = view.transaction
        what = escape(t.merchant or t.note or "") or category_label(view.category, language)
        icon = view.category.emoji if view.category else KIND_ICON[t.kind]
        lines.append(
            f"{number}. {icon} <b>{format_minor(t.amount_minor, t.currency)}</b> · {what}"
            f" · <i>{format_when(t.occurred_at, tz, now)}</i>"
        )
    lines += ["", _("Tap a number to edit or delete a record.")]
    return "\n".join(lines)


# --------------------------------------------------------------------------- reports
def _share(part: int, total: int) -> str:
    if total <= 0:
        return ""
    pct = (Decimal(part) * 100 / Decimal(total)).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return f" ({pct}%)"


def _delta(value: Decimal | None) -> str:
    if value is None:
        return ""
    arrow = "▲" if value > 0 else "▼" if value < 0 else "="
    return f" {arrow} {format_percent(value)}"


def report_text(report: Report, language: Language, tz: ZoneInfo) -> str:
    title = _(_PERIOD_TITLES[report.period])
    start = format_date(report.current.start, tz)
    end = format_date(report.current.end, tz)
    span = start if start == end else f"{start} – {end}"
    lines = [f"📊 <b>{title}</b> · {escape(report.space.name)}", f"<i>{span}</i>", ""]

    if report.is_empty:
        lines.append(_("No records for this period yet."))
        return "\n".join(lines)

    currency = report.currency
    lines.append(
        _("💸 Expenses: <b>{amount}</b>").format(
            amount=format_minor(report.expense_minor, currency)
        )
        + _delta(report.expense_delta_pct)
    )
    lines.append(
        _("💰 Income: <b>{amount}</b>").format(amount=format_minor(report.income_minor, currency))
        + _delta(report.income_delta_pct)
    )
    if report.expense_delta_pct is not None or report.income_delta_pct is not None:
        lines.append(f"<i>{_(_PERIOD_COMPARISON[report.period])}</i>")

    if report.expenses:
        lines += ["", _("<b>Expenses by category</b>")]
        for line in report.expenses:
            lines.append(
                f"{category_label(line.category, language)} — "
                f"{format_minor(line.total_minor, currency)}"
                f"{_share(line.total_minor, report.expense_minor)}"
            )
    if report.incomes:
        lines += ["", _("<b>Income by category</b>")]
        for line in report.incomes:
            lines.append(
                f"{category_label(line.category, language)} — "
                f"{format_minor(line.total_minor, currency)}"
            )
    if report.top_merchants:
        lines += ["", _("<b>Top places</b>")]
        for number, merchant in enumerate(report.top_merchants, start=1):
            lines.append(
                f"{number}. {escape(merchant.merchant)} — "
                f"{format_minor(merchant.total_minor, currency)}"
            )
    if report.pending_fx:
        lines += [
            "",
            _("⏳ Records waiting for an exchange rate (not included above): {count}").format(
                count=report.pending_fx
            ),
        ]
    return "\n".join(lines)
