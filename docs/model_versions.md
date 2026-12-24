# Model versions

| Version | Config | Hash | Status |
| --- | --- | --- | --- |
| **Baseline v1** | `config/models.json` | `0d925f8ec499f73f` | Frozen 2026-12-09 (M2). Unchanged: its forecasts are bit-identical before and after Sprint 2 (checked on the real validation split, 3,040 forecast rows, and by golden-value tests against commit 418d999). Collected prospectively |
| Baseline v2 | `config/models_v2.json` | `631b77b78f8626bd` | Frozen and evaluated, then **superseded**: the independent review found an Elo opening-weekend defect. Kept so its reports stay reproducible. Not collected |
| **Baseline v2.1** | `config/models_v2_1.json` | `628cf4e238dd97f4` | v2 with the Elo defect fixed. Poisson and Dixon-Coles entries are identical to v2. Collected prospectively |

Every evaluation report records `config_hash`, `code_fingerprint` and `data_content_hash`. Every
test-split run is appended to `config/test_runs.jsonl`.

## Defects fixed (v2 / v2.1)

| Defect (from the M1/M2 handoff or review) | Fix | Regression test |
| --- | --- | --- |
| **Elo between-season regression toward an all-time mean.** Every club ever seen, including clubs relegated years earlier, was regressed toward the mean of all ratings ever seen. The promoted-team rating came from that same pool, and a club returning after years away resumed a stale rating close to the all-time mean | `season_model="active_league"`: only last season's clubs are regressed, toward their own mean. Any club that did not play last season starts at the mean of the three lowest regressed ratings | `test_elo_v2_regresses_toward_active_league_mean`, `test_elo_v2_returning_team_starts_as_promoted_not_stale` |
| **v2's own defect (found in review).** Before a club's first match of a new season, a current-season forecast gave last season's clubs the promoted-team prior. This affected about 43 of 9,560 dev-to-holdout fixtures, all on opening weekends | `season_model="active_league_v21"` (v2.1) | `test_elo_v21_keeps_ratings_of_clubs_yet_to_play_this_season` |
| **Dixon-Coles optimiser success was never checked** | Projected-gradient stationarity check, recorded in `fit_info` for every fit. With `safeguards=True`, a non-converged fit raises `ConvergenceError` and the walk-forward records an abstention | `test_convergence_is_recorded_and_enforced`, `test_walk_forward_abstains_on_non_convergence` |
| **Unsafe rho.** With rho < -1/lambda, tau(0,1) or tau(1,0) went negative, and the renormalisation silently set that cell to 0 | `safe_rho` clips rho per fixture to the range where all four tau factors stay positive, and the clip is flagged | `test_safe_rho_keeps_every_tau_positive`, `test_v1_silently_zeroed_a_negative_cell_v2_does_not` |
| **Invalid probability distributions** were only renormalised | `validate_matrix` checks shape, finiteness, non-negativity and sum to 1. `check_rates` rejects non-finite or non-positive rates. Callers abstain on `InvalidDistributionError` | `test_validate_matrix_rejects`, `test_non_finite_rates_rejected` |
| **Score-matrix tail truncation at 15 goals** | Investigated: the largest rate in the development walk-forward was 5.36, which drops P(X>15) = 1.5e-4, and renormalising distorts any market by at most that much. Rho never needed clipping on real data (min rho -0.159 > -1/5.36). v2 rejects rates whose tail would exceed 1e-3 (rate about 7.1, never seen) instead of hiding them | `test_tail_truncation_guard` |

All safeguards are off by default, which keeps v1 unchanged, and are on in v2 and v2.1.

## Goal-forecast improvement: totals shrinkage

**Diagnosis.** This draws on the track C research (docs/research/track_c_open_source_research.md).
- Team effects on the *sum* of the two goal rates are small and estimated from few noisy
  matches, so their spread is inflated. The development calibration slope of about 0.5 on
  over 2.5 is the signature of that.
- Dixon-Coles cannot change P(over 2.5) at all: its four adjusted cells all have 2 goals or
  fewer, and their adjustments sum to zero.
- Total goals are close to Poisson-dispersed given the model rates. The mean of
  (T - E[T])² / E[T] on the development split is 1.054 for Poisson, 1.053 for Dixon-Coles and
  1.031 for Elo. That is too little over-dispersion to justify a negative-binomial margin before
  fixing the totals spread.

**Method** (`models/totals.py`).
1. Split each fixture's rates into a log scoring level t = (log λh + log λa)/2 and a log ratio
   d = log λh − log λa.
2. Replace t with m + k(t − m), where m is the league's recency-weighted log scoring level. Its
   half-life is separate from team decay, so it follows league scoring trends.
3. k = 1 is the base model exactly. k = 0 gives every fixture the league scoring level and keeps
   the team-specific split d.
4. The adjusted rates go through the base model's own matrix (Dixon-Coles tau included), so all
   markets stay coherent.

**Selection.** Done on the development split 2001/02-2022/23 only:
- one walk-forward per base model, then a grid of k ∈ {0, 0.1, …, 1} × half-life
  ∈ {180, 365, 730} days, scored without refitting;
- the criterion is the lowest exact-score log loss, which is the joint likelihood of the
  observed score;
- validation, test and hold-out seasons were not used for tuning;
- `notadegen tune-v2` reproduces this.

| Model | Chosen k, half-life | Dev exact-score LL base → chosen | Dev total LL | Dev O2.5 calibration slope |
| --- | --- | --- | --- | --- |
| Poisson | 0.5, 730 d | 2.8938 → 2.8866 | 1.8649 → 1.8576 | 0.51 → 0.81 |
| Dixon-Coles | 0.5, 730 d | 2.8938 → 2.8867 | 1.8648 → 1.8576 | 0.52 → 0.81 |
| Elo (v2.1) | 0.8, 180 d | 2.8912 → 2.8910 | 1.8606 → 1.8605 | 0.81 → 0.82 |

The selected k ≈ 0.5 for Poisson and Dixon-Coles matches the diagnosis. Elo's totals were
already well calibrated, so it barely changes.

Not added: machine learning, bivariate or negative-binomial margins, and post-hoc calibration
maps. The dispersion check and the size of the remaining gains do not justify them yet. Track C
lists them as later options. The best-evidenced route for totals is shot-based ratings, which
need a data source; see track B.

## Results: v2.1 against frozen v1

Retrospective backtests at T-24h on identical fixtures. Each cell is the per-match difference
v2.1 − v1 with a 95% week-block bootstrap interval; negative means v2.1 has lower loss. Produced
by `scripts/compare_versions.py <split> baseline_v2_1`.

**Status of the comparison splits.** None of these is an untouched test of v2.1:
- 2025/26 was opened for v1 before v2 was designed.
- Validation was used to judge v1.

The only genuinely out-of-sample evidence will come from the prospective ledger.

| Split (n) | Model | 1X2 LL | Total-goals LL | O2.5 LL | BTTS LL | Exact-score LL |
| --- | --- | --- | --- | --- | --- | --- |
| Validation 2023-25 (760) | Poisson | +0.0012 [−0.0006, +0.0032] | **−0.0082 [−0.0148, −0.0018]** | −0.0040 [−0.0100, +0.0021] | −0.0037 [−0.0078, +0.0008] | **−0.0081 [−0.0148, −0.0015]** |
| | Dixon-Coles | +0.0012 [−0.0005, +0.0033] | **−0.0082 [−0.0149, −0.0018]** | −0.0040 [−0.0100, +0.0021] | −0.0037 [−0.0078, +0.0008] | **−0.0081 [−0.0146, −0.0017]** |
| | Elo | **−0.0077 [−0.0125, −0.0031]** | −0.0031 [−0.0063, +0.0007] | −0.0024 [−0.0051, +0.0004] | **−0.0017 [−0.0029, −0.0003]** | **−0.0122 [−0.0193, −0.0063]** |
| 2025/26, already seen (380) | Poisson | −0.0005 [−0.0032, +0.0026] | −0.0058 [−0.0166, +0.0047] | −0.0056 [−0.0136, +0.0031] | −0.0021 [−0.0080, +0.0040] | −0.0059 [−0.0165, +0.0045] |
| | Dixon-Coles | −0.0008 [−0.0036, +0.0022] | −0.0057 [−0.0166, +0.0048] | −0.0056 [−0.0135, +0.0031] | −0.0017 [−0.0076, +0.0043] | −0.0058 [−0.0164, +0.0046] |
| | Elo | **+0.0108 [+0.0002, +0.0214]** | +0.0017 [−0.0023, +0.0062] | +0.0011 [−0.0018, +0.0044] | +0.0003 [−0.0014, +0.0019] | +0.0099 [−0.0011, +0.0204] |
| 2026/27 to 12 Oct (60) | Poisson | +0.0029 [−0.0035, +0.0080] | −0.0111 [−0.0420, +0.0126] | −0.0084 [−0.0337, +0.0094] | −0.0078 [−0.0231, +0.0059] | −0.0123 [−0.0426, +0.0118] |
| | Dixon-Coles | +0.0019 [−0.0044, +0.0072] | −0.0106 [−0.0415, +0.0132] | −0.0079 [−0.0324, +0.0094] | −0.0063 [−0.0215, +0.0072] | −0.0116 [−0.0416, +0.0121] |
| | Elo | +0.0082 [−0.0040, +0.0270] | +0.0017 [−0.0048, +0.0076] | +0.0011 [−0.0038, +0.0069] | −0.0024 [−0.0059, +0.0004] | +0.0068 [−0.0243, +0.0426] |

Bold: the interval excludes zero.

**Against the naive league rates.** Validation, v2.1 minus naive:
- Total-goals LL: Poisson −0.0091 [−0.0190, −0.0002], Dixon-Coles −0.0087 [−0.0190, +0.0002].
- O2.5 LL: both −0.0072 [−0.0155, +0.0004].
- BTTS LL: Poisson −0.0052 [−0.0111, +0.0008].

In v1 the same figures were −0.0009, −0.0031 and −0.0015, with intervals centred near zero.
Validation O2.5 calibration slopes rose from 0.48 to 0.57: still over-confident.

**What this supports.**
1. **Poisson / Dixon-Coles v2.1.** Totals and exact-score forecasts improve on v1 in every
   split. The gain is significant on validation and the same direction on the other two, where
   intervals include zero. 1X2 is unchanged within ±0.003.
   v2.1 Poisson and Dixon-Coles are the recommended goal-market models. **They still do not
   reliably beat the naive league rate on over 2.5 or BTTS**: every such interval includes
   zero, and the totals interval only barely excludes it for Poisson on validation.
2. **Elo v2.1 is inconclusive.** The between-season fix improves validation 1X2 (−0.0077,
   significant) but worsens 2025/26 (+0.0108, interval just above zero) and the 60 hold-out
   matches (not significant). The old all-time-mean behaviour was a design flaw, but correcting
   it did not reliably improve forecasts. Frozen v1 Elo stays the reference Elo, and both
   are collected prospectively.
3. **No model is better than another on 1X2** with confidence, as in M2.

**Simpler models retained.** v1 is unchanged and stays collected. Nothing more complex was added,
because the evidence for further complexity is not there.

## Trial models (shadow only)

| Set | Config | Hash | Model | Status |
| --- | --- | --- | --- | --- |
| v3 draw | `config/models_v3_draw_candidate.json` | `2f01c0c0d1235432` | Dixon-Coles v1 + adaptive draw adjustment | collected, not promoted ([note](research/draw_calibration.md)) |
| v4 average | `config/models_v4_average_candidate.json` | `5339fdd8ae2b76a8` | mean of Dixon-Coles v1, Elo v1 and a score-driven rating | collected, not promoted ([note](research/score_driven_average.md)) |

## Champions League model sets (v1.0)

| Set | Config | Hash | Models | Status |
| --- | --- | --- | --- | --- |
| CL v1 | `config/models_cl_v1.json` | `fbdb0585cfb75265` | naive, Poisson, Dixon-Coles, elo_cl, elo_cl_noassoc | frozen; test split run once |
| CL v2 | `config/models_cl_v2.json` | `c83b00e6cf3e94bb` | CL v1 + elo_global (CL plus 7 domestic leagues) | frozen; validated once, test split run once |

Details and results: docs/champions_league.md and docs/research/cl_domestic_strength.md. The
`selection` note inside `models_cl_v2.json` was written before the test run and cannot be edited
without changing the frozen hash; the test run is recorded in `config/test_runs_cl.jsonl` and in
those documents.

Live-only rules, which do not change any backtest (CL v1 and v2 validation reproduced exactly
after they were added):
- Models without a neutral-venue term (naive, Poisson, Dixon-Coles) abstain on neutral-venue
  fixtures (the final).
- `elo_global` abstains when the domestic file is missing or its newest result is more than 30
  days before the forecast time.
