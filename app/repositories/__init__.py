"""Data access layer: queries only, no business rules, never commits."""

from app.repositories.budgets import BudgetRepository
from app.repositories.categories import CategoryRepository
from app.repositories.fx import FxRateRepository
from app.repositories.recurring import RecurringRuleRepository
from app.repositories.spaces import InviteRepository, MembershipRepository, SpaceRepository
from app.repositories.transactions import (
    CategoryTotal,
    DayTotal,
    DraftRepository,
    MemberTotal,
    MerchantTotal,
    RawInputRepository,
    SpaceHintRepository,
    TransactionFilter,
    TransactionRepository,
)
from app.repositories.users import UserRepository

__all__ = [
    "BudgetRepository",
    "CategoryRepository",
    "CategoryTotal",
    "DayTotal",
    "DraftRepository",
    "FxRateRepository",
    "InviteRepository",
    "MemberTotal",
    "MembershipRepository",
    "MerchantTotal",
    "RawInputRepository",
    "RecurringRuleRepository",
    "SpaceHintRepository",
    "SpaceRepository",
    "TransactionFilter",
    "TransactionRepository",
    "UserRepository",
]
