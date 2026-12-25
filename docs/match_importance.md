# Match importance

"What does this match decide?" Ranks the next Premier League matches by how much they matter for the
title, the top four and relegation. Paper-only research.

## The number

**In how many simulated seasons would a different result in this one match, with every other score
unchanged, give a different champion, top four or relegated three?** 0% is a dead rubber. 100% means the
match settles something whatever happens elsewhere.

It uses the [season simulator](season_simulator.md)'s own 10,000 seasons. In each one, the match is set to
a home win, a draw and an away win in turn, and the table is ranked each time. The new score is drawn from
that season's scoring rates, limited to the result needed. The title, top four and relegation count
equally, and are also given separately.

For the two clubs playing, the file gives their chances now and after a win, a draw or a defeat. A club's
swing is the chance after a win minus the chance after a defeat. The headline number also counts changes
for other clubs.

## Why change the result instead of sorting the seasons

The simple way is to compare the seasons where a club happened to win with those where it lost. But the
simulator also varies how good each club is. A club that wins in a simulated season is more often one that
was drawn strong, and it wins its other matches too. On past seasons this made the average change 33%
larger, part of it noise from small groups. Changing one result keeps strength and every other score fixed. It also uses all 10,000 seasons for
every match, even when an away win is rare.

So "chance after a win" counts the points and goal difference only. It leaves out what the result would
teach us about the club.

## Earlier work

- [Lahvička (2012)](https://mpra.ub.uni-muenchen.de/40998/1/MPRA_paper_40998.pdf) also simulates the rest
  of the Premier League season. He records the match result and the final outcome in each run, and measures
  how strongly they go together (Kendall-Stuart tau-c, from 0 to 1), for each club and outcome. That is the
  sorting approach, but his club strengths are fixed, so the problem above does not arise there.
- Schilling, "The Importance of a Game", *Mathematics Magazine* 67 (1994), measures how the chance of
  reaching a goal changes with the result. We could not open the article. This follows the summary in
  [a later review](https://arxiv.org/pdf/2207.02316). Our club swing is of this kind.

The share of seasons where the result changes who finishes where is our own headline choice.

## Does it work?

The rules are in `scripts/backtest_importance.py` and were fixed before the first run. Ten dates a season,
from 10% of matches played to the morning of the final day, and the next ten matches each time. Nothing
was tuned. 2025/26 and later were not used. Brackets are 95% intervals from resampling whole seasons.

**Are the swings the right size?** Yes, as far as can be measured. When a result came in, the change in
chance that had been announced for it is compared with what happened. 1 is the right size, 0 is no
information.

| Seasons | Matches | All | Title | Top four | Relegation |
| --- | --- | --- | --- | --- | --- |
| 2005/06 to 2022/23 | 1791 | 1.07 [0.91, 1.21] | 1.02 [0.35, 1.69] | 1.03 [0.75, 1.36] | 1.09 [0.80, 1.36] |
| 2023/24 and 2024/25 | 200 | 1.11 [0.45, 1.48] | 0.85 | 0.96 | 2.10 |

Two seasons are too few for a reliable interval. Their relegation swings were too small. Sorting by result
gives 0.90 [0.79, 1.00] on the first 18 seasons, so its swings may be slightly too large.

**Does the headline number come true?** In the real final table, only that match's result was changed.

| Forecast share | Matches | Mean forecast | Really decided something |
| --- | --- | --- | --- |
| 0% to 1% | 185 | 0% | 0% |
| 1% to 5% | 89 | 3% | 4% |
| 5% to 10% | 131 | 8% | 5% |
| 10% to 20% | 645 | 16% | 16% |
| 20% to 40% | 655 | 26% | 22% |
| 40% to 100% | 86 | 56% | 48% |

(2005/06 to 2022/23.) The order is right and the numbers may run a little high: 18.6% forecast, 16.4% real,
a gap of 2.2 points [-2.0, 6.0] (this interval was added after the first run). In the two check seasons it
was 16.5% against 12.6%. The mean squared error was 0.124, against 0.136 when every match gets the average
of its date. That is a small gain, with a difference of -0.012 [-0.020, -0.004].

**When it said "with this result, 40%", did it happen 40% of the time?** Clubs with a swing of at least 5
points, 2005/06 to 2022/23. A club can appear many times, so these are not independent.

| Forecast with the result | Cases | Mean forecast | Happened |
| --- | --- | --- | --- |
| 0% to 20% | 802 | 12% | 9% |
| 20% to 40% | 554 | 29% | 32% |
| 40% to 60% | 369 | 50% | 55% |
| 60% to 80% | 311 | 70% | 66% |
| 80% to 100% | 277 | 89% | 89% |

Its Brier score is 0.160, against 0.166 for the chance before the match.

**Two final days.** On the morning of 13 May 2012 the top match was Manchester City v Queens Park Rangers
(86%), and on 22 May 2022 Manchester City v Aston Villa (69%). Matches between clubs with nothing left to
play for got 0%.

## Noise

With 10,000 seasons the standard error is at most 0.5 points. Two matches share a rank unless their gap is
more than three standard errors, and a match below 1% gets no rank. With 20 seeds on three past dates, two
matches ranked apart by both seeds swapped places in 19 of 22,563 comparisons. Without shared ranks it was
390 of 25,650. The spread between seeds was up to 0.7 points.

## Limits

- Early in the season most matches come out near 20% and the order says little. It gets useful late on.
- A match later in the window is judged as things stand today, before the matches in between.
- "Top four" is the league position. Fifth place and other European places are not counted.
- Everything the season simulator ignores is ignored here: injuries, transfers, motivation, congestion.
- Clubs level on points, goal difference and goals are split at random.

## Published file

The cloud job writes `importance.json` once a day for the matches of the next 10 days, or the next round
after a longer break. If a day fails, the match forecasts are unaffected and the last good file stays, with
its own date. It has no results in it. In it, `win`, `draw` and `loss` are from that club's side.

## Reproduce

```bash
uv run notadegen ingest
uv run python scripts/backtest_importance.py               # about 4 minutes on 2 busy cores
uv run python scripts/backtest_importance.py --validation  # the two check seasons
uv run python scripts/backtest_importance.py --noise       # 20 seeds
```
