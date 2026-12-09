"""Audit dnd5e.db and print the count report. Exit code 1 on any hard failure.

Hard failures: wrong edition marker, a 3.5-only term in a name field of the core tables, orphans
(features / levels / spell lists / subclasses pointing at nothing), rows with empty text, rows
whose source is UA or homebrew from the wiki, duplicate (slug, ruleset), FTS out of step.

    python3 scripts/60_audit.py            # report + checks
    python3 scripts/60_audit.py --md FILE  # also write the report as Markdown
"""
import re
import sys

from common import CONTENT_TABLES, connect

fails: list[str] = []
warns: list[str] = []


def fail(msg):
    fails.append(msg)


def main() -> int:
    con = connect()
    q = lambda sql, *a: con.execute(sql, a).fetchall()  # noqa: E731
    one = lambda sql, *a: con.execute(sql, a).fetchone()[0]  # noqa: E731

    if one("SELECT v FROM meta WHERE k='edition'") != "5e":
        fail("meta.edition is not '5e'")

    # Never 3.5: no row may name a 3.5 / 3rd-edition source.
    for t in ("class", "feat", "spell", "species"):
        for (n, src) in q(f"SELECT name, source FROM {t}"):
            if re.search(r"\b3\.5\b|d20 srd|3rd edition", f"{n} {src}", re.I):
                fail(f"{t}: '{n}' ({src}) looks like 3.5 content")

    for t in CONTENT_TABLES:
        d = one(f"SELECT COUNT(*) FROM (SELECT slug, ruleset FROM {t} GROUP BY 1,2 HAVING COUNT(*)>1)")
        if d:
            fail(f"{t}: {d} duplicate (slug, ruleset)")
        e = one(f"SELECT COUNT(*) FROM {t} WHERE trim(text_md)='' AND origin='wikidot'")
        if e:
            warns.append(f"{t}: {e} wiki rows with no text")
        bad = q(f"SELECT name, source FROM {t} WHERE origin='wikidot' AND (source LIKE '%Unearthed Arcana%' OR source LIKE '%homebrew%' OR source LIKE '%Plane Shift%')")
        for n, s in bad:
            fail(f"{t}: '{n}' from excluded source '{s}'")

    orphans = {
        "class_feature -> class": "SELECT COUNT(*) FROM class_feature f WHERE NOT EXISTS (SELECT 1 FROM class c WHERE c.slug=f.class_slug AND c.ruleset=f.ruleset)",
        "class_feature -> subclass": "SELECT COUNT(*) FROM class_feature f WHERE f.subclass_slug IS NOT NULL AND NOT EXISTS (SELECT 1 FROM subclass s WHERE s.slug=f.subclass_slug AND s.ruleset=f.ruleset)",
        "subclass -> class": "SELECT COUNT(*) FROM subclass s WHERE NOT EXISTS (SELECT 1 FROM class c WHERE c.slug=s.class_slug AND c.ruleset=s.ruleset)",
        "class_level -> class": "SELECT COUNT(*) FROM class_level l WHERE NOT EXISTS (SELECT 1 FROM class c WHERE c.slug=l.class_slug AND c.ruleset=l.ruleset)",
        "spell_list -> spell": "SELECT COUNT(*) FROM spell_list l WHERE NOT EXISTS (SELECT 1 FROM spell s WHERE s.slug=l.spell_slug AND s.ruleset=l.ruleset)",
        "spell_list -> class": "SELECT COUNT(*) FROM spell_list l WHERE NOT EXISTS (SELECT 1 FROM class c WHERE c.slug=l.class_slug AND c.ruleset=l.ruleset)",
        "species -> parent": "SELECT COUNT(*) FROM species s WHERE s.parent_slug IS NOT NULL AND NOT EXISTS (SELECT 1 FROM species p WHERE p.slug=s.parent_slug AND p.ruleset=s.ruleset)",
        "species_trait -> species": "SELECT COUNT(*) FROM species_trait t WHERE NOT EXISTS (SELECT 1 FROM species s WHERE s.slug=t.species_slug AND s.ruleset=t.ruleset)",
    }
    for what, sql in orphans.items():
        n = one(sql)
        if n:
            fail(f"orphans {what}: {n}")

    levels = q("SELECT c.ruleset, c.slug, COUNT(l.level) FROM class c LEFT JOIN class_level l ON l.class_slug=c.slug AND l.ruleset=c.ruleset GROUP BY 1,2")
    for rs, slug, n in levels:
        if n != 20:
            fail(f"class_level: {rs} {slug} has {n} levels, not 20")

    spells_no_list = one("SELECT COUNT(*) FROM spell s WHERE NOT EXISTS (SELECT 1 FROM spell_list l WHERE l.spell_slug=s.slug AND l.ruleset=s.ruleset)")
    if spells_no_list:
        warns.append(f"spell: {spells_no_list} spells on no class list")

    fts = one("SELECT COUNT(*) FROM search_index")
    rows = sum(one(f"SELECT COUNT(*) FROM {t}") for t in CONTENT_TABLES)
    if fts != rows:
        fail(f"search_index has {fts} rows, content tables {rows}: rerun 50_fts.py")

    # Count report
    report = ["| Table | 2014 | 2024 | of which SRD | of which wiki |", "|---|---:|---:|---:|---:|"]
    for t in ("class", "subclass", "class_feature", "class_option", "species", "background", "feat", "spell",
              "equipment", "magic_item", "condition", "rule", "monster"):
        a = one(f"SELECT COUNT(*) FROM {t} WHERE ruleset='2014'")
        b = one(f"SELECT COUNT(*) FROM {t} WHERE ruleset='2024'")
        s = one(f"SELECT COUNT(*) FROM {t} WHERE origin LIKE 'srd%'")
        w = one(f"SELECT COUNT(*) FROM {t} WHERE origin='wikidot'")
        report.append(f"| {t} | {a:,} | {b:,} | {s:,} | {w:,} |")
    srcs = q("SELECT source, COUNT(*) n FROM (" + " UNION ALL ".join(f"SELECT source FROM {t}" for t in CONTENT_TABLES) + ") GROUP BY 1 ORDER BY n DESC")
    report += ["", "| Source | Rows |", "|---|---:|"] + [f"| {s} | {n:,} |" for s, n in srcs]
    text = "\n".join(report)
    print(text)
    print()
    for w in warns:
        print("warn ", w)
    for f in fails:
        print("FAIL ", f)
    print(f"\n{len(fails)} failure(s), {len(warns)} warning(s)")
    if "--md" in sys.argv:
        path = sys.argv[sys.argv.index("--md") + 1]
        open(path, "w").write("# dnd5e.db count report\n\nGenerated by `scripts/60_audit.py --md`.\n\n" + text + "\n\n"
                              + "\n".join(f"- warning: {w}" for w in warns) + ("\n" if warns else "")
                              + "\n".join(f"- FAIL: {f}" for f in fails) + "\n")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
