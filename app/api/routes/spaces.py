from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Query

from app.api.convert import category_out, space_detail_out, space_out, summary_out
from app.api.deps import SessionDep, UserDep
from app.api.errors import ApiError
from app.api.schemas import CategoryOut, SpaceDetailOut, SpaceOut, SummaryOut
from app.domain.periods import Period
from app.services import ReportService, SpaceService
from app.services.drafts import user_tz

router = APIRouter(prefix="/spaces", tags=["spaces"])


@router.get("", response_model=list[SpaceOut], operation_id="listSpaces")
async def list_spaces(
    user: UserDep, session: SessionDep, include_archived: bool = False
) -> list[SpaceOut]:
    """Spaces the user is a member of, with their role and what that role allows."""
    views = await SpaceService(session).list_for_user(user, include_archived=include_archived)
    return [space_out(v.space, v.role, is_active=v.is_active) for v in views]


@router.get("/{space_id}", response_model=SpaceDetailOut, operation_id="getSpace")
async def get_space(space_id: int, user: UserDep, session: SessionDep) -> SpaceDetailOut:
    """Space settings and members (read-only here; members are managed in the bot)."""
    space, role, members = await SpaceService(session).list_members(user, space_id)
    return space_detail_out(space, role, members, user=user)


@router.get(
    "/{space_id}/categories", response_model=list[CategoryOut], operation_id="listCategories"
)
async def list_categories(
    space_id: int, user: UserDep, session: SessionDep, include_archived: bool = False
) -> list[CategoryOut]:
    items = await SpaceService(session).list_categories(
        user, space_id, include_archived=include_archived
    )
    return [category_out(c) for c in items]


@router.get("/{space_id}/summary", response_model=SummaryOut, operation_id="getSummary")
async def get_summary(
    space_id: int,
    user: UserDep,
    session: SessionDep,
    period: Literal["today", "week", "month"] = "month",
    date_from: Annotated[date | None, Query(description="Custom range start (local day)")] = None,
    date_to: Annotated[date | None, Query(description="Custom range end, inclusive")] = None,
) -> SummaryOut:
    """Totals in the base currency, by category, daily trend, budget, pending-FX count.

    `period` is "so far" (this month until now) and is compared with the same elapsed span of
    the previous period, exactly like the bot's /month. A `date_from`..`date_to` range wins
    over `period` and is compared with the range of the same length before it.
    """
    service = ReportService(session)
    if date_from is not None or date_to is not None:
        if date_from is None or date_to is None:
            raise ApiError(422, "invalid_input", "date_from and date_to go together")
        report = await service.build_range(user, date_from, date_to, space_id=space_id)
    else:
        report = await service.build(user, Period(period), space_id=space_id)
    return summary_out(report, await service.daily(report, user_tz(user)))
