"""Rebuild search_index (FTS5) from every content table, and fill text_plain where missing.

    python3 scripts/50_fts.py
"""
import json
import sys

from common import CONTENT_TABLES, connect, md_to_plain


def main() -> int:
    con = connect()
    con.execute("DELETE FROM search_index")
    total = 0
    for t in CONTENT_TABLES:
        rows = con.execute(f"SELECT id, slug, name, ruleset, content_type, text_md, text_plain, data FROM {t}").fetchall()
        for r in rows:
            plain = r["text_plain"] or md_to_plain(r["text_md"])
            if plain != r["text_plain"]:
                con.execute(f"UPDATE {t} SET text_plain=? WHERE id=?", (plain, r["id"]))
            aka = json.loads(r["data"] or "{}").get("aka")
            name = f"{r['name']} ({aka})" if aka else r["name"]
            con.execute("INSERT INTO search_index (name, text_plain, kind, slug, ruleset, content_type) VALUES (?,?,?,?,?,?)",
                        (name, plain, t, r["slug"], r["ruleset"], r["content_type"]))
            total += 1
    con.commit()
    print(f"search_index: {total:,} rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
