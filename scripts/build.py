"""Rebuild dnd5e.db from scratch, in order. Nothing is fetched: the wiki pages come from
sources/wikidot/raw.tar.gz (2014, refresh with 10_crawl_wikidot.py) and
sources/wikidot2024/raw.tar.gz (2024, refresh with 12_crawl_wikidot2024.py); re-pack after a crawl.

    python3 scripts/build.py
"""
import subprocess
import sys
import tarfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
# The crawl caches are committed packed; unpack each once.
for WIKI in (HERE.parent / "sources" / "wikidot", HERE.parent / "sources" / "wikidot2024"):
    if not (WIKI / "raw").is_dir() and (WIKI / "raw.tar.gz").is_file():
        with tarfile.open(WIKI / "raw.tar.gz") as t:
            t.extractall(WIKI, filter="data")
STEPS = ["00_create.py", "01_ingest_srd.py", "11_ingest_wikidot.py", "13_ingest_wikidot2024.py", "50_fts.py", "45_schema_doc.py", "60_audit.py"]

for step in STEPS:
    print(f"== {step}", flush=True)
    args = [sys.executable, str(HERE / step)] + (["--md", str(HERE.parent / "docs" / "COUNTS.md")] if step == "60_audit.py" else [])
    r = subprocess.run(args)
    if r.returncode:
        sys.exit(f"{step} failed ({r.returncode})")
print("build ok")
