# Match statistics and historical odds (research only, manual import)

The Premier League shots, corners, fouls, cards, referee and historical odds published by
football-data.co.uk can be imported **from files you download yourself**. They go into a
research store that no model reads. The only thing that uses them is the experiment script
described below, which you run yourself.

**Status (2026-12-10): no real results exist yet.** No football-data.co.uk file has been
imported anywhere in this project. The importer and the experiment have only been tested on
synthetic files (`tests/fixtures/synthetic/football_data_co_uk/`). Every figure in this document
describes the code, not the data.

## Terms, and why the project never downloads the files

football-data.co.uk allows use by private individuals. Its terms exclude automated collection
(bots, scrapers or AI) for commercial or data-training products (docs/data_sources.md). This
project is built and run with an AI agent, so it never fetches anything from the site: no
download code, no scheduled job, no "helper" URL list. You download the files in a browser. The
files and everything derived from them stay under `data/`, which git ignores (`data/*` and
`*.csv` in `.gitignore`). Do not commit, publish or redistribute them.

## Manual download steps

1. Open <https://www.football-data.co.uk/englandm.php> in your browser.
2. For each season you want, click the **Premier League** link. The file is `E0.csv`, under a
   season folder such as `mmz4281/2425/`.
3. Save it into one local folder **with the season code in the file name**, e.g.
   `E0_2425.csv` for 2024/25 or `E0_0001.csv` for 2000/01. The importer reads the season from
   the first four-digit group whose halves are consecutive years. A file without one is
   rejected. Keep the folder outside the repository, or inside `data/`.
4. Statistics start in 2000/01; earlier files contain results only. Those files still import,
   but their statistics columns are empty.
5. The current-season file changes every week. Download it again and save it under a new name,
   e.g. `E0_2627_2026-12-14.csv`, or overwrite the old one. On import it **supersedes** the
   stored rows for the same matches, and the report lists them.

## Column meanings (from the site's `notes.txt`)

| football-data | Stored as | Meaning |
|---|---|---|
| `Div` | `div` | League division (`E0` = Premier League) |
| `Date`, `Time` | `match_date`, `kickoff_time_local` | Match date (`dd/mm/yy` or `dd/mm/yyyy`); kick-off time (UK local; only in newer seasons) |
| `HomeTeam`, `AwayTeam` | `home_name`, `away_name` (+ `home_team_id`, `away_team_id`) | Team names as published, plus canonical IDs |
| `FTHG`/`HG`, `FTAG`/`AG`, `FTR`/`Res`, `HTHG`, `HTAG` | `fthg`, `ftag`, `ftr`, `hthg`, `htag` | Full-time and half-time goals and result |
| `Referee` | `referee` | Match referee |
| `HS`, `AS` | `home_shots`, `away_shots` | Shots (on and off target) |
| `HST`, `AST` | `home_shots_on_target`, `away_shots_on_target` | Shots on target |
| `HC`, `AC` | `home_corners`, `away_corners` | Corners |
| `HF`, `AF` | `home_fouls`, `away_fouls` | Fouls committed |
| `HY`, `AY`, `HR`, `AR` | `home_yellow`, `away_yellow`, `home_red`, `away_red` | Cards. The notes say some English yellow counts leave out the first yellow of a two-yellow sending-off |
| `B365H/D/A`, `PSH/D/A`, `MaxH/D/A` (`BbMx*`), `AvgH/D/A` (`BbAv*`) | `odds_1x2_pre_{b365,pinnacle,max,avg}_{home,draw,away}` | 1X2 decimal odds collected **before closing**. The site collects them on Friday afternoon for weekend games and on Tuesday for midweek games. Older files use the Betbrain `Bb*` columns for the maximum and average |
| `B365CH`, `PSCH`, `MaxCH`, `AvgCH`, ... | `odds_1x2_close_*` | Closing 1X2 odds (from 2019/20; Pinnacle closing from 2012/13) |
| `B365>2.5`, `P>2.5`, `Max>2.5`, `Avg>2.5` and `<2.5` | `odds_ou25_pre_{book}_{over,under}` | Over/under 2.5 goals, pre-closing |
| `B365C>2.5`, `PC>2.5`, `MaxC>2.5`, `AvgC>2.5`, ... | `odds_ou25_close_*` | Over/under 2.5 goals, closing |
| `AHh` (`BbAHh`), `AHCh` | `ah_pre_line`, `ah_close_line` | Asian handicap line (home team's handicap) |
| `B365AHH/A`, `PAHH/A`, `MaxAHH/A`, `AvgAHH/A` and the `C` variants | `odds_ah_{pre,close}_{book}_{home,away}` | Asian handicap prices |

If a column is missing from a file, it is stored as empty and listed under `columns_absent` in
the report. Columns that are present but not used, such as other bookmakers, are listed under
`columns_not_imported`. The site warns that its Pinnacle odds have been unreliable since
23 July 2025. They are stored as published, so treat them with care.

**Odds are research and benchmark fields only.** Nothing in this project places, sizes or ranks
bets with them.

## What is stored, and where

`data/research_stats/match_stats.csv` holds one row per match. It is a plain CSV, so no new
dependency is needed. It is kept apart from `data/notadegen.duckdb` and from every model input.
A test (`test_match_stats_are_not_a_model_input`) checks that `models/`, `evaluation/`,
`matches.py`, `prospective.py` and `ledger.py` never refer to it. Each row has:

- **Provenance:** `source` (`football-data.co.uk (manual download)`), `source_file`,
  `file_sha256`, `imported_at_utc`, `season`, and `row_number` (the 1-based data row, header
  excluded).
- **Identity:** canonical `home_team_id` and `away_team_id`, plus `fixture_id` when a canonical
  fixture matches. `canonical_date_offset_days` and `canonical_score_agrees` record how well it
  matched.
- **Time:** `kickoff_utc` (UK local time converted to UTC; empty when the file has no time),
  `usable_from_utc` and `availability_policy` (`retrospective_v1`).
- The research columns from the table above.

### Import rules

- **One file at a time, all or nothing.** A file with any error stores no rows. Other files in
  the folder are still imported.
- **Errors** (the file is rejected):
  - a division other than `E0`, unless `allow_other_divisions=True`;
  - no season code in the file name;
  - a missing required column (`Div`, `Date`, `HomeTeam`, `AwayTeam`, `FTHG`/`HG`, `FTAG`/`AG`);
  - a date that cannot be parsed, or that falls outside the season named by the file;
  - a value that is not a number, a negative or fractional count, or a price of 1.0 or less;
  - a row without a full-time score;
  - a **team name that does not map to the canonical PL team table**. Names are never guessed.
    Check the name, then add it to `NAME_MAP` in `src/notadegen/ingest/football_data.py`;
  - a **duplicate** match in the file (same date, home and away team).
- **Warnings** (rows are kept, and every case is listed):
  - a fixture found only within ±1 day of its date;
  - no canonical fixture found;
  - a full-time score that differs from the canonical result;
  - a kick-off time that differs from the canonical one;
  - shots on target greater than shots;
  - duplicate header names.
- **Re-import:** importing the same file again (same SHA-256) changes nothing. A different file
  that contains the same matches (same division, date, home and away) replaces their older
  rows, and the replacement is listed under `superseded`.
- **Encodings:** UTF-8, UTF-8 with a byte-order mark, and latin-1. Trailing empty rows are
  ignored. Columns are read by header, never by position.
- **Availability:** `usable_from_utc` follows `RETRO_V1` (docs/availability.md). It is kick-off +
  2h30 + 30 min. When the file has no kick-off time, it is the end of the local (Europe/London)
  match day + 30 min. Pre-match odds were of course known before kick-off. They sit on the same
  row only so a forecast can be benchmarked against them, never as an input.

## How to run

The lead wires the CLI command. Until then, the module entry point does the same job:

```
uv run notadegen import-match-stats --dir C:\path\to\football-data
uv run python -m notadegen.match_stats --dir C:\path\to\football-data [--data-dir data]
```

Run `notadegen ingest` first: the canonical PL tables are needed to resolve teams and fixtures.
The exit code is 0 when every file was imported or had already been imported, 1 when any file
was rejected, and 2 when there is no database.

From Python:

```python
from notadegen import match_stats as ms
report = ms.import_folder(folder, data_dir, tables, now=datetime.now(UTC))  # tables: store.read_tables
df = ms.load(data_dir)                         # empty frame with ms.COLUMNS when nothing imported
recent = ms.team_recent_stats(df, team_id, before_utc, n=10)  # rows usable strictly before
```

## Validation output

`data/reports/match_stats_import.json` contains:

- `files[]`, one entry per file:
  - `status` (`imported`, `already_imported` or `rejected`), with `errors` and `warnings`;
  - `coverage` (share of rows with a value, per research column), `missing_values`,
    `columns_absent` and `columns_not_imported`;
  - `duplicates`;
  - `fixture_match`: `exact`, `shifted` within ±1 day, and `unmatched`;
  - `score_agreement` and `kickoff_time_agreement`;
  - `availability`: rows with a kick-off time vs. end-of-day rows.
- `coverage_by_season`: what is stored after the import.
- `superseded`, `totals`, `restrictions` and `ok`.

## Experiment: shot-based totals ratings (`scripts/experiment_shot_ratings.py`)

Run it yourself after importing:

```
uv run python scripts/experiment_shot_ratings.py [--data-dir data]
```

The script is in the spirit of Wheatcroft (2020), "A profitable model for predicting the
over/under market in football", *International Journal of Forecasting* 36(3):916-932, GAP
ratings:

- **Ratings.** Each team has exponentially weighted home and away attack and defence ratings for
  shots, shots on target and corners. They use fixed, untuned values `lam=0.1` and `phi=0.75`.
- **Goals model.** The expected match totals of the three statistics are mapped to expected
  total goals with a Poisson GLM. The GLM is refitted at every daily anchor, using only matches
  whose result and statistics were usable before the anchor (`RETRO_V1`, forecasts 24h before
  kick-off). Each training match's features are the values computed before that match.
- **Scoring.** Forecasts are scored on the PL development split (`SPLITS["dev"]`, 2001/02 to
  2022/23) on the fixtures every model forecast, against two comparisons:
  - the naive league base rate (the empirical total-goals distribution of the last three years);
  - the v2.1 Dixon-Coles totals, when `data/reports/v2_dev_rates_dixon_coles.csv` from
    `notadegen tune-v2` exists.
- **Report.** `data/reports/experiment_shot_ratings_dev.json` holds:
  - total-goals log loss (0..6, 7+);
  - over 2.5 log loss and Brier score;
  - over 2.5 calibration (ECE, intercept, slope);
  - ISO-week block-bootstrap 95% intervals, including paired differences against the base rate;
  - the last GLM coefficients.
- **Seasons it reads.** Seasons after the evaluated split are dropped before anything runs.
  Validation and test are refused unless you pass `--split <name>
  --i-understand-this-is-not-dev`. Do not do that while models are still being chosen.
- **Runtime.** About 100 s on the full PL dev split. This was a timing run on synthetic
  statistics, so its scores mean nothing.

## Other free sources checked (2026-12-10)

| Source | Finding | Status |
|---|---|---|
| [datahub.io core/english-premier-league](https://datahub.io/core/english-premier-league) | Season CSVs for 1993/94 to 2025/26, with shots, fouls, corners and cards from 2000/01. The page labels them ODC-PDDL-1.0, but **it says the data is sourced from football-data.co.uk** | **Verified (page read).** Not used: the public-domain label comes from a redistributor, not from the rights holder, and the upstream terms do not grant redistribution. It adds no coverage beyond football-data.co.uk |
| [tara-nguyen/english-premier-league-datasets-for-10-seasons](https://github.com/tara-nguyen/english-premier-league-datasets-for-10-seasons) | 2010/11 to 2019/20, with shots, shots on target and corners. Taken from football-data.co.uk. No licence file; the README says "free to use ... give credit" | Verified (README read). Not used: a derivative with no licence and less coverage |
| StatsBomb open data | Event-level data, but only 2 PL seasons | Verified earlier (docs/research/stats_coverage.md) |
| FBref, Understat | No data licence; scraping is not permitted or not licensed | Secondary (docs/data_sources.md). Not used |
| OpenML dataset 43817 (EPL) | Appears in search results; the page redirected and was not read | Unverified |

No reputable, free source licensed by its rights holder with additional historical PL shots or
corners coverage was found. Downloading football-data.co.uk files by hand is still the only
route.

## Limitations

- **No real data has been imported or evaluated yet.** All tests use synthetic files.
- football-data.co.uk disclaims accuracy. Old seasons may have gaps (see `missing_values`), and
  the yellow-card definition caveat above applies.
- Kick-off times are read as UK local time. Seasons without a `Time` column use the end-of-day
  availability rule.
- Only today's file content is stored. Later corrections at the source can only be picked up by
  downloading and importing the file again; earlier versions are not reconstructed.
- `NAME_MAP` covers the PL clubs since 2000/01. A newly promoted club with an unusual short name
  is rejected until it is added by hand.
- The experiment's GAP parameters are fixed a priori. The GLM uses only three log features. It
  is a first check of whether shot-based ratings carry totals information beyond the base rate,
  not a model version.
