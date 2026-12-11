"""Building blocks for forwarded bank / card notifications (CLAUDE.md §2.2 item 4).

* :class:`ForwardOrigin` — who the forwarded message originally came from (a bank bot, a
  channel, a person, a hidden user), built from aiogram's ``message.forward_origin``.
* :class:`BankTransaction` — what a parser extracts. External data → Pydantic (§8); it is
  validated again (allowed currency, minor units, no future dates) before it becomes a draft.
* :class:`BankParser` — the protocol every per-source parser implements.

Per-source parsers are written **only** from real anonymized samples stored in
``tests/fixtures/bank_messages/<source>/`` — never from guessed formats.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from app.domain.enums import TransactionKind


class OriginType(StrEnum):
    USER = "user"  # a person or a bot (`is_bot`) the message was forwarded from
    HIDDEN_USER = "hidden_user"  # the sender hides their account; only a display name is known
    CHAT = "chat"  # sent on behalf of a group
    CHANNEL = "channel"  # a channel post


class ForwardOrigin(BaseModel):
    """Where a forwarded message came from. Every field except `type` may be missing."""

    model_config = ConfigDict(frozen=True)

    type: OriginType
    id: int | None = None  # user / chat / channel id
    name: str | None = None  # display name or chat title
    username: str | None = None  # without "@"
    is_bot: bool = False
    date: datetime | None = None  # when the original message was sent (aware, UTC)

    @property
    def handle(self) -> str | None:
        """Lower-cased username, the most stable key for matching a source."""
        return self.username.lower() if self.username else None


class BankTransaction(BaseModel):
    """One money movement read from a notification. Never carries a balance or a full card
    number: `card_last4` is the only card detail kept."""

    model_config = ConfigDict(frozen=True)

    kind: TransactionKind
    amount: Decimal = Field(gt=0)
    currency: str = Field(min_length=3, max_length=3)
    merchant: str | None = Field(default=None, max_length=128)
    occurred_at: datetime | None = None  # aware; None = when it was forwarded
    card_last4: str | None = Field(default=None, pattern=r"^\d{4}$")


@runtime_checkable
class BankParser(Protocol):
    """A deterministic parser for one notification source.

    Both methods get the **sanitized** text (card numbers masked to ``****1234``, balance
    fragments removed — see :mod:`app.bank_parsers.sanitize`), never the raw message.
    """

    name: str

    def can_parse(self, text: str, origin: ForwardOrigin | None) -> bool:
        """Cheap check: is this message from my source and in a format I know?"""
        ...

    def parse(self, text: str, origin: ForwardOrigin | None) -> list[BankTransaction]:
        """The transactions in the message; [] for a non-transaction (OTP, declined, ad).
        May raise — the registry logs the error and falls through to the LLM."""
        ...
