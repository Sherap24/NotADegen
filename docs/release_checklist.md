# Release acceptance checklist: v1.0.0

Tick each item on your Windows PC before merging PR 1. Items marked **(CI)** are checked by
GitHub Actions on every push (Linux and `windows-latest`); the rest need your machine, your key
or your judgement.

## Release blockers (must pass before merging)

- [ ] (CI) `test`, `real-data` and `windows` jobs are green on the PR's latest commit.
- [ ] `uv sync --locked` and `uv run pytest -q` succeed on your PC.
- [ ] `uv run notadegen verify` prints `OK: rebuild is identical`.
- [ ] `uv run notadegen cl-ingest` reports `content_hash` `0d675e4753a4e4fd…` (no longer `f3cb6143…`).
- [ ] `uv run notadegen cl-ingest-domestic` reports `file_sha256` `92273e42bddc437e…`.
- [ ] `scripts\register_collect_task.ps1` prints `Registered and verified NotADegenCollect`, and
      `Get-ScheduledTask NotADegenCollect` shows `Ready`. If it prints an error, the task was
      **not** registered: send the error.
- [ ] The task runs: after `Start-ScheduledTask`, `Get-ScheduledTaskInfo NotADegenCollect` shows
      `LastTaskResult` 0 and `data\reports\last_run.json` shows `"ok": true`.
- [ ] `uv run python scripts/check_key_exposure.py` prints `files containing the key: 0`. It
      prints counts and file names only, never the key or a matching line.
- [ ] `ledger` prints `OK` with the head hash, and the record count is at least the 32 records
      from your earlier run (the ledger is preserved).
- [ ] `fetch-current --competition CL` exits 0 (36 league-phase clubs) and
      `audit-current --competition CL` reports no look-alike club errors. Fix any with
      `aliases` or `confirmed_new` in `config/team_aliases_football_data_org_cl.json`.
- [ ] The dashboard opens; switching between PL and CL works; CL forecasts are labelled
      90-minute; probabilities are hidden while inputs are inadequate.
- [ ] No page or report suggests stakes, bets or rankings.

## Open review items (visible, not blockers)

- **10 PL kickoff differences classed "reschedule or data error"** in your 2026-12-10 audit
  (73 differences: 63 provisional Saturday 15:00 slots, 10 unexplained). They stay in
  `audit-current` output as `KICKOFF_UNEXPLAINED`; nothing suppresses or explains them
  automatically. football-data.org's time is used for forecasts. Check each against the
  official Premier League fixture list when convenient.

## Documented limitations (future work, not blockers)

- Free domestic data ends 2026-09-20, so CL v2 `elo_global` abstains live by design.
- The tie simulator's extra-time and penalty assumptions are not validated.
- football-data.org terms (storage, attribution) are unread.
- The shot-ratings experiment needs your football-data.co.uk CSVs.
- No model reliably beats the league rate on totals or BTTS.
- No resolved prospective forecasts yet; forecasts are made only while the PC is on.
- CI registers the task as the runner's administrator account; your non-admin registration is
  the real check of that path.

## Owner validation sequence (Windows PowerShell)

Run once, in order, from your NotADegen folder. It keeps your `.env`, `data\ledger\` and
backups untouched, re-runs only the steps the fixes affect, and runs one evaluation (CL v2
validation, which you have not run yet). Never run a `--split test` command.

```powershell
cd C:\path\to\NotADegen
git pull
uv sync --locked
uv run pytest -q
uv run notadegen verify
uv run notadegen cl-ingest
uv run notadegen cl-ingest-domestic
uv run notadegen fetch-current
uv run notadegen fetch-current --competition CL
uv run notadegen audit-current
uv run notadegen audit-current --competition CL
uv run notadegen cl-evaluate --split validation --model-version cl_v2
uv run notadegen collect
uv run notadegen collect --competition CL
uv run notadegen ledger
uv run python scripts/check_key_exposure.py
powershell -ExecutionPolicy Bypass -File scripts\register_collect_task.ps1
Get-ScheduledTask -TaskName NotADegenCollect | Select-Object TaskName, State
Start-ScheduledTask -TaskName NotADegenCollect
Start-Sleep -Seconds 120
Get-ScheduledTaskInfo -TaskName NotADegenCollect | Select-Object LastRunTime, LastTaskResult
Get-Content data\logs\collect.log -Tail 30
uv run streamlit run app/streamlit_app.py
```

Expected: CL v2 validation shows elo_global 0.8902 and elo_cl 0.9128 on 248 matches.
`cl-ingest` and `cl-ingest-domestic` rewrite `data\cl\*.csv` with LF line endings; they do not
touch the ledger. Send back the output of `cl-ingest` (hash line), `audit-current --competition
CL`, `ledger`, the task lines, `check_key_exposure.py`, and any error lines.
