"""Shared helpers for the dnd5e-db build scripts (stdlib only)."""
import html
import json
import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "dnd5e.db"
EDITION = "5e"  # written to meta.edition; exporters refuse a DB whose marker differs

RULESETS = ("2014", "2024")
SRD_SOURCE = {"2014": "SRD 5.1", "2024": "SRD 5.2.1"}
SRD_ORIGIN = {"2014": "srd-5.1", "2024": "srd-5.2.1"}

# Tables that share the common content columns (see schema.sql) and feed search_index.
CONTENT_TABLES = (
    "class", "subclass", "class_feature", "class_option", "species", "background", "feat",
    "spell", "equipment", "magic_item", "condition", "rule", "monster",
)
COMMON_COLS = ("slug", "name", "ruleset", "source", "content_type", "license", "origin",
               "source_url", "text_md", "text_plain", "data")

FULL_CASTERS = {"bard", "cleric", "druid", "sorcerer", "wizard"}
HALF_CASTERS = {"paladin", "ranger", "artificer"}
PACT_CASTERS = {"warlock"}


def connect(path: Path = DB_PATH) -> sqlite3.Connection:
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def slugify(name: str) -> str:
    s = html.unescape(name).lower().replace("’", "'").replace("'", "")
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s


_MD_STRIP = [
    (re.compile(r"!\[[^\]]*\]\([^)]*\)"), ""),          # images
    (re.compile(r"\[([^\]]+)\]\([^)]*\)"), r"\1"),       # links
    (re.compile(r"[*_`#>]+"), ""),                        # emphasis, code, headings, quotes
    (re.compile(r"^\s*[-+]\s+", re.M), ""),              # bullets
    (re.compile(r"^\|?[-:| ]+\|?$", re.M), ""),           # table rules
    (re.compile(r"\|"), " "),                             # table pipes
    (re.compile(r"[ \t]+"), " "),
    (re.compile(r"\n{3,}"), "\n\n"),
]


def md_to_plain(md: str) -> str:
    s = md or ""
    for rx, rep in _MD_STRIP:
        s = rx.sub(rep, s)
    return s.strip()


def as_md(desc) -> str:
    """SRD JSON text is a list of paragraphs (2014) or one string (2024)."""
    if desc is None:
        return ""
    if isinstance(desc, list):
        return "\n\n".join(str(p).strip() for p in desc if str(p).strip())
    return str(desc).strip()


def insert(con: sqlite3.Connection, table: str, row: dict, *, replace: bool = False) -> int:
    row = dict(row)
    if "data" in row and not isinstance(row["data"], str):
        row["data"] = json.dumps(row["data"], ensure_ascii=False, sort_keys=True)
    if "text_md" in row and "slug" in row and "text_plain" not in row:
        row["text_plain"] = md_to_plain(row["text_md"])
    cols = ", ".join(row)
    qs = ", ".join("?" for _ in row)
    verb = "INSERT OR REPLACE" if replace else "INSERT"
    cur = con.execute(f"{verb} INTO {table} ({cols}) VALUES ({qs})", tuple(row.values()))
    return cur.lastrowid


def cost_to_cp(cost) -> int | None:
    if not cost:
        return None
    if isinstance(cost, (int, float)):  # 2024 poisons: plain gp
        return int(round(cost * 100))
    mult = {"cp": 1, "sp": 10, "ep": 50, "gp": 100, "pp": 1000}.get(cost.get("unit"), None)
    q = cost.get("quantity")
    return None if mult is None or q is None else int(round(q * mult))


def spellcasting_kind(class_slug: str) -> str:
    if class_slug in FULL_CASTERS:
        return "full"
    if class_slug in HALF_CASTERS:
        return "half"
    if class_slug in PACT_CASTERS:
        return "pact"
    return "none"
