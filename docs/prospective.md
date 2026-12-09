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

`scripts/register_collect_task.ps1` registers a Windows Task Scheduler job that runs
`fetch-current` and then `collect` every hour from 08:05 to 23:05, logging to
`data\collect.log`. Run it once from the repository folder in
PowerShell. Remove the job with `Unregister-ScheduledTask -TaskName NotADegenCollect`. A GitHub
Actions schedule is not used: the ledger must persist between runs, and committing forecast
data or storing the key in GitHub was not approved.

## Evaluation

`uv run notadegen ledger` verifies the chain and writes `data/reports/prospective_report.json`.
For each horizon it reports metrics per `model@version` on resolved fixtures every model
forecast: log loss, Brier, RPS, totals, BTTS, calibration and bootstrap intervals. The dashboard
warns when fewer than 100 fixtures are resolved.

Paper-only: the ledger stores probabilities, never stakes, prices, orders or recommendations.
