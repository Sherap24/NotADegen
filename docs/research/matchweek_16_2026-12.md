# Matchweek 16 check: forecasts against results (19 to 21 December 2026)

Paper-only. Nothing here places, sizes or ranks bets, and no model was changed.

## Short answer

- **The models had not seen these matches.** The owner's PC recorded forecasts for all 10 before
  kickoff, in the hash-chained ledger. The pinned history in this repository stops at 12 October.
- **Win/draw/loss: better than the league-average baseline.** Dixon-Coles v1 log loss was 0.896
  against 1.014 (lower is better). It was closer than the baseline in 7 of 10 matches.
- **The favourite won 6 of 10, which is no better than always picking the home team.** The models
  made the home side favourite in all 10 matches, and 6 home sides won.
- **Exact scores: 0 of 10.** The single most likely scoreline never came up.
- **Goals and both teams to score: no better than the baseline.**
- Ten matches cannot show that a model is good or bad.

## Match by match (Dixon-Coles v1, T-24h ledger record)

| Match | Result | Home / Draw / Away | Most likely score | Chance given to the actual score | Favourite won |
|---|---|---|---|---|---|
| Brentford v Newcastle | 1-4 | 0.48 / 0.25 / 0.27 | 1-1 | 0.9% | No |
| Bournemouth v Coventry | 1-1 | 0.68 / 0.19 / 0.13 | 2-1 | 8.6% | No (draw) |
| Leeds v Fulham | 3-0 | 0.45 / 0.30 / 0.25 | 1-1 | 4.1% | Yes |
| Man City v Hull | 2-1 | 0.51 / 0.27 / 0.22 | 1-1 | 9.5% | Yes |
| Liverpool v Tottenham | 2-1 | 0.58 / 0.23 / 0.19 | 1-1 | 9.9% | Yes |
| Nottm Forest v Everton | 2-1 | 0.42 / 0.31 / 0.28 | 1-1 | 8.4% | Yes |
| Brighton v Ipswich | 4-0 | 0.73 / 0.17 / 0.10 | 2-0 | 5.7% | Yes |
| Sunderland v Crystal Palace | 2-2 | 0.41 / 0.30 / 0.30 | 1-1 | 4.7% | No (draw) |
| Arsenal v Man United | 3-2 | 0.68 / 0.20 / 0.12 | 2-0 | 2.8% | Yes |
| Chelsea v Aston Villa | 0-2 | 0.44 / 0.24 / 0.32 | 1-1 | 4.1% | No |

"T-24h" is a time window, not an exact time: these records were made 9 to 24 hours before kickoff.

## Scores (T-24h, 10 matches, lower is better)

| Model | 1X2 log loss | 1X2 Brier | Over 2.5 log loss | Both teams to score log loss |
|---|---|---|---|---|
| naive | 1.014 | 0.608 | 0.618 | 0.644 |
| Poisson v1 | 0.895 | 0.528 | 0.766 | 0.699 |
| Dixon-Coles v1 | 0.896 | 0.531 | 0.765 | 0.693 |
| Elo v1 | 0.865 | 0.501 | 0.623 | 0.659 |
| Poisson v2.1 | 0.887 | 0.521 | 0.683 | 0.671 |
| Dixon-Coles v2.1 | 0.887 | 0.523 | 0.683 | 0.666 |
| Elo v2.1 | 0.879 | 0.512 | 0.629 | 0.664 |

T-72h scores are within 0.002 of these. T-3h records exist for only 2 of the 10 matches.

**Uncertainty.** The mean Dixon-Coles difference from naive is -0.118 with a standard error of
about 0.085 across matches, so chance alone could plausibly explain it. No interval is given: one
week is one block.

**Calibration, in aggregate only.** Ten matches are too few for a reliability curve. Summing the
Dixon-Coles v1 probabilities gives 5.4 home wins, 2.5 draws and 2.2 away wins expected; 6, 2 and 2
happened. It expected 2.87 goals per match; 3.40 were scored. It gave over 2.5 goals 54% on
average; it happened in 8 of 10.

**Live record so far (matchweeks 15 and 16, 20 matches, T-24h).** Dixon-Coles v1 0.909, Poisson v1
0.913, Elo v1 0.928, naive 1.054. The Dixon-Coles favourite won 12 of 20; always picking the home
side gives 10 of 20.

## How leakage was ruled out

1. The ledger's hash chain verifies (412 records, head `9426b720e458b6d1`).
2. For all 176 records on these fixtures, every input snapshot was observed before the forecast
   time, and the record was written before kickoff. Forecasts for later matches may use results
   already final by then, as intended.
3. **Independent replay.** The frozen v1 models were refitted with one strict cut-off, 24 hours
   before the first kickoff (18 December 12:30 UTC), so no matchweek 16 result was available to
   any forecast. The latest training match was on 14 December. Log loss: Dixon-Coles 0.895,
   Poisson 0.894, Elo 0.865, naive 1.014. No probability differs from the ledger by more than
   0.0023.

## Results sources

Scores come from football-data.org, as recorded by the ledger. All 10 match
[Football Web Pages](https://www.footballwebpages.co.uk/premier-league/fixtures-results) and
[SNA](https://sportnewsafrica.com/en/fixtures/premier-league/), read on 24 December 2026.
Arsenal 3-2 Manchester United is also in the
[Sky Sports report](https://www.skysports.com/football/arsenal-vs-manchester-united/report/559594).

## Found along the way

- **The PC is running older code.** Its ledger has no `candidate_v3_draw` records, although that
  shadow model merged on 17 December. Its trial has not started.
- **T-3h is still mostly missed** (2 of 10), because the hourly task has gaps on match days. The log
  shows no runs between 23:05 on 18 December and 23:05 on 19 December, PC local time.

## Not covered

No odds were available, so this says nothing about an edge over market prices. Line-ups and
injuries are not model inputs.

## Reproduce

Needs the owner's ledger, which is not in this repository.

```bash
uv run python scripts/review_past_forecasts.py --skip-retro --out build/mw16 \
    --ledger data/ledger/forecasts.jsonl --ledger-from 2026-12-19 --ledger-to 2026-12-21
```

This gives the score table. The strict replay was a one-off check and has no script here.
