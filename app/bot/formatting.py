"""Locale-aware formatting of money and dates for messages."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Final
from zoneinfo import ZoneInfo

from aiogram.utils.i18n import gettext as _

from app.bot.i18n import N_
from app.domain.money import from_minor, quantize

# Shown after UZS amounts: "45 000 so'm" (uz) / "45 000 UZS" (en).
UZS_LABEL: Final = N_("so'm")


def format_number(amount: Decimal) -> str:
    """Decimal('45000') → '45 000'; Decimal('1234.50') → '1 234.50'."""
    if amount == amount.to_integral_value():
        return f"{int(amount):,}".replace(",", " ")
    integer, _, fraction = f"{amount:f}".partition(".")
    sign = "-" if integer.startswith("-") else ""
    return f"{sign}{int(integer.lstrip('-')):,}".replace(",", " ") + "." + fraction


def currency_label(currency: str) -> str:
    return _(UZS_LABEL) if currency == "UZS" else currency


def format_money(amount: Decimal, currency: str) -> str:
    """'45 000 so'm', '3.50 USD' — always at the currency's minor-unit precision."""
    return f"{format_number(quantize(amount, currency))} {currency_label(currency)}"


def format_rate(rate: Decimal) -> str:
    """Exchange rate for display: 12147.71 → '12 147.71'; 26 → '26.00'; 0.92070000 → '0.9207'."""
    if abs(rate) >= 1:
        value = rate.quantize(Decimal("0.01"))
    else:
        value = rate.quantize(Decimal("0.000001")).normalize()
    text = f"{value:f}"
    sign = "-" if text.startswith("-") else ""
    integer, _, fraction = text.lstrip("-").partition(".")
    grouped = f"{int(integer):,}".replace(",", " ")
    return f"{sign}{grouped}.{fraction}" if fraction else f"{sign}{grouped}"


def format_minor(amount_minor: int, currency: str) -> str:
    return format_money(from_minor(amount_minor, currency), currency)


def format_when(moment: datetime, tz: ZoneInfo, now: datetime) -> str:
    """'Bugun 13:20' / 'Kecha 09:05' / '05.12.2026 18:40' in the user's time zone."""
    local = moment.astimezone(tz)
    today = now.astimezone(tz).date()
    clock = local.strftime("%H:%M")
    if local.date() == today:
        return _("Today {time}").format(time=clock)
    if local.date() == today - timedelta(days=1):
        return _("Yesterday {time}").format(time=clock)
    return f"{local:%d.%m.%Y} {clock}"


def format_date(moment: datetime, tz: ZoneInfo) -> str:
    return f"{moment.astimezone(tz):%d.%m.%Y}"


def format_percent(value: Decimal) -> str:
    """Decimal('12.5') → '+12.5%'; Decimal('-5.0') → '−5%'."""
    text = f"{abs(value):f}".rstrip("0").rstrip(".") or "0"
    if value > 0:
        return f"+{text}%"
    if value < 0:
        return f"−{text}%"
    return "0%"
