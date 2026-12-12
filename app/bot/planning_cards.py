"""Texts for budgets, recurring rules and export (CLAUDE.md §2.6)."""

from __future__ import annotations

from datetime import timedelta
from html import escape
from typing import Final
from zoneinfo import ZoneInfo

from aiogram.utils.i18n import gettext as _

from app.bot.cards import KIND_ICON, budget_label, budget_line, category_label, space_line
from app.bot.formatting import format_date, format_minor, format_when
from app.bot.i18n import N_
from app.bot.texts import user_display_name
from app.domain.enums import Language, RecurringFrequency, RecurringPauseReason, SpaceType
from app.domain.export import ExportPeriod
from app.models import RecurringRule
from app.services import BudgetOverview, BudgetWarning, RuleView
from app.services.budgets import budget_timezone
from app.services.drafts import utcnow

WEEKDAYS: Final = (
    N_("Monday"),
    N_("Tuesday"),
    N_("Wednesday"),
    N_("Thursday"),
    N_("Friday"),
    N_("Saturday"),
    N_("Sunday"),
)

_PAUSE_REASONS: Final = {
    RecurringPauseReason.LEFT_SPACE: N_("its author is no longer in the space"),
    RecurringPauseReason.SPACE_ARCHIVED: N_("the space is archived"),
    RecurringPauseReason.NO_PERMISSION: N_("its author can't add records to the space"),
}

EXPORT_PERIODS: Final = {
    ExportPeriod.THIS_MONTH: N_("This month"),
    ExportPeriod.LAST_MONTH: N_("Last month"),
    ExportPeriod.THIS_YEAR: N_("This year"),
    ExportPeriod.ALL: N_("All time"),
}


# --------------------------------------------------------------------------- budgets
def budgets_text(overview: BudgetOverview, language: Language) -> str:
    tz = budget_timezone()
    last_day = overview.period.end - timedelta(seconds=1)
    lines = [
        _("🎯 <b>Monthly budget</b> · {space}").format(space=escape(overview.space.name)),
        f"<i>{format_date(overview.period.start, tz)} – {format_date(last_day, tz)}</i>",
        "",
    ]
    if overview.items:
        lines += [budget_line(item, language) for item in overview.items]
    else:
        lines.append(_("No budget is set for this space yet."))
    if overview.pending_fx:
        lines += [
            "",
            _("⏳ Records waiting for an exchange rate (not included above): {count}").format(
                count=overview.pending_fx
            ),
        ]
    if not overview.can_manage:
        lines += ["", _("🔒 Only the owner and admins can change budgets.")]
    elif not overview.items:
        lines += ["", _("Set a limit and I'll warn you when 80% and 100% of it is spent.")]
    return "\n".join(lines)


def budget_warning_text(warning: BudgetWarning, language: Language) -> str:
    progress = warning.progress
    space = escape(warning.space.name)
    if progress.remaining_minor < 0:
        title = _("🚨 <b>{space}</b>: the monthly budget is exceeded")
        rest = _("Over the limit by {amount}").format(
            amount=format_minor(-progress.remaining_minor, progress.currency)
        )
    elif warning.threshold >= 100:
        title = _("🚨 <b>{space}</b>: the monthly budget is used up")
        rest = ""
    else:
        title = _("⚠️ <b>{space}</b>: 80% of the monthly budget is spent")
        rest = _("Left: {amount}").format(
            amount=format_minor(progress.remaining_minor, progress.currency)
        )
    lines = [title.format(space=space), budget_line(progress, language), rest]
    return "\n".join(line for line in lines if line)


def budget_prompt(label: str, currency: str) -> str:
    return (
        _("🎯 Send the monthly limit for <b>{name}</b> in {currency}, e.g. <i>2 mln</i>.").format(
            name=label, currency=currency
        )
        + "\n"
        + _("/cancel — stop editing")
    )


# --------------------------------------------------------------------------- recurring rules
def schedule_label(rule: RecurringRule) -> str:
    if rule.frequency is RecurringFrequency.WEEKLY:
        return _("Every week: {day}").format(day=_(WEEKDAYS[rule.day]))
    if rule.day > 28:
        return _("Every month on day {day} (or the last day of a shorter month)").format(
            day=rule.day
        )
    return _("Every month on day {day}").format(day=rule.day)


def _status_line(rule: RecurringRule, tz: ZoneInfo) -> str:
    if rule.active:
        return _("⏭ Next draft: {when}").format(when=format_when(rule.next_run_at, tz, utcnow()))
    if rule.paused_reason is not None:
        return _("⏸ Paused: {reason}").format(reason=_(_PAUSE_REASONS[rule.paused_reason]))
    return _("⏸ Paused")


def rule_card(view: RuleView, language: Language, tz: ZoneInfo) -> str:
    rule = view.rule
    lines = [
        f"🔁 <b>{schedule_label(rule)}</b>",
        f"{KIND_ICON[rule.kind]} <b>{format_minor(rule.amount_minor, rule.currency)}</b> — "
        f"{category_label(view.category, language)}",
    ]
    if rule.merchant:
        lines.append(f"📍 {escape(rule.merchant)}")
    if rule.note:
        lines.append(f"📝 {escape(rule.note)}")
    lines.append(space_line(view.space))
    if view.space.type is not SpaceType.PERSONAL:
        lines.append(_("👤 Added by: {name}").format(name=user_display_name(view.creator)))
    lines.append(_status_line(rule, tz))
    return "\n".join(lines)


def rule_created_text(view: RuleView, language: Language, tz: ZoneInfo) -> str:
    return "\n".join(
        [
            _("✅ <b>Recurring record created</b>"),
            rule_card(view, language, tz),
            "",
            _(
                "On the due date I'll send you a draft to confirm — nothing is saved by itself. "
                "Manage the rules with /recurring."
            ),
        ]
    )


def rules_text(views: list[RuleView], language: Language) -> str:
    if not views:
        return _(
            "🔁 No recurring records yet.\n\nSave a record (rent, a subscription…) and tap "
            "“🔁 Make recurring”, or open it from /last."
        )
    lines = [_("🔁 <b>Recurring records</b>"), ""]
    for number, view in enumerate(views, start=1):
        rule = view.rule
        what = escape(rule.merchant or rule.note or "") or category_label(view.category, language)
        lines.append(
            f"{number}. {'▶️' if rule.active else '⏸'} "
            f"<b>{format_minor(rule.amount_minor, rule.currency)}</b> · {what} · "
            f"<i>{schedule_label(rule)}</i> · 📂 {escape(view.space.name)}"
        )
    lines += ["", _("Tap a number to pause, resume or delete a rule.")]
    return "\n".join(lines)


__all__ = [
    "EXPORT_PERIODS",
    "WEEKDAYS",
    "budget_label",
    "budget_prompt",
    "budget_warning_text",
    "budgets_text",
    "rule_card",
    "rule_created_text",
    "rules_text",
    "schedule_label",
]
