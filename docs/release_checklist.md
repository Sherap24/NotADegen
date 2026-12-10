# Release acceptance checklist: v1.0.0

Tick each item on your Windows PC before merging PR 1. Items marked **(Claude)** were checked
in the cloud session; the rest need your machine, your key or your judgement.

## A. Build and integrity

- [ ] (Claude) `uv run pytest` passes and `uv run ruff check .` is clean.
- [ ] (Claude) GitHub Actions `test` and `real-data` jobs are green on the PR's latest commit.
- [ ] `uv sync --locked` succeeds on your PC.
- [ ] `uv run notadegen verify` prints OK (PL content hash `ff72d212…`).
- [ ] `uv run notadegen cl-ingest` reports `content_hash` `0d675e47…`.
- [ ] `uv run pytest -q` passes on your PC.

## B. Live data

- [ ] `fetch-current` exits 0: 380 PL fixtures, 20 clubs.
- [ ] `fetch-current --competition CL` exits 0: 36 league-phase clubs; knockouts parsed.
- [ ] `audit-current`: 0 result conflicts, 0 `KICKOFF_UNEXPLAINED` lines (or each one explained
      by a real reschedule you can name).
- [ ] `audit-current --competition CL`: every `NEW_CLUB` is genuinely new to the CL since
      2011/12; no look-alike errors remain (fix with `aliases` or `confirmed_new` in
      `config/team_aliases_football_data_org_cl.json`).
- [ ] `data\raw\manifest.jsonl` and `data\logs\*.log` contain no API key:
      `Select-String -Path data\raw\manifest.jsonl,data\logs\*.log -Pattern $env:FOOTBALL_DATA_ORG_API_KEY`
      returns nothing (set the variable from your `.env` value first, in that window only).

## C. Forecasts and ledger

- [ ] `collect` and `collect --competition CL` record forecasts or abstentions with reasons you
      understand (CL v2 `elo_global` abstaining because the domestic data is old is expected).
- [ ] `ledger` prints `OK` and a head hash, then resolved results by competition.
- [ ] `scheduled-run` completes; `data\reports\last_run.json` shows `ok: true` for PL and CL.
- [ ] The scheduled task runs on its own (check `data\logs\collect.log` an hour later).
- [ ] A backup appears in `data\backups\` (and your backup folder, if set).

## D. Dashboard

- [ ] `uv run streamlit run app/streamlit_app.py` opens without errors.
- [ ] PL: upcoming fixtures searchable; a fixture shows the model range, 1X2, expected goals,
      score heatmap, total goals and BTTS; form, head-to-head, standings and ratings appear.
- [ ] CL: competition switch works; forecasts show "90-minute" labels; the final shows only
      Elo-family forecasts; the qualification tab is labelled an approximation.
- [ ] Freshness and abstention notices appear when data is old (e.g. before `fetch-current`).
- [ ] Model evaluation and prospective ledger pages filter by competition.

## E. Scope and safety

- [ ] No page or report suggests stakes, bets, odds comparisons for betting, or rankings.
- [ ] Statistical forecasts are labelled as such; research statistics and team news are labelled
      as context, never model inputs.
- [ ] `git status` shows no `.env`, data or CSV files staged.

## Owner command sequence (Windows PowerShell)

Run from your NotADegen folder. Lines starting with `#` are notes.

```powershell
Disable-ScheduledTask -TaskName NotADegenCollect -ErrorAction SilentlyContinue
git fetch origin
git checkout claude/project-thread-phdiqe
git pull
uv sync --locked
uv run pytest -q
uv run notadegen ingest
uv run notadegen verify
uv run notadegen cl-ingest
uv run notadegen cl-ingest-domestic
uv run notadegen fetch-current
uv run notadegen fetch-current --competition CL
uv run notadegen current-status
uv run notadegen current-status --competition CL
uv run notadegen audit-current
uv run notadegen audit-current --competition CL
uv run notadegen evaluate --split validation
uv run notadegen cl-evaluate --split validation
uv run notadegen cl-evaluate --split validation --model-version cl_v2
uv run notadegen collect
uv run notadegen collect --competition CL
uv run notadegen scheduled-run
uv run notadegen ledger
powershell -ExecutionPolicy Bypass -File scripts\register_collect_task.ps1
Start-ScheduledTask -TaskName NotADegenCollect
Get-Content data\logs\collect.log -Tail 30
uv run streamlit run app/streamlit_app.py
# optional, with your own football-data.co.uk CSVs:
# uv run notadegen import-match-stats --dir C:\path\to\csvs
# uv run python scripts/experiment_shot_ratings.py
```

Expected validation numbers (unchanged since they were frozen): CL v1 elo_cl 0.9128 and CL v2
elo_global 0.8902 1X2 log loss on 248 matches. Do **not** run any `--split test` command: each
test run is logged and the frozen test sets are not for repeated checks.

Send back the output of `audit-current --competition CL`, `ledger`, and any error lines.
