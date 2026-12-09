"""Crawl dnd5e.wikidot.com (2014 rules) into a local cache of raw pages.

Polite by design: one request per second (--delay), a generic user agent, robots.txt
honoured (nested /p/ paths are never requested; we only fetch sitemap page URLs), and every
page is cached under sources/wikidot/raw/<page>.html so parsing never refetches.
Re-runs skip pages already cached unless --refresh is given.

Out of scope (decided 2026-12-09): Unearthed Arcana and homebrew. Pages whose name marks them
as such are skipped here; the parsers also drop any page whose "Source:" line says so.

    python3 scripts/10_crawl_wikidot.py            # crawl what is missing
    python3 scripts/10_crawl_wikidot.py --list     # print the pages that would be fetched
"""
import argparse
import json
import re
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "sources" / "wikidot" / "raw"
MANIFEST = ROOT / "sources" / "wikidot" / "manifest.json"
BASE = "https://dnd5e.wikidot.com"
UA = "Mozilla/5.0 (compatible; codex-builder/1.0; private reference build)"

# Categories (the part before ":") worth fetching. Everything else is site furniture.
KEEP_CATEGORIES = {
    "spell", "lineage", "feat", "background", "wondrous-items", "poisons", "siege-equipment",
    "artificer", "barbarian", "bard", "cleric", "druid", "fighter", "monk", "paladin", "ranger",
    "rogue", "sorcerer", "warlock", "wizard", "spells", "blood-hunter",
}
# Bare pages (no category) worth fetching: class pages, lists, equipment and misc rules.
KEEP_BARE = {
    "artificer", "barbarian", "bard", "cleric", "druid", "fighter", "monk", "paladin", "ranger",
    "rogue", "sorcerer", "warlock", "wizard", "spells", "lineage", "feats", "backgrounds", "blood-hunter",
    "weapons", "armor", "adventuring-gear", "tools", "firearms", "mounts-vehicles", "trinkets",
    "wondrous-items", "poisons", "explosives", "siege-equipment", "artifact-properties",
    "draconic-gifts", "dark-gifts", "supernatural-gifts", "charms", "this-is-your-life",
    "sidekicks", "spell-points", "madness", "renown", "lineage-feats", "racial-feats",
}
# Never fetched: UA, homebrew, and anything that names them.
SKIP_RE = re.compile(r"(^|[-:])(ua|homebrew|7pack|mystic|discipline|revised|ambuscade|multisubclass|wip|deleted)([-:]|$)")


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def sitemap_pages() -> list[str]:
    pages: list[str] = []
    index = fetch(f"{BASE}/sitemap.xml").decode("utf-8")
    for loc in re.findall(r"<loc>([^<]+)</loc>", index):
        if "sitemap_page_" not in loc:
            continue  # forum thread sitemaps
        body = fetch(loc).decode("utf-8")
        pages += [u.split(".wikidot.com/", 1)[1] for u in re.findall(r"<loc>([^<]+)</loc>", body)]
        time.sleep(1)
    return pages


def wanted(page: str) -> bool:
    if "/p/" in page or "_p/" in page or not page:
        return False
    if SKIP_RE.search(page):
        return False
    if ":" in page:
        return page.split(":", 1)[0] in KEEP_CATEGORIES
    return page in KEEP_BARE


def cache_path(page: str) -> Path:
    return RAW / (page.replace(":", "__") + ".html")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--delay", type=float, default=1.0)
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    RAW.mkdir(parents=True, exist_ok=True)
    pages = sorted({p for p in sitemap_pages() if wanted(p)})
    if args.list:
        print("\n".join(pages))
        print(f"{len(pages)} pages", file=sys.stderr)
        return 0

    manifest = json.loads(MANIFEST.read_text()) if MANIFEST.exists() else {}
    todo = [p for p in pages if args.refresh or not cache_path(p).exists()]
    if args.limit:
        todo = todo[: args.limit]
    print(f"{len(pages)} wanted, {len(todo)} to fetch", flush=True)
    failed = []
    for i, page in enumerate(todo, 1):
        try:
            html = fetch(f"{BASE}/{page}")
            cache_path(page).write_bytes(html)
            manifest[page] = {"fetched": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "bytes": len(html)}
        except Exception as e:  # noqa: BLE001 — keep crawling, report at the end
            failed.append((page, str(e)))
        if i % 50 == 0:
            print(f"  {i}/{len(todo)}", flush=True)
            MANIFEST.write_text(json.dumps(manifest, indent=1, sort_keys=True))
        time.sleep(args.delay)
    MANIFEST.write_text(json.dumps(manifest, indent=1, sort_keys=True))
    print(f"done: {len(todo) - len(failed)} fetched, {len(failed)} failed")
    for p, e in failed:
        print(f"  FAILED {p}: {e}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
