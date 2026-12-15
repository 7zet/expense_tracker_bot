"""Ishonchli navbat: ish bazada turadi, shuning uchun restartda yo'qolmaydi, xatoda qayta uriniladi.

Ish bir marta qo'yiladi (idempotency_key) va uni bir vaqtda bitta worker bajaradi. Bitta istisno:
Telegram xabarni olib, jarayon "bajarildi" deb yozishga ulgurmay o'chsa, xabar takrorlanadi.
Eslatma yo'qolganidan ko'ra ikki marta kelgani yaxshi."""

from datetime import datetime, timedelta

from db import queries
from db.database import Database

LEASE = timedelta(minutes=15)
MAX_ATTEMPTS = 20  # taxminan 8 soat
KEEP = timedelta(days=90)


async def enqueue(
    db: Database,
    *,
    user_id: int | None,
    kind: str,
    key: str,
    run_at: datetime,
    now: datetime,
    expires_at: datetime | None = None,
    payload: dict | None = None,
) -> bool:
    """False: bu ish allaqachon navbatda yoki bajarilgan. expires_at dan keyin yuborilmaydi."""
    job = {
        "user_id": user_id, "kind": kind, "key": key, "run_at": run_at, "now": now,
        "expires_at": expires_at, "payload": payload or {},
    }
    async with db.read() as conn:
        return await queries.enqueue(conn, job)


async def claim(db: Database, now: datetime, *, calls: bool = False) -> dict | None:
    async with db.transaction() as conn:
        return await queries.claim_job(conn, now, now + LEASE, calls)


async def finish(db: Database, job: dict, now: datetime, *, status: str = "done", error: str | None = None) -> None:
    async with db.read() as conn:
        await queries.finish_job(conn, job["id"], status, now, error)


def backoff(attempts: int) -> timedelta:
    """1, 2, 4, ... 30 daqiqa. 10 soniya zaxira: keyingi tick bir necha millisoniya erta kelsa ham ulgursin."""
    return timedelta(minutes=min(2 ** (attempts - 1), 30)) - timedelta(seconds=10)


async def retry(
    db: Database, job: dict, now: datetime, error: str, *, delay: timedelta | None = None
) -> bool:
    """False: urinishlar tugadi, ish yakunan bajarilmadi."""
    if job["attempts"] >= MAX_ATTEMPTS:
        await finish(db, job, now, status="failed", error=error)
        return False
    async with db.read() as conn:
        await queries.retry_job(conn, job["id"], now + (delay or backoff(job["attempts"])), error)
    return True


async def clean(db: Database, now: datetime) -> None:
    """Muddati o'tganlarni yopadi, eski yakunlanganlarni o'chiradi."""
    async with db.transaction() as conn:
        await queries.clean_jobs(conn, now, now - KEEP)
