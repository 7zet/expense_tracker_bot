"""SQLAlchemy models. Import every model module here so Alembic autogenerate sees it."""

from app.db.base import Base
from app.models.budget import Budget, BudgetAlert
from app.models.category import Category
from app.models.fx import FxRate
from app.models.recurring import RecurringRule
from app.models.space import Invite, Membership, Space
from app.models.transaction import Draft, RawInput, SpaceHint, Transaction
from app.models.user import User

__all__ = [
    "Base",
    "Budget",
    "BudgetAlert",
    "Category",
    "Draft",
    "FxRate",
    "Invite",
    "Membership",
    "RawInput",
    "RecurringRule",
    "Space",
    "SpaceHint",
    "Transaction",
    "User",
]
