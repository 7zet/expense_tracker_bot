"""Agent va tool'lar almashadigan oddiy turlar."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from llm.base import Image
from services.context import Ctx

__all__ = ["Attachment", "Confirmation", "Image", "Reply", "Run", "Tool"]


@dataclass(frozen=True)
class Attachment:
    filename: str
    data: bytes


@dataclass(frozen=True)
class Confirmation:
    """Tugma bilan tasdiqlanadigan amal. Token faqat bot qatlamiga beriladi, modelga hech qachon.
    kind: delete (o'chirish), card (pul yozuvlari), undo (saqlanganini qaytarish)."""

    token: str
    description: str
    kind: str = "delete"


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
    operations: list[dict] = field(default_factory=list)  # tasdiq kartasiga tushadigan pul yozuvlari
    cards: dict[int, dict | None] = field(default_factory=dict)  # shu xabarda tuzatilgan kartalar
    journal: list[dict] = field(default_factory=list)  # darhol saqlanganlar: "Bekor qilish" uchun


Handler = Callable[..., Awaitable[Any]]


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    schema: dict
    handler: Handler
    saved: str | None = None  # yozuvchi tool uchun: nima saqlangani (uzilib qolganda aytiladi)
    module: str = ""  # bo'sh: asosiy qism, har doim bor
    rare: bool = False
