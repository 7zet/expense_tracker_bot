"""Errors raised by services. Handlers translate them into user-facing (i18n) messages."""

from __future__ import annotations

from app.domain.permissions import PermissionDeniedError
from app.domain.spaces import InvalidSpaceNameError


class ServiceError(Exception):
    """Base class for expected, user-recoverable service failures."""


class NotFoundError(ServiceError):
    """The entity does not exist or is not visible to the acting user."""


class SpaceArchivedError(ServiceError):
    """The operation needs an active (non-archived) space."""


class ConflictError(ServiceError):
    """The operation would violate a uniqueness rule (e.g. a second personal space)."""


class DraftClosedError(ServiceError):
    """The draft was already saved or cancelled."""


class DraftExpiredError(ServiceError):
    """The draft is older than its TTL (CLAUDE.md §2.3: 24h)."""


class UndoExpiredError(ServiceError):
    """The undo window (10 minutes) is over, or the record was already removed."""


class InvalidInputError(ServiceError):
    """A user-typed value (amount, date...) could not be understood."""


class BaseCurrencyLockedError(ServiceError):
    """The space already has records, so its base currency can no longer change."""

    def __init__(self, space_id: int, records: int) -> None:
        self.space_id = space_id
        self.records = records
        super().__init__(f"space {space_id} has {records} records")


class NoWritableSpaceError(ServiceError):
    """The user has no space they may add records to (e.g. viewer everywhere)."""


__all__ = [
    "BaseCurrencyLockedError",
    "ConflictError",
    "DraftClosedError",
    "DraftExpiredError",
    "InvalidInputError",
    "InvalidSpaceNameError",
    "NoWritableSpaceError",
    "NotFoundError",
    "PermissionDeniedError",
    "ServiceError",
    "SpaceArchivedError",
    "UndoExpiredError",
]
