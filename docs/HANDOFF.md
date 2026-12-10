# Handoff: Sprint 2 (M3 current fixtures + M4 prospective evaluation)

> **Update 2026-12-09 23:00 UTC: owner-reported live validation.** These results come from
> Asahi's Windows run. Claude did not reproduce them, because this cloud session cannot reach
> football-data.org and holds no key.
> - Setup: `uv sync`, ingest and verify passed (44 snapshots); content hash `ff72d212…` matched.
> - football-data.org: authentication worked, and 380 fixtures plus 20 standings rows came back
>   in 2 requests (snapshot at 22:54:09 UTC).
> - `current-status`: ok=True, 20 teams, 140 played, 0 postponed, 0 results pending, no new
>   teams.
> - The dashboard ran with upcoming fixtures and forecasts.

Date: 2026-12-09. Branch: **`claude/project-thread-phdiqe`**, built on `m1-m2-mvp` at the reviewed
commit `418d999`. Nothing was rewritten; M1/M2 history is intact. Not merged to `main`.
The previous handoff, for M1/M2, is in git history at `418d999:docs/HANDOFF.md`.

## Status at a glance

| Deliverable | Status |
| --- | --- |
| 1. Current-fixture dashboard | **Done.** New start page, *Upcoming fixtures*: forecasts from v1 and v2.1, form, ratings, schedule, team news. Works today on openfootball data but abstains while that source lags |
| 2. Current results integration | **Live use verified by the owner (owner-reported, 2026-12-09):** 380 fixtures, 20 teams, 140 played, no unmapped clubs. Claude's own tests are on synthetic files only; this cloud session cannot reach the API. See docs/football_data_org.md |
| 3. Corrected, versioned models | **Done.** Baseline v1 frozen and unchanged. v2 superseded after review. **Baseline v2.1** (`628cf4e238dd97f4`) |
| 4. Prospective ledger and evaluation page | **Done.** Append-only, hash-chained ledger, `collect`, `record-outcomes`, `ledger`, *Prospective ledger* page. No resolved prospective forecasts yet |
| 5. Research evidence layer | **Done.** `import-research` (JSON/CSV, source required), shown per fixture, never a model input |
| 6. Feasibility reports | **Done.** `docs/research/track_a_champions_league.md`, `track_b_corners_players.md`, `track_c_open_source_research.md` |
| 7. Tests and CI | 206 tests pass locally (pytest, ruff, schema doc, AppTests). GitHub Actions run [48408085742](https://github.com/Sherap24/NotADegen/actions/runs/48408085742) on `5da574c` succeeded (`test` and `real-data` jobs) |
| 8. Windows setup | README and below |
| 9-10. Handoff, sanitized push | This file. `scripts/check_staged.py` was run before every commit |

## Sprint 3 (2026-12-09), all on PR 1, not merged

| Priority | Status |
| --- | --- |
| 1. Record the live validation | Done: banner above and the Status table in docs/football_data_org.md |
| 2. One consolidated PR | [PR 1](https://github.com/Sherap24/NotADegen/pull/1) into `main`, CI green, left open for review |
| 3. Reliable Windows collection | Done: `scheduled-run` with a run lock and stale-lock takeover, catch-up after missed runs (StartWhenAvailable plus AtLogOn), continuing past fetch failures, DB retries, rotating log, verified ledger backups, `last_run.json`. See docs/prospective.md |
| 4. Live integration audit | Built: `audit-current` (conflicts, one-sided results, kickoff/DST differences, identity, cross-snapshot changes, temporal checks, all ingest warnings). **Owner ran it live on 2026-12-10:** 0 result conflicts, 0 identity problems, temporal checks ok, 80 results only in football-data.org (expected openfootball lag). The 73 kickoff differences are openfootball's provisional Saturday 15:00 slots, now labelled as such. football-data.org is the authority for current kickoffs |
| 5. Champions League | CL v1 historical backtest done (docs/champions_league.md): openfootball CC0, 1,997 matches, 108 clubs (28 renames), 90-minute target. Frozen `fbdb0585cfb75265`, test run once. All team-aware models beat naive on 1X2 (test about −0.07 to −0.08); none reliably beats another. No advancement or live CL forecasts yet |
| 6. Richer statistics | docs/research/stats_coverage.md. **Verified on the owner's key (2026-12-10): the free plan has no lineups, events or match statistics.** The only free historical shots/corners path is the owner's own football-data.co.uk files |
| 7. Methods | docs/research/methods_sprint3.md. The Elo + Dixon-Coles pool showed no reliable gain on PL dev. Next: shots data, domestic strength for the CL, pi-ratings |
| 8. Dashboard | Sidebar status (last scheduled run, live-data age, CL loaded), CL reports in *Model evaluation* with a model-set filter, limitations updated |

### Owner actions (none blocking)
- The audit and field probe are done (2026-12-10, see docs/football_data_org.md).
- Optional: register the hourly task (`scripts/register_collect_task.ps1`) so the prospective
  ledger starts collecting.
- Decision only if you want richer statistics: a paid football-data.org add-on, or your own
  football-data.co.uk CSVs for private research (docs/research/stats_coverage.md).

## What was built

**Code**
- **`ingest/football_data_org.py`.** v4 client:
  - key read from `FOOTBALL_DATA_ORG_API_KEY` or `.env`, sent only in the header, redacted from
    errors;
  - 9 requests per minute, honours the server's counter headers, retries on 429, 5xx and network
    errors, 20 s timeout, 10-minute cache;
  - immutable snapshots with real retrieval times;
  - parses matches and standings; maps statuses (postponed, suspended, cancelled, awarded; live
    scores are never used as results); validates UTC timestamps;
  - reconciles team identity to the historical team ids (aliases file for exceptions; unknown
    clubs reported as `new_team`);
  - tracks reschedules across snapshots, runs freshness and completeness checks, and merges with
    openfootball, reporting any conflicts.
  - See docs/football_data_org.md.
- **Models.** `models/base.py`, `goals.py`, `elo.py`, `totals.py`: v2/v2.1 safeguards, Elo
  active-league seasons, totals shrinkage. `evaluation/shrink_tuning.py` handles dev-only
  selection. See docs/model_versions.md.
- **`ledger.py` and `prospective.py`.** The prospective ledger:
  - horizons T-72h, T-24h, T-3h;
  - an abstention policy;
  - guards: pre-kickoff only, real-clock check, input snapshots observed before the forecast
    time, no synthetic inputs, lock file, fsync, reserved keys;
  - rescheduled fixtures void old forecasts;
  - outcomes appended as new records.
  - See docs/prospective.md.
- **`research.py`.** Evidence import with validation, all-or-nothing imports and append-only
  storage. See docs/research_import.md.
- **App.** `app/intel_data.py` plus two new pages in `app/streamlit_app.py`:
  - *Upcoming fixtures*: source and freshness status, standings, postponements, forecast table
    and score distribution, reliability indicators; form over the last 5, 10 and 20 matches
    (all, home, away); opponent-adjusted attack and defence; model attack/defence and Elo
    ratings; rest days and congestion (league matches only, labelled); confirmed vs reported vs
    unverified team news with links and timestamps.
  - *Prospective ledger*: integrity check, counts by version, horizon and abstention; metrics
    and calibration per horizon with a small-sample warning; recorded forecasts.
  - Model evaluation now also lists v2 and v2.1 reports.
- **CLI.** `fetch-current`, `current-status`, `import-research`, `collect`, `record-outcomes`,
  `ledger`, `tune-v2`, and `evaluate --model-version {baseline_v1,baseline_v2,baseline_v2_1}`.
- **Scripts.** `compare_versions.py` gives paired new − v1 comparisons.
  `register_collect_task.ps1` sets up hourly Windows collection.

**Data flow (current fixtures)**
1. `fetch-current` saves snapshots.
2. `build_inputs` uses only snapshots observed before now, applying the freshness and
   completeness checks.
3. It merges with openfootball history.
4. Models are fitted at the forecast time.
5. `collect` appends forecasts or abstentions to `data/ledger/forecasts.jsonl`.
6. Later runs append outcomes.
7. `ledger` reports prospective metrics.

## Model results (summary; full tables in docs/model_versions.md)

Retrospective, T-24h, paired against frozen v1. Negative means v2.1 has lower loss.

- **Poisson and Dixon-Coles v2.1.**
  - Totals improve on v1: validation total-goals log loss −0.0082 [−0.0148, −0.0018].
  - Exact-score log loss: −0.0081, also significant on validation.
  - Same direction on 2025/26 and on 2026/27 to date, not significant there.
  - 1X2 unchanged.
  - Still **no reliable improvement over the naive league rate for over 2.5 or BTTS**: every
    interval includes zero, and calibration slopes are still about 0.55.
- **Elo v2.1 is inconclusive.** Better on validation 1X2 (−0.0077), worse on 2025/26
  (+0.0108). v1 Elo stays the reference, and both are collected prospectively.
- **No model can be ranked above another on 1X2** with confidence, as in M2.
- **2025/26 is not an untouched test set for v2 or v2.1.** Only ledger forecasts will be
  genuinely out of sample.

## Research findings (docs/research/)

- **A: Champions League and cross-league.**
  - openfootball/champions-league (CC0) has UCL 2011/12-2025/26 in Football.TXT (verified
    samples), a feasible free path.
  - It needs a new parser, a team alias table, stage, leg and tie fields, 90-minute versus
    advancement modelling, and league offsets learned from UEFA matches with shrinkage.
  - ClubElo's terms are unknown, so it is not used yet. FBref lost Opta data in January 2026.
- **B: corners and players.** No free, licensed, automatable source covers EPL corners, shots
  and lineups historically.
  - StatsBomb open data is verified but thin for the EPL (2 seasons).
  - The API-Football free plan is 100 requests a day; history coverage is unverified.
  - Sportmonks starts at EUR 29 a month; history is Enterprise only.
  - Recommended first step: let the owner load football-data.co.uk CSVs they downloaded
    themselves (corners and shots) for private research. No code download.
- **C: open source and research.**
  - penaltyblog (MIT, 1.13.2) is useful as a test oracle.
  - The literature has no verified case of a goals-only model beating base rates on totals or
    BTTS under proper scoring, so our null result is expected.
  - Dixon-Coles cannot move P(over 2.5).
  - Shot-based ratings (Wheatcroft 2020) are the best-evidenced route for totals.

## Independent review (separate agent) and resolutions

| Finding | Severity | Resolution |
| --- | --- | --- |
| Elo v2 gave established clubs the promoted prior before their first match of a season | Major | Fixed as `active_league_v21`. v2 superseded by **v2.1**, re-tuned on dev and re-evaluated. Regression test added |
| Rescheduled fixtures scored against stale forecasts and blocked from new ones | Major | Kickoff added to the ledger key. Old-kickoff forecasts are void, not scored. Test added |
| The pre-kickoff guard trusted the caller's timestamp, so back-dating was possible | Major | Every record gets a real `recorded_at_utc`. Forecast time must be within 10 minutes of the clock and before kickoff. Test added |
| No lock; a torn line crashed verification | Major | Lock file; one write plus fsync per record; `verify` reports bad lines. Tests added |
| A record's `kind` could be overridden | Minor | Reserved keys rejected. Test added |
| An old-season back-fill could be read as current data | Minor | Exact URL matching. Test added |
| openfootball outcome times were assumed rather than observed | Minor | The build's real ingest time is used |
| Fixed collection times missed T-3h for some kickoffs | Minor | Hourly Windows task |
| An abstention blocked later forecasts | Minor | Abstentions no longer block a later real forecast |
| Unknown clubs only produced warnings | Minor | Historical fixtures missing from the provider are now an error, so the forecast abstains |
| Tuning path; `.env` parsing (`export`, comments); `IncompleteRead` | Minor | Fixed, with tests |
| v2's 2025/26 numbers not from an untouched set | Note | Stated in reports (`test_set_note`) and docs |

The reviewer found no temporal leakage in the walk-forward, the tuning, the prospective inputs or
the dashboard helpers. It confirmed that v1 matrices are bit-identical to `418d999` and that all
26 real football-data.org club names it tried map without aliases.

## Tests and CI

- **Local (this session):**
  - 206 pytest tests pass, including DuckDB, CLI and Streamlit AppTests on synthetic data.
  - ruff is clean and the schema doc is in sync.
  - Licences checked: no GPL or AGPL packages, and no new dependencies.
- **Real-data checks (local):**
  - Ingest content hash `ff72d212…` reproduced and `verify` OK.
  - v1 validation and 2025/26 metrics reproduced exactly.
  - `collect` on openfootball-only inputs abstained on 80 forecasts (stale source) and the
    ledger verified.
- **CI changes.** New steps: licence gate, repository-hygiene tests, v2.1 validation evaluation,
  the paired comparison, and a `collect`/`ledger` smoke test.
- **GitHub Actions run [48408085742](https://github.com/Sherap24/NotADegen/actions/runs/48408085742)
  on `5da574c`: success.** Both jobs passed: `test` (lint, schema doc, pytest, licence gate,
  hygiene) and `real-data` (ingest, verify, content hash, v1 and v2.1 validation evaluations,
  paired comparison, collect/ledger smoke test). This handoff commit only changes the docs.

## Setup and launch on Windows (PowerShell)

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
# new terminal:
git clone https://github.com/Sherap24/NotADegen.git
cd NotADegen
git checkout claude/project-thread-phdiqe
uv sync --locked
uv run notadegen ingest
uv run notadegen verify
uv run notadegen evaluate --split validation
uv run notadegen evaluate --split validation --model-version baseline_v2_1
# current fixtures (after registering a free key at https://www.football-data.org/client/register)
Copy-Item .env.example .env      # set FOOTBALL_DATA_ORG_API_KEY=<key> in .env; never commit it
uv run notadegen fetch-current   # exit 0 = checks passed; 2 = see printed problems
uv run streamlit run app/streamlit_app.py
# prospective forecasts
uv run notadegen collect
uv run notadegen ledger
powershell -ExecutionPolicy Bypass -File scripts\register_collect_task.ps1   # hourly, optional
```

**Back up `data/ledger/forecasts.jsonl`.** It is git-ignored and is the only record of genuine
prospective forecasts. After each collection week, note the head hash printed by
`uv run notadegen ledger`.

## Unfinished work and blockers

| Item | Status | Next step |
| --- | --- | --- |
| Live football-data.org integration | **Owner-verified 2026-12-09** (Windows, local key). Not reproducible from the cloud session | Live-data audit (score conflicts, reschedules) on the owner's machine |
| football-data.org terms (storage, attribution) | Not read; the pages are not in the public docs | Owner reads them at registration |
| Prospective evaluation | Ledger works; 0 resolved forecasts. Without the API key every forecast abstains because openfootball lags | Key, then hourly collection; meaningful metrics after roughly 100+ fixtures |
| Cup and European fixtures in rest/congestion | Not in the data; labelled in the UI | Track A path (openfootball UCL) |
| Corners, shots, players and injuries data | No free licensed automated source | Owner decision on a manual CSV loader (football-data.co.uk, private use) or a paid API trial |
| Champions League modelling | CL v1 historical backtest done (docs/champions_league.md): 90-minute models beat naive on 1X2; no model beats another; no advancement or live CL forecasts yet | Tie simulator; live CL via football-data.org after owner check; domestic-league strength |
| GitHub-hosted scheduled collection | Not done: it would need the key stored in GitHub and persistent ledger storage | Owner decision; the local Windows task is provided |
| Temporary branch `tmp-relock-m1m2` | Still present | Owner can delete it on GitHub |
| Code licence | Not chosen | Owner decision |

## Recommended next sprint

1. Verify the live adapter with the key and start hourly collection.
2. After about 4 weeks, review the first prospective results: v1 against v2.1, per horizon.
3. Add a shot/corner data path. Options: a manual football-data.co.uk CSV loader, or an
   API-Football free-plan check.
4. Add GAP-style shot ratings for totals (track C, Wheatcroft 2020).
5. Champions League ingestion (track A), behind its own model version.
