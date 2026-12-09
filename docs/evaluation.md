# M2 evaluation: chronological baselines on the EPL

Generated from `data/reports/eval_*.json` by `scripts/eval_markdown.py` on 2026-12-09. All numbers
are **retrospective backtests** on CC0 openfootball data downloaded after the fact, under the
`retrospective_v1` availability policy (docs/availability.md); forecasts use only results final
before the cut-off, kickoff − 24h. They are not prospective, live results.

## Headline

- On **match outcome (1X2)** and **exact score**, Poisson, Dixon-Coles and Elo beat the naive
  league-average baseline in development, validation and the untouched 2025/26 test season: the
  95% week-block bootstrap interval of every paired difference excludes zero. In the 60-match
  2026/27 hold-out only Elo's interval excludes zero; Poisson's and Dixon-Coles' include it.
- On **total goals, over 2.5 and both-teams-to-score**, no model reliably beats the naive
  league rate: in validation and test every interval includes zero (Elo is marginally better in
  development only). Poisson and Dixon-Coles are *over-confident* on totals (calibration slope
  about 0.5 in development), so their totals/BTTS probabilities should not be trusted beyond the
  league rate.
- The three team models cannot be separated: every paired 1X2 log-loss interval between them
  includes zero in every split (largest gap: Elo 0.006 worse than Poisson in validation,
  interval -0.002 to +0.013). Dixon-Coles adds nothing measurable over independent Poisson. Its
  low-score correction rho is about -0.09 in fits at August 2010 and 2018 and about 0 at August
  2025. The fitted home advantage also fell (log-rate 0.39 in 2010, 0.29 in 2018, 0.14 in 2025).
- 2025/26 (test) is harder than the validation seasons for every model, naive included (1X2 log
  loss 1.028 vs 0.956 for Dixon-Coles). The gap to naive shrinks from about 0.11 to 0.056 but stays
  significant. No claim of superiority over anything stronger than naive is made: no market odds
  or external ratings were compared.

## Protocol

| Item | Choice |
| --- | --- |
| Data | openfootball EPL 2000/01-2026/27 (text primary, JSON cross-check), reconciled; content hash `ff72d212…` |
| Burn-in | 2000/01 (history only) |
| Development (tuning) | 2001/02-2022/23, 8,360 fixtures |
| Validation | 2023/24-2024/25, 760 fixtures |
| Test (untouched until frozen) | 2025/26, 380 fixtures, evaluated **once** after freezing (`config/test_runs.jsonl`) |
| Supplementary hold-out | 2026/27 to 2026-10-12, 60 fixtures (tiny; source lag) |
| Horizon | T-24h; daily refit anchors; identical fixtures for all models; abstentions reported (none occurred) |
| Tuning | Grid on development only, objective = mean 1X2 log loss (`evaluation/protocol.py` `GRIDS`) |
| Frozen config | `config/models.json`, hash `0d925f8ec499f73f`: naive 3-year window; Poisson and Dixon-Coles half-life 365 days, ridge 4; Elo K=15, HFA=50 |
| Uncertainty | Paired differences vs naive with 95% percentile intervals from 1,000 bootstrap resamples of ISO-week blocks |

**Test-set handling, stated plainly.** The configuration was frozen at 19:25:45 UTC; validation
ran at 19:26:12 and the test split at 19:26:28, so the validation results were not inspected
before the test split was opened (no decision depended on them). The test split was evaluated
once, and nothing was tuned afterwards. After an independent review, reporting-only changes were
made: pairwise model comparisons, no calibration slope for near-constant forecasts, and outcome
columns hidden from `predict_matrix` (a no-op, re-verified bit-for-bit on validation). The test
metrics were then re-summarised from the saved forecasts (`notadegen report`) without refitting.
Future test runs also log a code fingerprint, the data content hash and the policy.

Development metrics are in-sample for model selection (the grid was chosen on them); validation and
test are not. Tuning results: Poisson/Dixon-Coles half-lives of 180/365/730 days and ridge 1/4 span
0.9764-0.9807 on development; Elo K 15/20/30 spans 0.9762-0.9796 and HFA 50 vs 80 makes no
difference to 4 decimals (the goal-rate regression absorbs it).

## Results

Cells: mean (difference vs naive [95% CI]); `*` marks an interval that excludes zero. Lower is
better for every loss. ECE = expected calibration error (10 bins); slope = logistic
recalibration slope (1 is ideal; below 1 means over-confident). Naive slopes are meaningless:
its forecasts barely vary.

**dev**: 8360 fixtures, seasons 2001/02 to 2022/23; config `0d925f8ec499f73f`; test-set status: evaluated 1 time(s) with this frozen configuration only.

| Metric | naive | poisson | dixon_coles | elo |
| --- | --- | --- | --- | --- |
| 1X2 log loss | 1.0633 | 0.9764 (-0.0869 [-0.0948, -0.0790] *) | 0.9764 (-0.0869 [-0.0949, -0.0790] *) | 0.9762 (-0.0871 [-0.0953, -0.0794] *) |
| 1X2 Brier | 0.6423 | 0.5809 (-0.0615 [-0.0667, -0.0560] *) | 0.5809 (-0.0614 [-0.0668, -0.0559] *) | 0.5808 (-0.0615 [-0.0671, -0.0560] *) |
| 1X2 RPS | 0.2279 | 0.1982 (-0.0298 [-0.0323, -0.0272] *) | 0.1982 (-0.0297 [-0.0323, -0.0271] *) | 0.1982 (-0.0297 [-0.0323, -0.0270] *) |
| Exact-score log loss | 3.0424 | 2.8938 (-0.1486 [-0.1627, -0.1344] *) | 2.8938 (-0.1486 [-0.1623, -0.1342] *) | 2.8910 (-0.1514 [-0.1651, -0.1377] *) |
| Home-goals log loss | 1.5562 | 1.4941 (-0.0621 [-0.0698, -0.0538] *) | 1.4941 (-0.0622 [-0.0698, -0.0539] *) | 1.4910 (-0.0652 [-0.0721, -0.0577] *) |
| Away-goals log loss | 1.4183 | 1.3658 (-0.0525 [-0.0599, -0.0452] *) | 1.3658 (-0.0525 [-0.0599, -0.0452] *) | 1.3660 (-0.0523 [-0.0594, -0.0452] *) |
| Total-goals log loss | 1.8675 | 1.8648 (-0.0026 [-0.0082, +0.0027]) | 1.8648 (-0.0027 [-0.0080, +0.0026]) | 1.8608 (-0.0067 [-0.0096, -0.0039] *) |
| Over 2.5 Brier | 0.2498 | 0.2496 (-0.0001 [-0.0023, +0.0020]) | 0.2496 (-0.0001 [-0.0023, +0.0019]) | 0.2485 (-0.0012 [-0.0022, -0.0002] *) |
| BTTS log loss | 0.6939 | 0.6923 (-0.0016 [-0.0043, +0.0010]) | 0.6919 (-0.0020 [-0.0047, +0.0006]) | 0.6924 (-0.0015 [-0.0028, -0.0002] *) |
| ECE home (slope) | 0.001 (-0.24) | 0.012 (1.03) | 0.016 (1.02) | 0.015 (1.02) |
| ECE draw (slope) | 0.003 (0.34) | 0.015 (1.02) | 0.007 (0.96) | 0.015 (1.23) |
| ECE over 2.5 (slope) | 0.003 (0.65) | 0.038 (0.51) | 0.038 (0.52) | 0.011 (0.81) |
| ECE BTTS (slope) | 0.016 (-0.18) | 0.031 (0.56) | 0.026 (0.57) | 0.016 (0.69) |

Paired 1X2 log-loss differences between team models (week-block bootstrap):

| Pair | Mean | 95% CI |
| --- | --- | --- |
| dixon_coles minus elo | +0.0002 | [-0.0022, +0.0027] |
| dixon_coles minus poisson | +0.0000 | [-0.0008, +0.0009] |
| elo minus poisson | -0.0002 | [-0.0024, +0.0020] |

Observed: home 45.9%, draw 24.8%, away 29.3%, over 2.5 50.6%, BTTS 50.3%, 2.69 goals per match.

**validation**: 760 fixtures, seasons 2023/24 to 2024/25; config `0d925f8ec499f73f`; test-set status: evaluated 1 time(s) with this frozen configuration only.

| Metric | naive | poisson | dixon_coles | elo |
| --- | --- | --- | --- | --- |
| 1X2 log loss | 1.0687 | 0.9561 (-0.1126 [-0.1395, -0.0851] *) | 0.9558 (-0.1129 [-0.1399, -0.0857] *) | 0.9617 (-0.1070 [-0.1345, -0.0798] *) |
| 1X2 Brier | 0.6472 | 0.5672 (-0.0801 [-0.1000, -0.0606] *) | 0.5670 (-0.0803 [-0.1002, -0.0608] *) | 0.5712 (-0.0760 [-0.0969, -0.0571] *) |
| 1X2 RPS | 0.2349 | 0.1960 (-0.0389 [-0.0486, -0.0296] *) | 0.1960 (-0.0390 [-0.0486, -0.0296] *) | 0.1977 (-0.0372 [-0.0472, -0.0278] *) |
| Exact-score log loss | 3.1779 | 3.0282 (-0.1497 [-0.1963, -0.1083] *) | 3.0289 (-0.1490 [-0.1957, -0.1085] *) | 3.0341 (-0.1438 [-0.1897, -0.1025] *) |
| Home-goals log loss | 1.6091 | 1.5309 (-0.0782 [-0.1061, -0.0551] *) | 1.5310 (-0.0781 [-0.1060, -0.0553] *) | 1.5402 (-0.0689 [-0.0968, -0.0439] *) |
| Away-goals log loss | 1.5156 | 1.4551 (-0.0605 [-0.0856, -0.0356] *) | 1.4550 (-0.0606 [-0.0857, -0.0357] *) | 1.4524 (-0.0632 [-0.0853, -0.0417] *) |
| Total-goals log loss | 1.8866 | 1.8858 (-0.0009 [-0.0157, +0.0126]) | 1.8861 (-0.0005 [-0.0153, +0.0133]) | 1.8844 (-0.0023 [-0.0103, +0.0051]) |
| Over 2.5 Brier | 0.2426 | 0.2411 (-0.0015 [-0.0075, +0.0042]) | 0.2411 (-0.0015 [-0.0075, +0.0041]) | 0.2419 (-0.0006 [-0.0033, +0.0020]) |
| BTTS log loss | 0.6839 | 0.6824 (-0.0015 [-0.0103, +0.0076]) | 0.6829 (-0.0010 [-0.0099, +0.0082]) | 0.6828 (-0.0011 [-0.0047, +0.0025]) |
| ECE home (slope) | 0.016 (n/a) | 0.030 (1.14) | 0.035 (1.14) | 0.029 (1.09) |
| ECE draw (slope) | 0.005 (n/a) | 0.009 (1.20) | 0.017 (1.25) | 0.010 (1.06) |
| ECE over 2.5 (slope) | 0.044 (-1.61) | 0.061 (0.48) | 0.058 (0.48) | 0.050 (0.22) |
| ECE BTTS (slope) | 0.053 (-1.07) | 0.053 (0.38) | 0.062 (0.36) | 0.049 (-0.31) |

Paired 1X2 log-loss differences between team models (week-block bootstrap):

| Pair | Mean | 95% CI |
| --- | --- | --- |
| dixon_coles minus elo | -0.0059 | [-0.0132, +0.0007] |
| dixon_coles minus poisson | -0.0003 | [-0.0017, +0.0010] |
| elo minus poisson | +0.0056 | [-0.0015, +0.0128] |

Observed: home 43.4%, draw 23.0%, away 33.6%, over 2.5 60.7%, BTTS 59.5%, 3.11 goals per match.

**test**: 380 fixtures, seasons 2025/26 to 2025/26; config `0d925f8ec499f73f`; test-set status: evaluated 1 time(s) with this frozen configuration only.

| Metric | naive | poisson | dixon_coles | elo |
| --- | --- | --- | --- | --- |
| 1X2 log loss | 1.0837 | 1.0290 (-0.0548 [-0.0885, -0.0187] *) | 1.0276 (-0.0562 [-0.0906, -0.0184] *) | 1.0269 (-0.0569 [-0.0857, -0.0251] *) |
| 1X2 Brier | 0.6559 | 0.6178 (-0.0382 [-0.0624, -0.0123] *) | 0.6169 (-0.0390 [-0.0635, -0.0127] *) | 0.6166 (-0.0393 [-0.0599, -0.0162] *) |
| 1X2 RPS | 0.2278 | 0.2092 (-0.0186 [-0.0298, -0.0069] *) | 0.2091 (-0.0187 [-0.0299, -0.0069] *) | 0.2082 (-0.0196 [-0.0294, -0.0086] *) |
| Exact-score log loss | 2.9780 | 2.8938 (-0.0842 [-0.1311, -0.0421] *) | 2.8914 (-0.0866 [-0.1318, -0.0440] *) | 2.8862 (-0.0918 [-0.1285, -0.0570] *) |
| Home-goals log loss | 1.5348 | 1.4943 (-0.0404 [-0.0675, -0.0142] *) | 1.4944 (-0.0404 [-0.0675, -0.0141] *) | 1.4947 (-0.0401 [-0.0619, -0.0194] *) |
| Away-goals log loss | 1.4198 | 1.3932 (-0.0266 [-0.0522, +0.0029]) | 1.3932 (-0.0265 [-0.0525, +0.0027]) | 1.3855 (-0.0343 [-0.0569, -0.0107] *) |
| Total-goals log loss | 1.8482 | 1.8456 (-0.0026 [-0.0279, +0.0213]) | 1.8444 (-0.0038 [-0.0297, +0.0213]) | 1.8398 (-0.0084 [-0.0191, +0.0029]) |
| Over 2.5 Brier | 0.2486 | 0.2500 (+0.0014 [-0.0077, +0.0101]) | 0.2500 (+0.0014 [-0.0077, +0.0101]) | 0.2482 (-0.0004 [-0.0035, +0.0025]) |
| BTTS log loss | 0.6865 | 0.6852 (-0.0013 [-0.0131, +0.0107]) | 0.6847 (-0.0019 [-0.0138, +0.0098]) | 0.6856 (-0.0009 [-0.0050, +0.0032]) |
| ECE home (slope) | 0.020 (n/a) | 0.070 (1.01) | 0.063 (1.01) | 0.035 (1.03) |
| ECE draw (slope) | 0.041 (n/a) | 0.040 (0.88) | 0.038 (0.83) | 0.050 (0.82) |
| ECE over 2.5 (slope) | 0.032 (n/a) | 0.064 (0.30) | 0.064 (0.30) | 0.010 (0.11) |
| ECE BTTS (slope) | 0.014 (n/a) | 0.020 (0.56) | 0.017 (0.58) | 0.001 (0.64) |

Paired 1X2 log-loss differences between team models (week-block bootstrap):

| Pair | Mean | 95% CI |
| --- | --- | --- |
| dixon_coles minus elo | +0.0007 | [-0.0126, +0.0141] |
| dixon_coles minus poisson | -0.0014 | [-0.0046, +0.0015] |
| elo minus poisson | -0.0021 | [-0.0144, +0.0105] |

Observed: home 42.6%, draw 27.4%, away 30.0%, over 2.5 55.0%, BTTS 56.1%, 2.75 goals per match.

**holdout_2026**: 60 fixtures, seasons 2026/27 to 2026/27; config `0d925f8ec499f73f`; test-set status: evaluated 1 time(s) with this frozen configuration only.

| Metric | naive | poisson | dixon_coles | elo |
| --- | --- | --- | --- | --- |
| 1X2 log loss | 1.1062 | 1.0459 (-0.0603 [-0.1435, +0.0432]) | 1.0414 (-0.0648 [-0.1599, +0.0520]) | 1.0399 (-0.0663 [-0.1044, -0.0260] *) |
| 1X2 Brier | 0.6710 | 0.6240 (-0.0470 [-0.1020, +0.0212]) | 0.6203 (-0.0508 [-0.1115, +0.0223]) | 0.6238 (-0.0472 [-0.0744, -0.0183] *) |
| 1X2 RPS | 0.2249 | 0.2045 (-0.0204 [-0.0475, +0.0134]) | 0.2039 (-0.0210 [-0.0490, +0.0146]) | 0.2018 (-0.0231 [-0.0363, -0.0082] *) |
| Exact-score log loss | 3.1000 | 3.0951 (-0.0049 [-0.1369, +0.1664]) | 3.0921 (-0.0078 [-0.1446, +0.1804]) | 3.0666 (-0.0334 [-0.0969, +0.0364]) |
| Home-goals log loss | 1.6441 | 1.6266 (-0.0174 [-0.1308, +0.1372]) | 1.6268 (-0.0173 [-0.1329, +0.1419]) | 1.6159 (-0.0282 [-0.0803, +0.0330]) |
| Away-goals log loss | 1.4542 | 1.4446 (-0.0096 [-0.0667, +0.0493]) | 1.4442 (-0.0100 [-0.0678, +0.0494]) | 1.4282 (-0.0260 [-0.0564, +0.0089]) |
| Total-goals log loss | 1.9597 | 1.9681 (+0.0084 [-0.0517, +0.0843]) | 1.9648 (+0.0051 [-0.0506, +0.0671]) | 1.9554 (-0.0043 [-0.0353, +0.0299]) |
| Over 2.5 Brier | 0.2460 | 0.2514 (+0.0054 [-0.0183, +0.0306]) | 0.2509 (+0.0049 [-0.0181, +0.0301]) | 0.2460 (-0.0000 [-0.0073, +0.0093]) |
| BTTS log loss | 0.6907 | 0.6944 (+0.0037 [-0.0291, +0.0392]) | 0.6921 (+0.0014 [-0.0260, +0.0336]) | 0.6892 (-0.0015 [-0.0131, +0.0104]) |
| ECE home (slope) | 0.048 (n/a) | 0.168 (0.71) | 0.158 (0.68) | 0.119 (1.30) |
| ECE draw (slope) | 0.069 (n/a) | 0.111 (4.25) | 0.081 (3.83) | 0.102 (4.14) |
| ECE over 2.5 (slope) | 0.018 (n/a) | 0.099 (0.14) | 0.119 (0.18) | 0.028 (0.58) |
| ECE BTTS (slope) | 0.031 (n/a) | 0.125 (0.20) | 0.111 (0.30) | 0.012 (n/a) |

Paired 1X2 log-loss differences between team models (week-block bootstrap):

| Pair | Mean | 95% CI |
| --- | --- | --- |
| dixon_coles minus elo | +0.0015 | [-0.0588, +0.0831] |
| dixon_coles minus poisson | -0.0045 | [-0.0171, +0.0120] |
| elo minus poisson | -0.0060 | [-0.0738, +0.0428] |

Observed: home 38.3%, draw 31.7%, away 30.0%, over 2.5 56.7%, BTTS 55.0%, 2.95 goals per match.

## Limitations

- Results-only inputs: no line-ups, injuries, transfers, xG, shots or market odds.
- Promoted teams start from a prior (the three weakest established teams' strength), shrunk away as
  they play; early-season forecasts for promoted sides lean on that prior.
- Elo regresses ratings between seasons toward the mean of every club ever rated (46, including
  clubs long out of the league), not the current league's mean. This is not leakage but a known
  bias, left unchanged to keep the frozen test result valid; fix it in the next sprint and
  re-evaluate on 2026/27 onward.
- Retrospective availability assumes results are final 3 hours after kickoff and that today's
  values equal the values published at the time; revisions are not reconstructible.
- Both data sources are openfootball exports and probably not independent, so their 100%
  full-time agreement checks the export, not the facts. 2000/01-2009/10 have one source only.
- Week-block bootstrap treats weeks as independent; season-level shifts (2025/26) are larger than
  the within-season intervals suggest.
- The 2026/27 hold-out stops at 2026-10-12 (source lag; 80 later fixtures lack results) and has
  60 matches; its intervals are wide.

## Independent review (2026-12-09)

A separate reviewer with no part in writing the code found **no leakage**. On real data it
randomised, shuffled and deleted every result available at or after the anchor for 18 fixtures
across five seasons and the 2020 restart; no forecast probability changed (max difference 0.0).
It independently recomputed log loss and RPS from the saved forecasts and confirmed the
formulas, the bootstrap pairing, the probability coherence and the data checks. Its findings and
their resolution:

| Finding | Resolution |
| --- | --- |
| "Means within 0.002" claim was wrong and model-vs-model differences were not computed | Pairwise intervals added; claim corrected |
| Test-run log did not record code or data version; validation not inspected before the test | Fingerprint, data hash and policy now logged; timing disclosed above |
| Calibration slope meaningless for near-constant naive forecasts | Reported as n/a |
| Outcome columns passed to `predict_matrix` | Removed (verified no-op) |
| `summarize` assumed one row per model and fixture | Now asserted |
| Duplicate fixtures were flagged but not excluded | Every copy is flagged and excluded |
| Dixon-Coles tau can go negative above rate 4 at rho -0.25; optimiser success not checked | Not reached in data (max rate ~3, refits within 5.5e-5); listed for the next sprint |
| Elo between-season regression target | Documented limitation (above) |

---

## Sprint 2 addendum (2026-12-09)

Baseline v2 and v2.1 results, the defects they fix, and their paired comparison with this frozen
v1 are in [model_versions.md](model_versions.md). Points that bear on the numbers above:

- **v1 is unchanged.** It was re-run in Sprint 2 and its validation and 2025/26 numbers above
  reproduced exactly.
- **The v1 2025/26 test run was repeated once** (same frozen config `0d925f8ec499f73f`) to give
  paired predictions for the v2.1 comparison. Its metrics are identical to the first run. The
  repeat is logged in `config/test_runs.jsonl`.
- **2025/26 is no longer an untouched test set for any later version.** v2 and v2.1 were
  designed after the v1 test results were seen. The 2025/26 runs of v2 (`631b77b78f8626bd`) and
  v2.1 (`628cf4e238dd97f4`) are logged and labelled "previously seen season" in their reports.
- **Genuinely out-of-sample evidence will come only from the prospective ledger**
  ([prospective.md](prospective.md)).
