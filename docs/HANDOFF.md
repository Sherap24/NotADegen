# Handoff: NotADegen v1.0

Date: 2026-12-10. Released to `main` through [PR 1](https://github.com/Sherap24/NotADegen/pull/1)
after the owner's final validation and approval. Earlier handoffs (M1/M2, Sprint 2, Sprint 3)
are in the pre-release branch history of PR 1 (commits `418d999` and `396c062`).

Scope: analytics. Nothing in the code places wagers, executes orders or sizes stakes. Since 2026-12-25 the
owner allows ranked combos that inform their own decisions.

## README and live page for recruiters (2026-12-29)

- The MCP server is now the README's first section, with a replay of a real session ([text](mcp_server.md#recorded-session)). The live page's header
  names the owner and links to their homepage. The owner doesn't want the pages to announce what the project doesn't do.
- The owner chose to remove the odds comparison line from the README. The front page's copy of it went too.
- **Next:** the portfolio serves its own copy of `site/`, so it needs the same edits in the Website repository.

## Milestone 5, part 2: news agent (first entries 2027-01-02)

An AI agent may move Dixon-Coles v1's home, draw and away chances by at most 5 points, with sources. It is
scored live against the unchanged forecast: [news_agent.md](news_agent.md).

- The agent only proposes, on the `news-agent` branch. The public job checks the rules and writes
  `news_agent.jsonl` on the `ledger` branch. Model forecasts and the code fingerprint are unchanged.
- The scoring rule was fixed before any entry: first shown at 100 matches, a claim at 20 to 1.
- Two unpublished practice runs (29 and 30 December), then 7 published entries for 2 January 2027. The
  public job recorded all 7, and `public_ledger.py verify` passes.
- **Next:** the owner decides whether it runs daily. Until then every published run needs their approval.
  It uses their Claude plan. Expect "too early to say" this season.

## Milestone 5, part 1: MCP server (merged 2026-12-27)

The owner chose an MCP server first, then a news agent scored on live matches. The Bayesian model waits.

- `mcp_server/server.py` answers questions from the public ledger, read-only: [mcp_server.md](mcp_server.md).
- `mcp` is a development dependency, for the tests. Forecast code and the code fingerprint are unchanged.
- Claude Sonnet got 20 of 20 test questions right in one run on the owner's PC (2026-12-27).

## Agent workflow for combos (2026-12-25, rebuilt 2026-12-26)

- `/kalshi-combos` in Claude Code: an orchestrator, a news researcher per match and an independent reviewer.
  Code sets every number: `src/notadegen/combos.py` and `bookmaker_lines.py`, method in [combos.md](combos.md).
- **Kalshi's data terms bar AI use**, so the Kalshi reader was removed. The owner chose bookmaker prices from The
  Odds API. The workflow gives the most to pay, and the owner compares it with Kalshi in the app.
- Checked on past seasons: legs of one match must be priced together, not multiplied. **No edge is shown.**
- Forecast code, configs, ledger and the code fingerprint are unchanged.
- **Not run on real bookmaker prices yet.** Owner action: add the free key ([prices.md](prices.md)) and run it once.
- **Next:** save each highest price and score it after the match, before trusting any of them.

## Private price recorder (2026-12-25)

The owner chose this after the edge research. Setup, rules and limits: [prices.md](prices.md).

- `src/notadegen/prices.py` saves Kalshi and bookmaker prices from The Odds API at four times before each
  match. `src/notadegen/paper_prices.py` scores paper trades against the close. It places no orders.
- The rules (`paper_v1`) were fixed before any price was recorded. Don't change them once recording starts.
- Prices stay in `data/prices/` on the owner's PC. Never commit, publish or paste them anywhere.
- Models, configs, the ledger and the code fingerprint are unchanged.
- **Not checked yet:** a real answer from The Odds API. This includes whether it lists Kalshi for the Premier
  League and whether its Kalshi prices already include the fee.
- **Owner action:** the setup steps in prices.md, starting with `prices-check`.

## What users of similar products ask for (2026-12-25)

The owner asked for research on competitors and their bad reviews, and for the free fixes. Findings and sources:
[similar_products_2026-12.md](research/similar_products_2026-12.md).

- **Live page:** past forecasts stay listed, each match says why, visitors can follow one club, every forecast can
  be downloaded, and a warning shows when the season chances are over 36 hours old.
- **Public job:** `src/notadegen/record.py` adds `past.json` and `forecasts.csv` and gives `upcoming.json` its reasons.
  They come from the ledger; nothing is forecast again. A fault in the two new files never blocks forecasts.
- **Owner decision (2026-12-25):** final scores stay off the public page (`SHOW_RESULTS`). See [public_ledger.md](public_ledger.md).
- Forecast code, configs, ledger format and the code fingerprint are unchanged.
- **Still to do:** the portfolio serves its own copy, so it needs a separate pull request that also serves the two
  new files.

## Everything on the portfolio (2026-12-25)

The owner asked for every finished feature on the live site. PRs 16 and 19 were merged with main in one branch;
both daily extras (`fixtures.json`, `importance.json`) stay in the public job. The live page gained "Which
matches matter most?", which stays hidden until `importance.json` exists. The portfolio copy is a separate pull
request in the Website repository: it serves the data files from its own address and keeps October matches only.
Results of the odds comparison stay out of both.

## Match importance (2026-12-24)

`src/notadegen/importance.py`, method and checks in [match_importance.md](match_importance.md). It swaps one
result inside each simulated season and counts how often the title, top four or relegation changes. The cloud
job writes `importance.json` on the `ledger` branch once a day. A failure never blocks forecasts. Swing size on
2005/06 to 2022/23 was 1.07 [0.91, 1.21], where 1 is right. The two check seasons have been used once; don't
tune on them. The live page shows the top five. The code fingerprint is unchanged.

## FPL picks page (2026-12-25)

The owner asked for a button that opens the latest Fantasy Premier League picks, updated once a day.
Method and daily steps: [fpl_picks.md](fpl_picks.md).

- `site/fpl.html` opens from the front page and the live page. Shared page code moved to `site/common.js`.
- The public job adds `fixtures.json` once a day. A problem there never blocks match forecasts.
- Players come from published reports, through `scripts/fpl_picks.py`, on the `fpl-picks` branch.
- Forecast code, configs, ledger format and the code fingerprint are unchanged.
- The real job made its first `fixtures.json` on 2026-12-25, covering all 20 clubs. The owner chose daily
  picks, and hosting on the portfolio.

## Forecast testing and proof (2026-12-24)

From the owner's research list. Forecast code, configs, ledger format and the code fingerprint are unchanged,
so **merging does not restart live scoring**.

- **Verdict valid at every look:** [sequential_verdict.md](sequential_verdict.md). Two questions and all
  settings were fixed before any public forecast was scored; do not change them. It never promotes or
  retires v4. Expect "too early to say" for about a season on Dixon-Coles vs the league average, and for
  years on v4. At season rollover, check that past kickoff times still match.
- **Outside proof of time:** [public_ledger.md](public_ledger.md#outside-proof-of-time). Built, not yet seen
  running. After merging, confirm the first attestation, the first stamp and its Bitcoin upgrade a day later.
  Then the owner should protect the `ledger-proofs` branch.
- **Training across leagues:** tested, not worth adding. [cross_league.md](research/cross_league.md).
- **Betting market benchmark:** the owner chose hand-downloaded football-data.co.uk files, with results kept
  private: [odds_terms.md](research/odds_terms.md). Run on 2026-12-25; the owner has the results.
- **Date fault found:** 66 English results in the CL domestic file are dated a year early. The effect is
  0.0001 and no conclusion changes. [Correction](research/cl_domestic_strength.md). Fix it with the next CL
  model version.

## Milestone 4: season simulator and live page (done, live since 2026-12-25)

The owner chose this ahead of milestone 3. Method and scores: [season_simulator.md](season_simulator.md).

- `src/notadegen/season.py` simulates the rest of the season 10,000 times. `scripts/backtest_season.py`
  scored it on past seasons. The 2025/26 test season was not used.
- Each day the cloud job adds one line of season chances to `season.jsonl` on the `ledger` branch, once
  the results agree with the provider's league table. A problem there never blocks match forecasts.
- `site/live.html` reads the `ledger` branch directly, so it updates without copying.
- The page is online at https://www.asahilamasherpa.com/notadegen/live.
- Forecast code, configs and the ledger's code fingerprint are unchanged.
- **Schedule:** GitHub starts scheduled runs only about every five hours, even when asked for more. That
  would miss many 3-hour windows. The job now starts itself again 30 minutes after each run
  ([how](public_ledger.md)). The owner set the `forecast-wait` timer on 25 December, and runs have started
  about every 30 minutes since.
- **Checked on live data (2026-12-27):** the first seven matches (26 December) were scored, no forecast was
  missed, `verify` passed on 180 records, and season chances were published on three days. Seven matches say
  nothing yet about model quality.
- **Watch:** the page has a dated note on Man City's case. Update or remove it once the appeal is decided,
  due by 20 January 2027.

## Trial model: three-model average (2026-12-24)

The owner approved building this as a trial. Write-up:
[research/score_driven_average.md](research/score_driven_average.md).

- `candidate_v4_average` (hash `5339fdd8ae2b76a8`): equal-weight average of Dixon-Coles v1, Elo v1 and
  a new score-driven rating. Shadow only: collected on the PC and in the public ledger, never the default.
- Development 1X2 log loss vs Dixon-Coles v1: -0.0021 [-0.0039, -0.0004]. Validation, checked once
  after freezing: -0.0004 [-0.0035, +0.0031], so **no clear 1X2 gain there**. Test and hold-out not read.
- Promotion rule: at least 150 resolved PL fixtures after the freeze, 95% interval entirely below zero.
- **The code fingerprint changes**, so live scores start a new group from the first run on this code.
  Older records stay valid.
- **Owner action after merging:** update the PC to include the trial there. The public job updates itself.

## Milestone 2: public forecast ledger (live since 2026-12-24)

The owner approved building this for review. Design, limits and launch steps:
[public_ledger.md](public_ledger.md).

- `src/notadegen/public.py` and `notadegen public-run`: one cloud run into a folder of public files.
- `scripts/public_ledger.py`: `pull`, `publish`, `watch` and the public `verify`.
- Workflows `public-forecasts.yml` and `public-forecasts-watch.yml` (every six hours). Both
  do nothing useful until the `FOOTBALL_DATA_ORG_API_KEY` secret exists.
- Publishes forecasts, averages and coverage. Never results or raw provider responses.
- **First run (2026-12-24 09:07 UTC, started by the owner):** 35 forecasts for the 7 matches then within
  72 hours. GitHub signed the commit, and `public_ledger.py verify` passes from outside.
- Not seen working yet: an hourly scheduled run, scoring of real results, and the alert issue.
- Done when: two matchweeks run with every fixture forecast or given a recorded reason.
- Models, configs and the PC's collection are unchanged.
- The owner accepted the provider's terms, added the branch rule and added the secret.

## Milestone 1: foundation fixes (2026-12-24)

Approved by the owner on 2026-12-24. Brings the matchweek 16 check (PR 8), the injury backtest
(PR 7) and the ledger fixes from `codex/v1.1-data-intelligence` (up to `4ca9f99`) into one branch.
The defects are listed in [codex/audit.md](codex/audit.md).

- **Late forecasts:** kickoff is checked again under the ledger lock and just before the write, so a
  run that waits past kickoff is refused. Any late record already in a ledger is left out of scoring.
- **Missing history:** writes stop if the ledger is missing records that a verified backup has.
- **Backups:** a run is reported as failed if any configured backup destination fails, including the
  off-machine copy. The codex branch only failed when every destination failed.
- **Locks:** `src/notadegen/locks.py` uses locks held by the operating system. A crashed run releases
  its lock at once. This replaces both the old age limit and the codex branch's manual clean-up,
  which would have stopped hourly collection after any crash.
- **Forecast inputs:** PL forecasts need a kickoff confirmed by football-data.org, and the dashboard
  uses one cut-off for fitting and display. CL ties with a missing leg show no qualification estimate.
- New live records carry the policy `prospective_v2` and a new code fingerprint. The report groups
  them separately from older records. Old records stay valid and readable.
- Checked: frozen configs and test-run logs untouched; PL and CL content hashes and validation
  scores equal the documented ones (Dixon-Coles 0.9558, `elo_cl` 0.9128). No test split was run.
- **Not included:** the offline Bundesliga pilot (`546f3cc`), which is outside this milestone.
- **Owner-reported after merging (2026-12-24):** the PC at `C:\Users\asahi\NotADegen` runs the new
  code. The real ledger verifies: 412 records, head `9426b720e458b6d1`, the same as in the matchweek 16
  check. The hourly task was registered again with `-WakeToRun`.

## Play against the model (2026-12-24, awaiting review)

- The front page's "Your turn" is now a percentage game: split 100% across home, draw and away, then
  see the result, the model's percentages and both scores. It replaces picking a winner.
- Scoring is the project's Brier score turned into points out of 100 (`site/game.js`, method in
  [site/README.md](../site/README.md)). The end screen shows how much luck is involved.
- Same matches as before, no new data, no server. Models, configs and the ledger are unchanged.
- After merging, copy `index.html`, `app.js`, `game.js` and `style.css` changes to the portfolio by
  hand, keeping its October-only data, absolute paths and self-hosted fonts.
- Not built: guesses on upcoming matches. They need `upcoming.json` (PR 14) and a way to score without
  publishing results, such as asking the visitor how the match finished.

## New look: front page and dashboard (2026-12-24)

- New static page in `site/` (see site/README.md): real football photographs with deadpan captions,
  a ten-match results list to pick from, a 10,000-match replay from the model's score grid, and the
  evidence. The owner approved this direction on 2026-12-23 (US Central).
- The Streamlit dashboard now matches it: theme in `.streamlit/config.toml` (Sofia Sans from Google
  Fonts, Arial offline), styling, photo bands and outcome colours in `app/ui.py`. Photo bands appear
  on Overview, Model evaluation and Limitations, read from `site/img/`, with credits in the page
  footer. Interval charts are coloured by verdict and keep a marker shape per verdict.
- Models, data, ledger, wording of warnings and every table are unchanged.
- `scripts/export_album.py` rebuilds the front page data. `site/card.html` is the portfolio card.
- The owner chose to host the front page on their portfolio at `/notadegen`. The copy lives in the
  Website repository under `public/notadegen`, with the October matches only, absolute paths and
  self-hosted fonts. It goes live when the owner merges that pull request. `site/` here stays the
  source: repeat changes there by hand.
- Owner decisions: confirm football-data.org's terms before publishing the December matches
  (October is CC0); check the photo licences on Flickr.

## Matchweek 16 check (2026-12-24)

Write-up: [research/matchweek_16_2026-12.md](research/matchweek_16_2026-12.md).

- All 10 matches of 19 to 21 December had genuine pre-kickoff ledger forecasts. Dixon-Coles v1
  T-24h 1X2 log loss 0.896 vs naive 1.014; favourite won 6 of 10, the same as always picking home;
  0 of 10 exact scores. Live total is 20 resolved matches (0.909 vs 1.054): still too few.
- `scripts/review_past_forecasts.py` gains `--ledger-from` and `--ledger-to`. No model, config,
  ledger or test-run log changed.
- **Owner action:** the PC runs code from before the v3 draw candidate, so that trial has not
  started. Pull `main` and re-run `scripts\register_collect_task.ps1 -WakeToRun`.

## Availability backtest on API-Football injury lists (2026-12-18)

- Free API-Football plan (owner's key, env var `API_FOOTBALL_KEY`, never on disk): seasons
  2022-2024 only, at most 3 pages per query (so player stats are fetched per club),
  100 requests/day. `notadegen apifootball-backfill` (resumable) and
  `scripts/backtest_availability.py`; raw files stay in `data/raw/api_football/` (git-ignored).
- 2023/24 (exploratory): the pre-registered adjustment changed nothing (Dixon-Coles v1 +0.0002
  [-0.0147, +0.0142]); "first listed match only" -0.0019 [-0.0070, +0.0037].
- 2024/25 (pre-registered confirmation, run once): "first listed match only" +0.0019
  [-0.0023, +0.0061] for Dixon-Coles v1. **Not supported.** The scenario stays a labelled what-if
  in the dashboard; nothing promoted; frozen models, ledger and test split untouched.
- Details: [research/injury_impact.md](research/injury_impact.md), section 5b.

## Injuries and availability scenario (2026-12-16)

Write-up: [research/injury_impact.md](research/injury_impact.md) (sources and their terms,
published effect sizes, method, evaluation status).

- New `src/notadegen/absences.py`: reported absences (research items with the new optional
  fields `availability`, `position`, `season_starts`, `team_matches_played`,
  `stats_source_url`) become a goal-difference loss per team (central 0.12 per ever-present
  starter, range 0.02-0.26, from Jedelhauser, Flepp & Franck 2023), split between own attack and
  opponent attack by position, capped at 0.5, and applied by tilting each model's score matrix.
  Teams without items are "no availability data", never "full squad".
- Dashboard (Upcoming fixtures -> Team news & research): per-side absences with links and an
  unadjusted vs low/central/high scenario table per model; an "Availability outlook" expander for
  every fixture in the window. CLI: `availability-outlook`, `availability-evaluate`.
- **Not validated.** No backtest: no permitted free source of historical availability was found
  (FPL data is excluded by its terms). `availability-evaluate` scores the scenario on resolved
  ledger forecasts using only items retrieved and imported before each forecast.
- Frozen models, ledger records, test splits and the public-mode build are unchanged. Old
  research item ids are unchanged (new fields enter the id only when filled).
- Owner decisions: (1) free API-Football key for a backtest, or prospective scoring only;
  (2) start importing availability items before matchdays (template in docs/research_import.md).

## Dashboard redesign and public-view prep (2026-12-16)

- New look: theme (`.streamlit/config.toml`, light and dark), header band, Overview landing page
  (headline backtest tiles, each model against naive with 95% intervals), match card, forecast
  range tiles, 1X2 bars per model, score heatmap, goal distributions, calibration (reliability)
  chart, season points and rolling form. Charts live in `app/ui.py`; models keep a fixed colour
  everywhere (naive is grey); every chart keeps a table next to it.
- `NOTADEGEN_PUBLIC=1` public read-only mode with a first-start CC0 data build
  (`app/bootstrap.py`); see docs/deployment.md. **Not deployed**: owner decision pending.
- No model, data, evaluation or ledger code changed. Tests: AppTest landing page is now Overview;
  new public-mode and chart tests.
## Update 2026-12-16 (later): draw calibration and collection schedule

- Draw calibration ([research/draw_calibration.md](research/draw_calibration.md)): on 22
  development seasons, no draw adjustment improved 1X2 log loss (all +0.0002 to +0.003 worse on
  the held-out dev half). A shadow candidate `candidate_v3_draw` (Dixon-Coles v1 + adaptive draw
  rate, parameters fixed a priori, hash `2f01c0c0d1235432`) is now collected in the ledger and
  shown as "v3 draw (shadow)"; never the default. Promotion rule: 150+ resolved fixtures after
  freezing, interval vs Dixon-Coles v1 entirely below zero.
- Collection gap: `register_collect_task.ps1` now schedules hourly runs around the clock
  (`-DaytimeOnly` restores 08:05-23:05) and adds opt-in `-WakeToRun`. **Owner action:** re-run
  `powershell -ExecutionPolicy Bypass -File scripts\register_collect_task.ps1 -WakeToRun` (plus
  your `-BackupDir` if used) and allow wake timers in Windows power options.
- Code fingerprint changes with this release (new model module), as expected; frozen v1 and v2.1
  configs are untouched.

## Update 2026-12-16: forecast review (past forecasts vs results)

Full write-up: [research/forecast_review_2026-12.md](research/forecast_review_2026-12.md).
New script `scripts/review_past_forecasts.py` (tests: `tests/test_review_past_forecasts.py`).
No frozen config, test-run log, ledger record or model changed; no test split was logged.

- Pinned PL and CL builds reproduced the documented content hashes and metrics exactly.
- Live ledger (owner's PC, read-only copy): chain OK, head `5c0b196a…`, 210 records, 200 PL
  forecasts, **10 resolved fixtures** (12–14 Dec). Dixon-Coles v1 T-24h 0.922 vs naive 1.094 log
  loss; too few matches for any conclusion. **No T-3h forecasts were ever recorded**, and the
  task skipped about 2.5 days.
- PL: models beat naive in every period; draws under-forecast (never the top pick; observed
  27% in 2025/26 and 32% in the 2026/27 hold-out vs about 23% forecast); 2025/26 over-confident
  with fewer goals than forecast; v2.1 Elo worse than v1 Elo on 2025/26 (+0.011 [+0.000, +0.021]).
- CL: since the 2024/25 format, more goals and fewer draws than forecast; slightly under-confident.
- Totals and BTTS: still no skill over the league rate.
- Market edge: not assessed in this review. A comparison was run later, on 2026-12-25, and its results are
  private. At the time there were no closing odds on the PC; football-data.co.uk files had to be
  downloaded by hand and imported, then rerun the script with `--match-stats`.

Owner actions from this review: (1) hand-download PL `E0.csv` 2023/24–2026/27 from
football-data.co.uk and run `import-match-stats`; (2) decide how to make collection continuous
(keep the PC awake on match days, or a hosted runner with the API key as a secret); (3) approve
which improvement in section 5 of the review to pre-register first (recommended: draw
calibration, PL v3 candidate).

## Release status

| Area | Status |
| --- | --- |
| PL live forecasts | Done and owner-verified on Windows (2026-12-09/10): 380 fixtures, 20 clubs, `audit-current` 0 result conflicts, 0 identity problems; the 73 kickoff differences are openfootball's provisional Saturday 15:00 slots, and football-data.org is authoritative |
| CL live forecasts | Built and tested on synthetic provider data: CL profile (36-club league phase, knockouts, no PL assumptions), stage/leg/tie parsing, 90-minute scores separated from extra time and penalties, identity checks, freshness checks, CL v1 and v2 into the ledger with `competition: "CL"`, qualification estimates (labelled approximation). **Owner-verified live on 2026-12-10 (owner-reported): 144 fixtures, 36 clubs, audit ok** |
| Dashboard | PL/CL selector; searchable fixtures; overview with the range across models; 1X2, expected goals, score heatmap, total goals, BTTS; form, head-to-head, standings, ratings; team news with sources; freshness, abstention and missing-data notices; qualification tab; model evaluation and prospective ledger pages filtered by competition |
| Statistics | Manual importer for your football-data.co.uk CSVs (shots, shots on target, corners, fouls, cards, historical odds) with provenance, duplicate, identity, coverage and temporal checks. Research context only. The football-data.org free plan was verified to have no lineups, events or statistics |
| Modelling | PL v1 and v2.1 frozen; CL v1 frozen and tested once; CL v2 (domestic-strength global Elo) tuned on dev, validated once, tested once. Shot-ratings experiment ready but not run (needs your CSVs) |
| Reliability | Owner-verified non-admin task registration and scheduled run (2026-12-10). Hourly Windows task, run lock and ledger lock with stale takeover, retries, read-only DB with retries, rotating logs, verified backups that refuse a shrunken ledger, 90-day daily retention, recovery guide |
| Security | No secrets or data in git (staged-file checker and hygiene tests); key only in a header and redacted from errors; malformed-key errors never echo the key |
| Docs | README, setup guide (Windows, macOS/Linux, update, launch, troubleshooting), architecture, release checklist, model, CL, data-source, ledger and licensing docs |

## Results (summary)

**PL** (docs/evaluation.md, docs/model_versions.md). Poisson, Dixon-Coles and Elo beat the naive
league rate on 1X2 and exact score in development, validation and the 2025/26 test season. No
model reliably beats naive on total goals, over 2.5 or BTTS. The team models cannot be ranked
against each other. v2.1 improves totals log loss on validation (−0.0082 [−0.0148, −0.0018]) but
not over naive. An Elo + Dixon-Coles pool gave no reliable gain (−0.0012 [−0.0032, +0.0006]).

**CL** (docs/champions_league.md, docs/research/cl_domestic_strength.md). 90-minute target,
non-neutral matches, T-24h.
- CL v1 test (2024/25–2025/26, 376 matches, one run): every team model beats naive on 1X2 by about
  0.07–0.08 log loss; none reliably beats another.
- CL v2 validation (checked once): elo_global 0.8902 vs elo_cl 0.9128, difference −0.0227
  [−0.0382, −0.0055].
- CL v2 test (one run): elo_global 0.9316; elo_cl − elo_global +0.0056 [−0.0182, +0.0287];
  elo_global − poisson +0.0018 [−0.0316, +0.0335]. **The validation gain did not hold up on
  test.** Total goals vs naive: −0.0197 [−0.0363, −0.0034].
- No model is promoted. All frozen sets are collected prospectively, and only the ledger will give
  genuinely out-of-sample evidence. Backtest numbers and prospective numbers are reported
  separately and must not be pooled.

## Final owner validation (daebcc4, 2026-12-10, owner-reported)

Reported by the owner from a non-admin Windows PC; not reproduced in the cloud development session. All release
blockers in the [release checklist](release_checklist.md) passed:

- Task registration succeeded with all hourly triggers and the log-on trigger, no fallback and no
  admin rights; state Ready, wrapper exit 0. `scheduled-run`: ok, no errors, no blocked
  competitions; automatic ledger backup created.
- CL: fresh fetch 144 fixtures, 36 clubs, 108 completed, 0 overdue. The nine earlier overdue
  matches were `TIMED` with null scores in the provider response and resolved on a forced
  refresh, which confirms a provider-side lag rather than a code defect. Audit ok, no errors,
  no suggested aliases; AEK alias resolved; six reviewed newcomers. Collection `inputs_ok=true`.
- Ledger intact (32 records, head `593702102ccb5754`); key check 0 of 385 files.
- Dashboard: both competitions; sidebar separates task state, past run, retrieval and readiness;
  CL probabilities shown without the override. CL v2 `elo_global` abstains as expected.

Future work noted by the owner: Windows console encoding of accented club names; clearer
competition-specific retrieval timestamps.

## Release-fix pass (owner validation, 2026-12-10)

Owner's Windows run at `f8ab850`: PL audit 0 result conflicts, 0 missing identities, 0
collisions, temporal integrity true; 73 kickoff differences (63 provisional Saturday slots, **10
"reschedule or data error", still listed as `KICKOFF_UNEXPLAINED` for review**); CL v1 validation
matched exactly (elo_cl 0.9128, 248 matches); ledger OK, 32 records, head `593702102ccb5754`.

| Defect | Cause | Fix |
| --- | --- | --- |
| Task registration failed ("The parameter is incorrect", UserId set to the account's short name) yet printed success | A bare `$env:USERNAME` that Task Scheduler could not resolve; errors were not terminating | The script uses the signed-in identity (SID for the task, DOMAIN\name for the log-on trigger), stops on any error, re-enables a disabled task, and prints success only after reading the task back. CI registers, disables, re-registers and removes a test task on `windows-latest` |
| CL content hash `f3cb6143…` on Windows vs `0d675e47…` on Linux | pandas wrote the hash input with the platform line ending (CRLF on Windows). Re-serialising the same rows with CRLF reproduces `f3cb6143…` exactly, so the data were identical | Hash input and every CSV the project writes use LF and UTF-8. The documented hash is unchanged. `.gitattributes` keeps checkouts LF. Windows CI asserts the PL, CL and domestic hashes and the CL v1 validation numbers |

Frozen models and test splits were not touched; no test split was re-run.

## Release-fix pass 2 (owner validation of b0f0494)

Confirmed by the owner: hashes, validation numbers, ledger (32 records, head `593702102ccb5754`),
key check (0 of 380 files), and that registration now stops on failure.

| Item | Classification | Finding | Change |
| --- | --- | --- | --- |
| Registration still refused ("(129,8):UserId:") | Confirmed defect | `Register-ScheduledTask` writes an explicit user into the task principal; on the owner's account Task Scheduler rejected it, first as the short name, then as the SID. The exact element could not be read from the cmdlet's own XML | The script writes its own XML with an InteractiveToken principal that names no user and registers it through the COM API with `TASK_LOGON_INTERACTIVE_TOKEN` and no credentials, which Microsoft documents as registering under the calling user. If Task Scheduler rejects exactly the log-on trigger, the task is registered hourly-only (documented); any other refusal names the element. CI now also registers as a throwaway standard (non-admin) user |
| CL inputs blocked: 9 fixtures over 6 h without a result | Suspected upstream delay, not yet confirmed | 9 fixtures is one CL match night (MD6, 9 December). The status mapping treats only FINISHED/AWARDED as results; cache refresh is 10 minutes and per competition URL | The error now names each fixture, its provider status and the snapshot time; `scripts/diagnose_cl_results.py` shows the provider's raw status and lastUpdated from local snapshots before and after a fresh fetch. The 6-hour rule is unchanged |
| "0 abstained" next to an ABSTAIN REASON | Confirmed output defect | No CL fixture was inside a forecast window (next matches are in January), so no record was due; the reasons were competition-level | `collect` prints `COMPETITION BLOCKED` and `BLOCKING REASON`; `scheduled-run` writes `blocked_competitions`; the dashboard sidebar shows blocked competitions |
| Seven unrecognised clubs | 1 identity defect, 6 genuine newcomers | "PAE AEK" is AEK Athens, in the history as "AEK Athen (GRE)" (2018/19). Como 1907, Fenerbahçe SK, LASK Linz, Real Betis Balompié, Sabah FK and Viking FK have no CL match in 2011/12–2025/26 | Alias added; the six listed under `confirmed_new` and reported as reviewed newcomers |

### Dashboard checks from the owner's review (same pass)

| Item | Change |
| --- | --- |
| "Show forecasts despite inadequate inputs" | Relabelled as a research/debug override, unticked by default, display only. An orange "override is ON" warning sits above every overridden view (PL forecast and ratings, CL forecast and qualification). Ledger collection never reads it (AppTest checks both states) |
| Sidebar implied health from a past run | Separate rows: last scheduled run (marked as a past run), Windows task state (read-only `schtasks /Query` on Windows), live-data retrieval age (retrieval only), and per-competition forecast readiness from the last run's input checks (BLOCKED with the reason) |
| Domestic message suggested re-ingesting | The message now says rerunning `cl-ingest-domestic` cannot add results the pinned source does not have (it ends 2026-09-20) |
| Standings show 6 played vs 9 overdue fixtures | Not resolvable without the owner's snapshots. `diagnose_cl_results.py` now prints each overdue match's teams' `playedGames` from the held standings snapshot and says whether the two provider endpoints disagree |

## Changes in the v1.0 release phase

- **Champions League live path**: `cl/live.py`, `cl/ties.py`, competition profiles in the
  football-data.org client, `--competition CL` on `fetch-current`, `current-status`,
  `audit-current`, `collect`, `record-outcomes`; `scheduled-run` runs PL then CL in separate
  error boundaries.
- **CL v2**: `cl/global_elo.py`, `cl-ingest-domestic`, `cl-evaluate --model-version cl_v2`.
- **Statistics importer**: `match_stats.py`, `import-match-stats`.
- **Dashboard**: `app/cl_section.py`, competition selector, search, overview, head-to-head,
  standings fallback, research statistics, gating of every probability view.
- **Independent review fixes (2026-12-10)**. A fresh reviewer found no leakage. Fixed:

| Finding | Severity | Fix |
| --- | --- | --- |
| A model that abstained everywhere vanished from reports, and `cl-evaluate` could log a test run without it | High | Reports list `excluded_models`; `cl-evaluate` stops instead |
| Models without a neutral-venue term forecast the CL final with home advantage | Medium | They abstain on neutral fixtures in the ledger and dashboard; tie probabilities skip them |
| `elo_global` had no freshness rule; the domestic file was not in the provenance | Medium | Abstains when the newest domestic result is older than 30 days; the file's sha256 is in CL inputs and CL test logs. CL v1 and v2 validation results are unchanged |
| Abstention records multiplied when reason text changed; each append re-read the whole ledger | Medium | Reasons deduplicated with numbers removed; verified chain cached per file state |
| Qualification and ratings tabs ignored the abstention gate | Medium | Gated |
| A ledger lock left by a killed run blocked collection forever | Medium | Taken over after 10 minutes and logged |
| Backups copied without the lock and could rotate good copies away after damage | Low–Medium | Copied under the lock, checked, refused when the ledger shrank or was rewritten; daily copies kept 90 days |
| Every ±1 h kickoff gap was called DST | Low | Only within two weeks of a UK clock change |
| A known club under a new provider name became a "newcomer" with only a warning | Low–Medium | Now an error that stops CL forecasts until aliased or confirmed new |
| Others | Low | Malformed-key errors never echo the key; CL fingerprint covers live code; `task_stdout.log` rotates; version 1.0.0 |

The kickoff classification fix was re-audited: only openfootball's Saturday 15:00 UK slot moved
within the same Friday–Monday weekend counts as a placeholder; everything else, including any
one-hour gap away from a clock change, is counted in `kickoff_unexplained` and printed.

## Limitations and blockers

| Item | Effect | Next step |
| --- | --- | --- |
| football-data.org results can lag (owner-confirmed) | CL inputs blocked until a fetch has the results; forecasts abstain meanwhile | None needed; the 6-hour rule stays |
| Windows console encoding; per-competition retrieval times in the sidebar | Cosmetic (owner observation) | Future release |
| Free domestic data (openfootball/football.json) ends 2026-09-20 | CL v2 `elo_global` abstains live (by design); CL v1 and the other CL v2 models forecast | v1.1: domestic feed from football-data.org's free competitions |
| football-data.org terms (storage, attribution) | Not readable from the public docs | Owner reads them in the account area |
| Tie simulator assumptions (extra time at one third of the 90-minute rates, penalties 50/50) | Qualification probabilities are approximations, never in the ledger | Validate on past knockouts in a later release |
| Shot-ratings experiment | Ready, not run | Needs your football-data.co.uk CSVs |
| Totals, over 2.5 and BTTS | No model reliably beats the league rate | Shots-based ratings research |
| Prospective evidence | No resolved forecasts yet | Hourly collection; meaningful after roughly 100+ fixtures per competition |
| Forecasts only while the PC is on | Missed horizons stay missing (never back-filled) | Owner decision on a hosted runner |
| Code licence | MIT | See `LICENSE` |

## Owner actions

1. Final review of PR 1. Merge and tag only on your explicit authorisation; nothing else is
   required before that decision.

## Tests and CI

See the PR description for the latest commit, test count and GitHub Actions runs. CI has three
jobs: `test` (ruff, schema-doc drift, pytest on synthetic data, licence gate, hygiene),
`real-data` (pinned ingest with content-hash checks, PL v1 and v2.1 validation, CL ingest and
v1/v2 validation, domestic ingest, collect and ledger smoke test) and `windows` (tests, the same
hashes as Linux, CL v1 validation numbers, script parsing, task registration as the runner and
as a standard non-admin user).
