# Handoff: M1 data pipeline + M2 baselines + MVP dashboard

Date: 2026-12-09. Branch: **`m1-m2-mvp`** (from `m0-foundations` at `f589413`). Code verified
by CI at commit **`f3a55df`** (see "Tests and CI"); this handoff is the commit on top of it.
Status: **M1 and M2 complete; minimal Streamlit dashboard working.** Not merged to `main`.

## Completed

1. **M0 follow-ups.**
   - CI was green on M0 (run 48259165653).
   - The "30+ seasons, closing odds included" claim in the shared plan doc is corrected: odds from
     2000/01 per football-data.co.uk's notes, closing odds only from 2019/20 (Pinnacle 1X2 from
     2012/13), unverified against files.
   - penaltyblog 1.13.2 is MIT (its `LICENCE` file). It is not a dependency.
   - Kickoff time zone resolved: UK local, with evidence in docs/data_sources.md.
2. **Availability policies** (`availability.py`, docs/availability.md).
   - Prospective mode needs a real retrieval before the forecast time. Retrospective backtests use
     derived event availability (kickoff + 2h30 + 30 min; unknown kickoff = end of local day).
   - Observation times are never back-dated.
   - Regression tests cover legitimate historical use and rejection of genuine future data.
3. **M1 pipeline** (`notadegen ingest | verify | coverage`).
   - Pinned CC0 openfootball sources fetched over HTTPS or imported from local clones.
   - Immutable sha256 snapshots and parsers for both text layouts and the JSON export.
   - Reconciled canonical tables with documented precedence rules, stable team and fixture IDs,
     duplicate and league-integrity checks, a `data_issue` table, coverage and freshness report,
     and DuckDB store.
   - Deterministic table hashes; `verify` rebuilds from raw and compares.
   - Manual, local-only football-data.co.uk reconciliation (`reconcile-football-data`).
4. **M2 models and evaluation** (`notadegen tune | freeze | evaluate | report`).
   - Models: naive, independent Poisson, Dixon-Coles and Elo, each producing one coherent score
     matrix (1X2, totals, team goals, BTTS, exact score).
   - Walk-forward at T-24h with leakage assertions, on identical fixture sets.
   - Metrics: log loss, Brier, RPS and calibration, with week-block bootstrap intervals and
     paired comparisons.
   - Test-split guard and log.
5. **Dashboard** (`app/`): coverage and freshness, fixture forecasts, team history, evaluation and
   limitations, described in detail below.
6. **Independent review** by a separate agent: no leakage found. Its findings and resolutions are
   in docs/evaluation.md.

## Setup and launch on Windows (PowerShell)

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
# new terminal, then:
git clone https://github.com/Sherap24/NotADegen.git
cd NotADegen
git checkout m1-m2-mvp
uv sync --locked
uv run notadegen ingest          # ~44 CC0 files from raw.githubusercontent.com, pinned commits
uv run notadegen verify          # must print "OK: rebuild is identical"
uv run notadegen evaluate --split validation      # ~1 min
uv run notadegen evaluate --split dev             # ~5-10 min (optional)
uv run notadegen evaluate --split holdout_2026    # optional
uv run streamlit run app/streamlit_app.py         # http://localhost:8501
```

- `notadegen ingest --latest` uses the newest openfootball commits, which gives fresher 2026/27
  results and a different content hash.
- Re-running `evaluate --split test --confirm-frozen 0d925f8ec499f73f` is allowed with the same
  frozen config, but it appends a line to the tracked `config/test_runs.jsonl`.

## Data sources and coverage

| Source | Seasons | Use | Licence |
| --- | --- | --- | --- |
| openfootball/england `1-premierleague.txt` @ `c889666` | 2000/01-2026/27 | Primary | CC0 |
| openfootball/football.json `en.1.json` @ `e0819dc` | 2010/11-2026/27 | Reconciliation | CC0 |
| football-data.co.uk | none | Manual local reconciliation only; never downloaded by code | Private use; no automated/AI collection |

**Seasons and fixtures.** 27 seasons with 380 fixtures each and 46 clubs. 2000/01-2025/26 are
complete: every match has a score and a kickoff time, with no duplicates and no
error-severity issues.

**Coverage gaps.** Half-time scores are missing for 3-11% of matches per season.

**Reconciliation.** Full-time scores agree on 6,130 of 6,130 shared matches. There are two
conflict classes, each resolved by rule and logged:
- 66 JSON dates in 2019/20 are a year off.
- 23 kickoff times in the 2025/26 text file are in UTC.

**Freshness.** 2026/27 results run to 2026-10-12, with 80 past fixtures not yet in the source.
The dashboard flags this and abstains by default on scheduled fixtures.

**Reproducibility.** The content hash is `ff72d2121ac77651dce80e30bc2a21d69952b4bef65a4bcfe05af22f1fd8d21e`.
It is identical between this session (git clones) and CI (HTTPS fetch), and CI asserts it.

## Model evaluation results

Full tables are in [docs/evaluation.md](evaluation.md). The frozen config `0d925f8ec499f73f` was
chosen on development only. Results are retrospective backtests at T-24h. 1X2 log loss (lower is
better):

| Split | Fixtures | Naive | Poisson | Dixon-Coles | Elo |
| --- | --- | --- | --- | --- | --- |
| Development 2001/02-2022/23 (tuned on) | 8,360 | 1.0633 | 0.9764 | 0.9764 | 0.9762 |
| Validation 2023/24-2024/25 | 760 | 1.0687 | 0.9561 | 0.9558 | 0.9617 |
| **Test 2025/26 (evaluated once, after freezing)** | 380 | 1.0837 | 1.0290 | 1.0276 | 1.0269 |
| Hold-out 2026/27 to 12 Oct | 60 | 1.1062 | 1.0459 | 1.0414 | 1.0399 |

What the numbers support:
- **1X2 and exact score.** All three team models beat naive in development, validation and test,
  with paired intervals that exclude zero.
- **Goal markets.** For total goals, over 2.5 and BTTS, none of them beats the league rate in
  validation or test.
- **Model ranking.** Poisson, Dixon-Coles and Elo cannot be told apart.
- **Calibration.** Poisson and Dixon-Coles are over-confident on totals (development slope ~0.5).
- **Reproducibility.** CI's validation run reproduces these numbers.
- **Test-set handling.** The validation results were not inspected before the test split was
  opened. Disclosed in docs/evaluation.md.

## Tests and CI

- **Local** (this session has no duckdb, streamlit or ruff): 73 passed, 3 AppTests skipped; the
  three DuckDB test modules ran in CI only.
- **GitHub Actions `ci` on `f3a55df`:**
  - Lint passes, the schema doc is in sync, and pytest runs 131 tests including DuckDB, CLI and
    Streamlit AppTest.
  - The `real-data` job ingests the pinned sources, verifies the rebuild, asserts the content
    hash and runs the validation evaluation.
  - Run [48387885760](https://github.com/Sherap24/NotADegen/actions/runs/48387885760): success.
    Content hash `ff72d212…` reproduced; validation 1X2 log loss identical to the local run.

## Known limitations and unresolved blockers

| Item | Status | Unblock / next step |
| --- | --- | --- |
| No odds benchmark | football-data.co.uk odds can't be collected automatically under its terms | Owner downloads CSVs personally → `reconcile-football-data`; a licensed odds source for M4 |
| openfootball lags current results by ~2 months | Dashboard abstains on stale inputs | Licensed current-results source (football-data.org API key: owner registration) for M3 |
| This session's network | Data hosts and PyPI blocked; GitHub git allowed | Use the `notadegen` environment or run locally |
| Temporary branch `tmp-relock-m1m2` | Used to regenerate `uv.lock` in CI; the proxy blocked deleting it | Owner can delete it on GitHub (contains only a lock workflow) |
| Dependency licences of M1 additions | From known project licences; PyPI unreachable | `uv run pip-licenses` before redistribution |
| Elo between-season regression toward an all-time mean | Documented bias | Fix next sprint, evaluate on 2026/27 onward |
| Dixon-Coles optimiser success not checked; tau clipping above rate 4 | Not reached in data | Add convergence flag and safe rho bounds |
| Code licence | Not chosen | Owner decision |
| Data revisions | Retrospective tests use today's values | Prospective snapshot collection (M3) |

## Recommended next sprint (M3: prospective forecasting)

1. Licensed current fixtures and results: football-data.org free tier (needs the owner's API
   key), with scheduled snapshot collection under `prospective_v1`.
2. Frozen, hashed pre-kickoff forecasts written to the `forecast` table, with dashboard history
   and 2026/27 prospective scoring.
3. Model work on the evidence:
   - Fix Elo's regression target.
   - Add a totals-specific calibration or dispersion model, since team models don't beat the
     league rate on goals.
   - Add penaltyblog (MIT) as an independent cross-check of Poisson and Dixon-Coles.
4. Owner decisions: code licence; whether to download football-data.co.uk CSVs personally for
   reconciliation and odds benchmarks.
