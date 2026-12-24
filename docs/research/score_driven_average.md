# Score-driven ratings and a three-model average

Date: 2026-12-24. Status: trial (shadow) model `candidate_v4_average`. It replaces nothing.

## Question

Does averaging our two best models with a third, differently built one improve win/draw/loss forecasts?

## The models

**Score-driven rating** (`models/score_driven.py`). Each club has an attack and a defence rating. After
every match both move by a fixed step times the forecast miss: goals scored minus goals expected. The idea
follows Koopman and Lit (2019), "Forecasting football match results in national league competitions using
score-driven time series models", *International Journal of Forecasting* 35(2), 797-809. Ours is simpler:
independent Poisson goals, steps shared by all clubs, and a pull towards the league mean between seasons
only. Promoted clubs start at the mean of the three weakest clubs.

**Average** (`models/average.py`). The equal-weight mean of the full score grids of Dixon-Coles v1, Elo v1
and the score-driven rating. Every market comes from that one grid. There are no weights to tune.

## Development result

Seasons 2009/10 to 2022/23, 5,320 matches, T-24h. The score-driven settings for each season were chosen by
maximum likelihood on earlier seasons only. Dixon-Coles v1 and Elo v1 were themselves selected on
2001/02 to 2022/23, so their numbers here are slightly favourable. Lower is better; brackets are 95%
week-block intervals.

| Model | 1X2 log loss | Minus Dixon-Coles v1 |
| --- | --- | --- |
| Dixon-Coles v1 | 0.9738 | |
| Elo v1 | 0.9737 | -0.0001 [-0.0034, +0.0031] |
| Score-driven | 0.9737 | -0.0001 [-0.0030, +0.0028] |
| Dixon-Coles + Elo | 0.9720 | -0.0018 [-0.0035, -0.0002] |
| **All three** | **0.9717** | **-0.0021 [-0.0039, -0.0004]** |

- The average beat Dixon-Coles in 11 of 14 seasons. The gain is small.
- Most of it comes from averaging Dixon-Coles with Elo. Adding the third model changed the score by
  -0.0003 [-0.0011, +0.0005], which could be chance.
- Several combinations were compared on these seasons, so the interval is somewhat optimistic.
- An earlier prototype gave -0.0025 [-0.0042, -0.0008]. Its settings were a less likely fit. The table
  above is from the committed script, which searches from two starting points and keeps the likelier fit.

## Validation, checked once after freezing

2023/24 and 2024/25, 760 matches. Nothing was changed afterwards.

| Score | Average | Dixon-Coles v1 | Difference |
| --- | --- | --- | --- |
| **1X2 log loss** | 0.9554 | 0.9558 | **-0.0004 [-0.0035, +0.0031]** |
| 1X2 RPS | 0.1957 | 0.1960 | -0.0002 [-0.0012, +0.0008] |
| Total goals | 1.8789 | 1.8861 | -0.0072 [-0.0127, -0.0019] |
| Over 2.5 | 0.6711 | 0.6751 | -0.0040 [-0.0089, +0.0009] |
| Both teams to score | 0.6798 | 0.6829 | -0.0031 [-0.0071, +0.0010] |
| Exact score | 3.0219 | 3.0289 | -0.0069 [-0.0126, -0.0014] |

**The 1X2 gain was not confirmed.** Total goals and exact scores improved, but six scores were checked and
1X2 is the one the trial is judged on. The 2025/26 test season and 2026/27 hold-out were not read.

## Decision rule, fixed now

`config/models_v4_average_candidate.json`, hash `5339fdd8ae2b76a8`, is collected beside the frozen models
and labelled "v4 average (shadow)" on the dashboard. After at least 150 resolved Premier League fixtures
forecast after the freeze time, compare its 1X2 log loss with Dixon-Coles v1 on the same fixtures and
horizon. Promote only if the 95% week-block interval lies entirely below zero. Otherwise retire it. With
an effect this small, 150 matches will probably not be conclusive, and the rule then retires it.

## Reproduce

```bash
uv run notadegen ingest
uv run python scripts/experiment_score_driven.py --data-dir data
uv run python scripts/experiment_score_driven.py --data-dir data --check-validation
```
