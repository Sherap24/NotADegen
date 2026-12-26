# NotADegen public forecast record

Premier League forecasts recorded before kickoff by an unattended job, and scored afterwards. Paper-only research: no bets, no betting advice.

## Upcoming matches

Dixon-Coles v1, latest forecast for each match.

| Kickoff (UTC) | Match | Home | Draw | Away |
| --- | --- | --- | --- | --- |
| 26 Dec 2026 12:30 | Aston Villa FC v Leeds United FC | 44% | 28% | 29% |
| 26 Dec 2026 15:00 | Everton FC v Sunderland AFC | 42% | 32% | 26% |
| 26 Dec 2026 15:00 | Fulham FC v Brighton & Hove Albion FC | 28% | 29% | 43% |
| 26 Dec 2026 15:00 | Ipswich Town FC v Brentford FC | 17% | 21% | 62% |
| 26 Dec 2026 15:00 | Tottenham Hotspur FC v AFC Bournemouth | 38% | 28% | 35% |
| 26 Dec 2026 17:30 | Hull City AFC v Liverpool FC | 37% | 29% | 33% |
| 26 Dec 2026 20:00 | Newcastle United FC v Manchester City FC | 28% | 25% | 46% |
| 27 Dec 2026 14:00 | Coventry City FC v Chelsea FC | 21% | 22% | 57% |
| 27 Dec 2026 16:30 | Manchester United FC v Nottingham Forest FC | 42% | 27% | 31% |
| 27 Dec 2026 19:00 | Crystal Palace FC v Arsenal FC | 15% | 23% | 62% |

## Scores so far

No forecast match has finished yet.

## Verdict so far

These intervals stay valid however often you look. The questions and settings were fixed on 2026-12-24, before any match here was scored.

| Question | Matches used | Log loss difference | Verdict |
| --- | --- | --- | --- |
| Dixon-Coles v1 against the league average | 0 finished | shown from 100 matches | **too early to say** |
| v4 average (trial) against Dixon-Coles v1 | 0 finished | shown from 100 matches | **too early to say** |

"Ahead" means a lower average log loss over the matches so far, beyond what luck explains. It says nothing about future matches. "Too early to say" does not mean the models are equal. The chance that either row is ever wrong is at most 5%. Uses the T-24h window only and updates every 10 matches. Method: `docs/sequential_verdict.md` on the main branch.

## Coverage

Every match has three windows: 72 to 24 hours, 24 to 3 hours, and the last 3 hours before kickoff. Missed windows are never filled in later.

| Window | Forecast | Some models abstained | All abstained | Missed |
| --- | --- | --- | --- | --- |
| T-24h | 1 | 0 | 0 | 0 |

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
