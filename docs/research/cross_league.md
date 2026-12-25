# Ratings from many leagues in one boosted-tree model

Date: 2026-12-24. Status: finished, **not worth adding**. No live model changes.

## Question

Does one small boosted-tree model, trained on team ratings from seven leagues, improve Premier League
win/draw/loss forecasts? The idea comes from Berrar, Lopes and Dubitzky (2019),
[*Machine Learning* 108, 97-126](https://link.springer.com/article/10.1007/s10994-018-5747-8). This is
our own simple version, not a reproduction.

## Answer

- Other leagues helped the trees. Trees trained on all leagues beat the same trees trained on the
  Premier League only.
- That was only enough to catch up. The all-league trees did not clearly beat Dixon-Coles v1, and their
  score was slightly worse than the three-model average we already run as a trial.
- The rule set in advance was not met, so validation was not read.

## Data

- Premier League from 2000/01, from our database. Bundesliga from 2010/11, La Liga 2012/13, Serie A
  2013/14, Ligue 1 2014/15, Portugal and the Netherlands 2018/19. All openfootball, CC0.
- Club ids and scores agree between the two sources for every Premier League match checked.
- **Date fault found.** `domestic_matches.csv` dates 66 Premier League matches of the 2019/20 restart one
  year too early (July 2019, not July 2020). Using them would leak results. This experiment takes
  Premier League rows from the database, where the dates are right. The other leagues have no match
  dated before its season. The effect on the Champions League model that reads this file was then measured:
  [0.0001](cl_domestic_strength.md).

## Method

The full protocol is in the docstring of `scripts/experiment_cross_league.py`. It was committed before any
model score was computed.

- Twelve features: Elo difference, two expected-goal ratings, three league averages (home goals, away
  goals, draws), recent goal difference, rest days and matches played (the last three for each club). No
  club or league names.
- Every feature uses only results available before 00:00 UTC on the day of kickoff minus 24 hours. This
  holds in every league and for training rows too.
- One fit per scored season, on matches available before that season's first forecast.
- Settings for each season were chosen on the three seasons before it: 6 tree settings and 3 for the
  logistic regression.
- Scored: 2015/16 to 2022/23, 3,040 matches. Brackets are 95% week-block intervals, 2,000 resamples.

## Development result

Lower is better.

| Model | 1X2 log loss | RPS | Brier | Log loss minus Dixon-Coles v1 |
| --- | --- | --- | --- | --- |
| Dixon-Coles v1 | 0.9721 | 0.1998 | 0.5769 | |
| Elo v1 | 0.9718 | 0.2000 | 0.5768 | |
| Three-model average (v4) | 0.9697 | 0.1993 | 0.5754 | -0.0024 [-0.0047, -0.0002] |
| **Trees, all leagues** | **0.9712** | **0.1997** | **0.5762** | **-0.0009 [-0.0060, +0.0043]** |
| Trees, Premier League only | 0.9757 | 0.2008 | 0.5789 | +0.0036 [-0.0022, +0.0094] |
| Logistic regression, all leagues | 0.9732 | 0.2000 | 0.5772 | +0.0011 [-0.0032, +0.0054] |
| Trees, all leagues + Dixon-Coles | 0.9691 | 0.1992 | 0.5751 | -0.0030 [-0.0055, -0.0004] |

Other differences:

| Comparison | Log loss | RPS | Brier |
| --- | --- | --- | --- |
| Trees: all leagues minus PL only | -0.0045 [-0.0084, -0.0008] | -0.0010 [-0.0018, -0.0003] | -0.0027 [-0.0050, -0.0006] |
| Trees, all leagues, minus Elo v1 | -0.0006 [-0.0053, +0.0039] | -0.0003 [-0.0015, +0.0009] | -0.0006 [-0.0034, +0.0021] |
| Trees, all leagues, minus v4 average | +0.0015 [-0.0025, +0.0055] | +0.0004 [-0.0005, +0.0014] | +0.0008 [-0.0016, +0.0032] |
| Trees + Dixon-Coles minus v4 average | -0.0006 [-0.0025, +0.0011] | -0.0002 [-0.0006, +0.0003] | -0.0003 [-0.0014, +0.0007] |

**What the other leagues added.** They improved the trees in 7 of 8 seasons (not 2020/21). By 2022/23
they had raised the training rows from 7,980 to 22,127. A likely reason is that trees need many matches
to learn what our goal models assume from the start. We did not test that.

**Averaging with Dixon-Coles** gave the lowest score, but its gap to the v4 average could be chance. It was
declared as descriptive only, so it cannot trigger a validation check.

## Validation

Not read. The rule needed both of these for the all-league trees:

1. The whole interval against Dixon-Coles v1 below zero. **Failed**: it reaches +0.0043.
2. A lower log loss than the Premier League-only trees and the v4 average. **Failed**: the v4 average is lower.

## Limits

- These are development seasons. The comparators' settings, our Elo step and the goal-rating steps came
  from work that included them. This favours the comparators slightly.
- The trees are refitted once a season. The comparators are refitted daily.
- The smallest number of trees (60) was chosen every time. It is the edge of the grid, so a smaller model
  might do a little better. The grid was not extended after seeing this.
- Several models were compared without correcting the intervals for that.
- Only league matches are known, so rest days ignore cups and Europe.
- Seasons from 2023/24 on were not scored. 2025/26 and 2026/27 were dropped when the files were loaded.

## Decision

**Not worth adding.** It brings a new library and six more leagues to keep up to date, with no clear gain
over what we have. No live trial is proposed.

## Reproduce

scikit-learn is used for this run only. It is not a project dependency.

```bash
OMP_NUM_THREADS=1 uv run --no-sync --with scikit-learn==1.7.2 python scripts/experiment_cross_league.py --data-dir data
OMP_NUM_THREADS=1 uv run --no-sync --with scikit-learn==1.7.2 pytest tests/test_cross_league.py
```

About three and a half minutes on two cores, mostly the comparators. With those cached in
`/tmp/cross_league` it takes under a minute. `--check-validation` refuses to run unless the rule is met.
