# Repository structure

```
.github/workflows/ci.yml     Lint, schema-doc drift check, pytest on every push and PR
src/notadegen/
  schema.py                  Canonical tables (single source of truth) + DuckDB DDL
  ids.py                     Stable internal IDs (entity:uuid5 of a canonical key)
  timeutil.py                Local-to-UTC conversion; rejects naive datetimes
  snapshots.py               Immutable, content-addressed raw store + as-of filtering
  db.py                      DuckDB connection, schema creation, row inserts
  ingest/openfootball.py     openfootball JSON parser with phase validation
  audit/coverage.py          Field-by-season availability matrix for CSV sources
scripts/
  gen_schema_doc.py          Regenerates docs/schema.md (CI fails if it drifts)
  football_data_matrix.py    Builds the football-data.co.uk matrix (not run in M0: blocked)
  check_staged.py            Pre-commit scan: data files, >1 MB files, .env, secret patterns
tests/                       pytest; fixtures/synthetic/ holds invented data only
docs/                        Plan, audit, schema, licensing, security, handoff
data/                        Git-ignored local data (only README.md is tracked)
pyproject.toml, uv.lock      Dependencies locked with uv; Python 3.12 (.python-version)
.env.example                 Placeholders only
```

## Data flow (target)

`source -> snapshots (raw, immutable, sha256) -> parsers -> canonical DuckDB/Parquet tables ->
as-of feature views -> models -> frozen forecasts -> evaluation -> reports/dashboard`.

M0 implements the first three steps and the schema; models start in M2.

## Design choices

- **DuckDB + Parquet** over a server database: zero cost, single file, fast analytical queries.
- **Our own small loaders** rather than soccerdata: two static-file sources do not justify a
  scraper dependency whose targets have their own terms.
- **Schema in Python, docs generated** so the documentation cannot silently drift.
- **uv** for a reproducible lockfile and fast CI installs.
