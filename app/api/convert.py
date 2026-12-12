"""Service results → API payloads (no business rules here, only shape)."""

from __future__ import annotations

from decimal import Decimal

from app.api.schemas import (
    AuthorOut,
    BudgetOut,
    CategoryBudgetOut,
    CategoryOut,
    CategoryTotalOut,
    DayOut,
    MemberOut,
    MemberTotalOut,
    MerchantOut,
    SpaceDetailOut,
    SpaceOut,
    SpacePermissionsOut,
    SummaryOut,
    TransactionOut,
    minor,
)
from app.domain.enums import Role
from app.domain.permissions import Action, is_allowed
from app.models import Category, Space, User
from app.services import MemberView, Report, TransactionView
from app.services.reports import CategoryLine, DayLine


def category_out(category: Category) -> CategoryOut:
    return CategoryOut(
        id=category.id,
        name_uz=category.name_uz,
        name_en=category.name_en,
        emoji=category.emoji,
        kind=category.kind,
        archived=category.archived_at is not None,
    )


def permissions_out(space: Space, role: Role) -> SpacePermissionsOut:
    writable = not space.is_archived

    def can(action: Action) -> bool:
        return writable and is_allowed(role, action, space.type)

    return SpacePermissionsOut(
        add_record=can(Action.ADD_RECORD),
        edit_any_record=can(Action.EDIT_ANY_RECORD),
        manage_members=can(Action.REMOVE_MEMBERS),
        manage_categories=can(Action.MANAGE_CATEGORIES),
    )


def space_out(space: Space, role: Role, *, is_active: bool) -> SpaceOut:
    return SpaceOut(
        id=space.id,
        name=space.name,
        type=space.type,
        base_currency=space.base_currency,
        description=space.description,
        role=role,
        is_active=is_active,
        archived=space.is_archived,
        starts_at=space.starts_at,
        ends_at=space.ends_at,
        permissions=permissions_out(space, role),
    )


def space_detail_out(
    space: Space, role: Role, members: list[MemberView], *, user: User
) -> SpaceDetailOut:
    base = space_out(space, role, is_active=space.id == user.active_space_id)
    return SpaceDetailOut(
        **base.model_dump(),
        members=[
            MemberOut(
                user_id=m.user.id,
                first_name=m.user.first_name,
                username=m.user.username,
                role=m.role,
                joined_at=m.joined_at,
                is_me=m.user.id == user.id,
            )
            for m in members
        ],
    )


def _pct(value: Decimal | None) -> str | None:
    return None if value is None else f"{value:+f}"


def _category_lines(lines: list[CategoryLine]) -> list[CategoryTotalOut]:
    return [
        CategoryTotalOut(
            category=category_out(line.category) if line.category else None,
            total_minor=minor(line.total_minor),
            count=line.count,
        )
        for line in lines
    ]


def summary_out(report: Report, daily: list[DayLine]) -> SummaryOut:
    return SummaryOut(
        space_id=report.space.id,
        currency=report.currency,
        period=report.period.value if report.period else "custom",
        start=report.current.start,
        end=report.current.end,
        previous_start=report.previous.start,
        previous_end=report.previous.end,
        expense_minor=minor(report.expense_minor),
        income_minor=minor(report.income_minor),
        previous_expense_minor=minor(report.previous_expense_minor),
        previous_income_minor=minor(report.previous_income_minor),
        expense_delta_pct=_pct(report.expense_delta_pct),
        income_delta_pct=_pct(report.income_delta_pct),
        count=report.count,
        pending_fx=report.pending_fx,
        expenses=_category_lines(report.expenses),
        incomes=_category_lines(report.incomes),
        daily=[
            DayOut(
                date=d.day, expense_minor=minor(d.expense_minor), income_minor=minor(d.income_minor)
            )
            for d in daily
        ],
        top_merchants=[
            MerchantOut(merchant=m.merchant, total_minor=minor(m.total_minor), count=m.count)
            for m in report.top_merchants
        ],
        by_member=[
            MemberTotalOut(
                user_id=line.user.id if line.user else None,
                first_name=line.user.first_name if line.user else None,
                username=line.user.username if line.user else None,
                total_minor=minor(line.total_minor),
                count=line.count,
            )
            for line in report.by_member
        ],
        budget=next(
            (
                BudgetOut(
                    limit_minor=minor(b.limit_minor),
                    spent_minor=minor(b.spent_minor),
                    currency=b.currency,
                )
                for b in report.budgets
                if b.category is None
            ),
            None,
        ),
        category_budgets=[
            CategoryBudgetOut(
                category=category_out(b.category),
                limit_minor=minor(b.limit_minor),
                spent_minor=minor(b.spent_minor),
                currency=b.currency,
            )
            for b in report.budgets
            if b.category is not None
        ],
    )


def transaction_out(view: TransactionView, user: User) -> TransactionOut:
    t = view.transaction
    author = view.author
    return TransactionOut(
        id=t.id,
        space_id=t.space_id,
        kind=t.kind,
        amount_minor=minor(t.amount_minor),
        currency=t.currency,
        base_amount_minor=None if t.base_amount_minor is None else minor(t.base_amount_minor),
        base_currency=view.space.base_currency,
        fx_rate=None if t.fx_rate is None else f"{t.fx_rate.normalize():f}",
        fx_date=t.fx_date,
        fx_stale=t.fx_stale,
        category=category_out(view.category) if view.category else None,
        merchant=t.merchant,
        note=t.note,
        occurred_at=t.occurred_at,
        source=t.source,
        author=AuthorOut(id=author.id, first_name=author.first_name, username=author.username)
        if author
        else None,
        created_by_me=t.created_by == user.id,
        can_edit=view.can_modify(user.id),
        can_delete=view.can_modify(user.id, delete=True),
    )
