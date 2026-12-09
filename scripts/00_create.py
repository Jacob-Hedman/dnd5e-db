"""Create a fresh dnd5e.db from scripts/schema.sql and stamp it as a 5e database.

The build is rerunnable from scratch: this removes any existing dnd5e.db first.
    python3 scripts/00_create.py
"""
import sys
from datetime import datetime, timezone

from common import DB_PATH, EDITION, ROOT, connect


def main() -> int:
    if DB_PATH.exists():
        DB_PATH.unlink()
    con = connect()
    con.executescript((ROOT / "scripts" / "schema.sql").read_text())
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    con.executemany("INSERT INTO meta (k, v) VALUES (?, ?)", [
        ("edition", EDITION),
        ("rulesets", "2014,2024"),
        ("created", now),
        ("scope", "D&D 5th edition only. Never 3.5 or other editions; never UA or wiki homebrew."),
    ])
    con.commit()
    print(f"created {DB_PATH.name} (edition={EDITION})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
