import os
import subprocess
import time
from dataclasses import replace
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from db.database import Database
from db.migrate import migrate
from services.users import open_context

TZ = ZoneInfo("Asia/Tashkent")
NOW = datetime(2026, 12, 12, 15, 0, tzinfo=TZ)  # shanba


IMAGE = "pgvector/pgvector:pg17"


@pytest.fixture(scope="session")
def server():
    """Haqiqiy Postgres: TEST_DATABASE_URL yoki testlar davomida yashaydigan Docker konteyneri.
    Foydalanuvchi superuser bo'lishi kerak: testlar o'z bazalarini yaratib, o'chiradi."""
    if url := os.getenv("TEST_DATABASE_URL"):
        yield url
        return
    docker = ("docker", "run", "--rm", "-d", "-e", "POSTGRES_PASSWORD=test",
              "-e", "POSTGRES_INITDB_ARGS=--locale=C.UTF-8", "--tmpfs", "/var/lib/postgresql/data",
              "-p", "127.0.0.1::5432", IMAGE)
    name = subprocess.run(docker, check=True, capture_output=True, text=True).stdout.strip()
    try:
        address = subprocess.run(("docker", "port", name, "5432"), check=True, capture_output=True, text=True).stdout
        url = f"postgresql://postgres:test@{address.split()[0]}/postgres"
        for _ in range(120):
            try:
                psycopg.connect(url, connect_timeout=2).close()
                break
            except psycopg.OperationalError:
                time.sleep(0.5)
        yield url
    finally:
        subprocess.run(("docker", "stop", "-t", "1", name), check=False, capture_output=True)


def create_database(server: str, name: str) -> str:
    with psycopg.connect(server, autocommit=True) as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
        admin.execute(f"CREATE DATABASE {name}")
    return make_conninfo(server, dbname=name)


@pytest.fixture(scope="session")
def migrated(server, tmp_path_factory):
    url = create_database(server, "bot_test")
    migrate(url, tmp_path_factory.mktemp("backups"), NOW)
    return url


@pytest.fixture
def empty_url(server):
    """Migratsiyasiz, alohida baza: migratsiya, ko'chirish va tiklash testlari uchun."""
    return create_database(server, "bot_test_bosh")


@pytest.fixture
async def db(migrated):
    with psycopg.connect(migrated) as conn:
        conn.execute("TRUNCATE users RESTART IDENTITY CASCADE")
        conn.execute("TRUNCATE jobs RESTART IDENTITY")
    async with Database(migrated) as database:
        yield database


@pytest.fixture
async def ctx(db):
    return await open_context(db, 1, NOW, name="Videograf")


@pytest.fixture
async def other(db):
    return await open_context(db, 2, NOW, name="Boshqa")


def later(ctx, **delta):
    return replace(ctx, now=ctx.now + timedelta(**delta))
