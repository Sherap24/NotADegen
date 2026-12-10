# Richer statistics: verified coverage and the next checks (Sprint 3)

Goal: shots, corners, lineups and player data, preferring free and legal sources. This updates
track B (`track_b_corners_players.md`). Nothing has been integrated into any model.

## What is verified

| Source | Shots / corners | Lineups / players | Licence / terms | Status |
|---|---|---|---|---|
| openfootball (PL, CL) | No | No. Goal scorers are in the newer text files (2025/26 on for the PL) but are not parsed | CC0 | Verified in the files |
| StatsBomb open data | Yes (event level) | Yes | Research use with attribution (README read; LICENSE.pdf not read) | Verified: only 2 PL seasons, so it does not support current PL forecasting |
| football-data.co.uk CSVs | Yes: `HS AS HST AST HC AC` plus fouls and cards, PL back to the 2000s | No | Private use; automated collection excluded | Not fetched by this project. `scripts/football_data_matrix.py` measures column coverage per season in files the owner downloads by hand; `import-match-stats` stores them for research (docs/match_stats.md) |
| football-data.org (free plan) | **No** (verified) | **No** lineups, goals, bookings or substitutions (verified) | Terms not read | Owner's `probe-fields` run, 2026-12-10: only half-time score, referees and odds come back |

## Secondary claims, not verified

- A September 2026 [dev.to survey](https://dev.to/leomarsh886/a-survey-of-public-apis-for-building-a-football-live-score-site-in-2026-part-3-football-data-api-16hi)
  describes football-data.org's plans this way:
  - Free: 12 competitions, delayed scores.
  - Deep Data option (EUR 29): lineups, substitutions, scorers, bookings and squads.
  - Odds and detailed statistics: EUR 15 add-ons that require a paid plan.
- [TheStatsAPI](https://www.thestatsapi.com/blog/football-data-org-free-tier-limits-2026) says much
  the same. It is a competitor, so its claims are weighted accordingly.
- [API-Football](https://api-football.com) lists a free plan of 100 requests a day with "access
  to the entire API". It does not say which seasons the free plan covers, and its terms page could
  not be fetched.

## Recommended order (no cost, no new dependency)

1. **Done (2026-12-10):** the owner's `probe-fields` run confirmed the free plan has no lineups,
   events or statistics. Getting them from football-data.org needs a paid add-on, which is the
   owner's decision.
2. **Optional: football-data.co.uk.** If you download PL season CSVs by hand, run
   `uv run python scripts/football_data_matrix.py --dir <folder>`. It gives verified shots and
   corners coverage by season. A model experiment would read the files locally and never commit
   them. This is the only free path to historical shots and corners that has been identified.
   **Built (2026-12-10):** `notadegen import-match-stats --dir <folder>` imports them into a
   research store with validation, and `scripts/experiment_shot_ratings.py` runs a GAP-style
   shot-rating totals experiment on the dev split (docs/match_stats.md). No real files have been
   imported yet, so no results exist. A recheck on 2026-12-10 found no other free source,
   licensed by its rights holder, with more PL shots or corners coverage. The datahub.io and
   GitHub copies are football-data.co.uk derivatives.
3. **Goal scorers from openfootball (CC0).** A parser extension is possible for recent seasons
   only. Its value for team-level forecasting is low.
4. **Paid options** need an owner decision: football-data.org Deep Data, a Sportmonks trial, or an
   API-Football paid plan. Their terms must be read first.

No fabricated or estimated player, lineup or injury data is used anywhere. Absent data stays
absent.
