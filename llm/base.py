"""Provayderga bog'liq bo'lmagan turlar: agent sikli faqat shular bilan ishlaydi."""

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol


class LLMError(Exception):
    """Matni foydalanuvchiga ko'rsatiladi."""


@dataclass(frozen=True)
class Image:
    data: bytes
    media_type: str


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    schema: dict
    deferred: bool = False  # kam ishlatiladi: provayder qo'llasa, model kerak bo'lganda o'zi topib yuklaydi


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    input: Any


@dataclass(frozen=True)
class ToolResult:
    id: str
    content: str
    failed: bool


@dataclass(frozen=True)
class User:
    text: str
    image: Image | None = None


@dataclass(frozen=True)
class Assistant:
    """Tarixdagi eski javob: faqat matni saqlangan."""

    text: str


@dataclass(frozen=True)
class Turn:
    """Modelning hozirgi sikldagi javobi. raw shu provayderga o'zgarishsiz qaytariladi.
    stop: done (tugadi yoki tool so'radi), more (davom ettirish kerak), refusal, length (chala)."""

    stop: Literal["done", "more", "refusal", "length"]
    text: str
    raw: Any
    calls: list[ToolCall] = field(default_factory=list)
    usage: str = ""  # jurnal uchun


type Message = User | Assistant | Turn | list[ToolResult]


class LLMProvider(Protocol):
    async def complete(
        self, *, rules: str, context: str, tools: list[ToolSpec], messages: list[Message]
    ) -> Turn:
        """rules va tools barcha so'rovlarda bir xil (keshlanadi), context esa o'zgaruvchan. Xatoda LLMError."""
        ...


class Embedder(Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]: ...


KEY_BROKEN = "AI kaliti ishlamayapti. Bot egasi sozlamalarni tekshirishi kerak."
NO_CREDITS = "AI hisobida mablag' tugagan. Bot egasi hisobni to'ldirishi kerak."
BUSY = "Hozir so'rovlar ko'p, bir daqiqadan keyin qayta yozing."
OFFLINE = "AI xizmatiga ulanib bo'lmadi. Birozdan keyin qayta yozing."
BROKEN = "AI xizmatida vaqtinchalik xato. Birozdan keyin qayta yozing."
