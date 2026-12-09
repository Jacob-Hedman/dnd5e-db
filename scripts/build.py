"""Rebuild dnd5e.db from scratch, in order. Nothing is fetched: the wiki pages come from
sources/wikidot/raw.tar.gz (refresh with 10_crawl_wikidot.py, then re-pack).

    python3 scripts/build.py
"""
import subprocess
import sys
import tarfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
WIKI = HERE.parent / "sources" / "wikidot"
# The crawl cache is committed packed; unpack it once.
if not (WIKI / "raw").is_dir() and (WIKI / "raw.tar.gz").is_file():
    with tarfile.open(WIKI / "raw.tar.gz") as t:
        t.extractall(WIKI, filter="data")
STEPS = ["00_create.py", "01_ingest_srd.py", "11_ingest_wikidot.py", "50_fts.py", "45_schema_doc.py", "60_audit.py"]

for step in STEPS:
    print(f"== {step}", flush=True)
    args = [sys.executable, str(HERE / step)] + (["--md", str(HERE.parent / "docs" / "COUNTS.md")] if step == "60_audit.py" else [])
    r = subprocess.run(args)
    if r.returncode:
        sys.exit(f"{step} failed ({r.returncode})")
print("build ok")
