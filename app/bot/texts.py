"""Translated labels and message builders shared by several routers."""

from __future__ import annotations

from datetime import datetime
from html import escape
from typing import Final
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from aiogram.utils.i18n import gettext as _

from app.bot.i18n import N_
from app.config import APP_NAME
from app.domain.enums import Language, Role, SpaceType
from app.models import User

# Endonyms: each language is always shown in its own name, so these are deliberately
# not translated.
LANGUAGE_NAMES: Final = {
    Language.UZ: "🇺🇿 O'zbekcha",
    Language.EN: "🇬🇧 English",
}

_SPACE_TYPES: Final = {
    SpaceType.PERSONAL: N_("Personal"),
    SpaceType.TEAM: N_("Team"),
    SpaceType.TRIP: N_("Trip"),
    SpaceType.PROJECT: N_("Project"),
}

_ROLES: Final = {
    Role.OWNER: N_("owner"),
    Role.ADMIN: N_("admin"),
    Role.MEMBER: N_("member"),
    Role.VIEWER: N_("viewer"),
}

# Default name of the auto-created personal space (stored in the user's language).
PERSONAL_SPACE_NAME: Final = N_("Personal")


def space_type_label(space_type: SpaceType) -> str:
    return _(_SPACE_TYPES[space_type])


def role_label(role: Role) -> str:
    return _(_ROLES[role])


def timezone_label(tz_name: str, now: datetime | None = None) -> str:
    """'Asia/Tashkent (UTC+05:00)'."""
    try:
        tz = ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError):
        return tz_name
    offset = (now or datetime.now(tz)).astimezone(tz).strftime("%z")
    return f"{tz_name} (UTC{offset[:3]}:{offset[3:]})"


def welcome_text(first_name: str | None, space_name: str) -> str:
    return _(
        "👋 Hi, {name}! I'm <b>{app}</b> — I keep track of your expenses and income.\n"
        "\n"
        "You almost never have to type numbers by hand. Just send me:\n"
        "✍️ <b>Text</b> — e.g. <i>taksi 25k</i> or <i>coffee 3$</i>\n"
        "🎤 <b>Voice</b> — say what you spent\n"
        "📸 <b>Photo</b> — a screenshot of a payment or a receipt\n"
        "↪️ <b>Forward</b> — a message from your bank or card bot\n"
        "\n"
        "I prepare a draft and you confirm it with one tap. Nothing is saved without your OK.\n"
        "\n"
        "📂 Active space: <b>{space}</b>"
    ).format(
        name=escape(first_name or _("friend")),
        app=escape(APP_NAME),
        space=escape(space_name),
    )


_ROLE_ICONS: Final = {Role.OWNER: "👑", Role.ADMIN: "🛡", Role.MEMBER: "👤", Role.VIEWER: "👁"}

_SPACE_TYPE_HINTS: Final = {
    SpaceType.TEAM: N_("family, roommates, friends — one shared budget"),
    SpaceType.TRIP: N_("a trip or an event with start and end dates; archived after it ends"),
    SpaceType.PROJECT: N_("freelance or a small business: income and expenses"),
}


def role_icon(role: Role) -> str:
    return _ROLE_ICONS[role]


def space_type_hint(space_type: SpaceType) -> str:
    return _(_SPACE_TYPE_HINTS[space_type])


def user_display_name(user: User | None) -> str:
    """Escaped: first name, else @username, else a neutral placeholder."""
    if user is None:
        return escape(_("a former member"))
    if user.first_name:
        return escape(user.first_name)
    if user.username:
        return escape(f"@{user.username}")
    return escape(_("member #{id}").format(id=user.id))
