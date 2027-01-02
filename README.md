# NotADegen public forecast record

Premier League forecasts recorded before kickoff by an unattended job, and scored afterwards. Paper-only research: no bets, no betting advice.

## Upcoming matches

Dixon-Coles v1, latest forecast for each match.

| Kickoff (UTC) | Match | Home | Draw | Away |
| --- | --- | --- | --- | --- |
| 02 Jan 2027 12:30 | Brighton & Hove Albion FC v Manchester United FC | 54% | 25% | 22% |
| 02 Jan 2027 15:00 | Arsenal FC v Ipswich Town FC | 85% | 12% | 4% |
| 02 Jan 2027 15:00 | Brentford FC v Crystal Palace FC | 58% | 24% | 19% |
| 02 Jan 2027 15:00 | Liverpool FC v Coventry City FC | 79% | 14% | 8% |
| 02 Jan 2027 15:00 | Nottingham Forest FC v Fulham FC | 44% | 30% | 27% |
| 02 Jan 2027 15:00 | Sunderland AFC v Hull City AFC | 32% | 32% | 36% |
| 02 Jan 2027 17:30 | AFC Bournemouth v Aston Villa FC | 39% | 27% | 35% |
| 03 Jan 2027 14:00 | Chelsea FC v Newcastle United FC | 44% | 25% | 31% |
| 03 Jan 2027 16:30 | Manchester City FC v Tottenham Hotspur FC | 64% | 22% | 14% |

## Scores so far

Log loss on home/draw/away; lower is better. The difference is against the league-average model. Groups with different code versions are kept apart. Fewer than 100 matches is too few to rank models.

| Window | Code | Matches | Model | Log loss | Difference [95% interval] |
| --- | --- | --- | --- | --- | --- |
| T-24h | 18e4fe46 | 14 | average@candidate_v4_average | 0.964 | -0.183 |
| T-24h | 18e4fe46 | 14 | dixon_coles@baseline_v1 | 0.947 | -0.200 |
| T-24h | 18e4fe46 | 14 | dixon_coles@candidate_v3_draw | 0.946 | -0.201 |
| T-24h | 18e4fe46 | 14 | elo@baseline_v1 | 1.000 | -0.147 |
| T-24h | 18e4fe46 | 14 | naive@baseline_v1 | 1.147 | baseline |
| T-24h | 18e4fe46 | 14 | poisson@baseline_v1 | 0.956 | -0.191 |
| T-24h | bb53b646 | 7 | average@candidate_v4_average | 1.069 | -0.057 |
| T-24h | bb53b646 | 7 | dixon_coles@baseline_v1 | 1.074 | -0.051 |
| T-24h | bb53b646 | 7 | dixon_coles@candidate_v3_draw | 1.075 | -0.050 |
| T-24h | bb53b646 | 7 | elo@baseline_v1 | 1.064 | -0.061 |
| T-24h | bb53b646 | 7 | naive@baseline_v1 | 1.125 | baseline |
| T-24h | bb53b646 | 7 | poisson@baseline_v1 | 1.077 | -0.048 |
| T-3h | 18e4fe46 | 21 | average@candidate_v4_average | 0.998 | -0.140 |
| T-3h | 18e4fe46 | 21 | dixon_coles@baseline_v1 | 0.989 | -0.149 |
| T-3h | 18e4fe46 | 21 | dixon_coles@candidate_v3_draw | 0.989 | -0.150 |
| T-3h | 18e4fe46 | 21 | elo@baseline_v1 | 1.021 | -0.117 |
| T-3h | 18e4fe46 | 21 | naive@baseline_v1 | 1.139 | baseline |
| T-3h | 18e4fe46 | 21 | poisson@baseline_v1 | 0.996 | -0.143 |
| T-72h | 18e4fe46 | 11 | average@candidate_v4_average | 0.950 | -0.205 |
| T-72h | 18e4fe46 | 11 | dixon_coles@baseline_v1 | 0.945 | -0.210 |
| T-72h | 18e4fe46 | 11 | dixon_coles@candidate_v3_draw | 0.946 | -0.208 |
| T-72h | 18e4fe46 | 11 | elo@baseline_v1 | 0.966 | -0.189 |
| T-72h | 18e4fe46 | 11 | naive@baseline_v1 | 1.154 | baseline |
| T-72h | 18e4fe46 | 11 | poisson@baseline_v1 | 0.952 | -0.203 |
| T-72h | 9720c7da | 9 | dixon_coles@baseline_v1 | 0.994 | -0.104 |
| T-72h | 9720c7da | 9 | dixon_coles@candidate_v3_draw | 1.004 | -0.094 |
| T-72h | 9720c7da | 9 | elo@baseline_v1 | 1.021 | -0.076 |
| T-72h | 9720c7da | 9 | naive@baseline_v1 | 1.098 | baseline |
| T-72h | 9720c7da | 9 | poisson@baseline_v1 | 0.992 | -0.105 |
| T-72h | bb53b646 | 1 | average@candidate_v4_average | 1.533 | +0.179 |
| T-72h | bb53b646 | 1 | dixon_coles@baseline_v1 | 1.470 | +0.116 |
| T-72h | bb53b646 | 1 | dixon_coles@candidate_v3_draw | 1.351 | -0.003 |
| T-72h | bb53b646 | 1 | elo@baseline_v1 | 1.622 | +0.268 |
| T-72h | bb53b646 | 1 | naive@baseline_v1 | 1.354 | baseline |
| T-72h | bb53b646 | 1 | poisson@baseline_v1 | 1.547 | +0.193 |

## Verdict so far

These intervals stay valid however often you look. The questions and settings were fixed on 2026-12-24, before any match here was scored.

| Question | Matches used | Log loss difference | Verdict |
| --- | --- | --- | --- |
| Dixon-Coles v1 against the league average | 21 finished | shown from 100 matches | **too early to say** |
| v4 average (trial) against Dixon-Coles v1 | 21 finished | shown from 100 matches | **too early to say** |

"Ahead" means a lower average log loss over the matches so far, beyond what luck explains. It says nothing about future matches. "Too early to say" does not mean the models are equal. The chance that either row is ever wrong is at most 5%. Uses the T-24h window only and updates every 10 matches. Method: `docs/sequential_verdict.md` on the main branch.

## News agent trial

An AI agent reads team news and may move Dixon-Coles v1's home, draw and away chances by at most 5 points each, with sources. It is scored against the unchanged forecast on the same matches. So far it entered 0 of 0 possible matches that have kicked off and changed 0 of them. The verdict is shown from 100 finished matches.

Every entry and its sources are in `news_agent.jsonl`. The texts there are the AI's. Method: `docs/news_agent.md` on the main branch.

## Coverage

Every match has three windows: 72 to 24 hours, 24 to 3 hours, and the last 3 hours before kickoff. Missed windows are never filled in later.

| Window | Forecast | Some models abstained | All abstained | Missed |
| --- | --- | --- | --- | --- |
| T-72h | 21 | 0 | 0 | 0 |
| T-24h | 27 | 0 | 0 | 0 |
| T-3h | 21 | 0 | 0 | 0 |

## Season chances

`season.jsonl` holds one line a day with each club's simulated title, top-four and relegation chances. The method and its past accuracy are in `docs/season_simulator.md` on the main branch. `importance.json` ranks the next matches by how often their result alone changes the champion, the top four or the relegated clubs (`docs/match_importance.md`).

`fixtures.json` rates each club's coming matches for the FPL picks page (`docs/fpl_picks.md`).

## Every forecast

`forecasts.csv` opens in any spreadsheet. It has every forecast by every model, the time each was recorded and the hash of its line in `forecasts.jsonl`. `past.json` has the last forecast for each match that has kicked off. None is ever removed.

## Check it yourself

`forecasts.jsonl` is append-only and hash-chained. Each update is a commit that GitHub signed and dated. From a clone of the main branch, this checks the chain and that every forecast was published before its kickoff:

```bash
uv run python scripts/public_ledger.py verify
```

The method is in `docs/public_ledger.md` on the main branch.

Football data provided by the Football-Data.org API. Historical results: openfootball (CC0).
