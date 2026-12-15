"""BirBosBot zaxirasini tiklash.

Ishlatish (DATABASE_URL yangi Postgres'ga yo'naltirilgan bo'lishi kerak):
    python restore.py birbosbot-backup-XXXX.json

Diqqat: mavjud jadvallardagi barcha ma'lumotlar zaxira bilan almashtiriladi.
"""
import json
import sys

import config
import database as db


def main():
    if len(sys.argv) != 2:
        print(__doc__)
        return 1
    if not config.DATABASE_URL:
        print("DATABASE_URL sozlanmagan")
        return 1
    with open(sys.argv[1], encoding="utf-8") as fh:
        data = json.load(fh)
    counts = {k: len(v) for k, v in data.get("tables", {}).items()}
    print("Zaxira tarkibi:", counts)
    if input("Mavjud ma'lumotlar almashtiriladi. Davom etasizmi? (yes/no): ").strip().lower() != "yes":
        print("Bekor qilindi")
        return 0
    db.import_snapshot(data)
    print("Tiklash tugadi ✅")
    return 0


if __name__ == "__main__":
    sys.exit(main())
