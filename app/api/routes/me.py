from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import UserDep
from app.api.schemas import MeOut

router = APIRouter(tags=["me"])


@router.get("/me", response_model=MeOut, operation_id="getMe")
async def get_me(user: UserDep) -> MeOut:
    """The signed-in user: bot language (the Mini App uses it for its UI) and active space."""
    return MeOut(
        id=user.id,
        first_name=user.first_name,
        username=user.username,
        language=user.language,
        timezone=user.timezone,
        active_space_id=user.active_space_id,
    )
