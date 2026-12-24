# Season simulator

Plays the rest of the Premier League season 10,000 times from the real table and counts how often each
club wins the title, finishes in the top four or goes down. Paper-only research.

## How it works

1. Fit the frozen Dixon-Coles v1 model on every result known at that time.
2. For each simulated season, shift every club's attack and defence by a random amount (normal, standard
   deviation 0.15 on the log-goal scale). This stands for how wrong the ratings may be.
3. Draw a score for every match left, add up the points, and rank by points, goal difference and goals.
   Clubs still level are split at random, in place of head-to-head records and play-offs.

It treats strengths as fixed for the rest of the season. It knows nothing about injuries, transfers,
managers or fixture congestion. "Top four" means the league position, not Champions League places.

**Points deductions.** Live runs compare the points from results with the provider's league table. A
lower total is a deduction and is counted. Any other difference stops that day's update. Pending cases
are not modelled.

## Does it work?

Four checkpoints a season: before the first match, and after 25%, 50% and 75% of matches. Only results
and deductions known then were used. The rules are written in `scripts/backtest_season.py` and were
fixed before the first run. The 2025/26 test season was not used.

The comparison is the same simulation with the league-average model. It knows the table and the matches
left, but not how good each club is. Position score is the mean squared gap between forecast and actual
cumulative finishing place (ranked probability score). Lower is better, except in the last column,
which should be 80%.

| Seasons | Method | Position score | Title (Brier) | Top four (Brier) | Relegation (Brier) | Points error | Inside the 80% range |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2005/06 to 2022/23 (used to choose the setting) | Simulator | 0.0734 | 0.0221 | 0.0464 | 0.0783 | 5.7 | 83% |
| 2005/06 to 2022/23 (used to choose the setting) | Table and fixtures only | 0.1011 | 0.0301 | 0.0820 | 0.0870 | 9.4 | 54% |
| 2023/24 and 2024/25 (check) | Simulator | 0.0651 | 0.0213 | 0.0395 | 0.0387 | 6.4 | 77% |
| 2023/24 and 2024/25 (check) | Table and fixtures only | 0.0932 | 0.0320 | 0.0862 | 0.0616 | 10.0 | 56% |

On the first 18 seasons the difference in position score is -0.0277, with a 95% interval of -0.0314 to
-0.0232 from resampling whole seasons. That interval is slightly flattering, because the setting was
chosen on the same seasons. The two check seasons agree, but two seasons are too few for an interval.

Position score in the check seasons, by share of matches played:

| Played | Simulator | Table and fixtures only |
| --- | --- | --- |
| 0% | 0.0957 | 0.1754 |
| 25% | 0.0735 | 0.0920 |
| 50% | 0.0492 | 0.0599 |
| 75% | 0.0420 | 0.0454 |

The advantage shrinks as the season goes on, because the table itself says more.

### Choosing the rating uncertainty

| Standard deviation | Position score | Inside the 80% range |
| --- | --- | --- |
| 0.0 | 0.0742 | 74% |
| 0.05 | 0.0740 | 75% |
| 0.1 | 0.0736 | 79% |
| 0.15 | 0.0734 | 83% |
| 0.2 | 0.0737 | 87% |
| 0.25 | 0.0744 | 90% |

0.15 has the lowest score. The differences between 0.05 and 0.2 are small.

### When it said 30%, did it happen 30% of the time?

First 18 seasons, 1440 club-checkpoints. The same club appears up to four times a season, so these are not
independent.

| Outcome | Forecast | Cases | Mean forecast | Happened |
| --- | --- | --- | --- | --- |
| Champions | 0% to 20% | 1314 | 1% | 1% |
| Champions | 20% to 40% | 58 | 30% | 28% |
| Champions | 40% to 60% | 43 | 50% | 56% |
| Champions | 60% to 80% | 10 | 70% | 80% |
| Champions | 80% to 100% | 15 | 93% | 100% |
| Top four | 0% to 20% | 1049 | 2% | 1% |
| Top four | 20% to 40% | 94 | 30% | 32% |
| Top four | 40% to 60% | 57 | 50% | 54% |
| Top four | 60% to 80% | 70 | 71% | 76% |
| Top four | 80% to 100% | 170 | 94% | 95% |
| Relegated | 0% to 20% | 1075 | 4% | 3% |
| Relegated | 20% to 40% | 170 | 29% | 35% |
| Relegated | 40% to 60% | 85 | 48% | 49% |
| Relegated | 60% to 80% | 60 | 69% | 63% |
| Relegated | 80% to 100% | 50 | 91% | 82% |

Weak spot: clubs given more than an 80% chance of relegation went down less often than forecast.

## Reproduce

```bash
uv run notadegen ingest
uv run python scripts/backtest_season.py               # choose the setting, about 90 seconds
uv run python scripts/backtest_season.py --validation  # check it
```
