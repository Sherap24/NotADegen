# NotADegen

Soccer analytics, statistical forecasting and **paper-only** research. The project builds
reproducible match forecasts (starting with the English Premier League) and evaluates them on
historical and prospective data. It does not place wagers, execute orders, or recommend bets.

Status: **M1 data pipeline + M2 baselines + MVP dashboard** (branch `m1-m2-mvp`). See
[docs/HANDOFF.md](docs/HANDOFF.md) and [docs/evaluation.md](docs/evaluation.md).

## Quick start (Windows, PowerShell)

```powershell
# 1. Install uv once (it also installs Python 3.12 for this project)
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
# open a new terminal so `uv` is on PATH, then:
git clone https://github.com/Sherap24/NotADegen.git
cd NotADegen
git checkout m1-m2-mvp
uv sync --locked

# 2. Build the data: downloads 44 small CC0 openfootball files pinned to fixed commits
uv run notadegen ingest
uv run notadegen verify        # rebuild from the raw snapshots; must print "OK"

# 3. Optional: evaluation reports for the dashboard (validation ~1 min, dev ~5-10 min)
uv run notadegen evaluate --split validation
uv run notadegen evaluate --split dev

# 4. Launch the dashboard (opens http://localhost:8501)
uv run streamlit run app/streamlit_app.py
```

macOS/Linux: the same commands, with `curl -LsSf https://astral.sh/uv/install.sh | sh` for step 1.

`uv run notadegen ingest --latest` uses the newest openfootball commits instead of the pinned
ones (fresher 2026/27 results; the content hash will then differ from the documented one).

## Development

```bash
uv run pytest             # synthetic data only; no network needed
uv run ruff check .
uv run python scripts/gen_schema_doc.py   # after any schema change
uv run python scripts/check_staged.py     # before every commit (public repo)
```

## Layout

See [docs/repository.md](docs/repository.md). Key documents:

- [docs/HANDOFF.md](docs/HANDOFF.md): current state, results, blockers, next sprint
- [docs/evaluation.md](docs/evaluation.md): M2 evaluation protocol and results
- [docs/availability.md](docs/availability.md): retrospective vs prospective data availability
- [docs/data_sources.md](docs/data_sources.md): data-source audit and M1 findings
- [docs/schema.md](docs/schema.md): canonical, competition-agnostic schema
- [docs/development_plan.md](docs/development_plan.md): plan summary and milestones
- [docs/licensing.md](docs/licensing.md), [docs/security.md](docs/security.md)

## Data

No third-party data is committed. Raw snapshots, the DuckDB database and reports live under the
git-ignored `data/` directory (`NOTADEGEN_DATA_DIR` overrides it). Primary data: openfootball
(CC0). football-data.co.uk is never downloaded by this code (its terms exclude automated
collection); `uv run notadegen reconcile-football-data --dir <folder>` compares files you
downloaded yourself. Test fixtures under `tests/fixtures/synthetic/` are invented.
