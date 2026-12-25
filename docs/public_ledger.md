# Public forecast ledger

Status: **live since 24 December 2026** on the [`ledger` branch](https://github.com/Sherap24/NotADegen/tree/ledger). [Launch](#launch) lists the
setup steps. Paper-only: no bets, prices, stakes or recommendations.

A GitHub Actions job records Premier League forecasts before kickoff and commits them to the
`ledger` branch. It then scores the finished matches. It doesn't depend on anyone's PC.

## How a run works

`.github/workflows/public-forecasts.yml` starts itself again 30 minutes after each run, using the wait
timer of the `forecast-wait` environment. GitHub also starts a few scheduled runs a day, which restart
the chain if it stops. Each run does this:

1. Build the CC0 history, or restore it from the cache. The cache never holds football-data.org data.
2. Copy the published ledger from the `ledger` branch. If the branch can't be read, the run stops. It
   never starts a second ledger by mistake.
3. Fetch current fixtures (2 requests) and record forecasts with the same code and frozen models as the
   PC (`notadegen public-run`). If the fetch fails, nothing is recorded and the run fails.
4. Publish all changes as one commit, only if the new ledger extends the published one and no new
   record is past kickoff. Matches starting within 10 minutes are left out, to allow for a slow upload.

The public record holds the four v1 models and two trials: the v3 draw adjustment and the v4
[three-model average](research/score_driven_average.md). A model added later counts towards coverage only
in windows that opened after its first record. The v2.1 models score almost the same
as v1, so they stay in the PC ledger to keep the public file small. At about 4 KB a forecast, the rest
of this season adds roughly 13 MB. Champions League forecasts are not included yet.

## What is published

| File | Contents |
| --- | --- |
| `forecasts.jsonl` | Forecasts and abstentions, with teams, kickoff, probabilities, model settings and input hashes |
| `season.jsonl` | One line a day: each club's chances of the title, top four and relegation ([method](season_simulator.md)) |
| `upcoming.json` | The latest Dixon-Coles forecast for each match to come |
| `scoreboard.json` | Average scores per model against the league-average model, by window and code version |
| `coverage.json` | Every closed window that wasn't a full forecast, with the reason |
| `README.md` | The same for people |

Match results and raw provider responses are **not** published. Results are used in a temporary copy
to work out averages, then dropped. The files carry the credit line football-data.org asks for.

Intervals appear only once a group covers eight weeks. Forecasts from different code versions are
scored separately, so changing model or input code mid-season splits the sample.

## Checking it

```bash
uv run python scripts/public_ledger.py verify
```

This needs no key. It checks that:

- the hash chain is intact;
- no commit removed or changed a record, or a day of season chances;
- GitHub's own signature time (`verified_at`) on the commit that added each forecast is before kickoff.

GitHub sets that time, so a commit can't be backdated. Rewriting the branch would give the replaced
commits new times, and their past forecasts would then show as late.

**What it can't show:** if the newest records were deleted by rewriting the branch, the check alone
wouldn't notice. The branch rule below prevents that. The check also doesn't prove that a forecast
came from the stated model; anyone can rebuild the history and models from this repository, but the
current-season responses are not public.

## Alerts

`.github/workflows/public-forecasts-watch.yml` runs every six hours. It opens an issue assigned to the
owner if no run has succeeded for four hours, a window was missed in the past day, or the season
chances are more than 36 hours old. It closes the
issue once healthy. GitHub can delay or drop scheduled jobs and turns them off after 60 days without
repository activity. The watcher is a scheduled job too, so it can't report a full stop of both.

Missed windows are never filled in later. They stay in the coverage counts.

## Launch

Owner steps, in this order:

1. Read the [football-data.org terms](https://api.football-data.org/register) and decide whether you
   are comfortable publishing fixtures and kickoff times beside our forecasts. The copy read on
   2026-12-24 asks for the credit line and one application per key. It doesn't clearly address
   republishing. It also says keys must not be stored in open-source code: a GitHub secret is
   encrypted and kept outside the code.
2. Add a branch rule: repository **Settings → Rules → Rulesets → New branch ruleset**, target `ledger`,
   and turn on **Restrict deletions** and **Block force pushes**.
3. Add the key: **Settings → Secrets and variables → Actions → New repository secret**, named
   `FOOTBALL_DATA_ORG_API_KEY`.
4. Set the wait: **Settings → Environments → New environment**, named `forecast-wait`. Turn on
   **Wait timer**, enter `30` and save. Without it only the scheduled runs happen, every five hours or so.
5. **Actions → public forecasts → Run workflow**, then check the new `ledger` branch.

To stop, disable the workflow or delete the secret.

## Relation to the PC ledger

The PC keeps its own ledger, unchanged. It started before this one and is reported separately. The two are never merged, because only the public one can be checked by others.
