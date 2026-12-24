# Prospective forecast ledger (M4)

Modules: `src/notadegen/ledger.py` and `src/notadegen/prospective.py`. Commands: `collect`,
`record-outcomes`, `ledger`. Dashboard: **Prospective ledger**.

## What counts as a prospective forecast

A forecast is prospective only if it is written to the ledger **before kickoff**, using data
snapshots **actually retrieved before the forecast time**. Each new record identifies its input
policy and code fingerprint. The ledger
refuses:
- a forecast at or after kickoff;
- a forecast with a snapshot observed at or after the forecast time;
- synthetic inputs;
- a second forecast for the same fixture, model, version, horizon and kickoff time.

Premier League collection requires a kickoff confirmed by football-data.org. A listed time
from openfootball or a provider fixture still marked `SCHEDULED` produces a recorded abstention
when its listed kickoff falls in a collection window. The Upcoming page keeps the fixture visible.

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
version and kickoff time. The Windows task runs hourly during its configured hours. Overnight
gaps, outages and unconfirmed kickoffs can leave buckets empty. Fixtures more than 72 h ahead
are skipped. The labels describe lead-time windows, so compare the stored `lead_hours` when
the exact forecast timing matters.

**Rescheduled fixtures:** the kickoff time is part of the key, so a moved match is forecast
again for its new date. Forecasts made for the old kickoff are kept but are **void**: they are
not scored. **Abstentions** stay on record but do not block a later real forecast in the same
bucket if the inputs recover.

**Clock and integrity guards**

- The ledger checks the clock again under its append lock, after verifying the ledger and
  backup continuity, then checks it once more immediately before the write. The recording time must precede kickoff and be within 10 minutes of
  the claimed forecast time. Late legacy forecasts and forecasts without a recording
  timestamp remain visible in the ledger and are excluded from scoring.
- The append lock (`forecasts.jsonl.lock`) serialises writes and backup publication.
  Each record uses one write call followed by `fsync`. Verification detects torn records.
- Scheduled collection and direct CLI appends require the active ledger to contain every
  verified backup chain as a prefix. They check `data/backups/` and the directory named
  by `NOTADEGEN_BACKUP_DIR` in the current process. Set that variable in the interactive
  shell too if the scheduled task uses an external backup directory.
- Continuity compares verified record counts and full chain heads. This accepts byte-level
  formatting differences such as LF versus CRLF. Each published copy still matches the
  active ledger byte for byte. If candidates exist and none verifies, writes stop. With no
  backup evidence, the active chain alone cannot reveal that a tail was removed.
  Each process verifies candidate chains on first sight and reuses their counts and heads
  while the file identity, size and timestamps stay unchanged.
- Outcomes from openfootball are timestamped with the build's real retrieval time. An
  outcome observed before the latest recorded outcome for its fixture is skipped under
  the append lock. A kickoff correction can be recorded even when the score is unchanged.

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
| Overlapping runs | Task Scheduler uses *IgnoreNew*. The program also holds a lock on `data\locks\scheduled_run.lock` through status reporting, so an overlapping run exits immediately however long the first one takes. The ledger has its own append lock. The operating system holds both locks and releases them if the process dies, so a crash never blocks the next run. The lock files stay on disk; that is normal |
| Network or API failure | The client retries 429, 5xx and timeouts. If the fetch still fails, the error is logged and collection runs on the snapshots already held. The freshness rules then decide whether to abstain (stale data over 24 h makes forecasts abstain) |
| Database concurrency | Collection opens DuckDB read-only. If a writer (`ingest`) holds the lock, it retries 5 times with back-off |
| Logging | `data\logs\collect.log` is rotated (2 MB × 5). `task_stdout.log` (rotated at 5 MB) and `task_wrapper.log` record exit codes. `data\reports\last_run.json` holds the last status, shown on the Prospective ledger page |
| Ledger backups | The scheduler checks continuity before collection. After collection it verifies and copies the ledger under the append lock to `data\backups\` and optionally `NOTADEGEN_BACKUP_DIR`. It checks each copy byte for byte before publication. It keeps the last 30 verified copies plus one per day for 90 days and preserves corrupt copies for inspection. With a ledger present, the run is reported as failed if any configured destination has no verified copy for the run. The run report retains the list of successful paths and adds per-destination results under `steps.backup_status`. Destination failures are also logged |
| Ledger growth | Repeated abstentions with the same reason (numbers ignored, e.g. data ages) are recorded once per fixture, model and horizon. Appends reuse the verified chain instead of re-reading the file |
| Credentials | Read from the local `.env` by the program. Not stored in the task or logs. The task is registered through the Task Scheduler COM API with an interactive-token principal that names no user, so it runs as the user who registered it, only while logged on, least privilege, with no stored password and no admin rights. If Task Scheduler rejects the log-on trigger, the task is registered hourly-only and the script says so |
| Run time | 30-minute limit. Runs on battery. Requires a network connection |

### Recovery

For a broken or missing ledger, or a continuity error:

1. Disable the task with `Disable-ScheduledTask -TaskName NotADegenCollect`. Wait for any
   active task to finish and close out all manual writers, including `collect`,
   `record-outcomes` and `scheduled-run`. Keep writers stopped throughout recovery.
2. Preserve copies of the active ledger, if present, and the backup candidates from both
   locations.
3. In an isolated directory, copy each candidate to `ledger\forecasts.jsonl` and run
   `uv run notadegen --data-dir <isolated-dir> ledger`. Check the exit status, chain
   verification, record count and head. Choose the verified candidate with the longest
   chain that contains the other verified heads. A newer filename can contain a shorter
   chain or damaged data. If verified chains disagree or all copies fail verification,
   stop and investigate using the preserved evidence.
4. Keep the active ledger if it verifies and extends the selected chain. For a restore,
   stage the chosen bytes beside the active ledger, confirm the staged copy matches the
   verified candidate, then replace the active file using a same-directory atomic rename
   or replace. Verify the restored chain and head before re-enabling the task. A restore
   can lose records beyond the chosen backup. Preserve the original bytes for investigation.

If the task exits 2 with "uv not found", re-run `scripts\register_collect_task.ps1`.

Remove the task with `Unregister-ScheduledTask -TaskName NotADegenCollect -Confirm:$false`.

**Limits.** Forecasts are only made while the PC is on. A cloud alternative, a scheduled GitHub
Actions workflow, is not used: it would need the API key stored as a GitHub secret and a
persistent home for the ledger (for example committing it to a data branch). That is an owner
decision.

## Evaluation

`uv run notadegen ledger` verifies the chain and writes `data/reports/prospective_report.json`.
The `by_cohort` array groups resolved forecasts by competition, horizon, input policy and
code fingerprint. Within each group it reports coverage per `model@version` and calculates
log loss, Brier, RPS, totals, BTTS, calibration and bootstrap intervals on shared fixtures.
Older records with missing provenance are displayed as `unknown`. If there are no shared
fixtures, the dashboard shows resolved counts by model. It flags samples below 100 shared
fixtures. The legacy `by_competition` and `by_horizon` views list a bucket only when it has a
single cohort.

Paper-only: the ledger stores probabilities, never stakes, prices, orders or recommendations.
