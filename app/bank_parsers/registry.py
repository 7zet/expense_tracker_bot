"""Registry of per-source bank parsers and dispatch.

Dispatch asks every parser in registration order; the **first** one whose ``can_parse`` is
true and whose ``parse`` succeeds wins. A parser that raises is logged and skipped, so a
format change at one bank can never break the forward flow — the message falls through to the
next parser and finally to the LLM. A parser that matches but returns ``[]`` (OTP, declined
payment, promotion) is a definitive "no transaction" answer.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from app.bank_parsers.base import BankParser, BankTransaction, ForwardOrigin
from app.logging import get_logger

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class ParserMatch:
    parser: str
    transactions: list[BankTransaction] = field(default_factory=list)


class BankParserRegistry:
    def __init__(self, parsers: Iterable[BankParser] = ()) -> None:
        self._parsers: list[BankParser] = []
        for parser in parsers:
            self.register(parser)

    def register(self, parser: BankParser) -> BankParser:
        if any(p.name == parser.name for p in self._parsers):
            raise ValueError(f"bank parser {parser.name!r} is already registered")
        self._parsers.append(parser)
        return parser

    @property
    def parsers(self) -> tuple[BankParser, ...]:
        return tuple(self._parsers)

    def __len__(self) -> int:
        return len(self._parsers)

    def dispatch(self, text: str, origin: ForwardOrigin | None) -> ParserMatch | None:
        """The first parser that understands `text`; None = nobody did (→ LLM fallback)."""
        for parser in self._parsers:
            try:
                if not parser.can_parse(text, origin):
                    continue
                transactions = list(parser.parse(text, origin))
            except Exception as exc:  # a broken parser must never break the forward flow
                log.warning("bank_parser.failed", parser=parser.name, error=type(exc).__name__)
                continue
            log.info("bank_parser.matched", parser=parser.name, count=len(transactions))
            return ParserMatch(parser.name, transactions)
        return None


def default_registry() -> BankParserRegistry:
    """The parsers shipped with the bot.

    Empty on purpose: parsers are added only from real anonymized samples in
    ``tests/fixtures/bank_messages/<source>/`` (CLAUDE.md §2.2 item 4). Until then every
    forwarded notification goes to the LLM fallback.
    """
    return BankParserRegistry()
