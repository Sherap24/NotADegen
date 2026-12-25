# Domestic-league strength for Champions League forecasts (global club Elo)

Status: research experiment, 2026-12-10. Retrospective backtest (RETRO_V1, T-24h) on data
downloaded after the fact. The CL test split (2024/25-2025/26) was **not** run.

Question: CL clubs play 6-13 CL matches a season, so the CL-only `elo_cl` knows little about a
club's current form. Does adding the clubs' domestic top-flight matches improve 90-minute CL
forecasts?

## Sources

| Data | Repo, commit | Licence | Coverage used | Kickoff zone |
|---|---|---|---|---|
| CL (unchanged) | openfootball/champions-league `abfaeddc2ee3d14f99ecc163c9ddb46cb4d67cef` | CC0 1.0 | 2011/12-2025/26 | Europe/Paris |
| Premier League `en.1` | openfootball/football.json `e0819dc1af0f2e38c95e7c402529725d16316b71` | CC0 1.0 (LICENSE.md read in the clone) | 2010/11- | Europe/London |
| Bundesliga `de.1` | same | same | 2010/11- | Europe/Berlin |
| La Liga `es.1` | same | same | 2012/13- | Europe/Madrid |
| Serie A `it.1` | same | same | 2013/14- | Europe/Rome |
| Ligue 1 `fr.1` | same | same | 2014/15- | Europe/Paris |
| Primeira Liga `pt.1` | same | same | 2018/19- | Europe/Lisbon |
| Eredivisie `nl.1` | same | same | 2018/19- | Europe/Amsterdam |

* All seven leagues come from one repository and commit (the football.json commit is already
  pinned for the Premier League in `notadegen.ingest.sources.PINNED_REFS`), parsed with the
  existing football.json parser (`notadegen.ingest.openfootball.parse_matches`). The per-country
  txt repos (openfootball/espana, deutschland, italy; france now lives in openfootball/europe)
  were cloned too: CC0, same first seasons (espana 2012-13, italy 2013-14, europe/france
  2014-15), so they add nothing earlier. Earlier Spanish, Italian and French seasons are not in
  openfootball and were skipped; Portugal and the Netherlands start in 2018/19 (cheap to add, so
  added). Other associations (e.g. AUT, SCO, UKR) were not added.
* Kickoff times in the files are local wall-clock times. Checked from the 2023/24 slot
  frequencies: Bundesliga 15:30/18:30/20:30, Serie A 20:45/15:00/18:00, Ligue 1 21:00/15:00, La
  Liga 21:00/16:15/18:30, Eredivisie 14:30/20:00, Primeira Liga 15:30/18:00/20:30. These are the
  usual local slots, not UTC.
* Parsing: 32,834 domestic fixtures, 30,648 with a score, zero parser warnings (the JSON
  parser has no free-text lines to skip). Unscored rows: the 2026/27 season in progress, the abandoned 2019/20 Ligue 1 (101) and
  Eredivisie (74) seasons, and gaps in the pinned files: the last round of 2024/25 La Liga and
  Serie A (10 matches each, `"score": {}`) and one match each in 2025/26 Ligue 1 and Eredivisie.
  Unscored matches are not used.

## Identity

`config/team_aliases_domestic_cl.json`, reviewed by hand against every distinct name and the
seasons it appears in:

* `to_cl`: each domestic spelling of a club that played in the CL maps to its CL name (as in
  `data/cl/cl_matches.csv`); the id is `notadegen.cl.build.team_key` of that name, so English
  clubs also keep their Premier League ids.
* `renames`: spellings of non-CL clubs merged across seasons (e.g. `Werder Bremen` ->
  `SV Werder Bremen`). AVS (founded 2023) is deliberately not merged with CD Aves.
* `build_domestic_frame` fails (severity "error") on: two names of one club in the same league
  season, two names resolving to one id in a season, one id in two leagues, a domestic name that
  hits a CL id without a reviewed `to_cl` entry, and a `to_cl` target that is not a CL club or
  belongs to another association. CL clubs from a covered association that never matched are
  listed as issues, never guessed.

Result: 239 domestic clubs, **54 CL clubs matched** (ENG 9, ESP 10, GER 11, ITA 8, FRA 8 +
Monaco, POR 4, NED 3), **0 errors, 0 unmatched** CL clubs from the covered associations.

Coverage of CL target matches (non-neutral, played) where the club played in a covered league
that season: development 43% both clubs, 46% one club, 11% neither (by season, at least one
club covered: 79% in 2013/14 rising to 97% from 2018/19); validation 61% both, 35% one, 4%
neither.

## Method

`elo_global` (`src/notadegen/cl/global_elo.py`), built through `build_cl_model`:

* One Elo rating per club, replayed over domestic and CL matches in the order their results
  became available (ClubElo-style; league strength is not a parameter but emerges because CL
  matches move points between leagues and domestic matches spread them inside a league).
  Domestic: K `k_dom`, home advantage `hfa_dom`. CL: K `k_cl`, home advantage `hfa_cl`, **zero at
  neutral venues**. World Football Elo goal-difference multiplier, as the league Elo.
* New clubs: promoted clubs start at the mean of the three lowest regressed ratings of last
  season's league (as `EloModel`); clubs new to the CL, and clubs of a league in its first
  covered season, get the `elo_cl` association prior (CL pool mean + `newcomer_offset`, shrunk
  toward the association's recent CL clubs); league-entry clubs add `entry_offset`.
* Season boundary: covered-league clubs regress toward their league mean by
  `season_regression`, other recent CL clubs toward the CL pool mean.
* Optional league offsets `delta_L` (added to a club's rating in CL matches only; updated by
  cross-league CL results with K `offset_k`; shrunk toward 0 by `offset_regression` each season).
* Goal mapping: the two Poisson regressions of `EloModel.fit` on the pre-match rating
  difference, fitted on **CL matches only** (window 6 years, half-life 3 years, as `elo_cl`).
* Leakage: walk-forward targets and training rows are exactly those of `cl_walk_forward`. The
  model loads the domestic frame itself and uses only rows with `result_available_utc < anchor`
  (RETRO_V1: kickoff + 3h), asserting it for both domestic and CL rows. The replay state is
  reused between anchors only after an event-by-event prefix check; a test checks cached and
  fresh replays agree.

Citations:

* Hvattum, L. M. & Arntzen, H. (2010). Using ELO ratings for match result prediction in
  association football. International Journal of Forecasting 26(3), 460-470. Abstract verified
  earlier (docs/research/track_c_open_source_research.md); they use Elo differences as
  covariates in ordered logit for 1X2, not a Poisson goal mapping.
* ClubElo (clubelo.com): single European club Elo across leagues. **Secondary only**: the site was
  blocked from this sandbox; description from soccerdata/penaltyblog docs
  (docs/research/track_a_champions_league.md).
* World Football Elo goal-difference multiplier and the league offset with shrinkage design:
  as already used/planned in this repository (models/elo.py, track A plan); not re-verified here.

## Tuning on development only

Development split 2013/14-2021/22, 1,104 non-neutral matches. Fixed: `hfa_dom` 60,
`newcomer_offset` -50, `assoc_weight` 1, `entry_offset` -100 (the `elo_cl` v1 values where they
exist). Grid 1 (72 configurations, declared before running): `k_dom` {10, 20} x `k_cl`
{20, 30, 40} x `hfa_cl` {50, 70} x `season_regression` {0.1, 0.25} x offsets {none, K 5, K 10
(both shrink 0.5)}. Its best sat on edges (K_cl 40, HFA 70, regression 0.1), so grid 2 (32, 30 new)
went one step further: `k_dom` {20, 30} x `k_cl` {40, 50} x `hfa_cl` {70, 90} x regression
{0.05, 0.1} x offsets {none, K 5}. 102 configurations in total.

* Best (chosen by lowest dev 1X2 log loss): `k_dom` 20, `k_cl` 40, `hfa_cl` 90,
  `season_regression` 0.05, **no offsets**: 0.9168. It is still on the edge of `hfa_cl` and
  `season_regression`; further steps were not taken (the top configurations differ by <0.001).
* Robustness: 98 of 102 configurations beat `elo_cl` (0.9317) on dev; the median is 0.9211; 7 beat
  Poisson (0.9178). Best by family: no offsets 0.9168, offsets K 5 0.9177, K 10 0.9189.
* Best by parameter value: `k_dom` 10/20/30: 0.9186/0.9168/0.9199; `season_regression`
  0.05/0.1/0.25: 0.9168/0.9176/0.9228.

Dev selection over 102 configurations makes the dev numbers of `elo_global` optimistic (`elo_cl`
and Poisson were also tuned on dev, over smaller grids).

### Development (1,104 matches; selection-biased for elo_global)

| model | 1X2 LL | Brier | RPS | totals LL | O2.5 LL | BTTS LL | exact LL |
|---|---|---|---|---|---|---|---|
| naive | 1.0505 | 0.6344 | 0.2331 | 1.9066 | 0.6826 | 0.6942 | 3.2615 |
| poisson | 0.9178 | 0.5408 | 0.1876 | 1.9002 | 0.6916 | 0.6939 | 3.0183 |
| elo_cl | 0.9317 | 0.5484 | 0.1913 | 1.8916 | 0.6817 | 0.6933 | 3.0282 |
| elo_global_off (ablation, offsets K 5) | 0.9177 | 0.5393 | 0.1872 | 1.8919 | 0.6790 | 0.6902 | 3.0021 |
| **elo_global** | 0.9168 | 0.5388 | 0.1869 | 1.8915 | 0.6790 | 0.6904 | 3.0011 |

Paired differences, `elo_global` minus reference (mean [95% CI], ISO-week block bootstrap,
1,000 resamples):

| metric | vs elo_cl | vs poisson |
|---|---|---|
| 1X2 log loss | -0.0149 [-0.0293, -0.0013] | -0.0010 [-0.0155, +0.0128] |
| Brier 1X2 | -0.0097 [-0.0185, -0.0010] | -0.0021 [-0.0125, +0.0075] |
| RPS | -0.0044 [-0.0087, -0.0003] | -0.0006 [-0.0053, +0.0036] |
| totals LL | -0.0001 [-0.0068, +0.0062] | -0.0088 [-0.0266, +0.0091] |
| O2.5 LL | -0.0027 [-0.0083, +0.0029] | -0.0126 [-0.0267, +0.0012] |
| BTTS LL | -0.0029 [-0.0056, -0.0001] | -0.0035 [-0.0125, +0.0052] |
| exact-score LL | -0.0272 [-0.0462, -0.0088] | -0.0173 [-0.0413, +0.0057] |

By season (1X2 LL), `elo_global` is at or below `elo_cl` in 8 of 9 dev seasons (2014/15:
0.9381 vs 0.9302 is the exception). Calibration (logistic slope, 1 = ideal): home 0.99, draw
0.96, away 0.96 for `elo_global` vs 0.93, 0.78, 0.93 for `elo_cl`; ECE about 0.02 for both.

## Validation (checked once, 248 matches)

The single dev-chosen configuration and the offsets ablation, run once on 2022/23-2023/24:

| model | 1X2 LL | Brier | RPS | totals LL | O2.5 LL | BTTS LL | exact LL |
|---|---|---|---|---|---|---|---|
| naive | 1.0503 | 0.6341 | 0.2328 | 1.9221 | 0.6927 | 0.6942 | 3.2897 |
| poisson | 0.9192 | 0.5413 | 0.1889 | 1.9308 | 0.7036 | 0.7090 | 3.0597 |
| elo_cl | 0.9128 | 0.5365 | 0.1863 | 1.9059 | 0.6779 | 0.6971 | 3.0282 |
| elo_global_off (ablation) | 0.8923 | 0.5212 | 0.1791 | 1.8972 | 0.6662 | 0.6997 | 2.9917 |
| **elo_global** | 0.8902 | 0.5200 | 0.1785 | 1.8967 | 0.6660 | 0.6998 | 2.9892 |

| metric | elo_global - elo_cl | elo_global - poisson |
|---|---|---|
| 1X2 log loss | **-0.0227 [-0.0382, -0.0055]** | -0.0290 [-0.0557, -0.0050] |
| Brier 1X2 | -0.0166 [-0.0270, -0.0049] | -0.0214 [-0.0394, -0.0053] |
| RPS | -0.0078 [-0.0129, -0.0022] | -0.0103 [-0.0182, -0.0029] |
| totals LL | -0.0092 [-0.0160, -0.0017] | -0.0341 [-0.0690, -0.0010] |
| O2.5 LL | -0.0120 [-0.0183, -0.0049] | -0.0376 [-0.0588, -0.0159] |
| BTTS LL | +0.0027 [-0.0047, +0.0109] | -0.0092 [-0.0285, +0.0138] |
| exact-score LL | -0.0390 [-0.0629, -0.0138] | -0.0705 [-0.1128, -0.0329] |

By season: 2022/23 0.8812 vs `elo_cl` 0.9124; 2023/24 0.8991 vs 0.9132. Offsets ablation vs
`elo_cl`: -0.0206 [-0.0355, -0.0026]. Calibration on 248 matches is noisy: 1X2 slopes
1.14/1.80/1.24 (home/draw/away; `elo_cl` 1.11/1.70/1.33), i.e. forecasts slightly too cautious
for both; the O2.5 slope (2.2) and BTTS slope (negative) say the goal-market side of every model
here has little resolution, not that `elo_global` is better calibrated there.

## Conclusion (cautious)

* Adding domestic top-flight results through a single global Elo improved CL 1X2 forecasts over
  the CL-only `elo_cl` on development (-0.015 log loss, CI excluding 0, selection-biased) and on
  the once-checked validation split (-0.023, 95% CI [-0.038, -0.006]), in 10 of 11 seasons, with
  better Brier, RPS and exact-score log loss. The effect is plausible (domestic leagues give
  30-38 extra matches a season per club) and robust to the grid (98 of 102 dev configurations
  beat `elo_cl`).
* Against Poisson the dev difference is nil; the validation gain over Poisson (-0.029) has a CI
  excluding 0 but rests on 248 matches over two seasons;
  it is not claimed as general superiority.
* League offsets with shrinkage added nothing on top of the shared scale (dev best without them;
  the ablation is within 0.002 on both splits). Totals/BTTS gains are small or absent.
* Because the validation gain over `elo_cl` was clear and in the direction seen on dev,
  `config/models_cl_v2.json` (version `cl_v2`, hash `c83b00e6cf3e94bb`) was written: the cl_v1
  models unchanged plus the dev-chosen `elo_global`. The test split was not run.

## Limitations

* Burn-in is short: domestic data starts 2010/11 (ENG, GER), 2012/13 (ESP), 2013/14 (ITA),
  2014/15 (FRA), 2018/19 (POR, NED); early dev seasons have less domestic coverage. League levels
  start equal and are only moved by CL matches and the entry prior; no Europa/Conference League
  or qualifier matches link the leagues.
* Clubs from uncovered associations (11% of dev, 4% of validation matches have no covered club)
  are rated from CL matches only, as in `elo_cl`.
* Results are the files' current values (RETRO_V1); 22 domestic matches without scores in the
  pinned commit are skipped. The 2019/20 season boundary (COVID) is triggered by the first
  2020/21 event (Ligue 1, 21 Aug 2020), before the August 2020 CL rounds.
* The CL test split (2024/25-2025/26) was already evaluated once for cl_v1; a cl_v2 test run
  would be the first for `elo_global` but not a fresh hold-out for the cl_v1 models.
* Changing `cl/models.py` (the build hook) changes `cl_code_fingerprint`; `cl/global_elo.py` is
  not in `CL_FINGERPRINT_FILES` yet.

## Forecast-time data and reproduction

`elo_global` reads `data/cl/domestic_matches.csv` (or `domestic_path` in its config). To wire:

* `notadegen.cl.global_elo.ingest_domestic(store, data_dir, local_dir=None, cl_frame=...)`
  snapshots the pinned football.json files through `notadegen.ingest.sources.acquire` into the
  `SnapshotStore`, builds the frame with the identity checks, writes
  `data/cl/domestic_matches.csv` and returns a report (non-empty "error" issues -> exit 1).
  Suggested CLI: `notadegen cl-ingest-domestic [--domestic-dir CLONE]`.
* `notadegen.cl.global_elo.load_domestic(data_dir)` reads the frame back.
* For live forecasts the pinned commit must be advanced (and re-reviewed) to see current
  domestic results; the prospective rule then needs snapshot observation times, which this
  retrospective experiment does not use.

Reproduce (writes only to `/tmp/cl_domestic`; about 15 minutes):

```
git clone https://github.com/openfootball/football.json /tmp/domsrc/football.json
git -C /tmp/domsrc/football.json checkout e0819dc1af0f2e38c95e7c402529725d16316b71
uv run python scripts/experiment_cl_domestic.py ingest --domestic-dir /tmp/domsrc/football.json
uv run python scripts/experiment_cl_domestic.py dev
uv run python scripts/experiment_cl_domestic.py validation
```

CL frame: `data/cl/cl_matches.csv` (`notadegen cl-ingest`, commit abfaeddc; content hash
`0d675e4753a4e4fd...`).
Tests: `uv run pytest -q tests/test_cl_domestic.py`.

## Test split: one run of the frozen CL v2 (added by the lead, 2026-12-10)

`config/models_cl_v2.json` (`c83b00e6cf3e94bb`) was evaluated **once** on test (2024/25–2025/26,
376 matches) after the dev-only selection and the single validation check. The run is logged in
`config/test_runs_cl.jsonl`. These seasons had already been opened once for CL v1, so this is
not an untouched test set for CL v2. The domestic file came from the pinned football.json commit
`e0819dc`.

| | 1X2 log loss | Total goals vs naive | Over 2.5 vs naive |
|---|---|---|---|
| elo_global | 0.9316 | −0.0197 [−0.0363, −0.0034] | −0.0079 [−0.0180, +0.0032] |
| elo_cl | 0.9372 | −0.0135 [−0.0274, +0.0015] | −0.0084 [−0.0166, −0.0004] |
| poisson | 0.9298 | +0.0071 | −0.0027 |

Paired 1X2 differences on test:
- elo_cl − elo_global = +0.0056 [−0.0182, +0.0287];
- elo_global − poisson = +0.0018 [−0.0316, +0.0335].

**Reading.** The validation gain over elo_cl (−0.023, with an interval excluding zero) points the
same way on test but is smaller, and its interval includes zero. elo_global is not reliably
better than Poisson on test. It is the only CL model whose total-goals log loss beats naive with
an interval excluding zero on test. CL v2 is used alongside CL v1 (not instead of it) in the
prospective ledger, so live results can settle the question.

## Correction, 2026-12-24: 66 English results dated a year early

The pinned source dates the 66 Premier League matches of the 2019/20 restart in June and July 2019 instead
of 2020. The Premier League build corrects this. `domestic_matches.csv` did not, so `elo_global` saw those
results about a year too soon in its 2019/20 backtest. That is a leak.

Rerun with corrected dates, same frozen settings, 1X2 log loss:

| Split | As published | Corrected | Corrected minus published |
| --- | --- | --- | --- |
| Development, 1,104 matches | 0.9168 | 0.9169 | +0.0001 [-0.0004, +0.0006] |
| Validation, 248 matches | 0.8902 | 0.8903 | +0.0001 [+0.0000, +0.0002] |

The gain over `elo_cl` is the same to within 0.0001 on both splits, so no conclusion changes. The settings
were not chosen again, and the test split was not rerun. The file and the frozen model are left as they are:
fixing them changes the pinned file hash and the CL code fingerprint, which is the owner's decision.
