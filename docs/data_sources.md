# Data-source audit (M0)

Audit date: 2026-12-09. Every finding is labelled:

- **[sample]** confirmed by downloading and inspecting real files on 2026-12-09.
- **[docs]** taken from the provider's own documentation or web pages, not confirmed by a sample.
- **[unverified]** a claim we could not check; do not rely on it.

No real data is committed to this repository. Samples were inspected in a scratch directory and
discarded.

## Network status in M0

The M0 cloud session runs in an environment whose network policy allows only package registries
and GitHub. Requests to `www.football-data.co.uk` and `api.elections.kalshi.com` were refused by
the session's egress proxy (HTTP 403 at CONNECT) before reaching those sites; the same refusal
happened from the linked desktop VM. This is a policy block on our side, not a block by those
sites, and nothing was done to work around it. A personal environment named `notadegen` that
allows `football-data.co.uk`, `www.football-data.co.uk` and `api.elections.kalshi.com` was created
on 2026-12-09; the M0 session could not move onto it, so the next session must start there.

| Source | Sample retrieval | Blocked checks |
| --- | --- | --- |
| football-data.co.uk | **Blocked** (environment policy) | Field-by-season matrix, missingness, schema changes |
| openfootball football.json / champions-league | **Done** | none |
| StatsBomb open data | **Done** (metadata only) | none needed |
| Kalshi API | **Blocked** (environment policy) | Soccer series, contract types, history depth, liquidity |
| football-data.org API | Not attempted (needs an API key) | Rate limits, history depth |

## Summary

| Source | Role | Licence / redistribution | Decision |
| --- | --- | --- | --- |
| football-data.co.uk | Primary EPL results, stats, odds | Private individuals only; not for commercial or data-training use via bots/scrapers/AI **[docs]** | Use for private research after Asahi signs off; never commit or republish files |
| openfootball | Results cross-check; UCL results | CC0 **[sample: LICENSE.md]** | Use; validate, do not trust blindly |
| StatsBomb open data | Event-level research only | No redistribution, logo on published analysis **[sample: LICENSE.pdf]** | Not for baselines |
| football-data.org | Upcoming fixtures fallback (M3) | Account terms **[unverified]** | Evaluate in M3 |
| Kalshi | Paper-only price comparison (M4) | Data terms **[unverified]** | Evaluate in M4 |
| FBref | None | Advanced stats removed Jan 2026 **[docs]** | Not used |
| Understat | None | No published licence or API **[docs]** | Not used unless terms become clear |

---

## football-data.co.uk

- **Sample retrieval:** blocked by this environment (see above). `scripts/football_data_matrix.py`
  is ready to build the field-by-season matrix once the host is allowed and the terms question is
  answered; it is tested against synthetic CSVs only.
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
  products using automated bots, scrapers or AI **[docs]**. No redistribution licence. Our use is
  private, non-commercial research; raw files stay local and out of git. Automated download of a
  handful of CSVs needs Asahi's sign-off.
- **API limits and cost:** static CSV files, free; no API, no documented rate limit. We fetch one
  file at a time with a pause.
- **Integration complexity:** low (one CSV per league-season, header-driven parsing, team-name
  mapping, date formats `dd/mm/yy` and `dd/mm/yyyy`).
- **Fallback:** openfootball for results; no free fallback found for historical odds
  ([withqwerty/open-football](https://github.com/withqwerty/open-football) lists none better).

## openfootball (football.json and champions-league)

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
- **Use:** read-only, paper-only comparison. No orders, stakes or rankings.

## football-data.org

- **[docs]** Free tier lists Premier League and Champions League
  ([coverage](https://www.football-data.org/coverage)). Needs an API key (placeholder in
  `.env.example`). Rate limits and history depth **[unverified]**. Candidate for upcoming fixtures
  in M3.

## FBref and Understat

- FBref lost Opta advanced data in January 2026 and keeps basic stats only **[docs]**
  ([Awful Announcing](https://awfulannouncing.com/soccer/sports-reference-pulls-advanced-data-agreement-violation-dispute.html)).
- Understat has no published API or data licence **[docs]**; scraping tools exist but do not grant
  data rights. Not used.

---

## Existing projects reviewed

| Project | What it offers | Licence | Decision |
| --- | --- | --- | --- |
| [penaltyblog](https://penaltyblog.readthedocs.io/en/latest/models/overview.html) | Poisson, Dixon-Coles, bivariate Poisson, zero-inflated, negative binomial, Weibull-copula and Bayesian goal models; scrapers | **[unverified]** PyPI metadata (1.13.2) states no licence and no LICENSE file was found at the repo root | Reference implementation to cross-check our M2 fits; not a dependency until its licence is confirmed |
| [soccerdata](https://github.com/probberechts/soccerdata) | Scrapers for ClubElo, ESPN, FBref, football-data.co.uk, Sofascore, SoFIFA, Understat, WhoScored | Apache-2.0 **[sample: PyPI metadata]**; each site's terms still apply | Not used: our two sources are simple static files, and its scrapers target sites whose terms we have not accepted |
| [openfootball](https://github.com/openfootball) | Results datasets | CC0 | Used as data (above) |
| [StatsBomb open data](https://github.com/hudl/open-data) | Event data | Restrictive agreement | Research only |
| [withqwerty/open-football](https://github.com/withqwerty/open-football) | CC0 index of open football datasets and tools | CC0 (the list); linked resources carry their own licences | Used as a discovery checklist; it surfaced no better free EPL odds source |

What we build ourselves and why: a small header-driven loader per source, the canonical schema,
the snapshot store and the evaluation harness. These are small, and owning them keeps provenance
and as-of guarantees testable. Goal models will be written in M2 and checked against penaltyblog
on the same inputs rather than imported, unless its licence is confirmed and Asahi prefers to
depend on it.
