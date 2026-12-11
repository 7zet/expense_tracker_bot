"""Role → allowed actions matrix (CLAUDE.md §2.1).

Services call :func:`ensure_allowed` before every state change; handlers never decide
permissions on their own.
"""

from __future__ import annotations

from enum import StrEnum
from types import MappingProxyType
from typing import Final

from app.domain.enums import Role, SpaceType


class Action(StrEnum):
    VIEW_SPACE = "view_space"
    ADD_RECORD = "add_record"
    EDIT_OWN_RECORD = "edit_own_record"
    DELETE_OWN_RECORD = "delete_own_record"
    EDIT_ANY_RECORD = "edit_any_record"
    DELETE_ANY_RECORD = "delete_any_record"
    MANAGE_CATEGORIES = "manage_categories"
    MANAGE_BUDGETS = "manage_budgets"
    INVITE_MEMBERS = "invite_members"
    MANAGE_INVITES = "manage_invites"
    REMOVE_MEMBERS = "remove_members"
    CHANGE_ROLES = "change_roles"
    RENAME_SPACE = "rename_space"
    CHANGE_BASE_CURRENCY = "change_base_currency"
    ARCHIVE_SPACE = "archive_space"
    DELETE_SPACE = "delete_space"
    TRANSFER_OWNERSHIP = "transfer_ownership"


_VIEWER: Final = frozenset({Action.VIEW_SPACE})
_MEMBER: Final = _VIEWER | {
    Action.ADD_RECORD,
    Action.EDIT_OWN_RECORD,
    Action.DELETE_OWN_RECORD,
}
_ADMIN: Final = _MEMBER | {
    Action.EDIT_ANY_RECORD,
    Action.DELETE_ANY_RECORD,
    Action.MANAGE_CATEGORIES,
    Action.MANAGE_BUDGETS,
    Action.INVITE_MEMBERS,
    Action.MANAGE_INVITES,
    Action.REMOVE_MEMBERS,
    Action.CHANGE_ROLES,
    Action.RENAME_SPACE,
    Action.CHANGE_BASE_CURRENCY,
}
_OWNER: Final = frozenset(Action)

PERMISSIONS: Final = MappingProxyType(
    {
        Role.OWNER: _OWNER,
        Role.ADMIN: frozenset(_ADMIN),
        Role.MEMBER: frozenset(_MEMBER),
        Role.VIEWER: _VIEWER,
    }
)

# Actions that make no sense for a given space type, whatever the role.
# A personal space has exactly one member and can never be archived or deleted.
FORBIDDEN_FOR_SPACE_TYPE: Final = MappingProxyType(
    {
        SpaceType.PERSONAL: frozenset(
            {
                Action.ARCHIVE_SPACE,
                Action.DELETE_SPACE,
                Action.TRANSFER_OWNERSHIP,
                Action.INVITE_MEMBERS,
                Action.MANAGE_INVITES,
                Action.REMOVE_MEMBERS,
                Action.CHANGE_ROLES,
            }
        ),
        SpaceType.TEAM: frozenset[Action](),
        SpaceType.TRIP: frozenset[Action](),
        SpaceType.PROJECT: frozenset[Action](),
    }
)


class PermissionDeniedError(Exception):
    """The role (or the space type) does not allow the action."""

    def __init__(self, role: Role | None, action: Action, space_type: SpaceType | None) -> None:
        self.role = role
        self.action = action
        self.space_type = space_type
        super().__init__(f"{role} may not {action} (space type: {space_type})")


def is_allowed(role: Role | None, action: Action, space_type: SpaceType | None = None) -> bool:
    """`role=None` means "not a member" — nothing is allowed."""
    if role is None:
        return False
    if space_type is not None and action in FORBIDDEN_FOR_SPACE_TYPE[space_type]:
        return False
    return action in PERMISSIONS[role]


def ensure_allowed(role: Role | None, action: Action, space_type: SpaceType | None = None) -> None:
    if not is_allowed(role, action, space_type):
        raise PermissionDeniedError(role, action, space_type)


def can_modify_record(role: Role | None, *, is_own: bool, delete: bool = False) -> bool:
    """Edit/delete a transaction: own records need the *_OWN action, others the *_ANY one."""
    if delete:
        action = Action.DELETE_OWN_RECORD if is_own else Action.DELETE_ANY_RECORD
    else:
        action = Action.EDIT_OWN_RECORD if is_own else Action.EDIT_ANY_RECORD
    return is_allowed(role, action)
