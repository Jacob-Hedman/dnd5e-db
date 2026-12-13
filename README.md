# dnd5e-db

The source database for the **D&D 5e Codex** (`dnd5e-site`): `dnd5e.db`, SQLite + FTS5, built by
numbered, idempotent, stdlib-only Python scripts. Same conventions as `dnd35-db`.

**Scope: D&D 5th edition only, 2014 and 2024 rules.** Never 3.5 (that is `dnd35-db`, which this repo
never reads or writes), never Unearthed Arcana, never homebrew from the wiki. Homebrew Jacob supplies
later goes in tagged `content_type = 'homebrew'`. `meta.edition = '5e'` marks the file; the site's
exporter refuses a database without it.

## Documentation

- `SELECT * FROM schema_doc` or [docs/SCHEMA.md](docs/SCHEMA.md): every table and column.
- [docs/COUNTS.md](docs/COUNTS.md): row counts by ruleset and origin, rows per source, audit result.

## Build

```
python3 scripts/10_crawl_wikidot.py   # only to refresh the wiki cache (~40 min at 1 request/s), then:
tar -czf sources/wikidot/raw.tar.gz -C sources/wikidot raw
python3 scripts/12_crawl_wikidot2024.py   # same for the 2024 wiki (~20 min), then:
tar -czf sources/wikidot2024/raw.tar.gz -C sources/wikidot2024 raw
python3 scripts/build.py              # rebuild dnd5e.db from the committed sources, then audit
```

`build.py` runs, in order:

| Script | Does |
|---|---|
| `00_create.py` | fresh `dnd5e.db` from `scripts/schema.sql`, stamped `edition = 5e` |
| `01_ingest_srd.py` | SRD 5.1 (2014) + SRD 5.2.1 (2024) base layer from `sources/srd/` |
| `11_ingest_wikidot.py` | dnd5e.wikidot.com pages (2014) from the cache, merged over the SRD |
| `13_ingest_wikidot2024.py` | dnd2024.wikidot.com pages (2024: spells, species, feats, backgrounds, subclasses) from the cache, merged over SRD 5.2.1 |
| `50_fts.py` | `search_index` (FTS5) |
| `45_schema_doc.py` | `schema_doc` + `docs/SCHEMA.md` |
| `60_audit.py` | checks (edition, orphans, duplicates, excluded sources, 20 levels per class, FTS) + `docs/COUNTS.md` |

`python3 scripts/query.py "SELECT ..."` runs ad-hoc SQL.

## Sources and licences

| Source | Licence | Rows |
|---|---|---|
| SRD 5.1 and SRD 5.2.1, via [5e-bits/5e-database](https://github.com/5e-bits/5e-database) (pinned in `sources/srd/PINNED.txt`; code MIT) | CC-BY-4.0 | `license = 'CC-BY-4.0'`, `origin = srd-5.1 / srd-5.2.1` |
| [dnd5e.wikidot.com](https://dnd5e.wikidot.com/) (2014 rules), cached in `sources/wikidot/raw.tar.gz` | WotC copyright for non-SRD text | `license = 'proprietary'`, `origin = wikidot`; private use behind the Codex password only |
| [dnd2024.wikidot.com](https://dnd2024.wikidot.com/) (2024 rules), cached in `sources/wikidot2024/raw.tar.gz` | same | same |

Merge rule: where the SRD and the wiki have the same entry (same table, ruleset and name, with
"Melf's Acid Arrow" = "Acid Arrow"), the SRD row is kept and gets `data.also_in` / `data.aka`.

Excluded from the wiki: Unearthed Arcana, homebrew (Blood Hunter excepted: included, tagged third-party), Plane Shift, DMs Guild and
community material. Published non-WotC books (Tal'Dorei) are kept as `content_type = 'third-party'`.
The list of skipped pages is in `meta.wikidot_excluded`.

SRD attribution (required by CC-BY-4.0): *This work includes material from the System Reference
Document 5.1 and 5.2.1 ("SRD 5.1", "SRD 5.2.1") by Wizards of the Coast LLC, available at
https://dndbeyond.com/srd. The SRD is licensed under the Creative Commons Attribution 4.0
International License, available at https://creativecommons.org/licenses/by/4.0/legalcode.*

`dnd5e.db` is binary and stored with Git LFS: one version replaces the other, it cannot be merged.
