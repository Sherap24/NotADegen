# Methods review and experiments (Sprint 3)

This follows track C (`track_c_open_source_research.md`). All experiments use development data
only. Frozen versions (PL v1, v2.1, CL v1) are unchanged. Nothing here is a new model version.

## Status of the track C recommendations

| Rec. | Idea | Status | Evidence |
|---|---|---|---|
| R1 | Shrink the totals component of goal rates | **Done** in v2/v2.1 | validation totals −0.0082 [−0.0148, −0.0018] vs v1 (`model_versions.md`) |
| R2 | Separate league scoring level with its own half-life | **Done** in v2/v2.1 (`league_half_life_days`) | chosen on dev |
| R3 | Beta calibration of over 2.5 / BTTS | Not done | would break coherence with the score matrix; R1 covers most of the same miscalibration |
| R4 | Negative-binomial / CMP margins | **Not justified** | dev dispersion ratio about 1.03 (Elo), too little over-dispersion |
| R5 | Pool models | **Tested below: no reliable gain** | |

## Experiment E1: linear pool of v2.1 Elo and Dixon-Coles (PL)

Script: `scripts/experiment_ensemble.py`. It rebuilds the exact v2.1 dev forecasts from the saved
walk-forward base rates. The pool weight was chosen on dev 2001/02–2014/15 (5,320 matches) and
scored on dev 2015/16–2022/23 (3,040 matches). Intervals use a week-block bootstrap.

| Market | Weight on Elo | Pool | Best single (DC) | Pool − best | 95% CI |
|---|---|---|---|---|---|
| 1X2 log loss | 0.45 | 0.9703 | 0.9716 | −0.0012 | [−0.0032, +0.0006] |
| Over 2.5 log loss | 0.40 | 0.6841 | 0.6832 | +0.0009 | [−0.0006, +0.0023] |
| Exact score log loss | 0.40 | 2.9196 | 2.9201 | −0.0005 | [−0.0032, +0.0021] |

**Conclusion:** the pool is not reliably better than Dixon-Coles v2.1 in any market. Elo and
Dixon-Coles use the same information (goals only), so their errors are highly correlated. The
pool is not worth a new version. The Champions League showed the same pattern: no model reliably
beats another.

## What could plausibly add information (ranked)

1. **New information, not new goal models.** Shots and corners ratings (Wheatcroft 2020, IJF,
   GAP ratings) have the best published support for the totals markets.
   - They depend on the richer-stats data path (`stats_coverage.md`). The first step is the
     owner's `probe-fields` run or their own football-data.co.uk files.
   - Evaluate on the same PL splits, as a new version that leaves v1 and v2.1 untouched.
2. **Champions League: domestic-league strength** (track A).
   - Add openfootball CC0 big-5 league results, with per-league offsets learned from UEFA
     matches and shrinkage. Evaluate on the CL splits.
   - CL clubs play only 6 to 13 CL matches a season, so domestic form is the obvious missing
     signal.
3. **Pi-ratings** (Constantinou & Fenton 2013): a cheap alternative to Elo. penaltyblog's
   `PiRatingSystem` (MIT) can serve as a reference oracle. The evidence covers 1X2 only and comes
   from a single league. Given E1, expect a small gain at most.
4. **Dynamic strengths** (Koopman & Lit 2015, state-space bivariate Poisson): principled, but
   heavier. The reported gains come from short test windows.

**Out-of-sample evidence.** The prospective ledger remains the only genuinely out-of-sample
evidence for the PL. After about 4 weeks of hourly collection, compare v1 and v2.1 per horizon
there before choosing any new version.
