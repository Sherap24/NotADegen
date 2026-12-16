# Prospective forecast ledger (M4)

Modules: `src/notadegen/ledger.py` and `src/notadegen/prospective.py`. Commands: `collect`,
`record-outcomes`, `ledger`. Dashboard: **Prospective ledger**.

## What counts as a prospective forecast

A forecast is prospective only if it is written to the ledger **before kickoff**, using data
snapshots **actually retrieved before the forecast time** (policy `prospective_v1`). The ledger
refuses:
- a forecast at or after kickoff;
- a forecast with a snapshot observed at or after the forecast time;
- synthetic inputs;
- a second forecast for the same fixture, model, version and horizon.

Three kinds of evaluation are kept apart everywhere:

| Kind | Where | Meaning |
| --- | --- | --- |
| Retrospective backtest | `evaluate`, Model evaluation page | Files downloaded after the fact, with availability rules simulating the past |
| Frozen Baseline v1 test run | `config/test_runs.jsonl` | The one-time 2025/26 test evaluation of the v1 config (`0d925f8ec499f73f`) |
| **Prospective** | ledger, Prospective ledger page | Forecasts frozen before kickoff, scored after the result is observed |

## Ledger file

`data/ledger/forecasts.jsonl` is git-ignored: it stays on your machine, so back it up. It holds
one JSON record per line, appended only.

- **`forecast` records:**
  - identity: fixture id, teams, kickoff, forecast time, horizon, actual lead time;
  - model: name, version (`baseline_v1`, `baseline_v2`), config hash, code fingerprint, code
    version;
  - data: a combined data snapshot id plus every input snapshot (id, source, retrieval time);
  - forecast: the full market distribution and the score matrix for 0-10 goals each side, or
    `abstained: true` with reasons;
  - data-availability warnings.
- **`outcome` records:** the observed final score, the snapshot it came from, and when it was
  observed. A correction is a new outcome record, and scoring uses the latest one.
- **Hash chain:** each record stores `seq`, `prev_hash` and `record_hash`. Editing, deleting or
  reordering any line is detected by `uv run notadegen ledger`, and every later append is
  refused until the file is restored.
- **Anchoring:** note the printed head hash (for example in the handoff) to anchor the history
  externally.

## Horizons

Each `collect` run assigns every upcoming fixture to one bucket by its lead time:

| Bucket | Lead time |
| --- | --- |
| T-72h | over 24 h, up to 72 h |
| T-24h | over 3 h, up to 24 h |
| T-3h | up to 3 h |

The real lead time is stored too. A fixture gets at most one forecast per bucket, model,
version and kickoff time. Running `collect` hourly (the Windows task below) fills every bucket
for every kickoff time; with fewer runs, some kickoffs miss T-3h and per-horizon comparisons
cover different fixture sets. Fixtures more than 72 h ahead are skipped.

**Rescheduled fixtures:** the kickoff time is part of the key, so a moved match is forecast
again for its new date. Forecasts made for the old kickoff are kept but are **void**: they are
not scored. **Abstentions** stay on record but do not block a later real forecast in the same
bucket if the inputs recover.

**Clock and integrity guards** (added after the independent review):
- Every record carries `recorded_at_utc`, the real wall-clock time it was written. A forecast
  whose claimed time differs from it by more than 10 minutes is refused, so back-dated
  "prospective" forecasts are impossible through the code.
- A lock file (`forecasts.jsonl.lock`) serialises overlapping runs. Each record is written with
  one write call plus fsync, and a torn line is reported by `ledger` instead of crashing.
- Outcomes from openfootball are timestamped with the build's real retrieval time.

## Abstention (`prospective_v1`)

A forecast is recorded as an abstention, with reasons, when any of these hold:
- the current-season snapshot is older than 24 h;
- the team count is wrong;
- inputs are synthetic;
- current-season fixtures that kicked off more than 6 h ago still have no result in the inputs.

The last rule means that **without football-data.org data, openfootball's lag causes
abstentions.** This is by design.

Warnings, such as new teams, unconfirmed kickoff times or fixture counts, are stored with the
forecast but do not stop it.

## Scheduling on Windows

**Setup.** Run once from the repository folder:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\register_collect_task.ps1
# optional off-machine ledger copies (e.g. OneDrive):
powershell -ExecutionPolicy Bypass -File scripts\register_collect_task.ps1 -BackupDir "$env:OneDrive\NotADegenBackups"
# recommended since the 2026-12 review: also wake a sleeping PC so T-3h forecasts are recorded
powershell -ExecutionPolicy Bypass -File scripts\register_collect_task.ps1 -WakeToRun
Start-ScheduledTask -TaskName NotADegenCollect      # test run now
Get-Content data\logs\collect.log -Tail 20
```

The task calls `scripts\collect_once.ps1`, which runs `uv run --locked notadegen scheduled-run`.

| Concern | Handling |
| --- | --- |
| PATH | The full path to `uv.exe` is stored at registration, because scheduled tasks don't see the interactive PATH. If uv moves, the wrapper logs an error to `data\logs\task_wrapper.log`; re-run the registration |
| Computer asleep or off | Triggers hourly around the clock (00:05-23:05; `-DaytimeOnly` restores 08:05-23:05) and at log-on, with *StartWhenAvailable*, so a missed run starts when the PC is back. Each run is independent. Missed horizons are **not** back-filled: forecasts always carry their true lead time, and gaps show in the ledger counts. Forecasts are only made while the PC is on and you are logged on. `-WakeToRun` lets the task wake a sleeping PC (Windows power options must allow wake timers); without it, T-3h windows for early kickoffs are usually missed. Re-run the registration to apply either option |
| Overlapping runs | The Task Scheduler option *IgnoreNew* plus the program's own run lock (`data\locks\scheduled_run.lock`). An overlapping run exits immediately. A lock older than 45 minutes (crashed run) is taken over and logged. The ledger also has its own append lock; a ledger lock older than 10 minutes (an append takes milliseconds) is taken over and logged |
| Network or API failure | The client retries 429, 5xx and timeouts. If the fetch still fails, the error is logged and collection runs on the snapshots already held. The freshness rules then decide whether to abstain (stale data over 24 h makes forecasts abstain) |
| Database concurrency | Collection opens DuckDB read-only. If a writer (`ingest`) holds the lock, it retries 5 times with back-off |
| Logging | `data\logs\collect.log` is rotated (2 MB × 5). `task_stdout.log` (rotated at 5 MB) and `task_wrapper.log` record exit codes. `data\reports\last_run.json` holds the last status, shown on the Prospective ledger page |
| Ledger backups | After each run the ledger is verified under its lock and copied to `data\backups\`, and to `NOTADEGEN_BACKUP_DIR` if set. Each copy is checked byte for byte. Kept: the last 30 copies plus one per day for 90 days. A ledger that fails verification, or that no longer extends the newest backup (records removed or rewritten), is **never** backed up, and the log says so, so damage can't rotate good copies away |
| Ledger growth | Repeated abstentions with the same reason (numbers ignored, e.g. data ages) are recorded once per fixture, model and horizon. Appends reuse the verified chain instead of re-reading the file |
| Credentials | Read from the local `.env` by the program. Not stored in the task or logs. The task is registered through the Task Scheduler COM API with an interactive-token principal that names no user, so it runs as the user who registered it, only while logged on, least privilege, with no stored password and no admin rights. If Task Scheduler rejects the log-on trigger, the task is registered hourly-only and the script says so |
| Run time | 30-minute limit. Runs on battery. Requires a network connection |

### Recovery

| Symptom | What to do |
| --- | --- |
| `ledger` prints `verification FAILED` | Stop the task (`Disable-ScheduledTask -TaskName NotADegenCollect`). Copy the damaged file aside, then copy the newest file from `data\backups\` over `data\ledger\forecasts.jsonl` and run `uv run notadegen ledger`. Records made after that backup are lost; never edit lines by hand |
| Log says "not an extension of the newest backup" | Something removed or rewrote ledger lines. Compare the ledger with the newest backup before anything else; restore the backup if it holds more records |
| "ledger is locked by another run" | Only while another run is active. A lock left by a killed run is taken over automatically after 10 minutes |
| Task exits 2 with "uv not found" | uv moved: re-run `scripts\register_collect_task.ps1` |

Remove the task with `Unregister-ScheduledTask -TaskName NotADegenCollect -Confirm:$false`.

**Limits.** Forecasts are only made while the PC is on. A cloud alternative, a scheduled GitHub
Actions workflow, is not used: it would need the API key stored as a GitHub secret and a
persistent home for the ledger (for example committing it to a data branch). That is an owner
decision.

## Evaluation

`uv run notadegen ledger` verifies the chain and writes `data/reports/prospective_report.json`.
For each horizon it reports metrics per `model@version` on resolved fixtures every model
forecast: log loss, Brier, RPS, totals, BTTS, calibration and bootstrap intervals. The dashboard
warns when fewer than 100 fixtures are resolved.

Paper-only: the ledger stores probabilities, never stakes, prices, orders or recommendations.
