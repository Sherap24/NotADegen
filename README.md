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

## Coverage

Every match has three windows: 72 to 24 hours, 24 to 3 hours, and the last 3 hours before kickoff. Missed windows are never filled in later.

No window has closed since the record started.

## Season chances

`season.jsonl` holds one line a day with each club's simulated title, top-four and relegation chances. The method and its past accuracy are in `docs/season_simulator.md` on the main branch.

## Check it yourself

`forecasts.jsonl` is append-only and hash-chained. Each update is a commit that GitHub signed and dated. From a clone of the main branch, this checks the chain and that every forecast was published before its kickoff:

```bash
uv run python scripts/public_ledger.py verify
```

The method is in `docs/public_ledger.md` on the main branch.

Football data provided by the Football-Data.org API. Historical results: openfootball (CC0).
