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
| `fixtures.json` | Expected goals and clean-sheet chances in the coming matches, once a day ([use](fpl_picks.md)) |
| `importance.json` | Once a day: how much each match of the next days decides ([method](match_importance.md)) |
| `upcoming.json` | The latest Dixon-Coles forecast for each match to come, with its expected goals, likeliest scores, the other models' chances and the first forecast made |
| `past.json` | The last forecast before kickoff for every match since played, right or wrong. Forecasts for a kickoff that later moved are void and left out, as in the scores |
| `forecasts.csv` | Every forecast by every model in one spreadsheet, with the time it was recorded and its hash in `forecasts.jsonl` |
| `news_agent.jsonl` | The news agent trial, once it starts: each sourced change to a Dixon-Coles forecast ([method](news_agent.md)) |
| `scoreboard.json` | Average scores per model against the league-average model, by window and code version |
| `coverage.json` | Every closed window that wasn't a full forecast, with the reason |
| `README.md` | The same for people |

Match results and raw provider responses are **not** published. Results are used in a temporary copy
to work out averages, then dropped. `SHOW_RESULTS` in `src/notadegen/record.py` would add final scores to
`past.json` and `forecasts.csv`. The owner chose to keep it off on 2026-12-25,
because football-data.org's terms don't clearly address republishing. The files carry the credit line football-data.org asks for.

The page also gives a [verdict that stays valid however often you check it](sequential_verdict.md) on
two questions fixed in advance. It pools code versions and appears from 100 matches.

The scoreboard intervals appear only once a group covers eight weeks. They are ordinary ones, valid for a
single look. Forecasts from different code versions are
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
wouldn't notice. The branch rule below prevents that, and the [outside proofs](#outside-proof-of-time)
can reveal it. The check also doesn't prove that a forecast
came from the stated model; anyone can rebuild the history and models from this repository, but the
current-season responses are not public.

## Outside proof of time

Status: **built, not yet seen running.** No real timestamp or attestation has been made so far.

The check above trusts GitHub's clock and this repository's branch. Two more kinds of proof don't
depend on the repository owner:

| Proof | Made by | What it shows | Precision |
| --- | --- | --- | --- |
| [Attestation](https://github.com/actions/attest) | The forecast workflow, right after publishing new forecasts | That this workflow, on the main branch, vouched for this exact file, and when [Sigstore](https://www.sigstore.dev) logged it in its public log. You trust Sigstore and GitHub | Seconds |
| [OpenTimestamps](https://opentimestamps.org) | `.github/workflows/public-proof.yml`, as soon as new forecasts are published | That the file existed before a certain Bitcoin block. You trust the Bitcoin chain, and no company | About two hours either way |

`forecasts.jsonl` only grows, so a proof of one version covers every forecast in it. Forecasts made
before this was added are covered too, but only from the time of the first proof.

An OpenTimestamps proof starts as a promise from public calendar servers. **A promise isn't a proof.**
The job turns it into a Bitcoin proof on a later run, usually some hours after. Forecasts made in the
last hours before kickoff will therefore rarely have a Bitcoin proof from before kickoff. The
attestation covers those.

Proofs are stored on the `ledger-proofs` branch as `proofs/<lines>-<sha256>.ots`. The name says how
many ledger lines are covered and gives their SHA-256.

```bash
python scripts/ledger_proof.py verify
```

Run it in a clone of this repository. It needs Python 3.12, git and the
[GitHub CLI](https://cli.github.com), signed in to any account. For each match and window it gives the
earliest proof of each kind and whether that is before kickoff:

- **before kickoff**: proven. For Bitcoin, the block is more than two hours before kickoff.
- **too close to say**: the block time is within two hours of kickoff.
- **after kickoff**, **pending** or **none**: not proven by this kind. That doesn't make the forecast
  late. It only means this proof can't show it was on time.

It ends with an error if a stamped version no longer matches the ledger, which means that old records
were changed or removed. It says "not checked" if a service couldn't be reached.

The script asks a public block explorer for the block, then checks the proof and the block's proof of
work itself. To avoid the explorer, use the
[OpenTimestamps client](https://github.com/opentimestamps/opentimestamps-client) with your own Bitcoin
node: save the first `<lines>` lines of the ledger to a file and run `ots verify -f FILE PROOF.ots`.
To check one attestation by hand, use the file from a commit that added forecasts:

```bash
gh attestation verify forecasts.jsonl --repo Sherap24/NotADegen \
  --signer-workflow Sherap24/NotADegen/.github/workflows/public-forecasts.yml \
  --source-ref refs/heads/main
```

**What these can't show:** that a forecast is any good, that it came from the stated model, or that no
other ledger was kept elsewhere. The owner could delete the `ledger-proofs` branch or an attestation.
Copies made by others would still verify.

**What is sent out:** calendar servers get only a hash, made from the file's SHA-256 and a random
number. Sigstore's public log gets the file's name and SHA-256 and the workflow's identity. No account
or payment is needed.

**If it fails:** forecasts carry on. Attestation runs in its own job after publishing and can't fail the
run. If the calendars are down, the next run tries again. No alert is sent, so look at the **public
proof** runs now and then.

**To turn it off:** disable the **public proof** workflow for OpenTimestamps. For attestations, delete
the `attest` job from `public-forecasts.yml`. A branch rule on `ledger-proofs` like the one for
`ledger` ([Launch](#launch), step 2) is a good idea once the branch exists.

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
