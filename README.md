# NotADegen

Soccer analytics, statistical forecasting and **paper-only** research for the English Premier
League (PL) and the UEFA Champions League (CL). It builds reproducible 90-minute match forecasts,
evaluates them on historical data (backtests) and on forecasts recorded before kickoff (the
prospective ledger), and shows them in a local dashboard. It does not place wagers, execute
orders, or recommend bets.

**Version 1.0.0** on `main` (released via [PR 1](https://github.com/Sherap24/NotADegen/pull/1)).
Start with [docs/HANDOFF.md](docs/HANDOFF.md) and the
[release acceptance checklist](docs/release_checklist.md).

## What you get

- **Dashboard** (Streamlit, local): pick PL or CL, search upcoming fixtures, see home/draw/away,
  expected goals, score distributions, total goals and both-teams-to-score probabilities from
  every frozen model, the range across models, form, head-to-head, standings, ratings,
  source-linked team news you import, data freshness and abstention reasons, CL qualification
  estimates (an approximation, labelled), backtest reports and prospective results.
- **Forecast ledger**: an append-only, hash-chained file of forecasts made before kickoff, with
  an hourly Windows task that collects them and backs the file up.
- **Data**: openfootball (CC0) history, football-data.org for the current season (free key),
  and optional football-data.co.uk CSVs you download yourself for research statistics.

## Windows setup (PowerShell, about 10 minutes)

You need Git for Windows (https://git-scm.com/download/win) and an internet connection.

```powershell
# 1. Install uv once (it also installs Python 3.12 for this project), then open a NEW terminal
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"

# 2. Get the code (pick a folder without spaces if you can, e.g. C:\code)
git clone https://github.com/Sherap24/NotADegen.git
cd NotADegen
uv sync --locked

# 3. Historical data (small CC0 files pinned to fixed commits) and its integrity check
uv run notadegen ingest
uv run notadegen verify                    # must print OK
uv run notadegen cl-ingest                 # Champions League 2011/12-2025/26
uv run notadegen cl-ingest-domestic        # 7 domestic leagues for CL v2 (see limitations)

# 4. Your free football-data.org key (https://www.football-data.org/client/register)
Copy-Item .env.example .env
notepad .env                               # FOOTBALL_DATA_ORG_API_KEY=<your key>; never commit it

# 5. Current season (exit code 0 = checks passed, 2 = problems are printed)
uv run notadegen fetch-current
uv run notadegen fetch-current --competition CL

# 6. Backtest reports for the dashboard (a few minutes)
uv run notadegen evaluate --split validation
uv run notadegen evaluate --split validation --model-version baseline_v2_1
uv run notadegen cl-evaluate --split validation
uv run notadegen cl-evaluate --split validation --model-version cl_v2
```

## Launch

```powershell
cd C:\code\NotADegen                       # your clone
uv run streamlit run app/streamlit_app.py  # opens http://localhost:8501; Ctrl+C to stop
```

Pick the competition in the sidebar. Every probability is a statistical estimate from a frozen
model, for the 90 minutes only, and is hidden while the inputs fail a freshness or integrity
check (you can still reveal it with an explicit checkbox).

To share a read-only copy with other people (free hosting, CC0 data only), see
[docs/deployment.md](docs/deployment.md). Nothing is published until you decide to.

## Prospective forecasts (paper-only)

```powershell
uv run notadegen collect                   # PL now
uv run notadegen collect --competition CL  # CL now
uv run notadegen ledger                    # verify the chain, report results
# hourly collection around the clock and at log-on (add -WakeToRun to wake a sleeping PC),
# with optional off-machine backups:
powershell -ExecutionPolicy Bypass -File scripts\register_collect_task.ps1 -BackupDir "$env:OneDrive\NotADegenBackups"
Start-ScheduledTask -TaskName NotADegenCollect
Get-Content data\logs\collect.log -Tail 20
```

The ledger (`data\ledger\forecasts.jsonl`) is the only record of genuine prospective forecasts.
It is git-ignored; backups go to `data\backups\` and the optional backup folder. Recovery steps
are in [docs/prospective.md](docs/prospective.md#recovery).

## Update to a newer version

```powershell
cd C:\code\NotADegen
git pull
uv sync --locked
uv run notadegen verify
uv run pytest -q                                   # optional: synthetic tests, no network
```

Your `data\` folder and `.env` are untouched by `git pull`. If a release note asks for it, rerun
`ingest`, `cl-ingest` or `cl-ingest-domestic`; they add snapshots and never delete the ledger.

## Optional: research statistics (shots, corners, cards, odds)

Download season CSVs yourself from https://www.football-data.co.uk (their terms exclude automated
collection, so this code never downloads them), put them in one folder, then:

```powershell
uv run notadegen import-match-stats --dir C:\path\to\csvs
uv run python scripts/experiment_shot_ratings.py   # research experiment, dev split only
```

These fields are research context with provenance. They are never inputs to the frozen models.

## Troubleshooting

| Problem | Fix |
| --- | --- |
| `uv` is not recognised | Open a new terminal after installing uv, or run `$env:Path += ";$env:USERPROFILE\.local\bin"` |
| "running scripts is disabled" | Use the commands exactly as above (`powershell -ExecutionPolicy Bypass -File ...`); no system-wide change is needed |
| `uv sync --locked` fails after `git pull` | Run `git status`; if you edited tracked files, `git stash`, then pull and sync again |
| `fetch-current` says the key is missing | `.env` must be in the NotADegen folder and contain `FOOTBALL_DATA_ORG_API_KEY=...` with no quotes or spaces |
| HTTP 400/403 from football-data.org | The key is wrong or the plan does not cover the competition; the free plan covers PL and CL |
| HTTP 429 | The free plan allows 10 requests a minute. The client waits and retries; just rerun later |
| Dashboard says "Abstaining" | Read the listed reasons: usually data older than 24 h (`fetch-current`), results missing, or an unresolved club name |
| CL: "resembles ... add an alias" | Edit `config/team_aliases_football_data_org_cl.json`: add the provider name under `aliases` if it is that club, or under `confirmed_new` if it is a different club. Rerun `audit-current --competition CL` |
| CL v2 `elo_global` abstains | Expected today: the free domestic data ends 2026-09-20 (see HANDOFF limitations) |
| "ledger is locked by another run" | Another collection is running; a lock left by a crashed run clears itself after 10 minutes |
| `ledger` prints verification FAILED | Stop the task and restore from `data\backups\` ([docs/prospective.md](docs/prospective.md#recovery)) |
| Database is locked | Close other `notadegen ingest` runs; collection and the dashboard only read it |
| Task registration prints an error | The task was not registered (success is only printed after a read-back check). Send the error; re-running the script is safe and replaces the task |
| `Start-ScheduledTask` fails because the task is disabled | Re-run `scripts\register_collect_task.ps1` (it re-enables the task) or `Enable-ScheduledTask -TaskName NotADegenCollect` |
| Check that your key is in no local file | `uv run python scripts/check_key_exposure.py` (prints counts and file names only) |
| Port 8501 in use | `uv run streamlit run app/streamlit_app.py --server.port 8502` |

## Development

```bash
uv run pytest                              # synthetic data only; no network needed
uv run ruff check .
uv run python scripts/gen_schema_doc.py    # after any schema change
uv run python scripts/check_staged.py      # before every commit (public repo)
```

macOS/Linux: the same commands, with `curl -LsSf https://astral.sh/uv/install.sh | sh` for uv.

## Documents

- [docs/HANDOFF.md](docs/HANDOFF.md): state of v1.0, results, limitations, owner actions
- [docs/release_checklist.md](docs/release_checklist.md): release acceptance checklist
- [docs/architecture.md](docs/architecture.md): components, data flow and guarantees
- [docs/model_versions.md](docs/model_versions.md), [docs/champions_league.md](docs/champions_league.md),
  [docs/evaluation.md](docs/evaluation.md): models, protocols and results
- [docs/prospective.md](docs/prospective.md): ledger, scheduling, backups and recovery
- [docs/football_data_org.md](docs/football_data_org.md), [docs/data_sources.md](docs/data_sources.md),
  [docs/match_stats.md](docs/match_stats.md): data sources and checks
- [docs/licensing.md](docs/licensing.md), [docs/security.md](docs/security.md)

## Data and licensing

No third-party data is committed. Raw snapshots, the DuckDB database, the ledger and reports live
under the git-ignored `data\` folder (`NOTADEGEN_DATA_DIR` overrides it). openfootball data is
CC0. football-data.org data is used under your own account's terms. football-data.co.uk files
stay on your machine. Test fixtures under `tests/fixtures/synthetic/` are invented.
