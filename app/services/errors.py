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


__all__ = [
    "ConflictError",
    "InvalidSpaceNameError",
    "NotFoundError",
    "PermissionDeniedError",
    "ServiceError",
    "SpaceArchivedError",
]
