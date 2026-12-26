# Data-source audit

M0 audit date: 2026-12-09; updated in M1 (same date). Every finding is labelled:

- **[sample]** confirmed by downloading and inspecting real files.
- **[docs]** taken from the provider's own documentation or web pages, not confirmed by a sample.
- **[unverified]** a claim we could not check; do not rely on it.

No real data is committed to this repository.

## M1 decisions

| Source | Role from M1 | Licence | Status |
| --- | --- | --- | --- |
| openfootball/england `1-premierleague.txt` | **Primary** EPL results 2000/01-2026/27 | CC0 **[sample: LICENSE.md]** | In use, pinned to commit `c889666` |
| openfootball/football.json `en.1.json` | Cross-source reconciliation 2010/11+ | CC0 **[sample]** | In use, pinned to commit `e0819dc` |
| openfootball/champions-league `cl.txt` | UEFA Champions League 2011/12-2025/26 (separate CL path, docs/champions_league.md) | CC0 **[sample: LICENSE.md]** | In use, pinned to commit `abfaedd` |
| football-data.co.uk | Optional reconciliation only, from files the owner downloads personally | Private individuals; excludes automated (bot, scraper, AI) collection for commercial or data-training products **[docs]** | **Not downloaded by this project.** `notadegen reconcile-football-data --dir` compares local files. `notadegen import-match-stats --dir` stores shots, corners, cards and odds in a separate research store under `data/` (docs/match_stats.md); nothing from them enters the canonical tables or models, or is committed or republished |
| Kalshi, football-data.org | M3/M4 | Unreviewed | Not used |

Why football-data.co.uk is not used automatically: its terms exclude automated and AI-driven
collection, and this pipeline is built and run by an AI agent. The owner's authorisation does not
override those terms. Its odds columns (the only free historical odds) therefore remain out of
scope until the owner downloads files personally; models do not need them.

Network in the M1 session: `raw.githubusercontent.com`, `www.football-data.co.uk` and PyPI were
refused by the session's egress policy; GitHub over git was allowed, so the CC0 openfootball
repositories were read from git clones at the pinned commits. CI fetches the same commits over
HTTPS and reproduces the identical content hash (see HANDOFF).

## M1 findings from the real files [sample]

- Every season 2000/01-2025/26: 380 fixtures, 20 clubs, each home/away pair once, no duplicate
  fixtures, every match with a full-time score and a kickoff time. 46 distinct clubs; club names
  in both sources map to one stable ID (FC/AFC affixes stripped).
- Half-time scores are missing for 3-11% of matches per season (`ht_missing` info issues).
- **Full-time scores: 6,130 of 6,130 shared matches agree** between the text and JSON sources
  (2010/11-2026/27).
- **JSON date defect:** 66 matches of the 2019/20 COVID restart are dated June-July *2019*
  instead of 2020 in `en.1.json`; the text source is correct. Rule: dates from the text source.
- **Text kickoff-time defect:** 23 kickoffs in the 2025/26 text file are in UTC (its
  `-full.txt` companion labels them `UTC+0`), e.g. Liverpool v Bournemouth 19:00 vs the real
  20:00 UK. Rule: kickoff time from the JSON where both sources share the date.
- **Kickoff time zone resolved:** times are UK local (Europe/London). All 14:00 kickoffs in
  2021/22 and 2024/25 fall on Sundays (the broadcast slot), final days kick off at 16:00, and
  spot checks match published UK kickoffs. 2000/01-2009/10 have one source only, so their times
  are unreconciled.
- **Freshness:** at the pinned commits the text file has 2026/27 results up to 2026-10-12 (60
  played) and the JSON up to 2026-09-20 (50). As of 2026-12-09, 80 past 2026/27 fixtures have no
  result in either source: openfootball is not a current-results source.
- Newer text files (2025/26 on) changed layout (`# Dates`, `▪ Regular Season - N`, goal-scorer
  notes); the parser handles both layouts and is tested on each.

## Network status in M0 (historical)

The M0 session's network policy allowed only package registries and GitHub. Requests to
`www.football-data.co.uk` and `api.elections.kalshi.com` were refused by the egress proxy
(HTTP 403 at CONNECT); nothing was done to work around it.

---

## football-data.co.uk

- **Sample retrieval:** not performed. `scripts/football_data_matrix.py` builds the
  field-by-season matrix from files the owner downloads personally (it no longer downloads).
- **Historical coverage [docs]** ([data page](https://football-data.co.uk/data),
  [downloads](https://football-data.co.uk/downloadm.php)):
  - EPL results from 1993/94 (full-time only in the earliest seasons).
  - Match statistics (shots, corners, fouls, offsides, cards, referee) from 2000/01 for major
    leagues.
  - Odds from up to 10 bookmakers from 2000/01; market average and maximum from 2005/06
    (Betbrain, then Oddsportal from 2019/20); Asian handicap from 2003/04 (EPL page).
  - Pinnacle closing 1X2 odds back to 2012/13.
  - Two odds sets (after market opening, and closing `C` columns) only from 2019/20; earlier
    seasons have only pre-closing odds.
  - The site warns Pinnacle odds are unreliable and out of date since 23 Jul 2025 and excludes
    them from average and maximum.
- **Fields [docs]** ([notes.txt](https://www.football-data.co.uk/notes.txt)): `Div, Date, Time,
  HomeTeam, AwayTeam, FTHG, FTAG, FTR, HTHG, HTAG, HTR, Referee, HS, AS, HST, AST, HC, AC, HF, AF,
  HY, AY, HR, AR`, xG columns where available, per-bookmaker 1X2, over/under 2.5 and Asian
  handicap prices, closing variants with a `C`.
- **Missingness:** **[unverified]**. Notes say some English yellow-card counts exclude the first
  yellow before a second-yellow red.
- **Schema changes [docs]:** columns are added and retired by season (retired bookmakers, the
  `Time` column, closing sets from 2019/20). The parser must read headers, never positions.
- **Update frequency [docs]:** page showed "Last updated: 07/12/26"; no stated schedule.
- **Data quality [docs]:** the publisher disclaims accuracy; Pinnacle warning above.
- **Licensing:** free, but "for private individuals" and not for commercial or data-training
  products using automated bots, scrapers or AI **[docs]**. No redistribution licence. Decision
  (M1): no automated download by this project; manual local reconciliation only.
- **API limits and cost:** static CSV files, free; no API, no documented rate limit. We fetch one
  file at a time with a pause.
- **Integration complexity:** low (one CSV per league-season, header-driven parsing, team-name
  mapping, date formats `dd/mm/yy` and `dd/mm/yyyy`).
- **Fallback:** openfootball for results; no free fallback found for historical odds
  ([withqwerty/open-football](https://github.com/withqwerty/open-football) lists none better).
- **Research import (2026-12-10):** `notadegen import-match-stats --dir <folder>` validates
  hand-downloaded PL files and stores the statistics and odds with per-row provenance in
  `data/research_stats/match_stats.csv`. That store is separate from every model input.
  Redistributed copies (datahub.io, GitHub mirrors) were checked and are derivatives of this
  source, not independently licensed. Details: docs/match_stats.md.

## openfootball (football.json and champions-league)

> **v1.0 note (2026-12-10).** football.json's master equals the pinned commit `e0819dc`, and all
> its 2026/27 domestic files end on 2026-09-20. CL v2's `elo_global` therefore abstains live
> (30-day freshness rule). A fresher free domestic feed is planned for v1.1.

- **Sample retrieval [sample]:** EPL `en.1.json` for 2010/11, 2024/25, 2025/26 and 2026/27; UCL
  `uefa.cl.json` 2024/25; UCL `cl.txt` 2024/25 and 2025/26; README and LICENSE.md.
- **Historical coverage:** EPL 2010/11 onward **[docs]**; UCL 2011/12 to 2025/26 **[docs]**. Each
  finished EPL season sampled has 380 matches; UCL 2024/25 and 2025/26 have 189 matches (144
  league phase, 16 playoff, 29 knockout) **[sample]**.
- **Fields [sample]:** `round, date, time, team1, team2, score{ht, ft, et, p}`. The text format
  also has scorers and minutes **[docs]**.
- **Missingness [sample]:** half-time scores missing for 25 of 380 matches in 2010/11 and 16 in
  2024/25; kickoff `time` present for every sampled match.
- **Schema changes [sample]:**
  - `score` is a dict in most seasons, but 27 matches in 2025/26 store a bare list `[h, a]`.
  - Club names gained an `FC` suffix over time ("Tottenham Hotspur" in 2010/11 vs
    "Tottenham Hotspur FC" later); UCL names carry a country code, e.g. "Arsenal FC (ENG)".
  - The `time` field has no time zone. Its convention is **[unverified]**: EPL 2024/25 lists 50
    kickoffs at 14:00 and 137 at 15:00, so whether all times are UK local must be checked against
    a second source before UTC conversion is trusted.
- **Update frequency [sample]:** the 2026/27 EPL file, fetched 2026-12-09, has scores only up to
  2026-09-20; fixtures dated from 2026-10-10 onward have none. It lags by more than two months,
  so it is not a current-results source.
- **Data quality [sample]:**
  - UCL 2024/25 JSON stores two round-of-16 shoot-outs as ties (`"p": [4, 4]`); the matching
    `cl.txt` says 1-4 and 2-4.
  - UCL 2024/25 JSON has an empty score for the final (31 May 2025); `cl.txt` has 5-0.
  - So the JSON export can disagree with the text source it is generated from. The parser
    validates phases and rejects tied shoot-outs (tested).
- **Licensing [sample]:** CC0 1.0 public domain dedication (champions-league LICENSE.md;
  football.json states CC0 **[docs]**). Redistribution allowed.
- **API limits and cost:** static files on GitHub, free.
- **Integration complexity:** low for JSON; medium for the richer `football.txt` format.
  `src/notadegen/ingest/openfootball.py` parses the JSON today.
- **Fallback:** football-data.co.uk (EPL); for UCL, parse `cl.txt` directly where the JSON is wrong.

## StatsBomb open data

- **Sample retrieval [sample]:** `competitions.json` and match lists.
- **Coverage [sample]:** 80 competition-seasons. Premier League: 2015/16 (380 matches) and
  2003/04. Champions League: 18 seasons listed, but those checked (2016/17, 2018/19) contain 1
  match each (the final).
- **Fields [docs]:** event-level data, lineups, 360 freeze frames for selected matches.
- **Licensing [sample: LICENSE.pdf]:** the user agreement forbids distributing or reproducing the
  data to third parties and commercial exploitation, requires the StatsBomb logo on published
  analysis, and asks users to register.
- **Decision:** too sparse for EPL or UCL baselines. Possible later use for event-model research,
  kept local only.

## Kalshi

- **Sample retrieval:** blocked (see above). Nothing here is confirmed by API inspection.
- **[docs]** Public market-data endpoints: historical trades require no authentication and page up
  to 1,000 results; settled markets and candlesticks move to `/historical/...` after a cutoff
  from `GET /historical/cutoff`
  ([historical data](https://docs.kalshi.com/getting_started/historical_data),
  [trades](https://docs.kalshi.com/api-reference/historical/get-historical-trades.md)).
- **[unverified]** Kalshi's EPL web page in early December 2026 showed a three-way result series
  `KXEPLGAME`; whether totals, BTTS or spreads exist, how far history goes, liquidity, fee formula
  and data terms all need checking in M4.
- **Update 2026-12-25:** public market data was read for result, total goals and both teams to score
  ([combos](combos.md)). The optional [price recorder](prices.md) never contacts Kalshi: it reads
  Kalshi's prices from The Odds API, on the owner's PC only.
- **Use:** read-only, for the owner's own decisions. No orders or stakes. Prices are never published.

## football-data.org

- **[docs]** Free tier lists Premier League and Champions League
  ([coverage](https://www.football-data.org/coverage)). Needs an API key (placeholder in
  `.env.example`).
- **[docs]** 10 requests per minute on the free plan ([policies](https://docs.football-data.org/general/v4/policies.html)).
- **Sprint 2:** adapter implemented (see [football_data_org.md](football_data_org.md)). It is
  tested only on synthetic files in the documented schema. **Live integration is unverified:**
  no API key yet, and this cloud session's proxy blocks `api.football-data.org`.
- History depth on the free tier is **[unverified]**; third-party sources say current season
  only.

## FBref and Understat

- FBref lost Opta advanced data in January 2026 and keeps basic stats only **[docs]**
  ([Awful Announcing](https://awfulannouncing.com/soccer/sports-reference-pulls-advanced-data-agreement-violation-dispute.html)).
- Understat has no published API or data licence **[docs]**; scraping tools exist but do not grant
  data rights. Not used.

---

## Existing projects reviewed

| Project | What it offers | Licence | Decision |
| --- | --- | --- | --- |
| [penaltyblog](https://github.com/martineastwood/penaltyblog) | Poisson, Dixon-Coles, bivariate Poisson, zero-inflated, negative binomial, Weibull-copula and Bayesian goal models; scrapers | **MIT [sample]**: the repository's `LICENCE` file (British spelling, which M0 missed), tag v1.13.2, commit `622b91f`; `pyproject.toml` declares `license-files = ["LICENCE"]` | Licence permits use. Not a dependency: our models are small, analytically differentiated and tested; penaltyblog remains a candidate cross-check |
| [soccerdata](https://github.com/probberechts/soccerdata) | Scrapers for ClubElo, ESPN, FBref, football-data.co.uk, Sofascore, SoFIFA, Understat, WhoScored | Apache-2.0 **[sample: PyPI metadata]**; each site's terms still apply | Not used: our two sources are simple static files, and its scrapers target sites whose terms we have not accepted |
| [openfootball](https://github.com/openfootball) | Results datasets | CC0 | Used as data (above) |
| [StatsBomb open data](https://github.com/hudl/open-data) | Event data | Restrictive agreement | Research only |
| [withqwerty/open-football](https://github.com/withqwerty/open-football) | CC0 index of open football datasets and tools | CC0 (the list); linked resources carry their own licences | Used as a discovery checklist; it surfaced no better free EPL odds source |

What we build ourselves and why: a small header-driven loader per source, the canonical schema,
the snapshot store and the evaluation harness. These are small, and owning them keeps provenance
and as-of guarantees testable. The M2 goal models are our own (analytic gradients, tested against
numerical gradients); penaltyblog (MIT) could be added later as an independent cross-check.
