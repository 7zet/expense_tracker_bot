"""Zaxira nusxa olish va qaytarish:

    python -m scripts.backup                  nusxa olish
    python -m scripts.backup restore FAYL     nusxadan tiklash (avval botni to'xtating)

Nusxa olish bot ishlab turganda ham xavfsiz. Faylni oddiy nusxalash xavfli, chunki oxirgi
yozuvlar hali alohida -wal faylida turgan bo'lishi mumkin."""

import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path

from config import load_config

KEEP = 14


def backup(db_path: Path, now: datetime) -> Path:
    """Nusxa yo'lini qaytaradi. Oxirgi KEEP tasi saqlanadi."""
    if not db_path.exists():
        raise FileNotFoundError(db_path)
    folder = db_path.parent / "backups"
    folder.mkdir(exist_ok=True)
    target = folder / f"bot_{now:%Y-%m-%d_%H-%M-%S}.db"
    partial = target.with_suffix(".tmp")
    with closing(sqlite3.connect(db_path)) as source, closing(sqlite3.connect(partial)) as copy:
        source.backup(copy)
        copy.execute("PRAGMA journal_mode = DELETE")  # nusxa bitta faylning o'zida bo'lsin
        if copy.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("Nusxa buzilgan chiqdi")
    partial.rename(target)
    for old in sorted(folder.glob("bot_*.db"))[:-KEEP]:
        old.unlink()
    return target


def restore(db_path: Path, copy_path: Path, now: datetime) -> Path | None:
    """Bazani nusxadagi holatga qaytaradi. Hozirgi bazaning nusxasi avval olinadi va yo'li qaytadi."""
    if not copy_path.exists():
        raise FileNotFoundError(copy_path)
    with closing(sqlite3.connect(f"file:{copy_path.resolve()}?mode=ro", uri=True)) as source:
        try:
            source.execute("SELECT COUNT(*) FROM schema_version").fetchone()
        except sqlite3.DatabaseError:
            raise ValueError("bu fayl botning bazasi emas") from None
        db_path.parent.mkdir(parents=True, exist_ok=True)
        safety = backup(db_path, now) if db_path.exists() else None
        with closing(sqlite3.connect(db_path)) as target:
            source.backup(target)
    return safety


def main(args: list[str]) -> None:
    db_path = Path(load_config().db_path)
    try:
        if not args:
            print(f"Nusxa olindi: {backup(db_path, datetime.now())}")
        elif len(args) == 2 and args[0] == "restore":
            safety = restore(db_path, Path(args[1]), datetime.now())
            print(f"Tiklandi: {args[1]}" + (f"\nOldingi holat nusxasi: {safety}" if safety else ""))
        else:
            sys.exit("Ishlatish: python -m scripts.backup [restore FAYL]")
    except FileNotFoundError as error:
        sys.exit(f"Fayl topilmadi: {error}")
    except ValueError as error:
        sys.exit(f"Tiklab bo'lmadi: {error}")


if __name__ == "__main__":
    main(sys.argv[1:])
