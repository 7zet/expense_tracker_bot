"""CSV export of a space's records (CLAUDE.md §2.6), built in memory — no temp files.

Format: UTF-8 with BOM (Excel opens it with the right encoding), comma-separated, one header
row with stable English column names. Amounts are exact decimal strings (never floats); dates
are ISO 8601 in the user's time zone. Category names are in the user's language. Text cells
that a spreadsheet would run as a formula are prefixed with `'`.
"""

from __future__ import annotations

import asyncio
import csv
import io
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import Language
from app.domain.export import ExportPeriod, export_range, safe_cell
from app.domain.money import from_minor
from app.domain.permissions import Action, ensure_allowed, is_allowed
from app.models import Category, Space, Transaction, User
from app.repositories import CategoryRepository, TransactionRepository, UserRepository
from app.services.drafts import Clock, user_tz, utcnow
from app.services.errors import ServiceError
from app.services.spaces import SpaceService, SpaceView

# Guards: Telegram bots may upload up to 50 MB; keep exports well below it.
MAX_ROWS: Final = 50_000
MAX_BYTES: Final = 20 * 1024 * 1024

HEADER: Final = (
    "id",
    "date",
    "type",
    "amount",
    "currency",
    "base_amount",
    "base_currency",
    "fx_rate",
    "fx_date",
    "fx_source",
    "fx_stale",
    "category",
    "merchant",
    "note",
    "author",
    "source",
)


class ExportTooLargeError(ServiceError):
    """More rows/bytes than one document may hold — pick a shorter period."""


@dataclass(frozen=True, slots=True)
class ExportFile:
    filename: str
    content: bytes
    rows: int
    space: Space


def author_name(user: User | None) -> str:
    if user is None:
        return "deleted user"
    if user.first_name:
        return user.first_name
    return f"@{user.username}" if user.username else f"member #{user.id}"


def render_csv(
    rows: Sequence[Transaction],
    space: Space,
    categories: Mapping[int, Category],
    authors: Mapping[int, User],
    language: Language,
    tz: ZoneInfo,
) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(HEADER)
    for t in rows:
        category = categories.get(t.category_id) if t.category_id else None
        base = t.base_amount_minor
        writer.writerow(
            (
                t.id,
                t.occurred_at.astimezone(tz).isoformat(timespec="seconds"),
                t.kind.value,
                str(from_minor(t.amount_minor, t.currency)),
                t.currency,
                "" if base is None else str(from_minor(base, space.base_currency)),
                space.base_currency,
                "" if t.fx_rate is None else f"{t.fx_rate.normalize():f}",
                "" if t.fx_date is None else t.fx_date.isoformat(),
                t.fx_source or "",
                "true" if t.fx_stale else "false",
                safe_cell(category.name(language) if category else None),
                safe_cell(t.merchant),
                safe_cell(t.note),
                safe_cell(author_name(authors.get(t.created_by) if t.created_by else None)),
                t.source.value,
            )
        )
    return buffer.getvalue().encode("utf-8-sig")


class ExportService:
    def __init__(self, session: AsyncSession, *, clock: Clock = utcnow) -> None:
        self.transactions = TransactionRepository(session)
        self.categories = CategoryRepository(session)
        self.users = UserRepository(session)
        self.spaces = SpaceService(session)
        self.clock = clock

    async def readable_spaces(self, user: User) -> list[SpaceView]:
        """Every space the user may look at (any role), archived ones included."""
        return [
            v
            for v in await self.spaces.list_for_user(user, include_archived=True)
            if is_allowed(v.role, Action.VIEW_SPACE, v.space.type)
        ]

    async def export_csv(self, user: User, space_id: int, period: ExportPeriod) -> ExportFile:
        space, role = await self.spaces.get_for_member(user, space_id)
        ensure_allowed(role, Action.VIEW_SPACE, space.type)
        tz = user_tz(user)
        now_local = self.clock().astimezone(tz)
        start, end = export_range(period, now_local)
        rows = await self.transactions.list_for_export(space.id, start, end, MAX_ROWS + 1)
        if len(rows) > MAX_ROWS:
            raise ExportTooLargeError(f"more than {MAX_ROWS} rows")
        categories = {
            c.id: c for c in await self.categories.list_for_space(space.id, include_archived=True)
        }
        author_ids = sorted({t.created_by for t in rows if t.created_by is not None})
        authors = {u.id: u for u in await self.users.list_by_ids(author_ids)}

        # Up to MAX_ROWS lines: built off the event loop so other updates are not held up.
        content = await asyncio.to_thread(
            render_csv, rows, space, categories, authors, user.language, tz
        )
        if len(content) > MAX_BYTES:
            raise ExportTooLargeError(f"more than {MAX_BYTES} bytes")
        stamp = now_local.strftime("%Y%m%d")
        filename = f"expenses_{space.id}_{period.value}_{stamp}.csv"
        return ExportFile(filename=filename, content=content, rows=len(rows), space=space)
