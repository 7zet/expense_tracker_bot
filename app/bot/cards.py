"""Message builders for confirmation cards, saved records, /last and reports (CLAUDE.md §2.3)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from html import escape
from typing import Final
from zoneinfo import ZoneInfo

from aiogram.utils.i18n import gettext as _

from app.ai.schemas import LineItem
from app.bot.formatting import (
    currency_label,
    format_date,
    format_minor,
    format_money,
    format_percent,
    format_rate,
    format_when,
)
from app.bot.i18n import N_
from app.bot.texts import space_type_label, user_display_name
from app.domain.enums import Language, Source, SpaceType, TransactionKind
from app.domain.fx import FxSource
from app.domain.periods import Period
from app.models import Category, Space
from app.services import DraftView, Report, TransactionView
from app.services.budgets import BudgetProgress
from app.services.drafts import DraftPayload
from app.services.fx import Conversion, RateRow
from app.services.reports import CategoryLine, MemberLine
from app.services.trips import TripSummary

LOW_CONFIDENCE: Final = 0.6
UNSURE: Final = " ❓"
KIND_ICON: Final = {TransactionKind.EXPENSE: "💸", TransactionKind.INCOME: "💰"}
# Receipt lines shown on a card (the rest is summarised) — keeps the card far below 4096 chars.
MAX_CARD_ITEMS: Final = 30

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


def conversion_line(conversion: Conversion, currency: str) -> str:
    """'≈ 375 000 so'm · 1 USD = 12 500.00 so'm' (+ a warning when the rate is stale)."""
    quote = conversion.quote
    line = (
        f"≈ <b>{format_minor(conversion.amount_minor, conversion.currency)}</b>"
        f" · 1 {currency} = {format_rate(quote.rate)} {currency_label(conversion.currency)}"
    )
    if quote.stale:
        line += "\n" + _(
            "⚠️ Rate sources are unavailable — the last known rate ({date}) was used."
        ).format(date=f"{quote.rate_date:%d.%m.%Y}")
    return line


def _fx_line(conversion: Conversion | None, currency: str, space: Space) -> str | None:
    if conversion is not None:
        return conversion_line(conversion, currency)
    return _rate_pending_line(currency, space)


# --------------------------------------------------------------------------- drafts
def _item_line(item: LineItem, currency: str) -> str:
    line = escape(item.name)
    if item.quantity is not None and item.quantity != 1:
        line += f" ×{item.quantity}"
    if item.amount is not None:
        line += f" — {format_money(item.amount, currency)}"
    return line


def items_block(payload: DraftPayload) -> str | None:
    """'🧾 Items on the receipt: 5' + the lines in a collapsed (expandable) quote."""
    if not payload.items:
        return None
    shown = payload.items[:MAX_CARD_ITEMS]
    lines = [_item_line(item, payload.currency) for item in shown]
    if hidden := len(payload.items) - len(shown):
        lines.append(_("… and {count} more").format(count=hidden))
    header = _("🧾 Items on the receipt: {count}").format(count=len(payload.items))
    return header + "\n<blockquote expandable>" + "\n".join(lines) + "</blockquote>"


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
    if view.draft.source is Source.RECURRING:
        lines.insert(0, _("🔁 <b>Recurring record</b> — save it if it happened."))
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
    if items := items_block(p):
        lines.append(items)
    if fx_line := _fx_line(view.conversion, p.currency, view.space):
        lines.append(fx_line)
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
    recurring = _("🔁 <b>Recurring record</b> — save it if it happened.")
    return card.replace("\n\n" + hint, "").replace(recurring + "\n", "").replace(UNSURE, "")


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
    # A shared record without an author: they deleted their account ("a former member").
    if view.author is not None or (
        view.author_deleted and view.space.type is not SpaceType.PERSONAL
    ):
        lines.append(_("👤 Added by: {name}").format(name=user_display_name(view.author)))
    if t.note:
        lines.append(f"📝 {escape(t.note)}")
    if fx_line := _fx_line(view.conversion, t.currency, view.space):
        lines.append(fx_line)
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
        author = f" · 👤 {user_display_name(view.author)}" if view.author is not None else ""
        lines.append(
            f"{number}. {icon} <b>{format_minor(t.amount_minor, t.currency)}</b> · {what}"
            f" · <i>{format_when(t.occurred_at, tz, now)}</i>{author}"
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
    period = report.period or Period.MONTH  # custom date ranges exist only in the Mini App API
    title = _(_PERIOD_TITLES[period])
    start = format_date(report.current.start, tz)
    end = format_date(report.current.end, tz)
    span = start if start == end else f"{start} – {end}"
    lines = [f"📊 <b>{title}</b> · {escape(report.space.name)}", f"<i>{span}</i>", ""]

    if report.is_empty:
        lines.append(_("No records for this period yet."))
        if report.budgets and report.period is Period.MONTH:
            lines += ["", _("<b>Budget</b>")]
            lines += [budget_line(item, language) for item in report.budgets]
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
        lines.append(f"<i>{_(_PERIOD_COMPARISON[period])}</i>")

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
    if report.budgets and report.period is Period.MONTH:
        lines += ["", _("<b>Budget</b>")]
        lines += [budget_line(item, language) for item in report.budgets]
    if report.by_member:
        lines += ["", _("<b>Expenses by member</b>")]
        lines += member_lines(report.by_member, report.expense_minor, currency)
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


def budget_label(progress: BudgetProgress, language: Language) -> str:
    if progress.category is None:
        return _("🎯 Whole space")
    return category_label(progress.category, language)


def budget_line(progress: BudgetProgress, language: Language) -> str:
    """'🟡 🍔 Food — 850 000 of 1 000 000 so'm (85%)'."""
    percent = progress.percent
    icon = "🔴" if percent >= 100 else "🟡" if percent >= 80 else "🟢"
    return f"{icon} {budget_label(progress, language)} — " + _(
        "{spent} of {limit} ({percent}%)"
    ).format(
        spent=format_minor(progress.spent_minor, progress.currency),
        limit=format_minor(progress.limit_minor, progress.currency),
        percent=f"{percent:f}".removesuffix(".0"),
    )


def member_lines(lines: list[MemberLine], total_minor: int, currency: str) -> list[str]:
    return [
        f"👤 {user_display_name(line.user)} — {format_minor(line.total_minor, currency)}"
        f"{_share(line.total_minor, total_minor)}"
        for line in lines
    ]


def _category_lines(
    lines: list[CategoryLine], total_minor: int, currency: str, language: Language
) -> list[str]:
    return [
        f"{category_label(line.category, language)} — {format_minor(line.total_minor, currency)}"
        f"{_share(line.total_minor, total_minor)}"
        for line in lines
    ]


# --------------------------------------------------------------------------- forward batches
# Lines listed on a batch summary card; the rest is summarised ("… and N more").
MAX_BATCH_LINES: Final = 20


def _batch_line(
    number: int,
    view: DraftView | TransactionView,
    language: Language,
    tz: ZoneInfo,
    now: datetime,
) -> str:
    if isinstance(view, DraftView):
        p = view.payload
        kind, amount, label = p.kind, format_money(p.amount, p.currency), p.merchant or p.note
        when = p.occurred_at
    else:
        t = view.transaction
        kind, amount, label = t.kind, format_minor(t.amount_minor, t.currency), t.merchant or t.note
        when = t.occurred_at
    icon = view.category.emoji if view.category else KIND_ICON[kind]
    what = escape(label or "") or category_label(view.category, language)
    return (
        f"{number}. {icon} <b>{amount}</b> · {what}"
        f" · <i>{format_when(when, tz, now)}</i> · 📂 {escape(view.space.name)}"
    )


def _batch_lines(
    views: Sequence[DraftView | TransactionView], language: Language, tz: ZoneInfo, now: datetime
) -> list[str]:
    shown = views[:MAX_BATCH_LINES]
    lines = [_batch_line(n, v, language, tz, now) for n, v in enumerate(shown, start=1)]
    if hidden := len(views) - len(shown):
        lines.append(_("… and {count} more").format(count=hidden))
    return lines


def batch_summary_card(
    views: list[DraftView], messages: int, language: Language, tz: ZoneInfo, now: datetime
) -> str:
    """Summary of the drafts from a burst of forwarded notifications."""
    lines = [
        _("📨 <b>{count} records</b> from {messages} forwarded messages:").format(
            count=len(views), messages=messages
        ),
        "",
        *_batch_lines(views, language, tz, now),
        "",
        _("Save them all at once, or review each card one by one."),
    ]
    return "\n".join(lines)


def batch_saved_card(
    saved: list[TransactionView],
    not_saved: int,
    language: Language,
    tz: ZoneInfo,
    now: datetime,
) -> str:
    lines = [_("✅ <b>Saved {count} records</b>").format(count=len(saved))]
    if saved:
        lines += ["", *_batch_lines(saved, language, tz, now)]
    if not_saved:
        lines += [
            "",
            _(
                "⚠️ {count} could not be saved (expired, already handled or not allowed in "
                "that space)."
            ).format(count=not_saved),
        ]
    return "\n".join(lines)


def batch_review_text(count: int) -> str:
    return _("👀 Reviewing {count} records — confirm each card below.").format(count=count)


# --------------------------------------------------------------------------- notifications
def record_notification(view: TransactionView, language: Language) -> str:
    """'👥 Uy · Ali added: 💸 45 000 so'm — 🍔 Food · Evos' (in the recipient's language)."""
    t = view.transaction
    what = f"{KIND_ICON[t.kind]} <b>{format_minor(t.amount_minor, t.currency)}</b> — " + (
        category_label(view.category, language)
    )
    if t.merchant:
        what += f" · {escape(t.merchant)}"
    return (
        _("👥 <b>{space}</b> · {name} added a record:").format(
            space=escape(view.space.name), name=user_display_name(view.author)
        )
        + "\n"
        + what
    )


def trip_summary_text(summary: TripSummary, language: Language, tz: ZoneInfo) -> str:
    space = summary.space
    lines = [_("🏁 <b>The trip is over: {name}</b>").format(name=escape(space.name))]
    if space.starts_at and space.ends_at:
        # `ends_at` is the midnight after the last day.
        last_day = space.ends_at - timedelta(seconds=1)
        lines.append(f"<i>{format_date(space.starts_at, tz)} – {format_date(last_day, tz)}</i>")
    lines.append("")
    if summary.count == 0 and summary.pending_fx == 0:
        lines.append(_("No records were added to this trip."))
    else:
        currency = summary.currency
        lines.append(
            _("💸 Expenses: <b>{amount}</b>").format(
                amount=format_minor(summary.expense_minor, currency)
            )
        )
        if summary.income_minor:
            lines.append(
                _("💰 Income: <b>{amount}</b>").format(
                    amount=format_minor(summary.income_minor, currency)
                )
            )
        if summary.expenses:
            lines += ["", _("<b>Expenses by category</b>")]
            lines += _category_lines(summary.expenses, summary.expense_minor, currency, language)
        if summary.by_member:
            lines += ["", _("<b>Expenses by member</b>")]
            lines += member_lines(summary.by_member, summary.expense_minor, currency)
        if summary.pending_fx:
            lines += [
                "",
                _("⏳ Records waiting for an exchange rate (not included above): {count}").format(
                    count=summary.pending_fx
                ),
            ]
    lines += [
        "",
        _("🗄 The space is now archived: its records are kept, new ones can't be added."),
    ]
    return "\n".join(lines)


# --------------------------------------------------------------------------- /kurs
FLAGS: Final = {
    "USD": "🇺🇸",
    "EUR": "🇪🇺",
    "RUB": "🇷🇺",
    "KZT": "🇰🇿",
    "CNY": "🇨🇳",
    "GBP": "🇬🇧",
}


def source_label(source: str) -> str:
    if source == FxSource.CBU:
        return _("Central Bank of Uzbekistan (cbu.uz)")
    if source == FxSource.FRANKFURTER:
        return _("Frankfurter (a mirror of the CBU rates)")
    return escape(source)


def _change(row: RateRow) -> str:
    change = row.change
    if change is None:
        return ""
    if change > 0:
        return f" ▲ +{format_rate(change)}"
    if change < 0:
        return f" ▼ −{format_rate(-change)}"
    return " = 0"


def rates_text(rows: list[RateRow]) -> str:
    known = [row for row in rows if row.current is not None]
    if not known:
        return _("😕 Exchange rates are not available right now. Please try again later.")
    latest = max(row.current.rate_date for row in known if row.current)
    lines = [_("💱 <b>Exchange rates</b> · {date}").format(date=f"{latest:%d.%m.%Y}"), ""]
    for row in rows:
        flag = FLAGS.get(row.currency, "💱")
        if row.current is None:
            lines.append(f"{flag} <b>{row.currency}</b> — " + _("no data"))
            continue
        line = (
            f"{flag} <b>1 {row.currency}</b> = {format_rate(row.current.rate)} "
            f"{currency_label('UZS')}{_change(row)}"
        )
        if row.current.rate_date != latest:
            line += f" <i>({row.current.rate_date:%d.%m.%Y})</i>"
        if row.current.stale:
            line += " ⚠️"
        lines.append(line)
    previous = [row.previous.rate_date for row in known if row.previous]
    lines.append("")
    if previous:
        lines.append(_("▲/▼ — change since {date}").format(date=f"{max(previous):%d.%m.%Y}"))
    sources = list(dict.fromkeys(row.current.source for row in known if row.current))
    lines.append(_("Source: {source}").format(source=", ".join(source_label(s) for s in sources)))
    if any(row.current.stale for row in known if row.current):
        lines.append(
            _("⚠️ The rate sources are unavailable right now — these are the last known rates.")
        )
    return "\n".join(lines)
