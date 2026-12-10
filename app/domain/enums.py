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
