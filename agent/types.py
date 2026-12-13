"""Agent va tool'lar almashadigan oddiy turlar."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from services.context import Ctx


@dataclass(frozen=True)
class Attachment:
    filename: str
    data: bytes


@dataclass(frozen=True)
class Image:
    data: bytes
    media_type: str


@dataclass(frozen=True)
class Confirmation:
    """O'chirish so'rovi. Token faqat bot qatlamiga beriladi, modelga hech qachon."""

    token: str
    description: str


@dataclass
class Reply:
    text: str = ""
    forwards: list[str] = field(default_factory=list)  # alohida, forward qilinadigan xabarlar
    attachments: list[Attachment] = field(default_factory=list)
    confirmations: list[Confirmation] = field(default_factory=list)
    screens: set[str] = field(default_factory=set)  # javobga tegishli ilova ekranlari


@dataclass
class Run:
    """Bitta xabarni bajarish holati. ctx.user_id serverdan keladi: tool sxemalarida
    foydalanuvchi ID'si umuman yo'q."""

    ctx: Ctx
    reply: Reply = field(default_factory=Reply)


Handler = Callable[..., Awaitable[Any]]


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    schema: dict
    handler: Handler
    saved: str | None = None  # yozuvchi tool uchun: nima saqlangani (uzilib qolganda aytiladi)

    def definition(self) -> dict:
        return {"name": self.name, "description": self.description, "input_schema": self.schema}
