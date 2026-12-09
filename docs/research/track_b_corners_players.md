# Track B: corners, shots and player-level data (read-only feasibility)

Date: 2026-12-09. Labels: **[VS]** verified sample (I fetched real data), **[VD]** verified docs/terms read, **[SEC]** secondary/unverified (search snippet, third-party article, or memory).
Network note: only raw.githubusercontent.com was reachable by curl. football-data.org, api-football.com, understat.com, fbref.com, football-data.co.uk, fotmob.com and figshare gave no response. Their claims below come from WebFetch/WebSearch summaries and are **[SEC]** unless stated. Nothing was signed up for or paid.

## Source comparison

| Source | Fields / coverage | Cost | Terms (automated access, redistribution, commercial) | Integration |
|---|---|---|---|---|
| **StatsBomb Open Data** (github.com/statsbomb/open-data) | Events (passes, shots with xG, corners as pass type, etc.), lineups (player, positions, cards), matches, some 360. **[VS]** `competitions.json` fetched: Premier League only 2015/16 and 2003/04 (Arsenal "Invincibles" only). La Liga 18 seasons (Messi-era Barcelona), Champions League 18, Women's leagues, World Cup, Euro. Event file 3754058 had 3,576 events (Pass, Carry, Pressure, Shot...) and shot objects. Lineup file has `player_id, player_name, jersey_number, country, cards, positions`. | Free | **[VS]** README: free for "research projects and genuine interest"; must credit StatsBomb and use their logo when publishing. Fits paper-only research. A `LICENSE.pdf` exists but I did not read it, so check it before any redistribution. | Easy (static JSON on GitHub). Coverage of current EPL is too thin for forecasting. |
| **football-data.org** | **[SEC]** Free tier: 12 competitions incl. PL, 10 calls/min, delayed scores/fixtures/tables, current season only. Lineups, subs, cards, squads, match stats (corners, shots) and history reportedly paid add-ons. Source is a competitor blog (TheStatsAPI), so weigh it accordingly. Injuries not mentioned. | Free tier EUR 0. Paid prices not found. | **[SEC]** Terms at api.football-data.org/register not read. | Easy REST. The free tier is not useful for this track. |
| **API-Football (api-sports.io)** | **[VD]** pricing page: Free 100 req/day, Pro 7,500, Ultra 75,000, Mega 150,000. Says "all plans include all competitions and endpoints". Page lists no prices. **[SEC]** The API has fixtures/statistics (corners, shots, SoT), lineups, players, and an injuries endpoint. Free-tier season limits were not confirmed on the page. | Free, no card. Paid prices unseen. | Terms not read. Redistribution and commercial limits unknown. | Easy REST. The most promising free option for a trial of corners/lineups/injuries, but check which seasons the free plan allows. |
| **Sportmonks** | **[VD]** Starter EUR 29/mo (5 leagues), Growth EUR 99, Pro EUR 249, Enterprise custom. 14-day trial. Page says all plans include lineups, fixture statistics, and "sidelined" (injuries/suspensions). Historical data is Enterprise-only on this page. A free tier exists but its limits are not described. | EUR 29+ per month | Terms not read. | Easy REST. Strongest on availability. The cost and the historical-data limit are the drawbacks. |
| **FBref** | **[VD/SEC]** Sports Reference removed Opta advanced data in Jan 2026 (Opta ended its feed and demanded deletion). Only basic stats remain. Reported by awfulannouncing.com, which I read. The Sports Reference blog itself I did not read. | Free | Scraping restricted. The Opta fallout makes this source unstable. | Do not build on it. |
| **soccerdata / worldfootballR** | **[SEC]** Scraper wrappers for FBref, Understat, FotMob, Sofascore, ESPN, football-data.co.uk, and others. The soccerdata README URL I guessed returned 404, so I did not verify it. | Free | They inherit each target site's terms. Automated scraping of these sites is generally disallowed or grey. | Avoid in production. FBref-dependent parts are likely broken. |
| **Understat** | **[SEC]** Shots with xG for top 6 leagues, roughly 2014/15 onward, plus player xG/xA. Site was unreachable and its terms were not read. | Free | Terms unverified. Treat scraping as not permitted. | Defer until the terms are read. |
| **Fotmob / Sofascore** | **[SEC]** Rich lineups, ratings, injuries via unofficial endpoints. Unreachable here. | Free (unofficial) | Typically forbid scraping. Unofficial APIs. | Do not use. |
| **Transfermarkt** | **[SEC]** Injury/suspension history, market values, squads. Scraping is against its terms. | Free | Not verified, expected to be restrictive. | Defer. Manual lookup only. |
| **Kaggle datasets** | **[SEC]** Various EPL match-stat and player datasets. Licences differ per dataset and often come from scraped sources. Not checked. | Free | Per-dataset. Check each licence. Provenance is often doubtful. | One-off imports only, after a licence check. |
| **Wyscout public dataset** (Pappalardo et al. 2019) | **[SEC]** Events for 2017/18 in 5 leagues plus Euro 2016 and World Cup 2018. CC BY 4.0 per the paper. Figshare was unreachable, so not verified. | Free | CC BY 4.0 (unverified here). Attribution required. | Single season only, so useful for modelling research, not for current forecasting. |
| **openfootball** | **[VS from project context]** CC0 results. Per-match goal scorers appear in the text format. No corners, shots, or lineups. | Free | CC0 | Already integrated. Could add scorers. |
| **Premier League official site** | **[SEC]** Has match stats and lineups. Its terms generally forbid scraping and there is no public API. | n/a | Not usable. | Do not use. |
| **football-data.co.uk** | **[SEC]** Per the brief: corners, shots, SoT, cards, referee, odds in CSVs, back to the 1990s for the EPL. Terms forbid automated collection. | Free | Manual download for private use only. | Manual drop-in file loader. |

## Findings on gaps

- No free, clearly licensed, bulk source covers current EPL corners and shots. The only reliable free path is the owner's manual football-data.co.uk download.
- StatsBomb open data is clean and permissively licensed for research, but has no useful EPL history.
- Player availability (injuries/suspensions) exists mainly in paid APIs (Sportmonks, and API-Football by its endpoint list). Free sources are scrapes with unclear terms.
- Historical player data is the hard part. Sportmonks historical access is Enterprise-only on its page, and API-Football's free plan seasons are unconfirmed.

## Ranked recommendation

**(a) Corners / shots**
1. Manual-import loader for owner-downloaded football-data.co.uk CSVs (local files only, no code that fetches them). Zero cost and the best history. Keep the files out of the repo to respect the terms.
2. Trial API-Football free plan (100 req/day) to test whether `fixtures/statistics` returns corners and shots for past EPL seasons. Do this only after the owner reads its terms and decides to sign up.
3. Defer Understat (xG) until its terms are read.

**(b) Lineups / minutes / goals / assists**
1. Extend the existing openfootball parser to capture goal scorers (CC0, free, no new dependency).
2. API-Football free plan, if the trial shows it exposes lineups and player stats for past seasons. This is the only candidate with both free access and these endpoints. I did not confirm the seasons.
3. StatsBomb open data for modelling experiments, not for live EPL forecasting.
4. Sportmonks Starter (EUR 29/mo) only if the API-Football trial is insufficient.

**(c) Player availability**
1. Sportmonks sidelined/injuries (paid, trial 14 days) or API-Football injuries endpoint. Try the API-Football free tier first.
2. Defer scraping Transfermarkt, Fotmob, Sofascore and FBref.

**Defer / avoid:** FBref and worldfootballR/soccerdata (Opta removal, scraping risk), Fotmob/Sofascore, the Premier League site, Kaggle (until per-dataset licences are checked), Wyscout (single season, not current).

## Open items to verify manually

1. API-Football terms and free-plan seasons, and football-data.org, Sportmonks and Understat terms.
2. StatsBomb `LICENSE.pdf` (not read).
3. Wyscout figshare licence.
4. The Sports Reference blog post on the Opta removal.

URLs: https://github.com/statsbomb/open-data, https://www.api-football.com/pricing, https://www.sportmonks.com/football-api/plans-pricing, https://www.thestatsapi.com/blog/football-data-org-free-tier-limits-2026, https://awfulannouncing.com/soccer/sports-reference-pulls-advanced-data-agreement-violation-dispute.html
