# UEFA Champions League (CL v1 and CL v2)

Status (v1.0): historical backtests for CL v1 and CL v2, plus live current-season forecasts from
football-data.org into the shared prospective ledger (see *Live* below). The live path is tested
on synthetic provider data and was verified live by the owner on 2026-12-10 (owner-reported:
144 fixtures, 36 clubs, audit ok; see docs/release_checklist.md).
Separate from the Premier League data, models and test log. Paper-only, like the rest of the
project.

Content hash of the pinned history: `0d675e4753a4e4fd47b844316e23a92a4067405a89c3bab9b0f63225079a2bf6`
on every platform. Before 1.0.0 Windows reported `f3cb6143…` for the same 1,997 matches because
the hash serialisation used the platform line ending (CRLF); that hash is exactly the CRLF form of
the same rows, so the data were identical. The serialisation now always uses LF and UTF-8, and
the Windows CI job checks the hash.

## Source

| | |
|---|---|
| Repository | [openfootball/champions-league](https://github.com/openfootball/champions-league), `{season}/cl.txt` |
| Licence | CC0 1.0 (LICENSE.md read at the pinned commit) |
| Pinned commit | `abfaeddc2ee3d14f99ecc163c9ddb46cb4d67cef` (inspected 2026-12-09) |
| Coverage | 2011/12 to 2025/26, 15 seasons, 1,997 matches, all played. 2026/27 is not in the repository |
| Not used | `clq.txt` (qualifying, only 2024-25 and 2025-26), Europa League and Conference League files |
| Content hash | `0d675e4753a4e4fd47b844316e23a92a4067405a89c3bab9b0f63225079a2bf6` (same from a local clone and from raw.githubusercontent.com; checked in CI) |

`uv run notadegen cl-ingest` saves each file as an immutable snapshot (same store as the PL
files; the PL `verify` ignores them), builds `data/cl/cl_matches.csv` and writes
`data/reports/cl_ingest.json` with counts, alias use and every parse or consistency issue.

## Parsing and checks (`src/notadegen/cl/parse.py`, `build.py`)

- **All 1,997 match lines parse.** The one issue is a 2015/16 line,
  `Atlético Madrid v PSV 8-7 pen. 0-0 a.e.t. (0-0)`, that has only one bracketed score. It is read
  as the 90-minute score and reported as a warning.
- **Score layout after `a.e.t.`:** the brackets hold (90-minute score, half time). This was checked
  against a known match: Liverpool v PSG on 11 March 2025, `1-4 pen. 0-1 a.e.t. (0-1, 0-1)`. It
  corrects the track A note, which had guessed the brackets were the first-leg score.
- **The model target is the 90-minute score.** Extra time (12 matches) and penalties (12 matches)
  are kept in their own columns (`aet_*`, `pen_*`, `decided_by`).
- **Stages:** group (1,248 matches), league phase (288), knockout play-off (32), knockout (414) and
  final (15).
- **Ties and legs:** the matches between the same two clubs in one round, ordered by date. A tie
  with a single match is treated as a neutral venue (21 matches). That covers every final plus the
  2019/20 single-match quarter-finals and semi-finals in Lisbon.
- **COVID relocations are not marked.** In 2020/21 some knockout legs were moved to third
  countries. No verified list was available, so those legs count as home matches.
- **Consistency checks, all passing on the real data:**
  - extra time appears only in the last match of a tie, after a level 90-minute aggregate;
  - penalties follow level extra time;
  - the a.e.t. score is never below the 90-minute score;
  - no tie has more than two matches.
- **Kickoff times** are Central European time (Europe/Paris) for every venue. All slots are 18:45 or
  21:00 (earlier seasons 18:00 or 20:45), and the 2024/25 Munich final is listed at 21:00, its CEST
  kickoff.

## Team identity

- There are 136 distinct names for **108 clubs**. From 2023/24 openfootball switched to fuller
  names, such as `Real Madrid (ESP)` becoming `Real Madrid CF (ESP)`.
- `config/team_aliases_openfootball_cl.json` maps 28 older names to newer ones, built by hand from
  the full name list.
- The build fails with an error if an alias and its target both appear in one season, or if two
  canonical names share an id.
- Monaco is coded `FRA` before 2024/25 and `MCO` after. Its association is set to FRA, because it
  plays in the French league.
- English clubs get the same team id as in the Premier League tables. This was checked for all 9:
  Arsenal, Aston Villa, Chelsea, Leicester, Liverpool, Man City, Man United, Newcastle and
  Tottenham. That leaves a path to cross-competition models later.

## Models (`config/models_cl_v1.json`, hash `fbdb0585cfb75265`)

| Model | Setting |
|---|---|
| naive | league-wide score distribution, last 3 years |
| poisson | attack/defence, half-life 1095 days, ridge 4, 9-year window, safeguards |
| dixon_coles | same as poisson plus the low-score correction |
| elo_cl | Elo k=30, home advantage 50 (0 at neutral venues), regression 0.2 per season. A new club starts at mean − 50, moved toward its association's recent clubs with weight n/(n+1) |
| elo_cl_noassoc | ablation: the same Elo without the association prior |

**How the Elo new-club rule is built:**
- "Recent" means a club from the same association that played in the last 3 seasons.
- The association mean is shrunk with 1 pseudo-club.
- Elo ratings come only from CL matches. Domestic league strength is not used.

### Splits and protocol

- **Splits:** burn-in 2011/12–2012/13, development 2013/14–2021/22, validation 2022/23–2023/24,
  test 2024/25–2025/26 (the new 36-club format).
- **Forecasts:** made at T-24h with the same leakage assertions as the league backtest. Neutral
  matches are used for training but not scored, because the shared models would apply home
  advantage to them.
- **Test runs** are logged in `config/test_runs_cl.jsonl`, separate from the PL log.

### Development grid (1,104 matches; 1X2 log loss, lower is better)

| Family | Tried | Best | 1X2 | Totals |
|---|---|---|---|---|
| naive | window 3 or 5 years | 3 years | 1.0505 | 1.9066 |
| poisson | half-life 365/730/1095/1460, ridge 2/4/8, window 6 or 9 years | 1095, ridge 4, 9 years | 0.9178 | 1.9002 |
| dixon_coles | half-life 730, ridge 4 | | 0.9229 | 1.9014 |
| elo_cl | k 20/30/40, home advantage 50/80, offset 0/−25/−50/−100, association weight none/1/2/4 | k 30, home advantage 50, offset −50, weight 1 | 0.9317 | 1.8916 |
| elo_cl without the association prior | same | | 0.9366 | 1.8920 |

On development the association prior lowered Elo's 1X2 log loss by about 0.004 to 0.008 at every
k and offset tried. Home advantage 50 versus 80 made almost no difference, because the goal-rate
regression absorbs it. Neither validation nor test was looked at before the freeze.

### Validation (2022/23–2023/24, 248 matches) and test (2024/25–2025/26, 376 matches)

Each cell is the difference from naive, with a week-block bootstrap 95% interval. Negative means
better than naive.

| Model | Valid 1X2 | Valid totals | Valid O2.5 | Test 1X2 | Test totals | Test O2.5 |
|---|---|---|---|---|---|---|
| poisson | −0.131 [−0.182, −0.082] | +0.009 [−0.038, +0.056] | +0.011 [−0.014, +0.037] | −0.079 [−0.113, −0.041] | +0.007 [−0.028, +0.041] | −0.003 [−0.025, +0.019] |
| dixon_coles | −0.131 [−0.183, −0.080] | +0.009 [−0.034, +0.056] | +0.010 [−0.015, +0.037] | −0.079 [−0.112, −0.041] | +0.009 [−0.026, +0.043] | −0.003 [−0.025, +0.019] |
| elo_cl | −0.138 [−0.183, −0.092] | −0.016 [−0.038, +0.004] | −0.015 [−0.025, −0.005] | −0.072 [−0.109, −0.031] | −0.014 [−0.027, +0.002] | −0.008 [−0.017, −0.000] |
| elo_cl_noassoc | −0.136 [−0.184, −0.089] | −0.015 [−0.036, +0.007] | −0.013 [−0.025, −0.003] | −0.070 [−0.105, −0.032] | −0.012 [−0.026, +0.004] | −0.008 [−0.016, +0.000] |

Absolute 1X2 log loss on test: naive 1.009, poisson 0.930, dixon_coles 0.930, elo_cl 0.937.

### What this shows, and what it does not

- **Every team-aware model beats the naive baseline on 1X2.** The intervals exclude zero on
  validation and on test. CL matches are lopsided, so the naive model, which knows nothing about
  the teams, is a weak benchmark. This is not evidence of an edge over bookmakers or any other
  external forecaster, and none was measured.
- **No model is reliably better than another.**
  - On test, elo_cl minus poisson is +0.007 [−0.014, +0.027].
  - The association prior's gain is −0.002 [−0.009, +0.006], which is within noise.
- **Totals:** Poisson and Dixon-Coles are no better than naive. Elo is marginally better on over
  2.5 goals, with an interval that just touches zero on test. BTTS shows no gain for any model.
- **Test conditions:**
  - It ran once for the frozen hash (`fbdb0585cfb75265`, data hash `0d675e47…`).
  - Code fingerprint at that run: `183bb8ba6823490b`. After the run, build.py had a lint-only
    refactor that left the content hash unchanged, so the fingerprint is now `9183bf432e89d5a0`.
  - Only this session has seen these seasons' results, so the test set was untouched before this
    run.

## CL v2: domestic-league strength (`config/models_cl_v2.json`, `c83b00e6cf3e94bb`)

CL v2 is CL v1 plus `elo_global`: one club Elo over CL matches and seven domestic top flights
(openfootball/football.json, CC0, pinned `e0819dc`; `notadegen cl-ingest-domestic`). It was
tuned on dev only and checked once on validation, where it beat elo_cl by −0.023 [−0.038,
−0.006] in 1X2 log loss. On the one test run the gain shrank to −0.006 [−0.029, +0.018], and
it is not reliably better than Poisson. Both versions are collected in the prospective ledger.
The full method, tables and ablations are in `docs/research/cl_domestic_strength.md`.

## Limits and next steps

1. **Advancement** is estimated by the tie simulator, an approximation (see Live). It is shown
   in the dashboard only, and it is not scored or recorded in the ledger.
2. **Club identity.** The owner still needs to run the first live CL audit. A provider club with
   no CL history whose name resembles a known club stops CL forecasts (abstention) until it is
   aliased or confirmed as new (see Club identity).
3. **Domestic data is stale.** openfootball/football.json, the free CC0 domestic source, ends on
   2026-09-20 for every 2026/27 league. `elo_global` abstains when the newest domestic result is
   more than 30 days old, so **CL v2's elo_global abstains live today**; CL v1 and the other CL
   v2 models still forecast. A fresher domestic feed (for example football-data.org's free
   domestic competitions) is the v1.1 path.
4. **Neutral venues.** naive, Poisson and Dixon-Coles have no neutral-venue term. They abstain
   on the final in the ledger and dashboard; elo_cl and elo_global forecast it without home
   advantage. Neutral matches are not scored in backtests.
5. **COVID 2020/21 relocations** are not marked as neutral, and those matches were also played
   behind closed doors. This affects the development split only.

## Live (v1.0): current season from football-data.org

Code: `src/notadegen/cl/live.py` and `cl/ties.py`. Tests: `tests/test_cl_live.py`, which uses
only SYNTHETIC provider JSON.

### Provider data

- **Requests.** `fetch-current --competition CL` makes 2 requests: `competitions/CL/matches`
  and `competitions/CL/standings`. It also makes 1 request to `competitions/CL/teams` when the
  stored club list is older than 7 days.
- **Stages.**

  | Provider stage | Internal stage | Round label |
  |---|---|---|
  | `LEAGUE_STAGE` | league | `League phase MD{n}` |
  | `PLAYOFFS` | playoff | `Knockout play-off MD{leg}` |
  | `LAST_16` | knockout | Round of 16 |
  | `QUARTER_FINALS` | knockout | Quarter-finals |
  | `SEMI_FINALS` | knockout | Semi-finals |
  | `FINAL` | final | Final |

  `GROUP_STAGE` (seasons before 2024/25) maps to group. Knockout fixtures whose clubs are not yet
  decided are skipped and counted in an info line.
- **90-minute score.**
  - When `duration` is `REGULAR`, the 90-minute score is `fullTime`.
  - Otherwise it is `regularTime`. `fullTime` is never used after extra time, because it includes
    extra-time goals and, in a shoot-out, the penalties.
  - A finished match without `regularTime` has an unknown 90-minute score: it is reported, kept
    out of training and outcomes, and never guessed.
- **Extra time and penalties.** The extra-time score (`regularTime + extraTime`) and the
  shoot-out score are kept separately in `aet_h/aet_a` and `pen_h/pen_a`, with `decided_by`.
- **Legs, ties and venues.**
  - Legs and tie ids are derived the same way as for the history (`build._assign_ties`).
  - A tie that goes to extra time after an unequal 90-minute aggregate is flagged.
  - Only the final is neutral.
- **Assessment profile** (`fdo.PROFILES["CL"]`).
  - The league phase has 36 clubs. Clubs are counted in league-phase rows only.
  - Stage counts are 144 / 16 / 16 / 8 / 4 / 1, and a season has at most 189 matches.
  - A stage over its count, more than one final, or more than 189 matches is an error.
  - A partial league phase or an odd tie is a warning.
  - The PL keeps its 20-club, 380-fixture profile unchanged.
- **Merge.**
  - The current frame is the history plus the provider rows.
  - The provider is authoritative for the seasons it returns: they replace those seasons.
  - A score that differs from history is a warning. A history fixture missing from the provider
    is an error.
  - A result counts as available from the later of kickoff + 3 h and the snapshot's real
    retrieval time.
  - A history file that was held after the forecast time is refused (leakage guard).

### Club identity

Reviewed on 2026-12-10 from the owner's first live run: "PAE AEK" maps to "AEK Athen (GRE)"
(alias). Como 1907, Fenerbahçe SK, LASK Linz, Real Betis Balompié, Sabah FK and Viking FK have no
CL match in 2011/12–2025/26 and are listed under `confirmed_new` (reported as reviewed
newcomers; they start from the newcomer rating). Fenerbahçe and Real Betis played CL group
stages before 2011/12, which the history does not cover.

- A provider club is matched to a CL history id in this order:
  1. an explicit alias in `config/team_aliases_football_data_org_cl.json`
     (`"provider name": "History Name (ASSOC)"`);
  2. the normalised name plus its association.
- The association comes from `competitions/CL/teams` (`area.code`), mapped from ISO codes to
  cl.txt codes (DEU→GER, NLD→NED, PRT→POR, CHE→SUI, …).
- A club with no history is marked `new_team`. When exactly one history club from the same
  association shares a name token, it is shown as a suggested alias. A suggestion is never
  applied automatically.
- Two provider clubs resolving to one id is an error ("ambiguous identity"), never a guess.
- The alias file starts empty. Fill it only from what a live `audit-current --competition CL`
  reports.

### Forecasts and the ledger

- Forecasts come from both frozen CL model sets: `config/models_cl_v1.json` (`fbdb0585cfb75265`)
  and `config/models_cl_v2.json` (`c83b00e6cf3e94bb`). They cover the 90-minute markets only
  (1X2, totals, BTTS, exact score), and every record is labelled with that.
- Ledger records use model versions `cl_v1` and `cl_v2` and carry `"competition": "CL"`. PL
  records carry `"PL"`. CL records also list the domestic file's sha256 among their inputs.
- Abstentions specific to the CL: models without a neutral-venue term on the final;
  `elo_global` when the domestic file is missing or more than 30 days old; every model when a
  look-alike club name is unresolved or the usual freshness checks fail.
- `collect`, `record-outcomes` and `ledger` share the one hash-chained ledger.
  `prospective_summary` reports results per competition, and its PL-only `by_horizon` view is
  unchanged.
- `scheduled-run` runs PL first, then CL, each in its own error boundary, so a CL failure is
  logged and the PL run still completes. CL is skipped when no CL history has been ingested.

### Tie simulator (`cl/ties.py`), an approximation

- It computes P(advance) for a two-legged tie from the two legs' 90-minute score matrices. An
  already-played leg 1 enters as its actual score.
- When the aggregate is level after 90 minutes (with no away-goals rule), extra time is 30
  minutes at independent Poisson rates of 1/3 of leg 2's 90-minute expected goals. If extra time
  is also level, penalties are 50/50.
- The final is one match: P(win in 90 minutes) + P(draw) × (extra time, then penalties).
- The extra-time and penalty assumptions are not fitted or validated. Because of that, the output
  is for reports and the dashboard only, never the ledger.

### Dashboard helper

```python
from notadegen.cl.live import cl_dashboard_view
view = cl_dashboard_view(data_dir, as_of, days_ahead=14, version="cl_v1")
```

It returns a `ClView` with these fields:
- `inputs`: the prospective inputs, with errors and warnings;
- `fixtures`: the upcoming fixtures;
- `forecasts`: one row per fixture and model;
- `matrices`: keyed by `(fixture_id, model)`;
- `ties`: one row per knockout tie, with `p_advance_a::<model>`;
- `model_errors`, `version` and `config_hash`.

### Owner commands (first live CL run)

```powershell
git pull
uv sync --locked
uv run notadegen cl-ingest                                 # CL history 2011/12-2025/26
uv run notadegen fetch-current --competition CL            # 2-3 requests; exit 0 = checks passed
uv run notadegen current-status --competition CL
uv run notadegen audit-current --competition CL            # NEW_CLUB lines: add aliases if any are wrong
uv run notadegen collect --competition CL                  # 90-minute forecasts into the ledger
uv run notadegen scheduled-run                             # PL then CL, as the task scheduler runs it
uv run notadegen ledger
```

Check:
1. 36 league-phase clubs.
2. `NEW_CLUB` lines name only clubs that are genuinely new to the CL since 2011/12. For any
   other club, add an alias and rerun `audit-current`.
3. `DECIDED_AFTER_90` lists the extra-time matches with their 90-minute scores.
4. `data/raw/manifest.jsonl` contains no key.

