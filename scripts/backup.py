"""Zaxira nusxa olish va qaytarish:

    python -m scripts.backup                  nusxa olish
    python -m scripts.backup restore FAYL     nusxadan tiklash (avval bot va worker'ni to'xtating)"""

import sys
from datetime import datetime
from pathlib import Path

from config import load_config
from db.backup import backup, restore


def main(args: list[str]) -> None:
    config = load_config()
    try:
        if not args:
            print(f"Nusxa olindi: {backup(config.database_url, config.backup_dir, datetime.now())}")
        elif len(args) == 2 and args[0] == "restore":
            safety = restore(config.database_url, config.backup_dir, Path(args[1]), datetime.now())
            print(f"Tiklandi: {args[1]}\nOldingi holat nusxasi: {safety}")
        else:
            sys.exit("Ishlatish: python -m scripts.backup [restore FAYL]")
    except FileNotFoundError as error:
        sys.exit(f"Fayl topilmadi: {error}")
    except (ValueError, RuntimeError) as error:
        sys.exit(f"Bajarilmadi: {error}")


if __name__ == "__main__":
    main(sys.argv[1:])
