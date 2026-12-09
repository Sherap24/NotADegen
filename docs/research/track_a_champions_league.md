# Track A: Champions League and Big-5 expansion (read-only feasibility)

Labels: **VS** = verified sample (I fetched real data), **VD** = verified docs, **SU** = secondary/unverified. Network note: this sandbox blocked clubelo.com, api.clubelo.com, api.football-data.org, football-data.org, fbref.com, transfermarkt, kaggle, wikidata and wikipedia (HTTP 403 from the proxy). Anything about those hosts is not first-hand unless stated. raw.githubusercontent.com worked. api.github.com did not (directory listings unavailable, so seasons were found by probing URLs).

## 1. Data sources

| Source | Coverage | Licence / terms | Update | Cost / access | Label |
|---|---|---|---|---|---|
| openfootball/champions-league (`{season}/cl.txt`, Football.TXT) | UCL **2011-12 to 2025-26** (cl.txt returned 200 for each; 2010-11 and 2009-10 returned 404). Europa League el.txt: 2020-21 to 2024-25 (200); 2011-12 to 2019-20 returned 404; 2025-26 returned 404. Conference League conf.txt: 2024-25 returned 200. | CC0 (LICENSE.md fetched) | Repo is maintained. 2025-26 file exists (dated through May 2026) | Free, raw HTTPS | VS |
| openfootball/football.json (`{season}/en.1.json`) | The same JSON shape already used for the EPL. I saw 2024-25 `en.1.json` (name, matches[round, date, time, team1, team2, score.ht/ft]). Other leagues' file names (es.1, de.1, it.1, fr.1) and season ranges not checked. | CC0 (SU for this repo; same project) | per season | Free | VS for the format |
| openfootball/europe, /deutschland, /espana, /italy etc. | The europe README lists many leagues. I did not verify Big-5 depth. | CC0 | varies | Free | VS (README only) |
| football-data.org v4 | Free tier: registered key at 10 requests/min (VD, docs.football-data.org/general/v4/policies.html). A third-party article lists 12 competitions (UCL, PL, La Liga, Bundesliga, Serie A, Ligue 1, Eredivisie, Primeira Liga, Championship, Brasileirao A, World Cup, Euros) and says free history is the current season only, with scores delayed (SU, thestatsapi.com). The official page did not state competitions, history depth or attribution terms. | Not verified. The ToS and attribution are not on the policies page | live | Free key. A history package is paid | VD/SU |
| ClubElo (api.clubelo.com) | Daily Elo for European clubs. Per-team history (`/Barcelona`) and all teams on a date (`/YYYY-MM-DD`) return CSV. Columns: rank, team, country, level, elo, from, to (SU, soccerdata and penaltyblog docs). Blocked here. No terms found. | **Unknown.** Neither doc page mentions terms or rate limits. Check clubelo.com directly and email the maintainer before redistributing. | daily | Free CSV | SU |
| FBref | **Correction to the brief: Opta advanced data was removed on 20 Jan 2026, not 2025.** Opta terminated the feed and required deletion. Basic stats stay (awfulannouncing.com article, SU, one outlet). Do not build on FBref advanced stats or worldfootballR advanced tables. Basic match results may still work, but scraping needs a ToS check. | Sports Reference ToS (not read) | n/a | n/a | SU |
| Transfermarkt | Squad values and transfers. No official API. | Scraping is restricted by its ToS (SU, not read). Kaggle/GitHub mirrors have unclear licences. | n/a | n/a | SU |
| football-data.co.uk (not in brief) | Big-5 results and odds CSVs back to the 1990s. Not fetched (host blocked) | Free for personal use (SU). Contains bookmaker odds, which a paper-only platform could use as a benchmark | per season | Free CSV | SU |
| Kaggle sets | Not fetched. Licences vary per set, so check each one. | | | | SU |

**VS: openfootball UCL format.** Group and league rows look like `Real Madrid CF (ESP) v VfB Stuttgart (GER) 3-1 (0-0)`. Team names carry an (ISO-ish country code) suffix. 2024-25 header: `Teams 36, Matches 189, Stages League (144) Playoffs (16) Finals (29)`. Stage headers: `▪ League, Matchday 1`, `▪ Playoffs, Matchday 1`, `▪ Finals, Round of 16`, `Quarterfinals`, `Semifinals`, `Final`. In 2021-22, extra time appears as `2-3 a.e.t. (1-3, 0-1)`, where the parentheses hold the halftime score and the first-leg score (my reading, not confirmed against a spec). Team names are not uniform across seasons: 2021-22 uses `Real Madrid (ESP)`, 2024-25 uses `Real Madrid CF (ESP)`. 2023-24 has no knockout aggregate column in what I saw. Penalty shoot-out outcomes were not found in the lines I grepped, so advancement may have to be derived or filled from a second source.

## 2. Team identity

- Sources disagree on names (VS: `Club Atlético de Madrid (ESP)` and `Real Madrid (ESP)` vs `Real Madrid CF (ESP)` inside openfootball alone; ClubElo uses short English names such as "Barcelona" (SU); football-data.org uses numeric team ids plus name, shortName and tla (SU)).
- Recommendation: an internal `team` table with a surrogate id and a `team_alias(source, source_name, valid_from, valid_to)` table. Optionally store a Wikidata QID, a football-data.org id and a ClubElo name per team as alternate keys. Wikidata was blocked here, so QID lookups are unverified.
- Rules: normalise by stripping the "(XXX)" country suffix, accents and "FC/CF". Seed the mapping manually (about 150 clubs cover UCL 2011-26 plus the Big-5 top flights), then fail loudly on any unmapped name. Keep the country code as a disambiguation key. Treat the club as the entity and do not split it on renames. Handle relegation by league-membership rows keyed on season, not on the team.
- Competition-agnostic: one `team_id` appears in the league, UCL, UEL and UECL.

## 3. Cross-league strength methodology (all SU: from memory, not fetched; 538 methodology URL redirected away, so unverified)

- **ClubElo**: a single Elo scale, with no league term. Inter-league matches (UEFA competitions, friendlies) transfer rating points between leagues, so league strength emerges from results. Home advantage is a fixed offset, and goal-difference scaling is used.
- **FiveThirtyEight SPI** (Silver/Boice, 2016 methodology): offensive and defensive ratings per team. Matches against clubs from other leagues anchor the leagues, so one global scale. FiveThirtyEight shut down in March 2025 (SU), so SPI is no longer a live data source.
- **Opta Power Rankings**: a 0-100 scale across leagues. The publicly described method uses an Elo-like strength with league-strength adjustment (SU, details not verified).
- **Academic work** (check titles and years before citing):
  - Dixon & Coles (1997), Applied Statistics 46(2): the base model.
  - Maher (1982): the Poisson attack/defence model.
  - Koopman & Lit (2015), JRSS-A: a dynamic bivariate Poisson model for the EPL.
  - Hvattum & Arntzen (2010), Int. J. Forecasting: Elo as a forecaster.
  - Baio & Blangiardo (2010), J. Applied Statistics: Bayesian hierarchical football model.
  - Ley, Van de Wiele & Van Eetvelde (2019), Statistical Modelling: compare Poisson variants.
  - Constantinou & Fenton (2012): pi-ratings.
  - Cross-league and hierarchical priors are less standard; the approach is usually the one below.
- **Practical design for NotADegen**: either (a) one global Elo/Dixon-Coles fit with a **per-league offset** `delta_L` on team strength, estimated from UEFA matches and tied together by a hierarchical prior (`team ~ N(delta_league, sigma^2)`), or (b) ratings per league plus a bridge only for UEFA matches. Option (a) needs the Big-5 data and the UEFA matches in one fit, and it needs a team-to-league membership table.

## 4. UCL rules (SU: from general knowledge; not checked against UEFA regulations)

- **2024-25 onward**: one league phase of 36 teams, 8 matches each against 8 different opponents (4 home, 4 away). Ranks 1-8 go to the round of 16. Ranks 9-24 play a two-legged playoff for the other 8 slots. Ranks 25-36 are out. Verified in the data: 144 league matches (36 x 8 / 2), 16 playoff matches, 29 final-stage matches (VS). The same format applies to UEL and UECL, with 36 teams and 189 matches (VS for el.txt 2024-25).
- **Knockouts**: two legs, with the away goals rule abolished from 2021-22 (SU). If aggregate is level, 30 minutes of extra time follow the second leg, then penalties. The final is a single match at a neutral venue.
- **Modelling**: store a match's 90-minute score (the market-style result) separately from advancement. Fields: `score_90`, `score_et` (optional), `pens` (optional), `leg`, `tie_id`, `neutral_venue` (final), `stage`. Fit goals models on 90-minute data only (extra time distorts goals-per-match). Simulate ties for advancement: leg 1 + leg 2 with the carried aggregate, then an extra-time process (about 1/3 of 90-minute rates) and a penalty coin-flip with a small skill parameter. Remove home advantage for the final. The league-phase table needs a tie-break (points, goal difference, goals scored, away goals and so on) before the seeding and playoff simulation.
- The football-data.org score object is believed to contain fullTime, halfTime, regularTime, extraTime and penalties, so it should cover this (SU, not verified).

## 5. Recommendation: minimal free path

1. **Ingest openfootball CC0 files only.** UCL `2011-12..2025-26/cl.txt` plus Big-5 league files from the openfootball repos or football.json. Write a Football.TXT parser for the cl.txt line format above, because it differs from the JSON the EPL path uses. Verify each Big-5 repo's season range first (not done here).
2. **Add a `team` + `team_alias` table** and a manual seed mapping. Fail the build on unmapped names.
3. **Extend the schema**: `competition`, `stage`, `leg`, `tie_id`, `neutral`, `score_90`, `score_et`, `pens`, plus `league_membership(team, season, league)`.
4. **Model**: fit a global Dixon-Coles or Elo on 90-minute results with league offsets learned from the UEFA matches; add an advancement simulator for knockouts. Use league-phase tables for the standings simulation.
5. **Optional later**: ClubElo ratings as a benchmark and prior, but only after the terms are confirmed. Use the football-data.org free key (10 req/min) for **live fixtures only**, not for history.

**Risks**
- Historical depth is limited: UCL data starts in 2011-12, UEL and UECL data is thinner than that, and Big-5 depth is unchecked.
- Penalty and extra-time details may be missing or inconsistent in the text files.
- Name drift between seasons.
- The football-data.org free tier may not give history and its terms/attribution are unverified.
- ClubElo has unknown terms.
- FBref advanced data is gone (Jan 2026), so an xG-based model is not a free option.
- Cross-league offsets are weakly identified: few inter-league games per season, so use shrinkage.
- Parsing the Football.TXT free-text layout by regex is fragile.

Sources: https://github.com/openfootball/champions-league, https://raw.githubusercontent.com/openfootball/champions-league/master/2024-25/cl.txt, https://raw.githubusercontent.com/openfootball/champions-league/master/LICENSE.md, https://raw.githubusercontent.com/openfootball/football.json/master/2024-25/en.1.json, https://docs.football-data.org/general/v4/policies.html, https://www.thestatsapi.com/blog/football-data-org-free-tier-limits-2026, https://awfulannouncing.com/soccer/sports-reference-pulls-advanced-data-agreement-violation-dispute.html, https://soccerdata.readthedocs.io/en/latest/datasources/ClubElo.html, https://penaltyblog.readthedocs.io/en/master/scrapers/clubelo.html
