"""Parse the cached dnd2024.wikidot.com pages (2024 rules) and add what the SRD 5.2.1 lacks.

Input: sources/wikidot2024/raw/*.html (from 12_crawl_wikidot2024.py). Nothing is fetched here.

Same merge rule and helpers as 11_ingest_wikidot.py (loaded from it, with RS = '2024'): an entry the SRD
already has keeps its SRD row and licence and only gains `data.also_in`; everything else is inserted with
origin 'wikidot', license 'proprietary', content_type 'official'. Used: species, backgrounds, feats, spells,
the subclasses of the twelve Player's Handbook classes and the Sorcerer's Metamagic options. Unearthed Arcana and homebrew are dropped
(never crawled, and any page whose Source line says so is skipped).

    python3 scripts/13_ingest_wikidot2024.py
"""
import importlib.util
import json
import re
import sys
from pathlib import Path

from common import ROOT, connect, insert, slugify
from wikihtml import page_body, page_title, sources_of, strip_sources, to_markdown

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("wiki14", HERE / "11_ingest_wikidot.py")
w = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(w)
# The 2014 ingest's helpers read these module globals at call time.
w.RS = "2024"
w.BASE = "https://dnd2024.wikidot.com/"
w.RAW = ROOT / "sources" / "wikidot2024" / "raw"
RS = w.RS
CLASSES = ["barbarian", "bard", "cleric", "druid", "fighter", "monk", "paladin", "ranger", "rogue", "sorcerer", "warlock", "wizard"]
ABILITY = w.ABILITY
SCHOOLS = w.SCHOOLS


def load(page: str):
    raw = (w.RAW / (page.replace(":", "__") + ".html")).read_text(encoding="utf-8", errors="replace")
    return raw, to_markdown(page_body(raw))


def sources_ok(page: str, md: str) -> list[str] | None:
    src = sources_of(md)
    if not src or w.skip(page, src):
        if not src:
            w.report["pages without a source (not used)"] += 1
        return None
    return src


# ------------------------------------------------------------------ spells

def spell(con, page, raw, md):
    src = sources_ok(page, md)
    if not src:
        return
    body = strip_sources(md)
    m = re.search(rf"^\*(?:Level (\d) ({SCHOOLS})|({SCHOOLS}) Cantrip)\s*(\([^)]*\))?([^*\n]*)\*\s*$", body, re.M | re.I)
    if not m:
        w.report["spell: no level line (not used)"] += 1
        return
    level = int(m.group(1)) if m.group(1) else 0
    school = (m.group(2) or m.group(3)).title()
    classes = [slugify(c) for c in re.split(r",\s*", (m.group(4) or "").strip("()")) if c.strip()]
    ritual = 1 if "ritual" in (m.group(5) or "").lower() else 0
    ct, rng, comp, dur = (w.field(body, x) for x in ("Casting Time", "Range", "Components", "Duration"))
    if ct and "ritual" in ct.lower():
        ritual = 1
    hl = re.search(r"\*\*(?:Using a Higher-Level Spell Slot|Cantrip Upgrade)\.\*\*\s*(.+)", body)
    text = body.replace(m.group(0), "", 1)
    text = w.drop_fields(text, ["Casting Time", "Range", "Components", "Duration"]).strip()
    mat = re.search(r"M \((.+)\)\s*$", comp or "")
    slug = w.upsert(con, "spell", {
        **w.common_row(page, page_title(raw), text, src), "level": level, "school": school, "casting_time": ct, "range": rng,
        "components": re.sub(r"\s*\(.*\)$", "", comp or "") or None, "material": mat.group(1) if mat else None,
        "duration": dur, "concentration": 1 if dur and "concentration" in dur.lower() else 0, "ritual": ritual,
        "higher_levels": hl.group(1).strip() if hl else None, "classes": ",".join(c for c in classes if c in CLASSES),
    })
    for c in classes:
        if c in CLASSES:
            con.execute("INSERT OR IGNORE INTO spell_list VALUES (?,?,?,NULL)", (slug, RS, c))


# ------------------------------------------------------------------ feats

def feat(con, page, raw, md):
    src = sources_ok(page, md)
    if not src:
        return
    body = strip_sources(md)
    head = re.search(r"^\*([^*\n]+)\*\s*$", body, re.M)
    line = head.group(1).strip() if head and body.index(head.group(0)) < 40 else ""
    cat_m = re.match(r"([A-Za-z' ]+?) Feat\b", line)
    pre = re.search(r"Prerequisites?:\s*([^)]+)\)?", line)
    if cat_m:
        category = slugify(cat_m.group(1))
    elif pre and "fighting style" in pre.group(1).lower():
        category = "fighting-style"
    else:
        category = "general"
    if line:
        body = body.replace(head.group(0), "", 1).strip()
    repeatable = 1 if re.search(r"\*\*Repeatable\.\*\*", body) else 0
    w.upsert(con, "feat", {**w.common_row(page, page_title(raw), body, src), "category": category,
                           "prerequisite": pre.group(1).strip().rstrip(")") if pre else None, "repeatable": repeatable})


# ------------------------------------------------------------------ backgrounds

def background(con, page, raw, md):
    src = sources_ok(page, md)
    if not src:
        return
    body = strip_sources(md)
    abl = w.field(body, "Ability Scores") or ""
    opts = ",".join(ABILITY[a.lower()] for a in re.findall(r"Strength|Dexterity|Constitution|Intelligence|Wisdom|Charisma", abl))
    skills = (w.field(body, "Skill Proficiencies") or "").replace(" and ", ", ") or None
    tools = w.field(body, "Tool Proficiency") or w.field(body, "Tool Proficiencies")
    name = re.sub(r"^Background:\s*", "", page_title(raw))
    equip = w.field(body, "Equipment")  # same shape as SRD 5.2.1: "Choose A or B: (A) ...; or (B) 50 GP"
    data = {"equipment_options": [{"choose": 1, "desc": equip}]} if equip else None
    w.upsert(con, "background", {**w.common_row(page, name, body, src, data), "skills": skills, "tools": tools,
                                 "languages": w.field(body, "Languages"), "ability_options": opts or None,
                                 "feat": w.field(body, "Feat")})
    if tools:  # SRD rows that lack a tool (Soldier's gaming set) take the wiki's
        con.execute("UPDATE background SET tools=? WHERE ruleset=? AND name=? AND origin!='wikidot' AND tools IS NULL", (tools, RS, name))


# ------------------------------------------------------------------ species

TRAIT = re.compile(r"^\*\*([^*]+?)\.\*\*\s*(.+?)(?=\n\*\*[^*]+?\.\*\*|\n#|\Z)", re.M | re.S)


def sfield(md, label):  # "**Size.** text" or "**Size:** text"
    m = re.search(rf"\*\*{re.escape(label)}[.:]?\*\*[.:]?\s*(.+)", md)
    return m.group(1).strip() if m else None


def species(con, page, raw, md):
    src = sources_ok(page, md)
    if not src:
        return
    body = strip_sources(md)
    name = page_title(raw)
    m = re.search(r"^#+ [^\n]*Traits\s*$", body, re.M)  # "### Boggart Traits"; else the whole page
    traits_md = body[m.end():] if m else body
    size = re.search(r"\b(Tiny|Small|Medium|Large)\b", sfield(body, "Size") or "")
    speed = re.search(r"(\d+) feet", sfield(body, "Speed") or "")
    ctype = re.search(r"\b(Aberration|Beast|Celestial|Construct|Dragon|Elemental|Fey|Fiend|Giant|Humanoid|Monstrosity|Ooze|Plant|Undead)\b",
                      sfield(body, "Creature Type") or "")
    ctype = ctype.group(1) if ctype else "Humanoid"
    dv = re.search(r"Darkvision with a range of (\d+) feet|see in dim light within (\d+) feet", body)
    hit = w.existing(con, "species", name, "AND parent_slug IS NULL")
    slug = w.upsert(con, "species", {**w.common_row(page, name, body, src), "parent_slug": None, "creature_type": ctype,
                                     "size": size.group(1) if size else None, "speed": int(speed.group(1)) if speed else None,
                                     "ability_bonuses": None, "darkvision": int(dv.group(1) or dv.group(2)) if dv else None},
                    "AND parent_slug IS NULL")
    if hit:  # the SRD's species keeps its own traits
        return
    for j, (tname, ttext) in enumerate(TRAIT.findall(traits_md)):
        if tname.strip().lower() in ("creature type", "size", "speed"):
            continue
        insert(con, "species_trait", {"species_slug": slug, "ruleset": RS, "name": tname.strip(), "text_md": ttext.strip(), "ord": j})


# ------------------------------------------------------------------ subclasses

def subclass(con, page, raw, md):
    src = sources_ok(page, md)
    if not src:
        return
    cls = page.split(":", 1)[0]
    name = page_title(raw)
    name = name.split(":", 1)[1].strip() if ":" in name else name
    body = strip_sources(md)
    feats = w.sections(body, 3)
    if not any(re.match(r"Level \d+:", t) for t, _ in feats):
        w.report["subclass: no level features (not used)"] += 1
        return
    if w.existing(con, "subclass", name, "AND class_slug=?", (cls,)):
        w.upsert(con, "subclass", {**w.common_row(page, name, "", src), "class_slug": cls, "flavor": None}, "AND class_slug=?", (cls,))
        return
    intro = body.split("\n### ", 1)[0].strip()
    sslug = w.upsert(con, "subclass", {**w.common_row(page, name, intro, src), "slug": slugify(name), "class_slug": cls, "flavor": None},
                     "AND class_slug=?", (cls,))
    for title, text in feats:
        m = re.match(r"Level (\d+):\s*(.+)", title)
        if not m:
            continue
        fname = m.group(2).strip()
        w.upsert(con, "class_feature", {**w.common_row(page, fname, text, src), "slug": f"{sslug}-{slugify(fname)}",
                                        "class_slug": cls, "subclass_slug": sslug, "level": int(m.group(1))},
                 "AND class_slug=? AND subclass_slug=?", (cls, sslug))


# ------------------------------------------------------------------ class options

def metamagic(con, page, raw, md):
    """sorcerer:metamagic: the ten Metamagic options, one "### Name" section each (Source, Cost, text)."""
    for name, text in w.sections(md, 3):
        src = re.search(r"^Source:\s*(.+?)\s*$", text, re.M)
        sources = [src.group(1)] if src else ["Player's Handbook"]
        if w.skip(page, sources):
            continue
        body = re.sub(r"^Source:.*\n?", "", text, flags=re.M).strip()
        w.upsert(con, "class_option", {**w.common_row(page, name, body, sources), "kind": "metamagic",
                                       "slug": f"metamagic-{slugify(name)}", "class_slug": "sorcerer",
                                       "prerequisite": None, "level_min": None},
                 "AND kind=?", ("metamagic",))


def main() -> int:
    con = connect()
    con.execute("DELETE FROM species_trait WHERE ruleset=? AND species_slug IN (SELECT slug FROM species WHERE origin='wikidot' AND ruleset=?)", (RS, RS))
    con.execute("DELETE FROM spell_list WHERE ruleset=? AND spell_slug IN (SELECT slug FROM spell WHERE origin='wikidot' AND ruleset=?)", (RS, RS))
    for t in ("spell", "feat", "background", "species", "class_feature", "subclass", "class_option"):
        con.execute(f"DELETE FROM {t} WHERE origin='wikidot' AND ruleset=?", (RS,))
    pages = sorted(f.stem.replace("__", ":") for f in w.RAW.glob("*.html"))
    for page in pages:
        cat, _, rest = page.partition(":")
        if rest in ("main", "spell-list", "") or re.search(r"(-hb|-ua)$", page):
            continue
        raw, md = load(page)
        try:
            if cat == "spell":
                spell(con, page, raw, md)
            elif cat == "feat":
                feat(con, page, raw, md)
            elif cat == "background":
                background(con, page, raw, md)
            elif cat == "species":
                species(con, page, raw, md)
            elif page == "sorcerer:metamagic":
                metamagic(con, page, raw, md)
            elif cat in CLASSES:
                subclass(con, page, raw, md)
            else:
                w.report["pages not used"] += 1
        except Exception as e:  # noqa: BLE001 — one bad page must not stop the build; listed below
            w.report["parse errors"] += 1
            print(f"  ERROR {page}: {e!r}")
    con.execute("UPDATE spell SET classes=(SELECT group_concat(class_slug) FROM (SELECT DISTINCT class_slug FROM spell_list l "
                "WHERE l.spell_slug=spell.slug AND l.ruleset=spell.ruleset AND l.subclass_slug IS NULL ORDER BY class_slug)) "
                "WHERE ruleset=?", (RS,))
    old = json.loads((con.execute("SELECT v FROM meta WHERE k='wikidot_excluded'").fetchone() or ["[]"])[0])
    con.execute("INSERT OR REPLACE INTO meta VALUES ('wikidot_excluded', ?)", (json.dumps(sorted(set(old) | set(w.excluded))),))
    con.commit()
    for k in sorted(w.report):
        print(f"  {k}: {w.report[k]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
