# NotADegen public forecast record

Premier League forecasts recorded before kickoff by an unattended job, and scored afterwards. Paper-only research: no bets, no betting advice.

## Upcoming matches

Dixon-Coles v1, latest forecast for each match.

| Kickoff (UTC) | Match | Home | Draw | Away |
| --- | --- | --- | --- | --- |
| 26 Dec 2026 20:00 | Newcastle United FC v Manchester City FC | 29% | 25% | 46% |
| 27 Dec 2026 14:00 | Coventry City FC v Chelsea FC | 21% | 22% | 57% |
| 27 Dec 2026 16:30 | Manchester United FC v Nottingham Forest FC | 43% | 27% | 31% |
| 27 Dec 2026 19:00 | Crystal Palace FC v Arsenal FC | 15% | 23% | 62% |
| 29 Dec 2026 19:30 | Hull City AFC v Leeds United FC | 44% | 31% | 25% |
| 29 Dec 2026 19:30 | Tottenham Hotspur FC v Brighton & Hove Albion FC | 29% | 28% | 44% |

## Scores so far

Log loss on home/draw/away; lower is better. The difference is against the league-average model. Groups with different code versions are kept apart. Fewer than 100 matches is too few to rank models.

| Window | Code | Matches | Model | Log loss | Difference [95% interval] |
| --- | --- | --- | --- | --- | --- |
| T-24h | bb53b646 | 5 | average@candidate_v4_average | 1.078 | +0.004 |
| T-24h | bb53b646 | 5 | dixon_coles@baseline_v1 | 1.105 | +0.032 |
| T-24h | bb53b646 | 5 | dixon_coles@candidate_v3_draw | 1.119 | +0.046 |
| T-24h | bb53b646 | 5 | elo@baseline_v1 | 1.062 | -0.012 |
| T-24h | bb53b646 | 5 | naive@baseline_v1 | 1.074 | baseline |
| T-24h | bb53b646 | 5 | poisson@baseline_v1 | 1.096 | +0.022 |
| T-3h | 18e4fe46 | 5 | average@candidate_v4_average | 1.078 | +0.004 |
| T-3h | 18e4fe46 | 5 | dixon_coles@baseline_v1 | 1.105 | +0.031 |
| T-3h | 18e4fe46 | 5 | dixon_coles@candidate_v3_draw | 1.119 | +0.045 |
| T-3h | 18e4fe46 | 5 | elo@baseline_v1 | 1.062 | -0.012 |
| T-3h | 18e4fe46 | 5 | naive@baseline_v1 | 1.074 | baseline |
| T-3h | 18e4fe46 | 5 | poisson@baseline_v1 | 1.096 | +0.022 |
| T-72h | 9720c7da | 5 | dixon_coles@baseline_v1 | 1.105 | +0.032 |
| T-72h | 9720c7da | 5 | dixon_coles@candidate_v3_draw | 1.120 | +0.046 |
| T-72h | 9720c7da | 5 | elo@baseline_v1 | 1.062 | -0.011 |
| T-72h | 9720c7da | 5 | naive@baseline_v1 | 1.073 | baseline |
| T-72h | 9720c7da | 5 | poisson@baseline_v1 | 1.096 | +0.023 |
| T-72h | bb53b646 | 5 | average@candidate_v4_average | 1.078 | baseline |

## Verdict so far

These intervals stay valid however often you look. The questions and settings were fixed on 2026-12-24, before any match here was scored.

| Question | Matches used | Log loss difference | Verdict |
| --- | --- | --- | --- |
| Dixon-Coles v1 against the league average | 5 finished | shown from 100 matches | **too early to say** |
| v4 average (trial) against Dixon-Coles v1 | 5 finished | shown from 100 matches | **too early to say** |

"Ahead" means a lower average log loss over the matches so far, beyond what luck explains. It says nothing about future matches. "Too early to say" does not mean the models are equal. The chance that either row is ever wrong is at most 5%. Uses the T-24h window only and updates every 10 matches. Method: `docs/sequential_verdict.md` on the main branch.

## Coverage

Every match has three windows: 72 to 24 hours, 24 to 3 hours, and the last 3 hours before kickoff. Missed windows are never filled in later.

| Window | Forecast | Some models abstained | All abstained | Missed |
| --- | --- | --- | --- | --- |
| T-72h | 3 | 0 | 0 | 0 |
| T-24h | 7 | 0 | 0 | 0 |
| T-3h | 6 | 0 | 0 | 0 |

## Season chances

`season.jsonl` holds one line a day with each club's simulated title, top-four and relegation chances. The method and its past accuracy are in `docs/season_simulator.md` on the main branch. `importance.json` ranks the next matches by how often their result alone changes the champion, the top four or the relegated clubs (`docs/match_importance.md`).

`fixtures.json` rates each club's coming matches for the FPL picks page (`docs/fpl_picks.md`).

## Check it yourself

`forecasts.jsonl` is append-only and hash-chained. Each update is a commit that GitHub signed and dated. From a clone of the main branch, this checks the chain and that every forecast was published before its kickoff:

```bash
uv run python scripts/public_ledger.py verify
```

The method is in `docs/public_ledger.md` on the main branch.

Football data provided by the Football-Data.org API. Historical results: openfootball (CC0).
