# Draw calibration (2026-12-16)

Follow-up to the [forecast review](forecast_review_2026-12.md), which found that recent PL
seasons had more draws than forecast (27% in 2025/26 and 32% in the first 60 matches of 2026/27,
against about 23% forecast).

## Method

`src/notadegen/models/draws.py` adds a wrapper that multiplies every diagonal cell of the score
matrix (0-0, 1-1, …) by exp(theta) and renormalises. All markets stay coherent, and the
home-to-away odds among non-draws are unchanged. theta is either fixed, or adaptive:
theta0 + beta × (logit of the recent league draw rate − logit of the 10-year rate), both computed
from training matches only.

`scripts/experiment_draw_calibration.py` runs the v1 Poisson, Dixon-Coles and Elo models
walk-forward over the development split (2001/02–2022/23) once, keeps the score matrices, then
fits the adjustment on 2001/02–2014/15 (5,320 matches) and scores it on 2015/16–2022/23
(3,040 matches). Validation, test and hold-out seasons were not used for selection.

## Result: no draw adjustment helps on historical data

| Base model | Mean forecast draw (dev, scoring half) | Observed | Best fixed theta (fit half) | Change in 1X2 log loss on scoring half |
|---|---|---|---|---|
| Poisson | 23.6% | 23.4% | +0.08 | +0.0007 (worse) |
| Dixon-Coles | 24.4% | 23.4% | 0.00 | 0 (no change chosen) |
| Elo | 23.2% | 23.4% | +0.10 | +0.0007 (worse) |

The adaptive version that follows the recent league draw rate was worse in every setting tried.
With half-life 365 days and beta = 1, the scoring-half change was +0.0002 (Dixon-Coles), +0.0008
(Poisson) and +0.0010 (Elo). With a 180-day half-life or a larger beta it was worse again.
Through 2022/23, swings in the league draw rate did not persist, so chasing them added noise.

Two points from the review are corrected here:
- **A draw that is never the most likely result is expected, not a defect.** Draw probabilities
  rarely exceed both win probabilities, even in a well-calibrated model. The tuned variants
  also made a draw the top pick in under 0.5% of matches.
- **The draw excess is recent.** It is not visible in 22 development seasons. It appears in
  2025/26 (already used as the test season) and early 2026/27 (60 matches). Selecting a
  correction on those seasons would fit noise and break the test protocol.

## Decision: shadow candidate, judged only on new matches

`config/models_v3_draw_candidate.json` (version `candidate_v3_draw`, hash `2f01c0c0d1235432`):
Dixon-Coles v1 plus the adaptive adjustment with half-life 365 days, beta 1, theta0 0. These
parameters were **set a priori, not tuned**. They encode the hypothesis "the draw rate has
shifted and will persist". The costs are on record:
- development scoring half: +0.0002 log loss against Dixon-Coles v1;
- validation 2023/24–2024/25, checked once after freezing: +0.0010 [−0.0005, +0.0024]. Recent
  draw rates were then below the long-run rate, so the adjustment lowered draw probabilities.

With data to 12 October 2026, the recent draw rate is 26.1% against 23.4% over 10 years
(theta ≈ +0.15). That raises draw probabilities by roughly 2–3 points.

The candidate is collected in the prospective ledger beside the frozen sets. It is labelled
"v3 draw (shadow)" on the dashboard and is never the default. **Promotion rule, fixed now:**
after at least 150 resolved PL fixtures forecast after the freeze time, compare its 1X2 log loss
with Dixon-Coles v1 on the same fixtures and horizon. Promote only if the 95% week-block interval
of the difference lies entirely below zero. Otherwise retire it.

## Reproduce

```bash
uv run notadegen ingest
uv run python scripts/experiment_draw_calibration.py --data-dir data --collect   # ~6 min
```
