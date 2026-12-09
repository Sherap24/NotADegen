# NotADegen

Soccer analytics, statistical forecasting and **paper-only** research. The project builds
reproducible match forecasts (starting with the English Premier League) and evaluates them on
historical and prospective data. It does not place wagers, execute orders, or recommend bets.

Status: **Sprint 2 (M3 + M4)** on branch `claude/project-thread-phdiqe`: current-fixture dashboard,
football-data.org adapter (live use needs your free API key), Baseline v2.1 models, an
append-only prospective forecast ledger and a research-evidence import. See
[docs/HANDOFF.md](docs/HANDOFF.md), [docs/model_versions.md](docs/model_versions.md) and
[docs/evaluation.md](docs/evaluation.md).

## Quick start (Windows, PowerShell)

```powershell
# 1. Install uv once (it also installs Python 3.12 for this project)
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
# open a new terminal so `uv` is on PATH, then:
git clone https://github.com/Sherap24/NotADegen.git
cd NotADegen
git checkout claude/project-thread-phdiqe
uv sync --locked

# 2. Build the data: downloads 44 small CC0 openfootball files pinned to fixed commits
uv run notadegen ingest
uv run notadegen verify        # rebuild from the raw snapshots; must print "OK"

# 3. Optional: evaluation reports for the dashboard (validation ~1 min, dev ~5-10 min)
uv run notadegen evaluate --split validation
uv run notadegen evaluate --split dev

# 4. Current fixtures (optional until you have a key; without it the app uses openfootball
#    and abstains on stale inputs). Get a free key at https://www.football-data.org/client/register
Copy-Item .env.example .env     # edit .env: FOOTBALL_DATA_ORG_API_KEY=<your key>; never commit it
uv run notadegen fetch-current

# 5. Launch the dashboard (opens http://localhost:8501); start page: Upcoming fixtures
uv run streamlit run app/streamlit_app.py

# 6. Prospective forecasts (paper-only): record now, or schedule hourly collection
uv run notadegen collect
uv run notadegen ledger
powershell -ExecutionPolicy Bypass -File scripts\register_collect_task.ps1

# 7. Checks and the Champions League backtest (separate from the PL data)
uv run notadegen audit-current     # live football-data.org data vs history
uv run notadegen cl-ingest
uv run notadegen cl-evaluate --split validation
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
- [docs/model_versions.md](docs/model_versions.md): Baseline v1 / v2 / v2.1, defects fixed, results
- [docs/football_data_org.md](docs/football_data_org.md): current fixtures adapter
- [docs/prospective.md](docs/prospective.md): forecast ledger, horizons, abstention
- [docs/research_import.md](docs/research_import.md): team-news and research import template
- [docs/research/](docs/research/): feasibility reports (Champions League, corners/players, models)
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
