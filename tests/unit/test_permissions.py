import itertools

import pytest

from app.domain.enums import Role, SpaceType
from app.domain.permissions import (
    FORBIDDEN_FOR_SPACE_TYPE,
    PERMISSIONS,
    Action,
    PermissionDeniedError,
    can_modify_record,
    ensure_allowed,
    is_allowed,
)

A = Action
# The full expected matrix (CLAUDE.md §2.1). Changing permissions must change this table.
EXPECTED: dict[Action, set[Role]] = {
    A.VIEW_SPACE: {Role.OWNER, Role.ADMIN, Role.MEMBER, Role.VIEWER},
    A.ADD_RECORD: {Role.OWNER, Role.ADMIN, Role.MEMBER},
    A.EDIT_OWN_RECORD: {Role.OWNER, Role.ADMIN, Role.MEMBER},
    A.DELETE_OWN_RECORD: {Role.OWNER, Role.ADMIN, Role.MEMBER},
    A.EDIT_ANY_RECORD: {Role.OWNER, Role.ADMIN},
    A.DELETE_ANY_RECORD: {Role.OWNER, Role.ADMIN},
    A.MANAGE_CATEGORIES: {Role.OWNER, Role.ADMIN},
    A.MANAGE_BUDGETS: {Role.OWNER, Role.ADMIN},
    A.INVITE_MEMBERS: {Role.OWNER, Role.ADMIN},
    A.MANAGE_INVITES: {Role.OWNER, Role.ADMIN},
    A.REMOVE_MEMBERS: {Role.OWNER, Role.ADMIN},
    A.CHANGE_ROLES: {Role.OWNER, Role.ADMIN},
    A.RENAME_SPACE: {Role.OWNER, Role.ADMIN},
    A.CHANGE_BASE_CURRENCY: {Role.OWNER, Role.ADMIN},
    A.ARCHIVE_SPACE: {Role.OWNER},
    A.DELETE_SPACE: {Role.OWNER},
    A.TRANSFER_OWNERSHIP: {Role.OWNER},
}


def test_expected_table_covers_every_action() -> None:
    assert set(EXPECTED) == set(Action)
    assert set(PERMISSIONS) == set(Role)


@pytest.mark.parametrize("role", list(Role))
@pytest.mark.parametrize("action", list(Action))
def test_matrix(role: Role, action: Action) -> None:
    expected = role in EXPECTED[action]
    assert is_allowed(role, action) is expected
    assert is_allowed(role, action, SpaceType.TEAM) is expected
    if expected:
        ensure_allowed(role, action)
    else:
        with pytest.raises(PermissionDeniedError) as info:
            ensure_allowed(role, action)
        assert info.value.role is role
        assert info.value.action is action


def test_roles_are_strictly_nested() -> None:
    order = [Role.VIEWER, Role.MEMBER, Role.ADMIN, Role.OWNER]
    for lower, higher in itertools.pairwise(order):
        assert PERMISSIONS[lower] < PERMISSIONS[higher]


def test_owner_can_do_everything() -> None:
    assert PERMISSIONS[Role.OWNER] == frozenset(Action)


@pytest.mark.parametrize("action", list(Action))
def test_non_member_can_do_nothing(action: Action) -> None:
    assert not is_allowed(None, action)
    with pytest.raises(PermissionDeniedError):
        ensure_allowed(None, action)


@pytest.mark.parametrize(
    "action",
    [A.ARCHIVE_SPACE, A.DELETE_SPACE, A.TRANSFER_OWNERSHIP, A.INVITE_MEMBERS, A.REMOVE_MEMBERS],
)
def test_personal_space_restrictions_apply_even_to_owner(action: Action) -> None:
    assert is_allowed(Role.OWNER, action, SpaceType.TEAM)
    assert not is_allowed(Role.OWNER, action, SpaceType.PERSONAL)
    with pytest.raises(PermissionDeniedError) as info:
        ensure_allowed(Role.OWNER, action, SpaceType.PERSONAL)
    assert info.value.space_type is SpaceType.PERSONAL


@pytest.mark.parametrize("action", [A.ADD_RECORD, A.RENAME_SPACE, A.MANAGE_CATEGORIES])
def test_personal_space_allows_normal_work(action: Action) -> None:
    assert is_allowed(Role.OWNER, action, SpaceType.PERSONAL)


@pytest.mark.parametrize("space_type", [SpaceType.TEAM, SpaceType.TRIP, SpaceType.PROJECT])
def test_shared_space_types_have_no_extra_restrictions(space_type: SpaceType) -> None:
    assert FORBIDDEN_FOR_SPACE_TYPE[space_type] == frozenset()


@pytest.mark.parametrize(
    ("role", "is_own", "delete", "expected"),
    [
        (Role.MEMBER, True, False, True),
        (Role.MEMBER, True, True, True),
        (Role.MEMBER, False, False, False),
        (Role.MEMBER, False, True, False),
        (Role.ADMIN, False, False, True),
        (Role.ADMIN, False, True, True),
        (Role.OWNER, False, True, True),
        (Role.VIEWER, True, False, False),
        (Role.VIEWER, True, True, False),
        (None, True, False, False),
    ],
)
def test_can_modify_record(role: Role | None, is_own: bool, delete: bool, expected: bool) -> None:
    assert can_modify_record(role, is_own=is_own, delete=delete) is expected
