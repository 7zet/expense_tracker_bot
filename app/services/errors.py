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


class OwnerCannotLeaveError(ServiceError):
    """The owner must transfer ownership (or delete the space) before leaving."""


class MemberNotManageableError(ServiceError):
    """The target member can't be managed by the actor (same/higher rank, or oneself)."""


class InviteError(ServiceError):
    """Base class: the invite link can't be used."""


class InviteNotFoundError(InviteError):
    """Malformed or unknown token, or the space is gone / archived."""


class InviteExpiredError(InviteError):
    pass


class InviteRevokedError(InviteError):
    pass


class InviteUsedUpError(InviteError):
    """All `max_uses` were taken."""


class AlreadyMemberError(ServiceError):
    """The user is already a member of the invite's space."""

    def __init__(self, space_id: int, space_name: str) -> None:
        self.space_id = space_id
        self.space_name = space_name
        super().__init__(f"already a member of space {space_id}")


__all__ = [
    "AlreadyMemberError",
    "BaseCurrencyLockedError",
    "ConflictError",
    "DraftClosedError",
    "DraftExpiredError",
    "InvalidInputError",
    "InvalidSpaceNameError",
    "InviteError",
    "InviteExpiredError",
    "InviteNotFoundError",
    "InviteRevokedError",
    "InviteUsedUpError",
    "MemberNotManageableError",
    "NoWritableSpaceError",
    "NotFoundError",
    "OwnerCannotLeaveError",
    "PermissionDeniedError",
    "ServiceError",
    "SpaceArchivedError",
    "UndoExpiredError",
]
