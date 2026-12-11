from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query, Response

from app.api.convert import transaction_out
from app.api.deps import FxDep, SessionDep, UserDep
from app.api.schemas import TransactionOut, TransactionPageOut, TransactionPatch
from app.domain.enums import TransactionKind
from app.services import TransactionService
from app.services.transactions import PAGE_LIMIT_MAX, TransactionQuery

router = APIRouter(prefix="/transactions", tags=["transactions"])


@router.get("", response_model=TransactionPageOut, operation_id="listTransactions")
async def list_transactions(
    user: UserDep,
    session: SessionDep,
    space_id: int | None = None,
    category_id: int | None = None,
    member_id: Annotated[int | None, Query(description="Who added the record")] = None,
    kind: TransactionKind | None = None,
    date_from: Annotated[date | None, Query(description="Local day, inclusive")] = None,
    date_to: Annotated[date | None, Query(description="Local day, inclusive")] = None,
    cursor: Annotated[str | None, Query(max_length=128)] = None,
    limit: Annotated[int, Query(ge=1, le=PAGE_LIMIT_MAX)] = 30,
) -> TransactionPageOut:
    """Records newest first; without `space_id` from every space the user belongs to."""
    page = await TransactionService(session).list_page(
        user,
        TransactionQuery(
            space_id=space_id,
            category_id=category_id,
            member_id=member_id,
            kind=kind,
            date_from=date_from,
            date_to=date_to,
        ),
        cursor=cursor,
        limit=limit,
    )
    return TransactionPageOut(
        items=[transaction_out(v, user) for v in page.items], next_cursor=page.next_cursor
    )


@router.patch("/{transaction_id}", response_model=TransactionOut, operation_id="patchTransaction")
async def patch_transaction(
    transaction_id: int, body: TransactionPatch, user: UserDep, session: SessionDep, fx: FxDep
) -> TransactionOut:
    """Change space (own records), category and/or note — same rules as editing in the bot."""
    service = TransactionService(session, fx=fx)
    fields = body.model_fields_set
    if "space_id" in fields and body.space_id is not None:
        await service.move_to_space(user, transaction_id, body.space_id)
    if "category_id" in fields and body.category_id is not None:
        await service.set_category(user, transaction_id, body.category_id)
    if "note" in fields:
        await service.set_note(user, transaction_id, body.note or "")
    result = transaction_out(await service.get(user, transaction_id), user)
    await session.commit()
    return result


@router.delete(
    "/{transaction_id}", status_code=204, response_class=Response, operation_id="deleteTransaction"
)
async def delete_transaction(transaction_id: int, user: UserDep, session: SessionDep) -> Response:
    """Soft delete: own records (member+) or anyone's (admin+)."""
    await TransactionService(session).delete(user, transaction_id)
    await session.commit()
    return Response(status_code=204)
