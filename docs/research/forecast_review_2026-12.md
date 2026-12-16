# Forecast review: past forecasts against actual results (2026-12-16)

Paper-only post-mortem. Nothing here places, sizes or ranks bets, and nothing here changes a
frozen model. Reproduce with `scripts/review_past_forecasts.py` (commands at the end).

## Short answer

- **Right:** every team model beats the league-average baseline on win/draw/loss (1X2) in every
  season checked, in the Premier League (PL) and the Champions League (CL), and in the first 10
  resolved live (prospective) forecasts.
- **Wrong, PL:** draws are under-forecast and never the most likely outcome; in 2025/26 the
  forecasts were over-confident and expected more goals than were scored; the v2.1 Elo change
  that helped on 2023–25 was worse on 2025/26.
- **Wrong, CL:** since the 2024/25 league-phase format, CL matches had more goals and fewer
  draws than forecast; the models were slightly *under*-confident.
- **No skill:** over 2.5 goals and both-teams-to-score are no better than the league rate in any
  period. This is unchanged from the v1.0 evaluation.
- **Not yet answerable:** whether the models have any edge over market prices. No closing odds
  were available (none imported on the owner's PC; football-data.co.uk forbids automated
  download), and 10 live matches are far too few. See "Market comparison" below.

## Evidence used, and how each part was checked

| Evidence | Fixtures | Results source | Status |
|---|---|---|---|
| PL validation 2023/24–2024/25 (frozen v1 and v2.1) | 760 | openfootball/england, pinned commit `c8896663`, CC0, content hash `ff72d212…` (reproduced exactly) | Out-of-sample for v1; v2.1 was designed after v1's test run |
| PL test 2025/26 | 380 | same | Already opened once for v1 (`config/test_runs.jsonl`); re-run here **for diagnosis only**, not logged as a test run, nothing tuned |
| PL hold-out 2026/27 to 2026-10-12 | 60 | same; openfootball master has no later results as of 2026-12-16 | Tiny sample |
| CL v1 validation 2022/23–2023/24 and test 2024/25–2025/26 | 248 / 376 | openfootball/champions-league pinned `abfaeddc`, content hash `0d675e47…` | Test already opened once; diagnosis only |
| **Live ledger** (owner's PC, `data/ledger/forecasts.jsonl`) | 200 PL forecasts on 15 fixtures; **10 resolved** (12–14 Dec 2026) | football-data.org outcomes recorded by the ledger | Hash chain verified OK (head `5c0b196a…`, 210 records). Genuinely prospective |

The re-run reproduces the documented numbers to four decimals (PL v1 test Dixon-Coles 1.0276 vs
naive 1.0837; CL v1 validation `elo_cl` 0.9128), which confirms the pipeline is reproducible.

**Live results cross-check.** Seven of the 10 ledger outcomes were confirmed against public match
reports: Coventry 0-6 Aston Villa ([sportschau](https://www.sportschau.de/live-und-ergebnisse/fussball/england-premier-league/ma12153574/coventry-city_aston-villa/blitztabelle),
[101 Great Goals](https://www.101greatgoals.com/match-reports/coventry-0-6-aston-villa-report-result-goals/));
Fulham 0-2 Brentford, Ipswich 0-3 Newcastle, Liverpool 0-0 Leeds, Man City 3-3 Chelsea
([RCTI+](https://www.rctiplus.com/news/detail/olahraga/5536471/hasil-lengkap-liga-inggris--liverpool-tertahan--man-city-gagal-dekati-arsenal),
[Qatar Tribune / PA](https://www.qatar-tribune.com/article/269376/sports/man-city-chelsea-share-six-goals-in-madcap-contest));
Arsenal 4-1 Bournemouth and Hull 2-0 Tottenham ([beIN Sports TR](https://beinsports.com.tr/mac-ozetleri-goller/ingiltere-premier-ligi/ozet/2026-2027/15/arsenal-4-1-bournemouth-mac-ozeti),
[beIN Sports TR](https://beinsports.com.tr/lig/ingiltere-premier-ligi/ozet/2026-2027/15/hull-city-2-0-tottenham-mac-ozeti)).
Brighton 2-1 Everton, Sunderland 2-2 Nottingham Forest and Crystal Palace 2-1 Manchester United
rest on football-data.org alone (not independently confirmed here).

## 1. Live (prospective) ledger: the first 10 resolved matches

Ten fixtures, one match week, so **no conclusion is possible**: bootstrap intervals are
suppressed below 8 calendar weeks. Numbers are shown only to confirm the scoring path works.

| Model (T-24h) | 1X2 log loss | Brier | Favourite won |
|---|---|---|---|
| naive | 1.094 | 0.663 | 4/10 |
| Poisson v1 | 0.931 | 0.550 | 6/10 |
| **Dixon-Coles v1** | **0.922** | 0.547 | 6/10 |
| Elo v1 | 0.991 | 0.593 | 6/10 |
| Dixon-Coles v2.1 | 0.923 | 0.546 | 6/10 |
| Elo v2.1 | 0.999 | 0.599 | 6/10 |

T-72h numbers are within 0.003 of T-24h. Per match (Dixon-Coles v1, T-24h):

| Match | Score | Home / Draw / Away | Verdict |
|---|---|---|---|
| Liverpool v Leeds | 0-0 | 0.53 / 0.25 / 0.22 | Draw missed |
| Ipswich v Newcastle | 0-3 | 0.23 / 0.23 / 0.54 | Right |
| Fulham v Brentford | 0-2 | 0.33 / 0.28 / 0.39 | Right (narrowly) |
| Man City v Chelsea | 3-3 | 0.61 / 0.21 / 0.18 | Draw missed |
| Brighton v Everton | 2-1 | 0.52 / 0.27 / 0.21 | Right |
| Sunderland v Nottm Forest | 2-2 | 0.34 / 0.32 / 0.34 | Toss-up; draw was 2nd |
| Arsenal v Bournemouth | 4-1 | 0.62 / 0.24 / 0.14 | Right |
| Coventry v Aston Villa | 0-6 | 0.26 / 0.24 / 0.49 | Right |
| Crystal Palace v Man United | 2-1 | 0.35 / 0.26 / 0.39 | Wrong side |
| Hull v Tottenham | 2-0 | 0.48 / 0.29 / 0.23 | Right |

Over 2.5 goals happened in 7/10 against about 53% forecast; with 10 matches that is noise.

**Collection gaps found in the ledger** (operational, not modelling):
- **No T-3h forecasts exist.** Forecasts were recorded in only 7 distinct hours between
  9 and 16 December; the scheduled task did not run in any T-3h window. The log shows no runs from about
  2026-12-14 05:40 UTC to 2026-12-15 04:10 UTC and from 2026-12-15 04:20 UTC to 2026-12-16
  16:36 UTC (the PC was presumably off or asleep).
- One run on 15 December abstained because the Hull v Tottenham result was more than 6 hours late
  in football-data.org; that is the designed behaviour.
- No CL fixtures were inside a forecast window (the next CL matches are in January).

## 2. Premier League backtests (frozen v1 and v2.1)

Cells: mean; difference vs naive with 95% week-block bootstrap interval.

| Split | Model | 1X2 log loss | vs naive | Brier | Favourite won |
|---|---|---|---|---|---|
| 2023–25 (760) | naive | 1.069 | | 0.647 | 43% |
| | Dixon-Coles v1 | 0.956 | −0.113 [−0.140, −0.086] | 0.567 | 56% |
| | Elo v1 | 0.962 | −0.107 [−0.135, −0.080] | 0.571 | 54% |
| | Elo v2.1 | 0.954 | −0.115 [−0.144, −0.085] | 0.566 | 54% |
| 2025/26 (380) | naive | 1.084 | | 0.656 | 43% |
| | Dixon-Coles v1 | 1.028 | −0.056 [−0.091, −0.018] | 0.617 | 47% |
| | Elo v1 | 1.027 | −0.057 [−0.086, −0.025] | 0.617 | 48% |
| | Elo v2.1 | 1.038 | −0.046 [−0.077, −0.011] | 0.625 | 48% |
| 2026/27 to 12 Oct (60) | naive | 1.106 | | 0.671 | 38% |
| | Dixon-Coles v1 | 1.041 | −0.065 [−0.160, +0.052] | 0.620 | 48% |
| | Elo v1 | 1.040 | −0.066 [−0.104, −0.026] | 0.624 | 47% |

### Where the PL forecasts went wrong

1. **Draws.** No model ever makes a draw the most likely outcome (0% of fixtures, every split).
   Forecast draw share is about 22–24%; observed was 23% in 2023–25, **27% in 2025/26** and
   **32% in the 2026/27 hold-out**, plus 3 of 10 live matches. All eight of the largest 2025/26
   misses (Dixon-Coles v1) are a strong home favourite (0.63–0.76) that drew or lost, e.g. Liverpool 1-1 Burnley
   (0.76 home) and Liverpool 0-0 Leeds (0.71).
2. **Over-confidence in 2025/26.** Pooled calibration slope 0.78–0.92 (1 is ideal; below 1 means
   too confident). Fixtures where the favourite was given 45–55% were won by the favourite only
   37–47% of the time. In 2023–25 the slope was 1.04–1.09 (slightly under-confident), so this is
   a season shift, not a fixed bias.
3. **Goal level in 2025/26.** 2.75 goals per match were scored; v1 Dixon-Coles expected 2.87
   and the naive 3-year rate 3.01. Away goals were over-forecast most (1.22 scored vs 1.32).
4. **v2.1 Elo regressed after it was designed.** On 1X2, v2.1 Elo − v1 Elo is −0.008
   [−0.013, −0.003] on 2023–25 (where it was checked) but **+0.011 [+0.000, +0.021] on 2025/26**
   and +0.008 [−0.004, +0.027] on the 2026/27 hold-out. Its draw calibration slope in 2025/26 was
   0.26. v2.1 Poisson and Dixon-Coles are indistinguishable from v1.
5. **Totals and BTTS have no skill.** Over 2.5 calibration slopes are 0.1–0.6 (forecasts vary far
   more than outcomes justify), and no interval vs naive excludes zero in 2025/26 or 2026/27.

### What did not explain the errors

- Early season (first six weeks) was **not** worse than later in the season.
- Promoted clubs were **not** harder: in 2023–25 fixtures with a promoted club were the easiest
  (0.82 vs 1.01 log loss; all six promoted clubs were relegated). In 2025/26 they were average.
- Elo vs Dixon-Coles: indistinguishable in every split (2025/26: −0.001 [−0.014, +0.013]). An
  equal-weight pool of the two scored 1.026 on 2025/26 vs 1.028 for Dixon-Coles, in line with the
  earlier finding that pooling gives no reliable gain.

## 3. Champions League backtests (frozen CL v1)

| Split | Model | 1X2 log loss | vs naive | Favourite won |
|---|---|---|---|---|
| 2022–24 (248) | naive | 1.050 | | 48% |
| | elo_cl | 0.913 | −0.138 [−0.183, −0.092] | 59% |
| 2024–26 (376) | naive | 1.009 | | 51% |
| | Poisson | 0.930 | −0.079 [−0.113, −0.041] | 59% |
| | elo_cl | 0.937 | −0.072 [−0.109, −0.031] | 58% |

Where it went wrong: the 2024/25 league-phase format produced **more goals (3.36 per match vs
3.07 forecast), fewer draws (15.7% vs 21%) and more over 2.5 (65% vs 58%)** than the models,
trained mostly on the old group stage, expected. Calibration slopes are 1.05–1.07 (slightly
under-confident), the opposite of the PL problem.

## 4. Market comparison (paper-only) — not yet possible

The original question was whether the models have an edge over market prices. This review could
not answer it, and no edge is claimed:

- No closing odds are on the owner's PC (`data/research_stats/` does not exist), and
  football-data.co.uk's terms exclude automated download, so the odds must be downloaded by
  hand and imported with `import-match-stats` (docs/match_stats.md).
- The script already supports it: `--match-stats` de-vigs Pinnacle closing odds (falling back to
  the market average), compares log loss and Brier with the model on the same fixtures, and
  audits disagreements of 5+ points, including the hypothetical flat-stake return at closing
  odds, labelled as hindsight evaluation only.
- Expectation to test, not a result: closing prices incorporate team news and lineups that these
  goals-only models never see, so they are expected to be harder to beat than the naive baseline.
  Any apparent edge on a few hundred matches needs an interval that excludes zero, and then
  confirmation on later, untouched data, before it means anything.
- Kalshi soccer markets would need their own price history and a review of Kalshi's data terms;
  not started (ask first per project rules).

## 5. Recommended improvements (in priority order)

Each modelling change must be specified and frozen **before** it is scored, then judged on the
rest of 2026/27 and on the ledger. 2025/26 is already opened and may not be used for selection.

1. **Get the market benchmark (owner action, free).** Download the PL `E0.csv` files for 2023/24
   to 2026/27 from football-data.co.uk by hand, run `import-match-stats`, then rerun this review
   with `--match-stats`. This is the only way to answer the edge question.
2. **Make the ledger complete.** T-3h is missing entirely and whole days were skipped. Either
   keep the PC awake on match days (Windows power settings; the task already wakes hourly) or
   move collection to a free hosted runner (needs an owner decision on storing the
   football-data.org key as a secret). Prospective evidence needs about 100+ resolved fixtures
   per competition; at the current rate that is roughly 10 match weeks.
3. **Fix draw under-forecasting (candidate v3, PL).** Options in order of simplicity: a
   draw-inflation term (zero-inflated diagonal / bivariate Poisson diagonal), or a single
   multinomial recalibration layer fitted on development seasons only. Success criterion set in
   advance: lower 1X2 log loss than v1 Dixon-Coles on 2026/27 from the freeze date onward, with
   the draw calibration slope closer to 1.
4. **Recency of the goal level.** The 2025/26 miss was a league-wide drop in scoring. v2.1 added a
   separate league half-life for totals but not for 1X2; test a shorter league-level half-life in
   the 1X2 path, chosen on development data.
5. **Retire v2.1 Elo from the dashboard default.** Keep collecting it in the ledger (records are
   never dropped), but show v1 Elo or Dixon-Coles as the headline, since v2.1 Elo lost to v1 on
   both later periods.
6. **CL format shift.** Down-weight pre-2024 group-stage seasons for the CL goal level, or add a
   format indicator, again chosen on 2024/25 data only and judged on 2026/27 league phase.
7. **Keep totals/BTTS labelled "no demonstrated skill".** Show the league rate beside the model
   figure until a shots-based model (blocked on the same football-data.co.uk files) shows a gain.

## Reproduce

```bash
uv sync --locked
uv run notadegen ingest && uv run notadegen cl-ingest          # pinned CC0 sources
uv run python scripts/review_past_forecasts.py --data-dir data --out build/review --cl \
    --ledger data/ledger/forecasts.jsonl \
    [--match-stats data/research_stats/match_stats.csv]
```

Output: `build/review/review.json` (all metrics, calibration tables, favourite bands, team
breakdowns, biggest misses) and per-match prediction CSVs (git-ignored). The script never calls
`notadegen evaluate`, never writes to `config/test_runs.jsonl`, and refuses an edited frozen
config. Runtime about 2–3 minutes for PL and 1 minute for CL on 4 cores.
