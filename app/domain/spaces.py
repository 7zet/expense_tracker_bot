"""Pure rules about spaces."""

from __future__ import annotations

from typing import Final

SPACE_NAME_MAX_LENGTH: Final = 64


class InvalidSpaceNameError(ValueError):
    pass


def normalize_space_name(name: str) -> str:
    """Collapse whitespace; a name must be 1..64 characters."""
    normalized = " ".join(name.split())
    if not normalized:
        raise InvalidSpaceNameError("space name must not be empty")
    if len(normalized) > SPACE_NAME_MAX_LENGTH:
        raise InvalidSpaceNameError(f"space name is longer than {SPACE_NAME_MAX_LENGTH} chars")
    return normalized
