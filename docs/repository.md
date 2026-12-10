# Repository structure

> For v1.0 components, data flow and guarantees see [architecture.md](architecture.md). The tree
> below is the M1/M2 core; v1.0 adds `cl/`, `prospective.py`, `ledger.py`, `scheduled.py`,
> `match_stats.py`, `research.py`, `audit/` and the dashboard modules in `app/`.

```
.github/workflows/ci.yml     Lint, schema-doc drift, pytest; real-data job: ingest pinned
                             openfootball, verify rebuild, check content hash, validation eval
app/
  dashboard_data.py          Dashboard logic (pure functions, unit-tested)
  streamlit_app.py           Streamlit UI (AppTest smoke tests in CI)
config/
  models.json                Frozen model configuration (hash recorded)
  test_runs.jsonl            Every evaluation of the 2025/26 test split
src/notadegen/
  schema.py                  Canonical tables (single source of truth) + DuckDB DDL
  ids.py, timeutil.py        Stable IDs; local-to-UTC conversion
  snapshots.py               Immutable, content-addressed raw store
  availability.py            Retrospective vs prospective availability policies
  ingest/sources.py          Pinned source registry; HTTPS fetch or local-clone import
  ingest/openfootball_txt.py openfootball text parser (primary)
  ingest/openfootball.py     openfootball JSON parser (cross-check)
  ingest/football_data.py    Manual, local-only football-data.co.uk reconciliation
  quality.py                 Reconciliation, league integrity checks, coverage rows
  pipeline.py                Snapshots -> reconciled canonical tables -> hashes
  store.py, db.py            DuckDB persistence
  matches.py                 Model-ready match frame with result availability times
  models/                    naive, Poisson / Dixon-Coles (goals.py), Elo; coherent score matrices
  evaluation/                walkforward.py, metrics.py, protocol.py (splits, freeze, test guard)
  cli.py                     `notadegen` command
  audit/coverage.py          Field-by-season matrix for CSV sources
scripts/                     gen_schema_doc, check_staged, football_data_matrix (local files),
                             eval_markdown (docs tables)
tests/                       pytest; fixtures/synthetic/ holds invented data only
docs/                        Handoff, plan, availability, evaluation, audit, schema, licensing
data/                        Git-ignored local data (only README.md is tracked)
```

## Data flow

`source -> snapshots (raw, immutable, sha256) -> parsers -> reconciled canonical DuckDB tables ->
as-of match frame (availability policy) -> models -> walk-forward forecasts -> evaluation ->
reports/dashboard`. Frozen prospective forecasts (the `forecast` table) start in M3/M4.

## Design choices

- **DuckDB + Parquet** over a server database: zero cost, single file, fast analytical queries.
- **Our own small loaders** rather than soccerdata: two static-file sources do not justify a
  scraper dependency whose targets have their own terms.
- **Schema in Python, docs generated** so the documentation cannot silently drift.
- **uv** for a reproducible lockfile and fast CI installs.
