"""Ingest the SRD 5.1 (2014) and SRD 5.2.1 (2024) base layer.

Source: sources/srd/<ruleset>/*.json, the English data of 5e-bits/5e-database pinned in
sources/srd/PINNED.txt (code MIT; the game text is Wizards of the Coast's SRD, CC-BY-4.0).
Every row gets license CC-BY-4.0, content_type official, origin srd-5.1 / srd-5.2.1.

    python3 scripts/01_ingest_srd.py
"""
import json
import sys

from common import (ROOT, SRD_ORIGIN, SRD_SOURCE, as_md, connect, cost_to_cp, insert,
                    spellcasting_kind)

SRD = ROOT / "sources" / "srd"

# Rules facts the SRD JSON leaves out for 2014 (PHB 2014 class tables / "Quick Build").
SUBCLASS_LEVEL_2014 = {"barbarian": 3, "bard": 3, "cleric": 1, "druid": 2, "fighter": 3, "monk": 3, "paladin": 3,
                       "ranger": 3, "rogue": 3, "sorcerer": 1, "warlock": 1, "wizard": 2, "artificer": 3}
PRIMARY_2014 = {"barbarian": "Strength", "bard": "Charisma", "cleric": "Wisdom", "druid": "Wisdom",
                "fighter": "Strength or Dexterity", "monk": "Dexterity and Wisdom", "paladin": "Strength and Charisma",
                "ranger": "Dexterity and Wisdom", "rogue": "Dexterity", "sorcerer": "Charisma", "warlock": "Charisma",
                "wizard": "Intelligence", "artificer": "Intelligence"}


def load(ruleset: str, name: str) -> list[dict]:
    p = SRD / ruleset / f"5e-SRD-{name}.json"
    return json.loads(p.read_text()) if p.exists() else []


def base(ruleset: str, slug: str, name: str, text_md: str = "", data: dict | None = None) -> dict:
    return {
        "slug": slug, "name": name, "ruleset": ruleset, "source": SRD_SOURCE[ruleset],
        "content_type": "official", "license": "CC-BY-4.0", "origin": SRD_ORIGIN[ruleset],
        "source_url": None, "text_md": text_md, "data": data or {},
    }


def text_of(r: dict) -> str:
    return as_md(r.get("desc") if r.get("desc") is not None else r.get("description"))


def names(refs) -> list[str]:
    return [x["name"] for x in (refs or [])]


def idx(refs) -> list[str]:
    return [x["index"] for x in (refs or [])]


def ingest(con, rs: str) -> dict:
    counts = {}

    # Classes + class table
    levels = load(rs, "Levels")
    for c in load(rs, "Classes"):
        slug = c["index"]
        sc = c.get("spellcasting") or {}
        lv = [l for l in levels if l["class"]["index"] == slug and not l.get("subclass")]
        sub_level = None
        for l in sorted(lv, key=lambda l: l["level"]):
            if any("subclass" in f["index"] or f["index"].endswith("-path") for f in l["features"]):
                sub_level = l["level"]
                break
        pa = c.get("primary_ability")
        info = sc.get("info") or []
        insert(con, "class", {
            **base(rs, slug, c["name"], "\n\n".join(f"### {i['name']}\n\n{as_md(i.get('desc'))}" for i in info), {
                "proficiencies": names(c.get("proficiencies")),
                "proficiency_choices": [p.get("desc") for p in c.get("proficiency_choices", []) if p.get("desc")],
                "multiclassing": c.get("multi_classing"),
                "subclasses": names(c.get("subclasses")),
            }),
            "hit_die": c.get("hit_die"),
            "primary_ability": pa["desc"] if isinstance(pa, dict) else PRIMARY_2014.get(slug),
            "saving_throws": ",".join(idx(c.get("saving_throws"))),
            "spellcasting": spellcasting_kind(slug),
            "casting_ability": (sc.get("spellcasting_ability") or {}).get("index"),
            "subclass_level": SUBCLASS_LEVEL_2014.get(slug) if rs == "2014" else (sub_level or 3),
        })
        for l in lv:
            s = l.get("spellcasting") or {}
            slots = [s.get(f"spell_slots_level_{i}", 0) or 0 for i in range(1, 10)]
            pact = slug == "warlock"
            insert(con, "class_level", {
                "class_slug": slug, "ruleset": rs, "level": l["level"], "prof_bonus": l.get("prof_bonus"),
                "features": ", ".join(names(l.get("features"))),
                "cantrips_known": s.get("cantrips_known"), "spells_known": s.get("spells_known"),
                "prepared": s.get("prepared_spells"),
                "slots": None if pact or not s else json.dumps(slots),
                "pact_slots": max(slots) if pact and s else None,
                "pact_slot_level": (max(i for i, n in enumerate(slots, 1) if n) if pact and any(slots) else None),
                "class_specific": json.dumps({**(l.get("class_specific") or {}),
                                              **({"ability_score_bonuses": l["ability_score_bonuses"]} if l.get("ability_score_bonuses") is not None else {})}, sort_keys=True),
            })
    counts["class"] = con.execute("SELECT COUNT(*) FROM class WHERE ruleset=?", (rs,)).fetchone()[0]

    # Subclasses (2024 embeds its features)
    for s in load(rs, "Subclasses"):
        insert(con, "subclass", {
            **base(rs, s["index"], s["name"], text_of(s), {"summary": s.get("summary"), "spells": s.get("spells")}),
            "class_slug": s["class"]["index"], "flavor": s.get("subclass_flavor"),
        })
        for f in s.get("features") or []:
            fslug = f"{s['index']}-{f['name']}".lower().replace(" ", "-").replace("'", "")
            insert(con, "class_feature", {
                **base(rs, fslug, f["name"], as_md(f.get("description"))),
                "class_slug": s["class"]["index"], "subclass_slug": s["index"], "level": f.get("level"),
            }, replace=True)

    # Class + subclass features
    for f in load(rs, "Features"):
        lvl = f.get("level")
        if isinstance(lvl, dict):  # 2024: {"index": "barbarian-1", ...}
            lvl = int(lvl["index"].rsplit("-", 1)[1])
        insert(con, "class_feature", {
            **base(rs, f["index"], f["name"], text_of(f), {
                k: f[k] for k in ("prerequisites", "feature_specific", "parent", "reference") if f.get(k)}),
            "class_slug": f["class"]["index"], "subclass_slug": (f.get("subclass") or {}).get("index"),
            "level": lvl,
        }, replace=True)

    # Species / races and their traits
    traits = load(rs, "Traits")
    parents = load(rs, "Races") or load(rs, "Species")
    children = load(rs, "Subraces") or load(rs, "Subspecies")
    for sp in parents:
        bonuses = ",".join(f"{b['ability_score']['index']}+{b['bonus']}" for b in sp.get("ability_bonuses") or [])
        opt = sp.get("ability_bonus_options") or {}
        if opt.get("choose"):  # Half-Elf: "two other ability scores of your choice increase by 1"
            per = (((opt.get("from") or {}).get("options") or [{}])[0]).get("bonus", 1)
            bonuses = ",".join(filter(None, [bonuses] + [f"any+{per}"] * int(opt["choose"])))
        md = "\n\n".join(x for x in (as_md(sp.get("desc")), as_md(sp.get("age")), as_md(sp.get("size_description")),
                                     as_md(sp.get("language_desc"))) if x)
        insert(con, "species", {
            **base(rs, sp["index"], sp["name"], md, {"languages": names(sp.get("languages")),
                                                    "subraces": names(sp.get("subraces") or sp.get("subspecies")),
                                                    "size_options": sp.get("size_options")}),
            "parent_slug": None, "creature_type": sp.get("type") or "Humanoid", "size": sp.get("size"),
            "speed": sp.get("speed"), "ability_bonuses": bonuses or None,
            "darkvision": 60 if any("darkvision" in t["index"] for t in sp.get("traits") or []) else None,
        })
    for ch in children:
        parent = (ch.get("race") or ch.get("species"))["index"]
        bonuses = ",".join(f"{b['ability_score']['index']}+{b['bonus']}" for b in ch.get("ability_bonuses") or [])
        insert(con, "species", {
            **base(rs, ch["index"], ch["name"], text_of(ch), {"damage_type": (ch.get("damage_type") or {}).get("name")}),
            "parent_slug": parent, "ability_bonuses": bonuses or None,
        })
    for t in traits:
        owners = idx(t.get("races") or t.get("species")) + idx(t.get("subraces") or t.get("subspecies"))
        for o in owners:
            insert(con, "species_trait", {"species_slug": o, "ruleset": rs, "name": t["name"], "text_md": text_of(t)})
    if rs == "2024":  # SRD 5.2.1 JSON drops the Wood Elf's level 1 cantrip (Elven Lineages table)
        for o in ("elf", "elven-lineage-wood-elf"):
            insert(con, "species_trait", {"species_slug": o, "ruleset": rs, "name": "Wood Elf: Druidcraft",
                                          "text_md": "You know the Druidcraft cantrip."})
    counts["species"] = con.execute("SELECT COUNT(*) FROM species WHERE ruleset=?", (rs,)).fetchone()[0]

    # Backgrounds
    for b in load(rs, "Backgrounds"):
        profs = names(b.get("starting_proficiencies") or b.get("proficiencies"))
        feature = b.get("feature") or {}
        md = f"**{feature['name']}.** {as_md(feature.get('desc'))}" if feature else ""
        insert(con, "background", {
            **base(rs, b["index"], b["name"], md, {k: b[k] for k in ("personality_traits", "ideals", "bonds", "flaws",
                                                                       "starting_equipment", "equipment_options") if b.get(k)}),
            "skills": ", ".join(p.replace("Skill: ", "") for p in profs if p.startswith("Skill:")) or None,
            "tools": ", ".join(p.replace("Tool: ", "") for p in profs if p.startswith("Tool:")) or None,
            "ability_options": ",".join(idx(b.get("ability_scores"))) or None,
            "feat": (b.get("feat") or {}).get("name"),
        })

    # Feats
    for f in load(rs, "Feats"):
        pre = []
        prereqs = f.get("prerequisites") or []
        if isinstance(prereqs, dict):  # 2024: one object
            if prereqs.get("minimum_level"):
                pre.append(f"Level {prereqs['minimum_level']}+")
            if prereqs.get("feature_named"):
                pre.append(f"{prereqs['feature_named']} feature")
            prereqs = []
        if (f.get("prerequisite_options") or {}).get("desc"):
            pre.append(f["prerequisite_options"]["desc"])
        for p in prereqs:
            if p.get("ability_score"):
                pre.append(f"{p['ability_score']['name']} {p.get('minimum_score')}+")
            elif p.get("minimum_level"):
                pre.append(f"Level {p['minimum_level']}+")
        insert(con, "feat", {
            **base(rs, f["index"], f["name"], text_of(f)),
            "category": f.get("type") or "general", "prerequisite": ", ".join(pre) or None,
            "repeatable": 1 if f.get("repeatable") else 0,
        })

    # Spells + spell lists
    for s in load(rs, "Spells"):
        classes = idx(s.get("classes"))
        insert(con, "spell", {
            **base(rs, s["index"], s["name"], text_of(s), {k: s[k] for k in ("damage", "dc", "attack_type", "area_of_effect",
                                                                              "heal_at_slot_level") if s.get(k)}),
            "level": s["level"], "school": s["school"]["name"], "casting_time": s.get("casting_time"),
            "range": s.get("range"), "components": ", ".join(s.get("components") or []),
            "material": s.get("material"), "duration": s.get("duration"),
            "concentration": 1 if s.get("concentration") else 0, "ritual": 1 if s.get("ritual") else 0,
            "higher_levels": as_md(s.get("higher_level")) or None, "classes": ",".join(classes),
        })
        for c in classes:
            con.execute("INSERT OR IGNORE INTO spell_list VALUES (?,?,?,NULL)", (s["index"], rs, c))
        for sc in idx(s.get("subclasses")):
            row = con.execute("SELECT class_slug FROM subclass WHERE slug=? AND ruleset=?", (sc, rs)).fetchone()
            if row:
                con.execute("INSERT OR IGNORE INTO spell_list VALUES (?,?,?,?)", (s["index"], rs, row[0], sc))

    # Equipment
    for e in load(rs, "Equipment"):
        cats = [e["equipment_category"]["index"]] if e.get("equipment_category") else idx(e.get("equipment_categories"))
        cat = ("weapon" if any("weapon" in c for c in cats) else "shield" if e["index"] == "shield"
               else "armor" if any("armor" in c for c in cats) else "tool" if any("tool" in c for c in cats)
               else "mount" if any("mount" in c or "vehicle" in c for c in cats) else "gear")
        ac = e.get("armor_class")
        sub = e.get("category_range")
        if ac:  # by the AC rule itself, which the category lists get wrong in places
            sub = ("Shield" if e["index"] == "shield" else "Medium Armor" if ac.get("max_bonus")
                   else "Light Armor" if ac.get("dex_bonus") else "Heavy Armor")
        if not sub:
            nice = [c for c in cats if c not in ("weapons", "armor", "weapon")]
            sub = nice[0].replace("-", " ").title() if nice else None
        ac_txt = None
        if ac:
            ac_txt = (f"+{ac['base']}" if e["index"] == "shield" else
                      f"{ac['base']} + Dex" + (f" (max {ac['max_bonus']})" if ac.get("max_bonus") else "") if ac.get("dex_bonus")
                      else str(ac["base"]))
        dmg = e.get("damage") or {}
        insert(con, "equipment", {
            **base(rs, e["index"], e["name"], text_of(e), {k: e[k] for k in ("range", "throw_range", "two_handed_damage",
                                                                              "contents", "speed", "capacity", "don_time",
                                                                              "doff_time", "ammunition", "utilize", "craft",
                                                                              "ability", "special", "quantity") if e.get(k)}),
            "category": cat, "subcategory": sub, "cost_cp": cost_to_cp(e.get("cost")), "weight_lb": e.get("weight"),
            "damage": dmg.get("damage_dice"), "damage_type": (dmg.get("damage_type") or {}).get("name"),
            "properties": ", ".join(names(e.get("properties"))) or None,
            "mastery": (e.get("mastery") or {}).get("name"), "armor_class": ac_txt,
            "str_req": e.get("str_minimum") or None,
            "stealth_disadvantage": 1 if e.get("stealth_disadvantage") else (0 if ac else None),
        })
    for p in load(rs, "Poisons"):
        insert(con, "equipment", {
            **base(rs, p["index"], p["name"], text_of(p), {"type": p.get("type")}),
            "category": "poison", "subcategory": p.get("type"), "cost_cp": cost_to_cp(p.get("cost")),
        })

    # Magic items
    for m in load(rs, "Magic-Items"):
        md = text_of(m)
        first = md.split("\n", 1)[0]
        att = m.get("attunement")
        if att is None:
            att = "requires attunement" in first.lower()
        by = None
        if "attunement by" in first.lower():
            by = first[first.lower().index("attunement by") + len("attunement "):].rstrip(")").strip()
        insert(con, "magic_item", {
            **base(rs, m["index"], m["name"], md, {"variants": names(m.get("variants")), "variant": m.get("variant"),
                                                   "limited_to": m.get("limited-to")}),
            "item_type": m["equipment_category"]["name"], "rarity": (m.get("rarity") or {}).get("name"),
            "attunement": 1 if att else 0, "attunement_by": by,
        })

    # Conditions, rules
    for c in load(rs, "Conditions"):
        insert(con, "condition", base(rs, c["index"], c["name"], text_of(c)))
    for i, r in enumerate(load(rs, "Rule-Sections")):
        insert(con, "rule", {**base(rs, r["index"], r["name"], text_of(r)), "chapter": None, "ord": i})
    rules = load(rs, "Rules")
    for r in rules:
        for sub in r.get("subsections") or []:
            con.execute("UPDATE rule SET chapter=? WHERE slug=? AND ruleset=?", (r["name"], sub["index"], rs))

    # Monsters (statblocks for summons, wild shape, companions)
    for m in load(rs, "Monsters"):
        ac = m.get("armor_class")
        ac_val = ac[0].get("value") if isinstance(ac, list) and ac else ac
        insert(con, "monster", {
            **base(rs, m["index"], m["name"], as_md(m.get("desc")),
                   {k: m[k] for k in m if k not in ("index", "name", "url", "image", "desc")}),
            "size": m.get("size"), "creature_type": m.get("type"), "alignment": m.get("alignment"),
            "cr": str(m.get("challenge_rating")), "armor_class": ac_val, "hit_points": m.get("hit_points"),
        })

    for t in ("subclass", "class_feature", "background", "feat", "spell", "equipment", "magic_item", "condition",
              "rule", "monster"):
        counts[t] = con.execute(f"SELECT COUNT(*) FROM {t} WHERE ruleset=?", (rs,)).fetchone()[0]
    return counts


def main() -> int:
    con = connect()
    for rs in ("2014", "2024"):
        c = ingest(con, rs)
        print(rs, c)
    con.execute("INSERT OR REPLACE INTO meta VALUES ('srd_pinned', ?)", ((SRD / "PINNED.txt").read_text().strip(),))
    con.commit()
    return 0


if __name__ == "__main__":
    sys.exit(main())
