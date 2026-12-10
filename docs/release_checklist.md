# Release acceptance checklist: v1.0.0

Tick each item on your Windows PC before merging PR 1. Items marked **(CI)** are checked by
GitHub Actions on every push (Linux and `windows-latest`); the rest need your machine, your key
or your judgement.

## Already confirmed by the owner (b0f0494, 2026-12-10)

- [x] `uv sync`, tests, `verify`, CL hash `0d675e47…`, domestic `file_sha256` `92273e42…`.
- [x] CL v1 and v2 validation numbers match the documented values.
- [x] Ledger OK, 32 records, head `593702102ccb5754`.
- [x] Key check: 380 files scanned, 0 containing the key.
- [x] The registration script stops on failure instead of reporting success.
- [x] Dashboard: PL (all eight model rows, probabilities, expected goals, heatmaps, goal
      distributions) and CL (switching, model selection, standings, fixture selection,
      90-minute labels); CL global Elo abstains because domestic data ends 2026-09-20.

## Release blockers (must pass before merging)

- [ ] (CI) `test`, `real-data` and `windows` jobs are green on the PR's latest commit,
      including registration by a standard (non-admin) local user.
- [ ] `scripts\register_collect_task.ps1` prints `Registered and verified NotADegenCollect`
      (with or without the log-on trigger), `Get-ScheduledTask` shows `Ready`, and a manual
      `Start-ScheduledTask` ends with `LastTaskResult` 0.
- [ ] CL identity: `collect --competition CL` shows `note: ... reviewed newcomer` for the six
      new clubs and no warning or error for AEK.
- [ ] CL results: either no `BLOCKING REASON`, or the diagnostic shows the provider had not
      marked those matches finished (an upstream delay, below), and a later run clears it.
- [ ] `ledger` prints `OK`, with at least 32 records.
- [ ] Dashboard override: on a blocked competition the box "Research/debug override …" is
      unticked; ticking it shows the orange "override is ON" warning above the forecast,
      qualification and ratings views. It never changes the ledger.
- [ ] Sidebar: "Last scheduled run" says it is a past run; "Windows task" shows registered and
      enabled; "Live data retrieved" is retrieval only; "CL forecast readiness" shows BLOCKED
      while the stale-results rule applies.

## Open review items (visible, not blockers)

- **10 PL kickoff differences classed "reschedule or data error"** (owner audit 2026-12-10;
  73 differences, 63 provisional Saturday slots). They stay in `audit-current` output as
  `KICKOFF_UNEXPLAINED`; nothing suppresses or explains them. football-data.org's time is used.

## Upstream data limitations (not defects in this code)

- **football-data.org free-plan scores may be delayed** (third-party summaries describe them as
  "delayed"; no official delay figure was found). Suspected, not yet confirmed: the diagnostic
  in the sequence below confirms or rules it out. When the provider has not marked last night's CL matches
  finished, CL inputs are blocked by the 6-hour stale-results rule and every CL forecast
  abstains. The rule is deliberately unchanged. The block clears once a fetch returns the
  results. It matters only when a fixture is inside a forecast window (T-72h).
- Free domestic data ends 2026-09-20, so CL v2 `elo_global` abstains live by design.

## Documented limitations (future work, not blockers)

- The tie simulator's extra-time and penalty assumptions are not validated.
- football-data.org terms (storage, attribution) are unread.
- The shot-ratings experiment needs your football-data.co.uk CSVs.
- No model reliably beats the league rate on totals or BTTS.
- No resolved prospective forecasts yet; forecasts are made only while the PC is on.
- Tested vs untested registration: CI tests registration by an administrator and by a
  standard local account (both local accounts, task not run). A Microsoft or Entra (AzureAD)
  account, and running the task, are tested only on your PC.

## Owner validation sequence (from your current state at b0f0494)

Run once, in order, from your NotADegen folder. It keeps `.env`, the database, snapshots, the
ledger and backups, and repeats no test, ingestion, hash check or evaluation. Lines starting with
`#` are notes.

```powershell
cd C:\path\to\NotADegen
git pull
uv sync --locked
# 1. CL results evidence: held snapshot, then a fresh fetch, then the same check again
uv run python scripts/diagnose_cl_results.py
uv run notadegen fetch-current --competition CL --no-cache
uv run python scripts/diagnose_cl_results.py
# 2. CL collection with the reviewed club names
uv run notadegen collect --competition CL
# 3. Task registration (no admin, no password); writes a redacted definition for evidence
powershell -ExecutionPolicy Bypass -File scripts\register_collect_task.ps1 -WriteDiagnostics
Get-ScheduledTask -TaskName NotADegenCollect | Select-Object TaskName, State
Start-ScheduledTask -TaskName NotADegenCollect
Start-Sleep -Seconds 120
Get-ScheduledTaskInfo -TaskName NotADegenCollect | Select-Object LastRunTime, LastTaskResult
Get-Content data\logs\collect.log -Tail 30
Get-Content data\reports\last_run.json
uv run notadegen ledger
# 4. Dashboard checks (override, sidebar); Ctrl+C to stop
uv run streamlit run app/streamlit_app.py
```

`diagnose_cl_results.py` also compares each overdue match with the provider's standings
(`playedGames`), which explains standings showing six played matches while the matches feed has
nine overdue fixtures: either the two endpoints disagree on the provider side, or the snapshots
were taken at different times. It prints which.

Send back: both `diagnose_cl_results.py` outputs, the `collect --competition CL` output, the
registration output (and `data\logs\task_definition_redacted.xml` only if registration failed:
it has your account replaced by placeholders), the task lines, and the `ledger` line. None of
these contain your key.
