"""Kirish, foydalanuvchi va sozlamalar."""

from datetime import UTC

from fastapi import APIRouter, Request

from api.auth import make_session, verify_init_data
from api.deps import CtxDep, StateDep
from api.schemas import AuthIn, AuthOut, Me, Options, Settings, SettingsPatch
from services import features, fields, users
from services.context import Ctx

router = APIRouter(tags=["account"])

OPTIONS = Options(
    project_types=list(fields.PROJECT_TYPES),
    project_statuses=list(fields.PROJECT_STATUSES),
    expense_categories=list(fields.EXPENSE_CATEGORIES),
    payment_methods=list(fields.PAYMENT_METHODS),
    equipment_categories=list(fields.EQUIPMENT_CATEGORIES),
    equipment_statuses=list(fields.EQUIPMENT_STATUSES),
    languages=list(features.LANGUAGES),
    modules=[{"key": key, "title": title, "hint": hint} for key, (title, hint) in features.MODULES.items()],
)


@router.post("/auth/telegram")
async def telegram(body: AuthIn, request: Request, state: StateDep) -> AuthOut:
    now = state.clock()
    state.auth_limit.check(request.client.host if request.client else "", now)
    user = verify_init_data(
        body.init_data, state.config.telegram_token, now, state.config.initdata_max_age
    )
    state.ensure_allowed(user["id"])
    await users.open_context(
        state.db, user["id"], now, default_tz=state.config.default_tz, name=user.get("first_name")
    )
    token, expires = make_session(user["id"], state.key, now)
    return AuthOut(token=token, expires_at=expires.astimezone(UTC).isoformat(timespec="seconds"))


async def _me(ctx: Ctx) -> dict:
    return {
        "id": ctx.user_id, "today": ctx.today.isoformat(),
        "settings": await users.get_settings(ctx), "options": OPTIONS,
    }


@router.get("/me", response_model=Me)
async def me(ctx: CtxDep):
    return await _me(ctx)


@router.patch("/settings", response_model=Settings)
async def update_settings(body: SettingsPatch, ctx: CtxDep):
    return await users.update_settings(ctx, **body.model_dump(exclude_unset=True))
