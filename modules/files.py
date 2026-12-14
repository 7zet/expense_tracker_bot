"""Loyiha fayllari qaysi diskda turgani."""

from agent.types import Tool
from modules.base import DATE, PROJECT_ID, Module, b, call, obj, s
from services import assets

TOOLS: tuple[Tool, ...] = (
    Tool(
        "add_file_record",
        "Loyiha fayllari qaysi diskda turganini yozadi.",
        obj(
            ("project_id", "disk"),
            project_id=PROJECT_ID,
            disk=s("Disk nomi, masalan Samsung T7 #2"),
            path=s("Papka yo'li"),
            size_gb={"type": "number", "description": "Hajmi, GB"},
            has_backup=b("Zaxira nusxasi bormi. Aytilmasa false"),
            delete_after=s(f"Shu sanadan keyin o'chirsa bo'ladi, {DATE}"),
        ),
        call(assets.add_file_record),
        "fayl yozuvi",
    ),
    Tool(
        "find_files",
        "Loyiha fayllari qaysi diskda ekanini topadi yoki diskda nimalar borligini ko'rsatadi.",
        obj(query=s("Mijoz, loyiha, disk yoki papka nomidan so'zlar"), project_id=PROJECT_ID),
        call(assets.find_files),
    ),
)

MODULE = Module("files", TOOLS, rare=True)
