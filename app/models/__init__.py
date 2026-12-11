"""SQLAlchemy models. Import every model module here so Alembic autogenerate sees it."""

from app.db.base import Base
from app.models.category import Category
from app.models.fx import FxRate
from app.models.space import Membership, Space
from app.models.transaction import Draft, RawInput, SpaceHint, Transaction
from app.models.user import User

__all__ = [
    "Base",
    "Category",
    "Draft",
    "FxRate",
    "Membership",
    "RawInput",
    "Space",
    "SpaceHint",
    "Transaction",
    "User",
]
