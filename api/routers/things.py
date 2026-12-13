"""Texnika, fayllar, shablonlar va barcha yozuvlarni o'chirish."""

from fastapi import APIRouter

from api.deps import CtxDep, CursorQuery, LimitQuery, OnceDep, paginate
from api.schemas import (
    Checklist,
    DeleteAsk,
    DeleteIn,
    Equipment,
    EquipmentIn,
    EquipmentPatch,
    EquipmentStatus,
    FileIn,
    FileItem,
    FilePatch,
    FileRecord,
    Filled,
    FillIn,
    Ok,
    Page,
    Template,
    TemplateIn,
    TemplatePatch,
)
from services import assets, planner, records
from services.errors import InvalidInput

router = APIRouter()


@router.get("/equipment", response_model=Page[Equipment], tags=["equipment"])
async def list_equipment(
    ctx: CtxDep, q: str | None = None, status: EquipmentStatus | None = None,
    cursor: CursorQuery = None, limit: LimitQuery = 50,
):
    return paginate(await assets.list_equipment(ctx, q, status=status), cursor, limit)


@router.get("/equipment/checklist", response_model=Checklist, tags=["equipment"])
async def checklist(ctx: CtxDep, date: str | None = None):
    """Sana berilmasa, ertangi kun."""
    return await assets.get_shoot_checklist(ctx, date)


@router.post("/equipment", response_model=Equipment, status_code=201, tags=["equipment"])
async def create_equipment(body: EquipmentIn, once: OnceDep):
    return await once(lambda ctx: assets.add_equipment(ctx, **body.model_dump()))


@router.patch("/equipment/{equipment_id}", response_model=Equipment, tags=["equipment"])
async def update_equipment(equipment_id: int, body: EquipmentPatch, ctx: CtxDep):
    return await records.update(ctx, "equipment", equipment_id, body.changes(), expected=body.updated_at)


@router.get("/files", response_model=Page[FileItem], tags=["files"])
async def list_files(ctx: CtxDep, q: str | None = None, cursor: CursorQuery = None, limit: LimitQuery = 50):
    rows = await assets.find_files(ctx, q)
    return paginate(sorted(rows, key=lambda r: (r["disk"].casefold(), -r["id"])), cursor, limit)


@router.post("/files", response_model=FileRecord, status_code=201, tags=["files"])
async def create_file(body: FileIn, once: OnceDep):
    return await once(lambda ctx: assets.add_file_record(ctx, **body.model_dump()))


@router.patch("/files/{file_id}", response_model=FileRecord, tags=["files"])
async def update_file(file_id: int, body: FilePatch, ctx: CtxDep):
    return await records.update(ctx, "file", file_id, body.changes(), expected=body.updated_at)


@router.get("/templates", response_model=Page[Template], tags=["templates"])
async def list_templates(ctx: CtxDep, cursor: CursorQuery = None, limit: LimitQuery = 50):
    return paginate(await planner.list_templates(ctx), cursor, limit)


@router.post("/templates", response_model=Template, status_code=201, tags=["templates"])
async def create_template(body: TemplateIn, once: OnceDep):
    async def work(ctx):
        saved = await planner.save_template(ctx, body.name, body.body)
        if not saved["created"]:  # botda nom bo'yicha yangilanadi, ilovada esa bu kutilmagan ustidan yozish
            raise InvalidInput("Bu nomli shablon allaqachon bor")
        return saved

    return await once(work)


@router.patch("/templates/{template_id}", response_model=Template, tags=["templates"])
async def update_template(template_id: int, body: TemplatePatch, ctx: CtxDep):
    return await records.update(ctx, "template", template_id, body.changes(), expected=body.updated_at)


@router.post("/templates/{template_id}/fill", response_model=Filled, tags=["templates"])
async def fill_template(template_id: int, body: FillIn, ctx: CtxDep):
    async with ctx.db.read() as conn:
        row = await records.require(conn, ctx, "template", template_id)
    return await planner.get_template(ctx, row["name"], project_id=body.project_id)


# --- o'chirish: avval nima o'chishi aytiladi, keyin tasdiqlanadi ---


@router.post("/deletes", response_model=DeleteAsk, tags=["deletes"])
async def ask_delete(body: DeleteIn, ctx: CtxDep):
    return await records.request_delete(ctx, body.kind, body.id)


@router.post("/deletes/{token}/confirm", response_model=Ok, tags=["deletes"])
async def confirm_delete(token: str, once: OnceDep):
    async def work(ctx):
        await records.confirm_delete(ctx, token)
        return Ok()

    return await once(work)


@router.delete("/deletes/{token}", response_model=Ok, tags=["deletes"])
async def cancel_delete(token: str, ctx: CtxDep):
    await records.cancel_delete(ctx, token)
    return Ok()
