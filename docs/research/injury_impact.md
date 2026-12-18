# Injuries and availability: sources, method and status (2026-12-16)

Question from the owner: track injuries, estimate how much each absence weakens a team, and show
the effect on upcoming fixtures, without ignoring it in match predictions.

Short answer: availability feeds a **labelled availability scenario** next to every forecast
(dashboard and CLI), built from source-linked items you import, sized from a published estimate.
**Backtest result (section 5b): on 2023/24 and 2024/25 Premier League injury lists it did not
improve the frozen models' 1X2 forecasts, as pre-registered or in the one pre-registered
refinement.** The scenario therefore stays a display aid that shows how much the listed
absences *could* matter; it is not a model input, and the frozen models and ledger are unchanged.

## 1. Sources checked (2026-12-16)

| Source | What it has | Terms (as read on 2026-12-16) | Decision |
| --- | --- | --- | --- |
| Premier League "Latest injury news" page (premierleague.com/en/latest-player-injuries) | Club-by-club list: player, injury, link to the club's own statement | Website terms: download/print for private and personal use; "creating a database ... that includes material downloaded or otherwise obtained from the Website" is not allowed; no commercial use | **Read by a person only**, to find the club's statement. Items are imported with the *club* page as the source. Never scraped or copied wholesale |
| Club official sites (team news, press conferences) | Confirmed absences, expected returns | Vary by club; individual facts with a link | **Primary source** for `confirmed` items |
| Fantasy Premier League API (`bootstrap-static`: status, news, chance of playing) | Daily availability flags for every player | FPL terms 28(d): you shall not "use automated systems to access the Game and extract information from the Game"; 29: the Premier League owns "any Game data" | **Not used.** Automated collection is forbidden |
| vaastav/Fantasy-Premier-League (GitHub) | Per-player, per-match minutes, starts and xG 2016/17-2025/26 (FPL-derived) | Repository code is MIT; the data is FPL Game data, which FPL terms 29 reserve to the Premier League | **Not used.** The MIT licence covers the code, not the Premier League's data |
| API-Football (api-sports.io) | `/injuries` (pre-match "missing" lists by fixture), `/fixtures/lineups`, per-match player stats | Free plan: 100 requests/day, all endpoints, "limited" seasons (not stated); no resale; publication needs rights-holder permission; betting/fantasy use may need extra licences | **Candidate for a backtest**, pending the owner's decision (needs a free account and key). Season coverage of the free plan is unverified |
| football-data.org (free tier) | No lineups, events or statistics (verified earlier, docs/football_data_org.md) | See docs/licensing.md | No availability data |
| Transfermarkt | Injury histories, market values | Terms not verified in this session; widely scraped by third parties | **Not used** |
| Sportmonks, Opta/Stats Perform | Lineups, injuries | Paid | Not used (ask before any paid service) |

## 2. How big is one absence? (published evidence)

- **Jedelhauser, Flepp & Franck (2023)**, *Journal of Sports Economics*,
  doi:10.1177/15270025231187880. Top five European leagues 2016/17-2018/19, 10,344 team
  performances, injuries from Transfermarkt, OLS on goal difference with team, season and round
  fixed effects. An injured player: **-0.138 goal difference per game (SE 0.061)**; injured
  "second-tier star" (top 5-20% by market value): -0.123 (SE 0.052); superstar (top 5%): -0.081
  (SE 0.076, not significant, not distinguishable from second-tier); other players: +0.002
  (no effect). This is the anchor of the prior below.
- **Arntzen & Hvattum (2021)**, *Statistical Modelling* 21(5), 449-470. Elo team ratings and
  plus-minus ratings of the *starting line-ups* each predict about equally well; using both is
  significantly better than either. Line-ups carry information that team ratings miss.
- **Gelade & Hvattum (2020)**, *Journal of Sports Analytics* 6(2). Line-up plus-minus models
  predict results; adding event statistics gives only marginal gains (quadratic loss 0.5704 to
  0.5688), and predictions from different variants correlate above 0.98.
- **Kharrat, McHale & Pena (2020)**, *European Journal of Operational Research* 283(2). Plus-minus
  ratings from 20,868 matches; their line-up model reached Brier 0.292 against 0.295 for
  bookmaker odds without the margin, i.e. close to the market.

Reading: absences matter mainly through *regular starters*; a single starter is worth roughly a
tenth of a goal of goal difference, with a wide interval; and markets already price line-ups,
so any edge from injuries alone should be expected to be small. Player-level ratings
(plus-minus) need historical line-ups, which no permitted free source provides here.

## 3. Method implemented (`src/notadegen/absences.py`)

Inputs: research items with `availability` (out, doubtful, available), `position`, and
`season_starts` / `team_matches_played` read from a cited stats page (`stats_source_url`).

| Step | Rule | Basis |
| --- | --- | --- |
| Size | Goal-difference loss = `start share x 0.12` (scenarios: low 0.02, central 0.12, high 0.26) | Jedelhauser et al. 2023: -0.138 +/- 1.96 x 0.061 gives about 0.02-0.26; -0.12 for second-tier stars. Start share replaces market value (assumption) |
| Doubtful | Weight 0.5 | Assumption |
| Position split (own attack / opponent attack) | GK 0/100, DEF 30/70, MID 50/50, FWD 70/30 | Assumption |
| Cap | Team total at most 0.5 goals | No published estimate covers many simultaneous absences |
| Freshness | News retrieved more than 10 days before kickoff is "stale" and not applied; an expected return on or before match day ends the absence; each player's latest item wins (`available` cancels) | Assumption |
| Timing | Only items retrieved *and imported* before the forecast time are used | Leakage guard |
| Apply | Tilt any model's score matrix, `P'[h,a] ~ P[h,a] x^h y^a`, to the new expected goals | Exactly a rate change for independent Poisson; keeps the Dixon-Coles low-score correction |
| Missing news | No items for a team = **"no availability data"**, not "full squad"; items without position or starts are "not quantified" and change nothing | Project rule: never invent availability |

Illustration (Poisson 1.5 v 1.1, home 46.4% / draw 25.8% / away 27.8%): one ever-present home
forward out moves the home win to 43.4% (range 45.9-39.9%); three ever-present midfielders out
move it to 37.7% (range 45.0-34.5%).

Relation to the forecast review (PR 2): the scenario moves expected goals only. It does not
address draw under-forecasting, and in matches with absences it may sharpen forecasts that were
already over-confident in 2025/26; that is why it stays a scenario until scored.

## 4. Where to see it

- Dashboard, **Upcoming fixtures -> Team news & research**: each side's applied, unquantified and
  stale items with links, and every model's 1X2 and expected goals unadjusted and in the three
  scenarios. The expander **Availability outlook** lists the net effect for every fixture in the
  window, which answers "how much it affects the upcoming fixtures".
- CLI: `uv run notadegen availability-outlook --days 14` (writes
  `data/reports/availability_outlook_PL.csv`).

## 5. Evaluation status

- **Backtest: not done.** It needs pre-match availability for past fixtures from a permitted
  source. Option on the table: a free API-Football key (owner's decision; season coverage of the
  free plan to be confirmed on first use).
- **Prospective scoring: ready.** `uv run notadegen availability-evaluate` re-scores every resolved
  ledger forecast whose fixture had at least one applied absence known (retrieved and imported)
  before that forecast's time, adjusted (central) against unadjusted, 1X2 log loss, bootstrap
  over fixtures. It reports "too few fixtures" below about 100 fixtures.
- Promotion rule (proposed): the adjustment becomes a candidate model only if the prospective
  difference is negative with a 95% interval below zero over at least 100 fixtures; the prior
  values are fixed now and are not to be tuned on the same data.

## 5b. Backtest on API-Football injury lists (2026-12-17)

Data: the owner's free API-Football plan (seasons 2022-2024 only; at most 3 pages per query, so
player statistics are fetched club by club). Pre-match injury lists ("Missing Fixture" = out,
"Questionable" = doubtful) for 2023/24, with each player's importance = his 2022/23 Premier League
starts / 38, which was known before 2023/24 began. Clubs and fixtures were matched to ours by
kickoff time with a one-to-one assignment: 20 of 20 clubs, 380 of 380 fixtures. 66% of listed
absences could be quantified (the rest had no 2022/23 Premier League starts: promoted squads and
new signings). Frozen Baseline v1 and v2.1, walk-forward T-24h, validation split; nothing was
tuned. Script: `scripts/backtest_availability.py`; raw data stays on the owner's PC.

Caveat: the provider gives no publication time for the lists and may revise them after kickoff.

**2023/24 results (1X2 log loss, adjusted minus unadjusted; negative = better; 95% interval
by week blocks):**

| Variant | Dixon-Coles v1 | Elo v1 | Poisson v1 | Naive |
| --- | --- | --- | --- | --- |
| Pre-registered prior, every listed absence (central) | +0.0002 [-0.0147, +0.0142] | +0.0011 [-0.0138, +0.0155] | -0.0001 [-0.0152, +0.0141] | +0.0146 [+0.0052, +0.0234] |
| Exploratory: only the first listed match of each absence | -0.0019 [-0.0070, +0.0037] | -0.0019 [-0.0072, +0.0035] | -0.0019 [-0.0071, +0.0035] | +0.0020 [-0.0013, +0.0053] |

v2.1 results are within 0.001 of v1. Reading:
- **As pre-registered, the adjustment adds nothing** over the team models in 2023/24. Lists are
  long (6.7 quantified absences per fixture on average, many of them long-term), so the 0.5 cap
  is often hit and the adjustment is mostly noise. Long absences are already reflected in a
  team's recent results, which the ratings have seen.
- Applied to the naive league-rate forecast it is clearly *worse*: big squads list more injured
  regulars, so absences counted without a strength model penalise strong teams.
- Counting an absence only on its **first** listed match (a *new* absence the ratings cannot yet
  know about) points the right way in every team model (about -0.002) but is not significant.
  The in-sample scale curve for this variant is flat between 1x and 2x the prior.

**Pre-registered confirmation (fixed 2026-12-17, before any 2024/25 data was read with player
importance):** on 2024/25, test the "first listed match only" variant with the unchanged prior
(central 0.12 per ever-present starter, doubtful 0.5, position split, cap 0.5), importance from
2023/24 starts. Primary metric: Dixon-Coles v1 1X2 log loss difference with a 95% week-block
interval. It supports the variant only if the interval is below zero; otherwise the scenario
stays a display aid and is not promoted. This is the only 2024/25 run planned.

**2024/25 confirmation (run once, 2026-12-18), "first listed match only", unchanged prior,
importance from 2023/24 starts:** 371 fixtures with lists, 252 with at least one applied absence,
67% of absences quantified (3 clubs' squads truncated by the free plan's 3-page cap: their
remaining players count as not quantified).

| Model | Unadjusted log loss | Central minus unadjusted [95%] | Low | High |
| --- | --- | --- | --- | --- |
| **Dixon-Coles v1 (primary)** | 0.9847 | **+0.0019 [-0.0023, +0.0061]** | +0.0002 | +0.0061 |
| Elo v1 | 0.9933 | +0.0023 [-0.0018, +0.0064] | +0.0003 | +0.0069 |
| Poisson v1 | 0.9847 | +0.0019 [-0.0023, +0.0061] | +0.0002 | +0.0061 |
| Elo v2.1 | 0.9805 | +0.0015 [-0.0027, +0.0056] | +0.0001 | +0.0051 |
| Naive | 1.0811 | +0.0048 [+0.0015, +0.0081] | +0.0007 | +0.0116 |

**Verdict: not supported.** The interval is not below zero, and the point estimate is slightly
worse; larger effect sizes are worse in every model. Per the pre-registration the scenario is not
promoted and no further 2024/25 variants will be tried.

What this means:
- With these lists and this importance proxy, the team ratings already carry what injuries add
  at T-24h. That fits the literature (an absent starter is worth about a tenth of a goal, and
  line-up effects are small next to team strength) and the market's known speed on team news.
- It does not show injuries are irrelevant. Limits: provider lists of unknown timing and
  quality; importance from last season's starts misses a third of absences (promoted squads,
  new signings); no information about *who replaces* the player; T-24h, not the confirmed line-up
  an hour before kickoff.
- Most promising next step, if pursued: confirmed starting line-ups at T-1h with player ratings
  (Arntzen & Hvattum 2021), which needs a line-up source (API-Football `/fixtures/lineups`, one
  request per fixture, about 8 days of the free quota per season).

## 6. Collecting availability items

Template and fields: docs/research_import.md. Suggested routine before each matchday: from each
club's official team news (the Premier League injury page links to them), one item per player
who is out or doubtful, with `position`, and starts / league matches read from a stats page you
cite. Use `confirmed` only for official club or league statements.
