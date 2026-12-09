"""Run SQL against dnd5e.db and print rows.  python3 scripts/query.py "SELECT ..." """
import sys

from common import connect

con = connect()
for stmt in [s for s in " ".join(sys.argv[1:]).split(";") if s.strip()]:
    cur = con.execute(stmt)
    cols = [d[0] for d in cur.description or []]
    if cols:
        print(" | ".join(cols))
    for r in cur.fetchall():
        print(" | ".join("" if v is None else str(v) for v in r))
    print()
