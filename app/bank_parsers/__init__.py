"""Forwarded bank / card notifications: sanitizer, origin, parser protocol and registry.

Per-source parser modules live next to this file, one per source, and are written only from
real anonymized samples in ``tests/fixtures/bank_messages/<source>/`` (none yet).
"""

from app.bank_parsers.base import BankParser, BankTransaction, ForwardOrigin, OriginType
from app.bank_parsers.origin import origin_from_message
from app.bank_parsers.registry import BankParserRegistry, ParserMatch, default_registry
from app.bank_parsers.sanitize import (
    notification_hash,
    sanitize_bank_text,
    sanitize_user_text,
)

__all__ = [
    "BankParser",
    "BankParserRegistry",
    "BankTransaction",
    "ForwardOrigin",
    "OriginType",
    "ParserMatch",
    "default_registry",
    "notification_hash",
    "origin_from_message",
    "sanitize_bank_text",
    "sanitize_user_text",
]
