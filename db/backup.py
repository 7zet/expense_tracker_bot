"""pg_dump bilan zaxira nusxa olish va tiklash."""

import os
import subprocess
from datetime import datetime
from pathlib import Path
from typing import IO

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

KEEP = 14
_ENV = {"host": "PGHOST", "port": "PGPORT", "user": "PGUSER", "password": "PGPASSWORD", "dbname": "PGDATABASE"}


def _run(url: str, *args: str, stdin: IO | None = None, stdout: IO | None = None) -> None:
    """Parol buyruq qatoriga emas, muhit o'zgaruvchisiga beriladi: jarayonlar ro'yxatida ko'rinmaydi."""
    info = conninfo_to_dict(url)
    env = {**os.environ, **{_ENV[k]: str(v) for k, v in info.items() if k in _ENV and v is not None}}
    done = subprocess.run(args, env=env, stdin=stdin, stdout=stdout or subprocess.DEVNULL,
                          stderr=subprocess.PIPE, text=True, check=False)
    if done.returncode:
        raise RuntimeError(f"{args[0]} xatosi: {done.stderr.strip()[-500:]}")


def backup(url: str, folder: Path, now: datetime) -> Path:
    """Nusxa yo'lini qaytaradi. Bot ishlab turganda ham xavfsiz. Oxirgi KEEP tasi saqlanadi."""
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"bot_{now:%Y-%m-%d_%H-%M-%S}.dump"
    partial = target.with_suffix(".tmp")
    try:
        with partial.open("wb") as file:
            _run(url, "pg_dump", "--format=custom", "--no-owner", "--no-privileges", stdout=file)
        _check(url, partial)
        partial.chmod(0o600)
        partial.rename(target)
    finally:
        partial.unlink(missing_ok=True)
    for old in sorted(folder.glob("bot_*.dump"))[:-KEEP]:
        old.unlink()
    return target


def _check(url: str, file: Path) -> None:
    with file.open("rb") as source:
        _run(url, "pg_restore", "--list", stdin=source)


def restore(url: str, folder: Path, file: Path, now: datetime) -> Path:
    """Nusxa avval alohida bazaga to'liq tiklanadi va tekshiriladi, keyin hozirgisining o'rniga
    qo'yiladi. Shu sababli buzuq fayl hozirgi ma'lumotga tegmaydi. Oldingi holat nusxasini qaytaradi."""
    if not file.exists():
        raise FileNotFoundError(file)
    try:
        _check(url, file)
    except RuntimeError:
        raise ValueError("bu fayl botning zaxira nusxasi emas") from None
    safety = backup(url, folder, now)
    name = conninfo_to_dict(url)["dbname"]
    fresh = f"{name}_tiklash"
    with psycopg.connect(make_conninfo(url, dbname="postgres"), autocommit=True) as admin:
        drop = sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(fresh))
        admin.execute(drop)
        admin.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(fresh)))
        try:
            fresh_url = make_conninfo(url, dbname=fresh)
            with file.open("rb") as source:
                _run(fresh_url, "pg_restore", "--exit-on-error", "--no-owner", "--no-privileges",
                     "--dbname", fresh, stdin=source)
            with psycopg.connect(fresh_url) as conn:
                if conn.execute("SELECT to_regclass('alembic_version'), to_regclass('users')").fetchone().count(None):
                    raise ValueError("bu fayl botning zaxira nusxasi emas")
            # Ulanish bo'lsa DROP xato beradi: ishlab turgan botning bazasi almashtirilmaydi
            try:
                admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))
            except psycopg.errors.ObjectInUse:
                raise ValueError("bot hali ishlayapti, avval uni to'xtating") from None
            admin.execute(sql.SQL("ALTER DATABASE {} RENAME TO {}").format(
                sql.Identifier(fresh), sql.Identifier(name)))
        except BaseException:
            admin.execute(drop)
            raise
    return safety
