# NotADegen

Soccer analytics, statistical forecasting and **paper-only** research. The project builds
reproducible match forecasts (starting with the English Premier League) and evaluates them on
historical and prospective data. It does not place wagers, execute orders, or recommend bets.

Status: **M0 (foundations)**. See [docs/HANDOFF.md](docs/HANDOFF.md).

## Quick start

```bash
uv sync --locked          # Python 3.12, locked dependencies
uv run pytest             # tests use synthetic fixtures only; no network needed
uv run ruff check .
```

## Layout

See [docs/repository.md](docs/repository.md). Key documents:

- [docs/development_plan.md](docs/development_plan.md): plan v1 summary and milestones
- [docs/data_sources.md](docs/data_sources.md): data-source audit (verified vs unverified)
- [docs/schema.md](docs/schema.md): canonical, competition-agnostic schema
- [docs/licensing.md](docs/licensing.md): code licence and third-party data terms
- [docs/security.md](docs/security.md): public-repo safeguards

## Data

No third-party data is committed. Raw files, Parquet and DuckDB live under the git-ignored
`data/` directory. Test fixtures under `tests/fixtures/synthetic/` are invented.
