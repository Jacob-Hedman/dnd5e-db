"""Parse the cached dnd5e.wikidot.com pages (2014 rules) and merge them over the SRD base layer.

Input: sources/wikidot/raw/*.html (from 10_crawl_wikidot.py). Nothing is fetched here.

Merge rule (the plan's step 4): an entry the SRD already has (same table, ruleset and
normalised name, e.g. "Melf's Acid Arrow" = SRD "Acid Arrow") keeps its SRD row and licence; the
wiki only adds `data.also_in` (the book it appears in) and `data.aka`. Everything else is
inserted with origin 'wikidot', license 'proprietary', content_type 'official'.

Excluded (decided 2026-12-09): Unearthed Arcana, homebrew and other unofficial material. A page
whose every Source line is UA / homebrew / Plane Shift is dropped and counted in the report.

    python3 scripts/11_ingest_wikidot.py
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

from common import ROOT, connect, insert, md_to_plain, slugify
from wikihtml import (THIRD_PARTY_RE, canon_source, excluded_source, ordinal, page_body, page_title, sources_of, strip_sources,
                      to_markdown)

RAW = ROOT / "sources" / "wikidot" / "raw"
BASE = "https://dnd5e.wikidot.com/"
RS = "2014"
CLASSES = ["artificer", "barbarian", "bard", "cleric", "druid", "fighter", "monk", "paladin", "ranger",
           "rogue", "sorcerer", "warlock", "wizard", "blood-hunter"]
# The Blood Hunter (Matthew Mercer / Critical Role, published on D&D Beyond): the one class from the wiki's
# non-WotC material Jacob asked for (2026-12-09). Tagged third-party under one source name.
BLOOD_HUNTER = "Blood Hunter (Critical Role)"
BH_DATA = {
    "proficiencies": ["Light Armor", "Medium Armor", "Shields", "Simple Weapons", "Martial Weapons", "Alchemist's Supplies",
                      "Saving Throw: DEX", "Saving Throw: INT"],
    "proficiency_choices": ["Choose three from Acrobatics, Arcana, Athletics, History, Insight, Investigation, Religion, and Survival"],
    "multiclassing": {
        "prerequisites": [{"ability_score": {"index": "int", "name": "INT"}, "minimum_score": 13}],
        "prerequisite_options": {"choose": 1, "from": {"options": [
            {"ability_score": {"index": "str", "name": "STR"}, "minimum_score": 13},
            {"ability_score": {"index": "dex", "name": "DEX"}, "minimum_score": 13}]}},
        # Not stated on the wiki page; taken as the class's armour and weapons (unverified against D&D Beyond).
        "proficiencies": [{"name": n} for n in ("Light Armor", "Medium Armor", "Shields", "Simple Weapons", "Martial Weapons")],
    },
}
# Class-category pages that are option lists, not subclasses.
OPTION_PAGES = {
    "artificer:infusions": ("infusion", "artificer"),
    "warlock:eldritch-invocations": ("invocation", "warlock"),
    "fighter:battle-master:maneuvers": ("maneuver", "fighter"),
    "blood-hunter:blood-curse": ("blood-curse", "blood-hunter"),
    "blood-hunter:mutagens": ("mutagen", "blood-hunter"),
    "monk:four-elements:disciplines": ("elemental-discipline", "monk"),
}
SKIP_PAGE_RE = re.compile(r"(-hb|-reborn|-pc|testpage|page-setup)$|^fighter:(gunslinger|renegade)")
MISC_PAGES = {
    "weapons": "Equipment", "armor": "Equipment", "adventuring-gear": "Equipment", "tools": "Equipment",
    "firearms": "Equipment", "explosives": "Equipment", "mounts-vehicles": "Equipment", "trinkets": "Equipment",
    "siege-equipment": "Equipment", "poisons": "Equipment", "artifact-properties": "Magic Items",
    "charms": "Supernatural Gifts", "dark-gifts": "Supernatural Gifts", "draconic-gifts": "Supernatural Gifts",
    "supernatural-gifts": "Supernatural Gifts", "this-is-your-life": "Character Creation",
    "sidekicks": "Variant Rules", "spell-points": "Variant Rules", "madness": "Variant Rules",
}

report = Counter()
excluded: list[str] = []


def norm(name: str) -> str:
    n = name.lower().replace("’", "'")
    n = re.sub(r"\s*\(.*?\)\s*$", "", n)
    n = re.sub(r"^[a-z]+(?: [a-z]+)?'s ", "", n)  # "Melf's Acid Arrow" -> "acid arrow"
    return re.sub(r"[^a-z0-9]+", " ", n).strip()


def page_name(f: Path) -> str:
    return f.stem.replace("__", ":")


def load(page: str):
    raw = (RAW / (page.replace(":", "__") + ".html")).read_text(encoding="utf-8", errors="replace")
    return raw, to_markdown(page_body(raw))


def first_source(sources: list[str]) -> str:
    keep = [s for s in sources if not excluded_source([s])]
    return (keep or sources or ["dnd5e.wikidot.com"])[0]


def common_row(page: str, name: str, md: str, sources: list[str], data: dict | None = None) -> dict:
    if page.startswith("blood-hunter"):
        sources = [BLOOD_HUNTER]
    return {
        "slug": slugify(name), "name": name, "ruleset": RS, "source": first_source(sources),
        "content_type": "third-party" if THIRD_PARTY_RE.search(first_source(sources)) or page.startswith("blood-hunter") else "official",
        "license": "proprietary", "origin": "wikidot",
        "source_url": BASE + page, "text_md": md, "data": {**(data or {}), **({"sources": sources} if len(sources) > 1 else {})},
    }


SUBCLASS_WORDS = re.compile(r"\b(path|college|domain|circle|way|oath|conclave|school|bloodline|of|the)\b")


def subclass_key(name: str) -> str:
    """'Path of the Berserker' and 'Berserker', 'Draconic Bloodline' and 'Draconic' are one subclass."""
    return re.sub(r"\s+", " ", SUBCLASS_WORDS.sub(" ", norm(name))).strip()


def existing(con, table: str, name: str, where: str = "", args: tuple = (), exact: bool = False):
    keyf = (lambda n: n.lower()) if exact else subclass_key if table == "subclass" else norm
    key = keyf(name)
    for r in con.execute(f"SELECT id, name, origin, data FROM {table} WHERE ruleset=? {where}", (RS, *args)):
        if keyf(r["name"]) == key:
            return r
    return None


def upsert(con, table: str, row: dict, where: str = "", args: tuple = (), exact: bool = False) -> str:
    """Insert a wiki row unless the SRD (or an earlier wiki page) already has it. Returns the slug used.
    exact=True matches the name as written ("Tabaxi (VGM)" is not "Tabaxi")."""
    hit = existing(con, table, row["name"], where, args, exact)
    if hit:
        if hit["origin"] != "wikidot":
            data = json.loads(hit["data"] or "{}")
            data["also_in"] = row["source"]
            data["wikidot_url"] = row["source_url"]
            if hit["name"] != row["name"]:
                data["aka"] = row["name"]
            con.execute(f"UPDATE {table} SET data=? WHERE id=?", (json.dumps(data, sort_keys=True), hit["id"]))
            report[f"{table}: matched SRD"] += 1
        else:
            report[f"{table}: duplicate page"] += 1
        return con.execute(f"SELECT slug FROM {table} WHERE id=?", (hit["id"],)).fetchone()[0]
    slug = row["slug"]
    n = 2
    while con.execute(f"SELECT 1 FROM {table} WHERE slug=? AND ruleset=?", (slug, RS)).fetchone():
        slug = f"{row['slug']}-{n}"
        n += 1
    insert(con, table, {**row, "slug": slug})
    report[f"{table}: added"] += 1
    return slug


def field(md: str, label: str) -> str | None:
    m = re.search(rf"\*\*{re.escape(label)}:?\*\*:?\s*(.+)", md)
    return m.group(1).strip().rstrip("  ").strip() if m else None


def drop_fields(md: str, labels: list[str]) -> str:
    for lab in labels:
        md = re.sub(rf"^\*\*{re.escape(lab)}:?\*\*:?.*$\n?", "", md, flags=re.M)
    return md


def skip(page: str, sources: list[str]) -> bool:
    if excluded_source(sources):
        excluded.append(page)
        return True
    return False


# ------------------------------------------------------------------ per page type

SCHOOLS = "abjuration|conjuration|divination|enchantment|evocation|illusion|necromancy|transmutation"


def spell(con, page, raw, md):
    sources = sources_of(md)
    if skip(page, sources):
        return
    name = page_title(raw)
    body = strip_sources(md)
    m = re.search(rf"^\*(?:(\d)\w\w-level ({SCHOOLS})|({SCHOOLS}) cantrip)(.*?)\*$", body, re.M | re.I)
    level = int(m.group(1)) if m and m.group(1) else 0
    school = ((m.group(2) or m.group(3)) if m else "").title() or None
    ritual = 1 if m and "ritual" in (m.group(4) or "").lower() else 0
    ct, rng, comp, dur = (field(body, x) for x in ("Casting Time", "Range", "Components", "Duration"))
    lists = field(body, "*Spell Lists.*") or ""
    hl = re.search(r"\*\*\*At Higher Levels\.\*\*\*\s*(.+)", body)
    text = re.sub(r"^\*.*?\*$\n?", "", body, count=1, flags=re.M) if m else body
    text = drop_fields(text, ["Casting Time", "Range", "Components", "Duration"])
    text = re.sub(r"^\*\*\*(At Higher Levels|Spell Lists)\.\*\*\*.*$\n?", "", text, flags=re.M).strip()
    classes = [slugify(c.split("(")[0]) for c in re.split(r",\s*", re.sub(r"\*", "", lists)) if c.strip()]
    mat = re.search(r"M \((.+)\)\s*$", comp or "")
    slug = upsert(con, "spell", {
        **common_row(page, name, text, sources), "level": level, "school": school, "casting_time": ct, "range": rng,
        "components": re.sub(r"\s*\(.*\)$", "", comp or "") or None, "material": mat.group(1) if mat else None,
        "duration": dur, "concentration": 1 if dur and "concentration" in dur.lower() else 0, "ritual": ritual,
        "higher_levels": hl.group(1).strip() if hl else None, "classes": ",".join(c for c in classes if c in CLASSES),
    })
    for c in classes:
        if c in CLASSES:
            con.execute("INSERT OR IGNORE INTO spell_list VALUES (?,?,?,NULL)", (slug, RS, c))


def feat(con, page, raw, md):
    sources = sources_of(md)
    if skip(page, sources):
        return
    body = strip_sources(md)
    pre = re.search(r"^\*{0,3}Prerequisites?:\*{0,3}\s*(.+?)\*{0,3}$", body, re.M)
    if pre:
        body = body.replace(pre.group(0), "").strip()
    prereq = pre.group(1).strip("* ") if pre else None
    racial = bool(prereq and re.search(r"\b(dwarf|elf|gnome|halfling|human|dragonborn|half-orc|half-elf|tiefling|orc|kobold|goblin)\b", prereq, re.I))
    upsert(con, "feat", {**common_row(page, page_title(raw), body, sources), "category": "racial" if racial else "general",
                         "prerequisite": prereq, "repeatable": 0})


def background(con, page, raw, md):
    sources = sources_of(md)
    if skip(page, sources):
        return
    name = re.sub(r"^Background:\s*", "", page_title(raw))
    body = strip_sources(md)
    if not field(body, "Skill Proficiencies"):  # "Optional Background Features", "Heroic Chronicle": rules pages, not backgrounds
        report["background: no skills (not a background)"] += 1
        return
    upsert(con, "background", {**common_row(page, name, body, sources),
                               "skills": field(body, "Skill Proficiencies"), "tools": field(body, "Tool Proficiencies"),
                               "languages": field(body, "Languages")})


def magic_item(con, page, raw, md):
    sources = sources_of(md)
    if skip(page, sources):
        return
    body = strip_sources(md)
    m = re.search(r"^\*([^*\n]+?),\s*(common|uncommon|rare|very rare|legendary|artifact|rarity varies|varies|unknown rarity)([^*\n]*)\*$", body, re.M | re.I)
    if not m:  # index pages ("Magic Items: Armor", "All Items") have no type/rarity line
        report["pages not used"] += 1
        return
    item_type = m.group(1).strip() if m else None
    rarity = m.group(2).lower() if m else None
    tail = (m.group(3) if m else "") or ""
    att = "attunement" in tail.lower()
    by = re.search(r"attunement (by [^)]+)", tail, re.I)
    upsert(con, "magic_item", {**common_row(page, page_title(raw), body, sources), "item_type": item_type,
                               "rarity": rarity, "attunement": 1 if att else 0, "attunement_by": by.group(1) if by else None})


def split_tabs(raw: str) -> list[str]:
    """Lineage pages hold one tab per book version; return each tab's HTML (first = page default)."""
    body = page_body(raw)
    parts = re.split(r'<div id="wiki-tab-0-\d+"[^>]*>', body)
    return parts[1:] if len(parts) > 1 else [body]


BOOK_ABBR = {
    "PHB": "Player's Handbook", "VGM": "Volo's Guide to Monsters", "MTF": "Mordenkainen's Tome of Foes",
    "MPMM": "Mordenkainen Presents: Monsters of the Multiverse", "MMotM": "Mordenkainen Presents: Monsters of the Multiverse",
    "MPMotM": "Mordenkainen Presents: Monsters of the Multiverse", "EEPC": "Elemental Evil Player's Companion",
    "SCAG": "Sword Coast Adventurer's Guide", "E:RLW": "Eberron: Rising from the Last War", "EGW": "Explorer's Guide to Wildemount",
    "GGR": "Guildmaster's Guide to Ravnica", "MOT": "Mythic Odysseys of Theros", "VRGR": "Van Richten's Guide to Ravenloft",
    "FTD": "Fizban's Treasury of Dragons", "WBW": "The Wild Beyond the Witchlight", "AWM": "Adventures with Muk, Extra Life 2019",
    "OGA": "One Grung Above", "LR": "Locathah Rising, Extra Life 2019", "SCC": "Strixhaven: A Curriculum of Chaos",
    "TTP": "The Tortle Package", "AI": "Acquisitions Inc", "AAG": "Spelljammer: Adventures in Space - Astral Adventurer's Guide",
    "Homebrew": "Homebrew", "UA": "Unearthed Arcana", "EE": "Exploring Eberron",
    **{k: f"Plane Shift: {k}" for k in ("Innistrad", "Kaladesh", "Zendikar", "Zendkiar", "Ixalan", "Dominaria", "Amonkhet")},
}
BOOK_SHORT = {
    "Player's Handbook": "PHB", "Volo's Guide to Monsters": "VGM", "Mordenkainen's Tome of Foes": "MTF",
    "Mordenkainen Presents: Monsters of the Multiverse": "MPMM", "Elemental Evil Player's Companion": "EEPC",
    "Elemental Evil Player's Guide": "EEPC", "Sword Coast Adventurer's Guide": "SCAG", "Eberron: Rising from the Last War": "ERLW",
    "Eberron - Rising from the Last War": "ERLW", "Explorer's Guide to Wildemount": "EGW", "Guildmaster's Guide to Ravnica": "GGR",
    "Mythic Odysseys of Theros": "MOT", "Mythic Odyssey of Theros": "MOT", "Van Richten's Guide to Ravenloft": "VRGR",
    "Fizban's Treasury of Dragons": "FTD", "The Wild Beyond the Witchlight": "WBW", "The Tortle Package": "TTP",
    "Spelljammer: Adventures in Space": "AAG",
}
# Pages with neither a book heading nor a "(BOOK)" title.
LINEAGE_SOURCE = {"lineage:human-variant": "Player's Handbook", "lineage:custom": "Tasha's Cauldron of Everything",
                  "lineage:dragonborn-ravenite": "Explorer's Guide to Wildemount",
                  "lineage:warforged-standard": "Eberron: Rising from the Last War"}
ABILITY = {"strength": "str", "dexterity": "dex", "constitution": "con", "intelligence": "int", "wisdom": "wis", "charisma": "cha"}
TRAIT_RE = re.compile(r"^(?:- )?\*\*\*?([^*]+?)\.\*?\*\*\*?\s*(.+)$", re.M)


def lineage_versions(page: str, raw: str) -> list[tuple[str, str, str]]:
    """[(name, book, markdown)] for each book version on a lineage page; the first is the page's default."""
    title = page_title(raw)
    md = to_markdown(page_body(raw))
    heads = list(re.finditer(r"^# (.+)$", md, re.M))
    if heads:
        out, shared = [], md[: heads[0].start()].strip()
        for i, h in enumerate(heads):
            head = h.group(1).strip()
            block = md[h.end(): heads[i + 1].start() if i + 1 < len(heads) else len(md)].strip()
            src = sources_of(block)
            if head.endswith("Features") and not src:  # "Aven Features": traits shared by the versions below
                shared = (shared + "\n\n" + block).strip()
                continue
            book = src[0] if src else canon_source(head)
            out.append((title, book, (shared + "\n\n" + strip_sources(block)).strip()))
            shared = ""
        return out
    m = re.search(r"\s*\(([^)]+)\)\s*$", title)
    if m and m.group(1) in BOOK_ABBR:
        return [(title[: m.start()].strip(), canon_source(BOOK_ABBR[m.group(1)]), md)]
    if page in LINEAGE_SOURCE:
        return [(title, LINEAGE_SOURCE[page], md)]
    src = sources_of(md)
    return [(title, src[0], strip_sources(md))] if src else []


traits_done: set[str] = set()


def lineage(con, page, raw, md):
    if page == "lineage:all" or page.endswith("-ee"):  # -ee: Exploring Eberron (DMs Guild) pages
        return
    versions = [v for v in lineage_versions(page, raw) if not excluded_source([v[1]])]
    if not versions:
        excluded.append(page)
        return
    base = page.split(":", 1)[1].split("-")[0]
    for i, (name, book, body) in enumerate(versions):
        if i > 0:  # later book versions get their own row: "Tabaxi (VGM)"
            name = f"{name} ({BOOK_SHORT.get(book, book)})"
        body = re.sub(r"^\*\*\*(.+?)\*\*\*$", r"*\1*", body, flags=re.M)  # bold-italic intro paragraphs -> italic
        traits = [(t.strip(), x.strip()) for t, x in TRAIT_RE.findall(body)]
        tmap = {t.lower(): x for t, x in traits}
        asi = tmap.get("ability score increase") or tmap.get("ability score increases") or ""
        bonuses = [f"{ABILITY[w.lower()]}+{n}" for w, n in
                   re.findall(r"(Strength|Dexterity|Constitution|Intelligence|Wisdom|Charisma) score increases? by (\d)", asi)]
        each = re.search(r"((?:(?:Strength|Dexterity|Constitution|Intelligence|Wisdom|Charisma)(?:,\s*(?:and\s+)?|\s+and\s+))+(?:Strength|Dexterity|Constitution|Intelligence|Wisdom|Charisma)) scores each increase by (\d)", asi)
        if not bonuses and each:  # "Your Strength, Constitution, and Charisma scores each increase by 1"
            bonuses = [f"{ABILITY[w.lower()]}+{each.group(2)}" for w in re.findall(r"Strength|Dexterity|Constitution|Intelligence|Wisdom|Charisma", each.group(1))]
        if not bonuses and re.search(r"increase one (?:ability )?score by 2", asi, re.I):
            bonuses = ["any+2", "any+1"]  # the "+2 and +1, or three +1s" rule; the sheet offers the +2/+1 form
        elif not bonuses and re.search(r"two different ability scores of your choice increase by 1", asi, re.I):
            bonuses = ["any+1", "any+1"]
        elif not bonuses and re.search(r"one ability score of your choice increases by 2", asi, re.I):
            bonuses = ["any+2"]
        size = re.search(r"\b(Tiny|Small|Medium|Large)\b", tmap.get("size", ""))
        speed = re.search(r"(\d+) feet", tmap.get("speed", "")) or re.search(r"walking speed (?:is|of) (\d+) feet", body)
        ctype = re.search(r"You are an? (\w+)", tmap.get("creature type", tmap.get("type", "")))
        dv = re.search(r"(\d+) feet", tmap.get("darkvision", tmap.get("superior darkvision", "")))
        parent = base if base != page.split(":", 1)[1] and con.execute(
            "SELECT 1 FROM species WHERE slug=? AND ruleset=?", (base, RS)).fetchone() else None
        slug = upsert(con, "species", {**common_row(page, name, body, [book], {"versions": len(versions)} if len(versions) > 1 else None),
                                       "parent_slug": parent, "creature_type": ctype.group(1).title() if ctype else "Humanoid",
                                       "size": size.group(1) if size else None, "speed": int(speed.group(1)) if speed else None,
                                       "ability_bonuses": ",".join(bonuses) or None, "darkvision": int(dv.group(1)) if dv else None},
                      exact=i > 0)
        if slug not in traits_done and con.execute("SELECT origin FROM species WHERE slug=? AND ruleset=?", (slug, RS)).fetchone()[0] == "wikidot":
            traits_done.add(slug)
            for j, (tname, ttext) in enumerate(traits):
                insert(con, "species_trait", {"species_slug": slug, "ruleset": RS, "name": tname, "text_md": ttext, "ord": j})


def sections(md: str, level: int = 3) -> list[tuple[str, str]]:
    """Split markdown on headings of the given level: [(title, body), ...]."""
    out, cur, buf = [], None, []
    for line in md.split("\n"):
        m = re.match(rf"^#{{{level}}} (.+)$", line)
        if m:
            if cur is not None:
                out.append((cur, "\n".join(buf).strip()))
            cur, buf = m.group(1).strip(), []
        elif cur is not None:
            buf.append(line)
    if cur is not None:
        out.append((cur, "\n".join(buf).strip()))
    return out


def feature_level(text: str) -> int | None:
    m = re.search(r"\b(?:at|starting at|beginning at|when you reach|reach|by) (\d+)(?:st|nd|rd|th) level", text, re.I)
    return int(m.group(1)) if m else ordinal(text[:200])


def table_level(con, cls: str, name: str) -> int | None:
    """Level at which the class table lists this feature, if it does."""
    key = norm(name)
    for lv, feats in con.execute("SELECT level, features FROM class_level WHERE class_slug=? AND ruleset=? ORDER BY level",
                                 (cls, RS)):
        if any(norm(f) == key for f in re.split(r",\s*", feats or "")):
            return lv
    return None


def class_page(con, page, raw, md):
    slug = page
    name = page_title(raw)
    hit_die = re.search(r"\*\*Hit Dice:\*\*\s*1d(\d+)", md)
    saves = field(md, "Saving Throws") or ""
    save_codes = ",".join(ABILITY[w.lower()] for w in re.findall(r"Strength|Dexterity|Constitution|Intelligence|Wisdom|Charisma", saves))
    have = con.execute("SELECT id FROM class WHERE slug=? AND ruleset=?", (slug, RS)).fetchone()
    intro = md.split("\n\n# ", 1)[0]
    if have:
        con.execute("UPDATE class SET data=json_set(data, '$.wikidot_url', ?) WHERE id=?", (BASE + page, have[0]))
        report["class: matched SRD"] += 1
    else:
        row = common_row(page, name, intro, ["Tasha's Cauldron of Everything"] if slug == "artificer" else [])
        if slug == "blood-hunter":
            row["data"] = {**row["data"], **BH_DATA}
            hit_die = hit_die or re.search(r"Hit Dice:\**\s*1d(\d+)", md)
        insert(con, "class", {**row,
                              "slug": slug, "hit_die": int(hit_die.group(1)) if hit_die else None,
                              "primary_ability": "Intelligence" if slug == "artificer" else "Strength or Dexterity" if slug == "blood-hunter" else None,
                              "saving_throws": save_codes or None,
                              "spellcasting": "half" if slug == "artificer" else None,
                              "casting_ability": "int" if slug == "artificer" else None, "subclass_level": 3})
        report["class: added"] += 1
        # class table from the first pipe table
        tbl = re.search(r"(\| Level \|.*?)(?:\n\n|$)", md, re.S)
        if tbl:
            rows = [r.strip("| ").split(" | ") for r in tbl.group(1).split("\n") if r.startswith("|") and "---" not in r]
            head = rows[0]
            for r in rows[1:]:
                lv = ordinal(r[0])
                if not lv:
                    continue
                cells = dict(zip(head, r))
                slots = [int(cells[k]) if cells.get(k, "-").isdigit() else 0 for k in ("1st", "2nd", "3rd", "4th", "5th", "6th", "7th", "8th", "9th")]
                extra = {k: v for k, v in cells.items() if k not in ("Level", "Proficiency Bonus", "Features", "Cantrips Known",
                                                                      "1st", "2nd", "3rd", "4th", "5th", "6th", "7th", "8th", "9th")}
                insert(con, "class_level", {
                    "class_slug": slug, "ruleset": RS, "level": lv,
                    "prof_bonus": int(cells.get("Proficiency Bonus", "+0").strip("+") or 0),
                    "features": cells.get("Features"),
                    "cantrips_known": int(cells["Cantrips Known"]) if cells.get("Cantrips Known", "-").isdigit() else None,
                    "slots": json.dumps(slots) if any(slots) else None, "class_specific": json.dumps(extra, sort_keys=True)})
    for title, text in sections(md, 3):
        if title.lower() in ("hit points", "proficiencies", "equipment", "quick build", "multiclassing"):
            continue
        clean = re.sub(r"\s*\(Optional\)\s*$", "", title)
        upsert(con, "class_feature", {**common_row(page, clean, text, [], {"optional": title.endswith("(Optional)")}),
                                      "source": BLOOD_HUNTER if slug == "blood-hunter" else "Tasha's Cauldron of Everything" if title.endswith("(Optional)") else (
                                          "Tasha's Cauldron of Everything" if slug == "artificer" else "Player's Handbook"),
                                      "slug": f"{slug}-{slugify(clean)}", "class_slug": slug, "subclass_slug": None,
                                      "level": table_level(con, slug, clean) or feature_level(text)},
               "AND class_slug=? AND subclass_slug IS NULL", (slug,))


def crimson_rites(con, md):
    """The Blood Hunter's Crimson Rites ("***Rite of the Flame.*** …") as class options."""
    for name, text in re.findall(r"^\*\*\*(Rite of [^.*]+)\.\*\*\*\s*(.+?)\s*$", md, re.M):
        lvl = re.search(r"Prerequisite: (\d+)(?:st|nd|rd|th) level", text)
        upsert(con, "class_option", {**common_row("blood-hunter", name, text, []), "kind": "crimson-rite",
                                     "slug": f"crimson-rite-{slugify(name)}", "class_slug": "blood-hunter",
                                     "prerequisite": f"{lvl.group(1)}th level" if lvl else None,
                                     "level_min": int(lvl.group(1)) if lvl else None},
               "AND kind=?", ("crimson-rite",))


# Choices listed inside a class or subclass feature ("- **Archery (PHB).** …"), stored as class options.
# page -> [(feature heading, kind, class_slug)]
LIST_OPTIONS = {
    "fighter": [("Fighting Style", "fighting-style", "fighter")],
    "paladin": [("Fighting Style", "fighting-style", "paladin")],
    "ranger": [("Fighting Style", "fighting-style", "ranger")],
    "sorcerer": [("Metamagic", "metamagic", "sorcerer")],
    "fighter:rune-knight": [("Rune Carver", "rune", "fighter")],
}
# The class pages tag these only on the fighter list (or not at all); all are from Tasha's Cauldron.
TCE_OPTIONS = {"blind fighting", "interception", "superior technique", "thrown weapon fighting", "unarmed fighting",
               "blessed warrior", "druidic warrior", "seeking spell", "transmuted spell"}
SRC_ABBR = {"PHB": "Player's Handbook", "TCE": "Tasha's Cauldron of Everything", "XGE": "Xanathar's Guide to Everything"}


def list_options(con, page, md):
    feats = dict(sections(md, 3))
    for heading, kind, cls in LIST_OPTIONS.get(page, []):
        text = feats.get(heading, "")
        items: list[list] = []
        for b in re.split(r"\n\s*\n(?=- )", text):
            m = re.match(r"- \*\*(.+?)\.?\*\*\s*(.*)", b.strip(), re.S)
            if m:
                items.append([m.group(1).strip().rstrip("."), m.group(2).strip()])
            elif items and b.strip().startswith("- "):
                items[-1][1] += "\n\n" + b.strip()[2:].strip()
        for name, body in items:
            tag = re.search(r"\s*\(([A-Za-z]+)\)$", name)
            if tag:
                if tag.group(1) == "UA" or tag.group(1) not in SRC_ABBR:
                    report[f"class_option: skipped {tag.group(1)}"] += 1
                    continue
                name = name[: tag.start()].strip()
            src = SRC_ABBR[tag.group(1)] if tag else ("Tasha's Cauldron of Everything" if kind == "rune" or name.lower() in TCE_OPTIONS
                                                     else "Player's Handbook")
            m = re.search(r"\s*\((\d+)(?:st|nd|rd|th) Level or Higher\)$", name, re.I)
            lvl = int(m.group(1)) if m else None
            name = name[: m.start()].strip() if m else name
            upsert(con, "class_option", {**common_row(page, name, body, [src]), "kind": kind,
                                         "slug": f"{kind}-{cls}-{slugify(name)}" if kind == "fighting-style" else f"{kind}-{slugify(name)}",
                                         "class_slug": cls,
                                         "prerequisite": (f"Rune Knight" + (f", {lvl}th level" if lvl else "")) if kind == "rune" else None,
                                         "level_min": lvl},
                   "AND kind=? AND class_slug=?", (kind, cls), exact=True)


def subclass_page(con, page, raw, md):
    sources = sources_of(md)
    if skip(page, sources):
        return
    cls, _, sub = page.partition(":")
    title = page_title(raw)
    name = title.split(":", 1)[1].strip() if ":" in title else title
    intro = strip_sources(md.split("\n\n### ", 1)[0])
    sslug = upsert(con, "subclass", {**common_row(page, name, intro, sources), "slug": slugify(name), "class_slug": cls,
                                     "flavor": None}, "AND class_slug=?", (cls,))
    for title_, text in sections(strip_sources(md), 3):
        upsert(con, "class_feature", {**common_row(page, title_, text, sources), "slug": f"{sslug}-{slugify(title_)}",
                                      "class_slug": cls, "subclass_slug": sslug, "level": feature_level(text)},
               "AND class_slug=? AND subclass_slug=?", (cls, sslug))


def option_page(con, page, raw, md, kind, cls):
    for title, text in sections(md, 3) or sections(md, 2) or sections(md, 6):
        pre = re.search(r"Prerequisites?:\s*([^*\n]+?)(?:Item:|\*|$)", text)
        lvl = re.search(r"(\d+)(?:st|nd|rd|th)[- ]level", pre.group(1)) if pre else None
        upsert(con, "class_option", {**common_row(page, title, text, ["Player's Handbook"]), "kind": kind,
                                     "slug": f"{kind}-{slugify(title)}", "class_slug": cls,
                                     "prerequisite": pre.group(1).strip() if pre else None,
                                     "level_min": int(lvl.group(1)) if lvl else None},
               "AND kind=?", (kind,))


def spell_lists(con, page, raw):
    cls = page.split(":", 1)[1]
    if cls not in CLASSES:
        return
    for s in re.findall(r'href="(?:https?://dnd5e\.wikidot\.com)?/spell:([a-z0-9-]+)"', page_body(raw)):
        row = con.execute("SELECT slug FROM spell WHERE ruleset=? AND (slug=? OR json_extract(data,'$.wikidot_url')=?)",
                          (RS, s, BASE + "spell:" + s)).fetchone()
        if row:
            con.execute("INSERT OR IGNORE INTO spell_list VALUES (?,?,?,NULL)", (row[0], RS, cls))
            report["spell_list: rows"] += 1


def gear_page(con, page, raw, md, category):
    sources = sources_of(md)
    if skip(page, sources):
        return
    upsert(con, "equipment", {**common_row(page, page_title(raw), strip_sources(md), sources), "category": category},
           "AND category=?", (category,))


def misc_page(con, page, raw, md, chapter):
    upsert(con, "rule", {**common_row(page, page_title(raw) or page.replace("-", " ").title(), md,
                                      sources_of(md) or ["dnd5e.wikidot.com"]), "chapter": chapter})


def main() -> int:
    con = connect()
    con.execute("DELETE FROM species_trait WHERE ruleset=? AND species_slug IN (SELECT slug FROM species WHERE origin='wikidot')", (RS,))
    for t in ("spell", "feat", "background", "magic_item", "species", "class_feature", "subclass", "class_option",
              "equipment", "rule"):
        con.execute(f"DELETE FROM {t} WHERE origin='wikidot'")
    con.execute("DELETE FROM class_level WHERE class_slug IN (SELECT slug FROM class WHERE origin='wikidot')")
    con.execute("DELETE FROM class WHERE origin='wikidot'")
    pages = sorted(page_name(f) for f in RAW.glob("*.html"))
    order = {"": 0}  # classes first, then subclasses, then spells, then lists
    def rank(p):
        cat = p.split(":", 1)[0] if ":" in p else ""
        if ":" not in p and p in CLASSES: return 0
        if cat in CLASSES: return 1
        if cat == "spell": return 2
        if cat == "spells": return 9
        return 5
    for page in sorted(pages, key=lambda p: (rank(p), p)):
        if SKIP_PAGE_RE.search(page):
            excluded.append(page)
            continue
        raw, md = load(page)
        if re.search(r"\((UA|HB|Homebrew)\)\s*$", page_title(raw)):
            excluded.append(page)
            continue
        cat = page.split(":", 1)[0] if ":" in page else ""
        try:
            if page in OPTION_PAGES:
                option_page(con, page, raw, md, *OPTION_PAGES[page])
            elif not cat and page in CLASSES:
                class_page(con, page, raw, md)
                if page == "blood-hunter":
                    crimson_rites(con, md)
                list_options(con, page, md)
            elif cat in CLASSES:
                subclass_page(con, page, raw, md)
                list_options(con, page, md)
            elif cat == "spell":
                spell(con, page, raw, md)
            elif cat == "spells":
                spell_lists(con, page, raw)
            elif cat == "feat":
                feat(con, page, raw, md)
            elif cat == "background":
                background(con, page, raw, md)
            elif cat == "wondrous-items":
                magic_item(con, page, raw, md)
            elif cat == "lineage":
                lineage(con, page, raw, md)
            elif cat == "poisons":
                gear_page(con, page, raw, md, "poison")
            elif cat == "siege-equipment":
                gear_page(con, page, raw, md, "siege")
            elif not cat and page in MISC_PAGES:
                misc_page(con, page, raw, md, MISC_PAGES[page])
            else:
                report["pages not used"] += 1
        except Exception as e:  # noqa: BLE001 — one bad page must not stop the build; listed below
            report["parse errors"] += 1
            print(f"  ERROR {page}: {e!r}")
    con.execute("UPDATE spell SET classes=(SELECT group_concat(class_slug) FROM (SELECT DISTINCT class_slug FROM spell_list l "
                "WHERE l.spell_slug=spell.slug AND l.ruleset=spell.ruleset AND l.subclass_slug IS NULL ORDER BY class_slug)) "
                "WHERE ruleset=?", (RS,))
    con.execute("INSERT OR REPLACE INTO meta VALUES ('wikidot_excluded', ?)", (json.dumps(sorted(excluded)),))
    con.commit()
    for k in sorted(report):
        print(f"{k:32} {report[k]}")
    print(f"{'excluded pages (UA/homebrew)':32} {len(excluded)}")
    return 1 if report["parse errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
