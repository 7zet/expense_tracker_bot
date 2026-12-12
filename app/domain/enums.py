"""Domain enums. Values are stored in the database — never rename a value without a migration."""

from __future__ import annotations

from enum import StrEnum


class Language(StrEnum):
    UZ = "uz"
    EN = "en"


DEFAULT_LANGUAGE = Language.UZ


class SpaceType(StrEnum):
    PERSONAL = "personal"
    TEAM = "team"
    TRIP = "trip"
    PROJECT = "project"


class Role(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    MEMBER = "member"
    VIEWER = "viewer"


class TransactionKind(StrEnum):
    EXPENSE = "expense"
    INCOME = "income"


class Source(StrEnum):
    TEXT = "text"
    VOICE = "voice"
    PHOTO = "photo"
    BANK_FORWARD = "bank_forward"
    MANUAL = "manual"
    RECURRING = "recurring"


class DraftStatus(StrEnum):
    PENDING = "pending"
    SAVED = "saved"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class BudgetPeriod(StrEnum):
    MONTHLY = "monthly"


class RecurringFrequency(StrEnum):
    MONTHLY = "monthly"
    WEEKLY = "weekly"


class RecurringPauseReason(StrEnum):
    """Why a recurring rule stopped creating drafts (NULL in the DB = paused by a person)."""

    LEFT_SPACE = "left_space"  # the creator is no longer a member
    SPACE_ARCHIVED = "space_archived"
    NO_PERMISSION = "no_permission"  # the creator may no longer add records there
