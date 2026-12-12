"""Mini App API payloads.

Money is sent as **integer minor units in a string** (`"4500000"` = 45 000.00 UZS) plus an ISO
4217 code: JSON numbers are binary floats in JavaScript, so amounts never travel as numbers.
The client formats them with the currency's minor-unit exponent.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.enums import Language, Role, Source, SpaceType, TransactionKind
from app.services.drafts import NOTE_MAX_LENGTH

# Our ids are PostgreSQL BIGINT; anything outside is invalid input, not a database error.
Id = Annotated[int, Field(ge=1, le=2**63 - 1)]
# Days the dashboard may ask for (far-off dates overflow time-zone arithmetic).
Day = Annotated[date, Field(ge=date(2000, 1, 1), le=date(2100, 12, 31))]

MinorAmount = Annotated[
    str,
    Field(
        pattern=r"^-?\d+$",
        description="Integer amount in minor units (ISO 4217 exponent), as a decimal string.",
        examples=["4500000"],
    ),
]


def minor(value: int) -> str:
    return str(value)


class ErrorOut(BaseModel):
    code: str = Field(examples=["init_data_invalid"])
    message: str


class MeOut(BaseModel):
    id: int
    first_name: str | None
    username: str | None
    language: Language
    timezone: str
    active_space_id: int | None


class SpacePermissionsOut(BaseModel):
    add_record: bool
    edit_any_record: bool
    manage_members: bool
    manage_categories: bool


class SpaceOut(BaseModel):
    id: int
    name: str
    type: SpaceType
    base_currency: str
    description: str | None
    role: Role
    is_active: bool = Field(description="The bot's default target space for new records.")
    archived: bool
    starts_at: datetime | None
    ends_at: datetime | None
    permissions: SpacePermissionsOut


class MemberOut(BaseModel):
    user_id: int
    first_name: str | None
    username: str | None
    role: Role
    joined_at: datetime
    is_me: bool


class SpaceDetailOut(SpaceOut):
    members: list[MemberOut]


class CategoryOut(BaseModel):
    id: int
    name_uz: str
    name_en: str
    emoji: str
    kind: TransactionKind
    archived: bool


class CategoryTotalOut(BaseModel):
    category: CategoryOut | None = Field(description="None: records without a category.")
    total_minor: MinorAmount
    count: int


class DayOut(BaseModel):
    date: date
    expense_minor: MinorAmount
    income_minor: MinorAmount


class MerchantOut(BaseModel):
    merchant: str
    total_minor: MinorAmount
    count: int


class MemberTotalOut(BaseModel):
    user_id: int | None
    first_name: str | None
    username: str | None
    total_minor: MinorAmount
    count: int


class BudgetOut(BaseModel):
    """Progress in the current calendar month (Asia/Tashkent), whatever period is asked for."""

    limit_minor: MinorAmount
    spent_minor: MinorAmount
    currency: str


class CategoryBudgetOut(BudgetOut):
    category: CategoryOut


class SummaryOut(BaseModel):
    space_id: int
    currency: str = Field(description="The space's base currency; every total is in it.")
    period: Literal["today", "week", "month", "custom"]
    start: datetime
    end: datetime
    previous_start: datetime
    previous_end: datetime
    expense_minor: MinorAmount
    income_minor: MinorAmount
    previous_expense_minor: MinorAmount
    previous_income_minor: MinorAmount
    expense_delta_pct: str | None = Field(description="'+12.5' vs the previous span; None: n/a.")
    income_delta_pct: str | None
    count: int
    pending_fx: int = Field(description="Records left out of the totals: FX rate still pending.")
    expenses: list[CategoryTotalOut]
    incomes: list[CategoryTotalOut]
    daily: list[DayOut]
    top_merchants: list[MerchantOut]
    by_member: list[MemberTotalOut] = Field(description="Expenses per member (shared spaces).")
    budget: BudgetOut | None = Field(description="None: the space has no monthly budget.")
    category_budgets: list[CategoryBudgetOut]


class AuthorOut(BaseModel):
    id: int
    first_name: str | None
    username: str | None


class TransactionOut(BaseModel):
    id: int
    space_id: int
    kind: TransactionKind
    amount_minor: MinorAmount
    currency: str
    base_amount_minor: MinorAmount | None = Field(description="None: FX rate pending.")
    base_currency: str
    fx_rate: str | None = Field(description="Decimal string, base currency per 1 unit.")
    fx_date: date | None
    fx_stale: bool
    category: CategoryOut | None
    merchant: str | None
    note: str | None
    occurred_at: datetime
    source: Source
    author: AuthorOut | None = Field(description="Who added it (shared spaces only).")
    created_by_me: bool
    can_edit: bool
    can_delete: bool


class TransactionPageOut(BaseModel):
    items: list[TransactionOut]
    next_cursor: str | None = Field(description="Pass as `cursor` for the next page.")


class TransactionPatch(BaseModel):
    """Only the fields present are changed. `note: null` (or "") clears the note."""

    model_config = ConfigDict(extra="forbid")

    space_id: Id | None = Field(default=None, description="Own records only.")
    category_id: Id | None = None
    note: str | None = Field(default=None, max_length=NOTE_MAX_LENGTH)

    @model_validator(mode="after")
    def _not_null(self) -> TransactionPatch:
        for name in ("space_id", "category_id"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name} can't be null")
        if not self.model_fields_set:
            raise ValueError("nothing to change")
        return self
