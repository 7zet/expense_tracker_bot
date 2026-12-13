"""Bugun, kalendar, loyihalar, mijozlar, vazifalar va eslatmalar."""

from typing import Annotated

from fastapi import APIRouter, Query

from api.deps import CtxDep, CursorQuery, LimitQuery, OnceDep, paginate
from api.schemas import (
    Calendar,
    Client,
    ClientDetail,
    ClientIn,
    ClientItem,
    ClientPatch,
    ClientSaved,
    DoneIn,
    Ok,
    Page,
    Project,
    ProjectDetail,
    ProjectIn,
    ProjectPatch,
    ProjectSaved,
    ProjectStatus,
    Reminder,
    ReminderIn,
    StatusIn,
    Task,
    TaskIn,
    TaskPatch,
    Today,
)
from services import clients, fields, overview, planner, projects, records

router = APIRouter()


@router.get("/today", response_model=Today, tags=["today"])
async def today(ctx: CtxDep):
    return {
        **await overview.get_day_overview(ctx),
        "waiting": await projects.find_projects(ctx, status=fields.PROJECT_STATUSES[3]),
        "month": (await overview.get_month_report(ctx))["current"],
    }


@router.get("/calendar", response_model=Calendar, tags=["calendar"])
async def calendar(ctx: CtxDep, start: Annotated[str, Query(alias="from")], end: Annotated[str, Query(alias="to")]):
    return await overview.get_calendar(ctx, start, end)


# --- loyihalar ---


@router.get("/projects", response_model=Page[Project], tags=["projects"])
async def list_projects(
    ctx: CtxDep, q: str | None = None, status: ProjectStatus | None = None,
    client_id: int | None = None, active: bool = False,
    cursor: CursorQuery = None, limit: LimitQuery = 50,
):
    """Eng yangi qo'shilgani birinchi."""
    rows = await projects.find_projects(ctx, q, status=status, client_id=client_id, active_only=active)
    return paginate(sorted(rows, key=lambda r: -r["id"]), cursor, limit)


@router.post("/projects", response_model=ProjectSaved, status_code=201, tags=["projects"])
async def create_project(body: ProjectIn, once: OnceDep):
    return await once(lambda ctx: projects.create_project(ctx, **body.model_dump()))


@router.get("/projects/{project_id}", response_model=ProjectDetail, tags=["projects"])
async def get_project(project_id: int, ctx: CtxDep):
    return await projects.get_project(ctx, project_id)


@router.patch("/projects/{project_id}", response_model=ProjectSaved, tags=["projects"])
async def update_project(project_id: int, body: ProjectPatch, ctx: CtxDep):
    return await projects.update_project(ctx, project_id, body.changes(), expected=body.updated_at)


@router.post("/projects/{project_id}/status", response_model=Project, tags=["projects"])
async def set_status(project_id: int, body: StatusIn, ctx: CtxDep):
    return await projects.set_project_status(ctx, project_id, body.status, expected=body.updated_at)


# --- mijozlar ---


@router.get("/clients", response_model=Page[ClientItem], tags=["clients"])
async def list_clients(ctx: CtxDep, q: str | None = None, cursor: CursorQuery = None, limit: LimitQuery = 50):
    return paginate(await clients.list_with_totals(ctx, q), cursor, limit)


@router.post("/clients", response_model=ClientSaved, status_code=201, tags=["clients"])
async def create_client(body: ClientIn, once: OnceDep):
    return await once(lambda ctx: clients.add_client(ctx, **body.model_dump()))


@router.get("/clients/{client_id}", response_model=ClientDetail, tags=["clients"])
async def get_client(client_id: int, ctx: CtxDep):
    return await clients.get_client_history(ctx, client_id)


@router.patch("/clients/{client_id}", response_model=Client, tags=["clients"])
async def update_client(client_id: int, body: ClientPatch, ctx: CtxDep):
    return await records.update(ctx, "client", client_id, body.changes(), expected=body.updated_at)


# --- vazifalar va eslatmalar ---


@router.get("/tasks", response_model=Page[Task], tags=["tasks"])
async def list_tasks(ctx: CtxDep, done: bool = False, cursor: CursorQuery = None, limit: LimitQuery = 50):
    """done=true: bajarilganlari ham."""
    return paginate(await planner.list_tasks(ctx, include_done=done), cursor, limit)


@router.post("/tasks", response_model=Task, status_code=201, tags=["tasks"])
async def create_task(body: TaskIn, once: OnceDep):
    return await once(lambda ctx: planner.add_task(ctx, **body.model_dump()))


@router.patch("/tasks/{task_id}", response_model=Task, tags=["tasks"])
async def update_task(task_id: int, body: TaskPatch, ctx: CtxDep):
    return await records.update(ctx, "task", task_id, body.changes(), expected=body.updated_at)


@router.post("/tasks/{task_id}/done", response_model=Task, tags=["tasks"])
async def complete_task(task_id: int, body: DoneIn, ctx: CtxDep):
    return await planner.complete_task(ctx, task_id, done=body.done)


@router.get("/reminders", response_model=list[Reminder], tags=["tasks"])
async def list_reminders(ctx: CtxDep):
    return await planner.list_reminders(ctx)


@router.post("/reminders", response_model=Reminder, status_code=201, tags=["tasks"])
async def create_reminder(body: ReminderIn, once: OnceDep):
    return await once(lambda ctx: planner.set_reminder(ctx, **body.model_dump()))


@router.delete("/reminders/{reminder_id}", response_model=Ok, tags=["tasks"])
async def cancel_reminder(reminder_id: int, ctx: CtxDep):
    await planner.cancel_reminder(ctx, reminder_id)
    return Ok()
