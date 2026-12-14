"""Modul va tool'lar uchun umumiy qismlar: sxema yordamchilari va servisni tool'ga o'rash."""

from dataclasses import dataclass, replace
from typing import Any

from agent.types import Run, Tool
from services import pending

# --- sxema yordamchilari ---


def s(description: str, **extra: Any) -> dict:
    return {"type": "string", "description": description, **extra}


def i(description: str) -> dict:
    return {"type": "integer", "description": description}


def b(description: str) -> dict:
    return {"type": "boolean", "description": description}


def enum(description: str, options: tuple[str, ...]) -> dict:
    return s(description, enum=list(options))


def obj(required: tuple[str, ...] = (), **properties: dict) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": list(required),
        "additionalProperties": False,
    }


def nullable(schema: dict) -> dict:
    """Tahrirlashda null maydonni tozalaydi."""
    result = {**schema, "type": [schema["type"], "null"]}
    if "enum" in schema:
        result["enum"] = [*schema["enum"], None]
    return result


DATE = "YYYY-MM-DD"
PROJECT_ID = i("Loyiha ID'si (find_projects dan)")


def call(function: Any) -> Any:
    """Servis funksiyasini tool'ga o'raydi: birinchi argument doim serverdagi ctx."""

    async def handler(run: Run, **kwargs: Any) -> Any:
        return await function(run.ctx, **kwargs)

    return handler


async def stage(run: Run, operation: dict) -> dict:
    """Pul yozuvini saqlamaydi, kartaga qo'shadi: uni foydalanuvchi tugma bilan tasdiqlaydi."""
    result = await pending.draft(run.ctx, operation, run.operations)
    checked = result.pop("operation")
    run.operations.append(checked)
    return {"holat": "hali saqlanmadi, foydalanuvchiga tasdiq kartasi ko'rsatiladi", "yozuv": checked["text"], **result}


@dataclass(frozen=True)
class Module:
    """key bo'sh bo'lsa, asosiy qism: uni o'chirib bo'lmaydi."""

    key: str
    tools: tuple[Tool, ...]
    commands: tuple[str, ...] = ()  # bot/handlers.py dagi buyruqlar
    jobs: tuple[str, ...] = ()  # scheduler/notifier.py dagi avtomatik xabarlar
    rare: bool = False  # tool'lari kam ishlatiladi: model kerak bo'lganda o'zi topib yuklaydi

    def marked(self) -> tuple[Tool, ...]:
        return tuple(replace(t, module=self.key, rare=self.rare) for t in self.tools)
