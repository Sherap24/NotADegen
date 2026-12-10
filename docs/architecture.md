# Architecture (v1.0)

NotADegen is a single-user, local application: a Python package (`src/notadegen`), a command
line (`notadegen`), a Streamlit dashboard (`app/`) and a git-ignored data folder (`data/`). There
is no server, no database service and no cloud component. CI runs on GitHub Actions with no
secrets.

## Components

| Area | Modules | Role |
| --- | --- | --- |
| Raw store | `snapshots.py` | Immutable, sha256-addressed copies of every download in `data/raw/`, listed in `manifest.jsonl` with the real retrieval time. URLs are stored without credentials |
| Identity and time | `ids.py`, `timeutil.py`, `availability.py` | Deterministic UUIDv5 ids; local-to-UTC kickoffs; the availability policies `retrospective_v1` (backtests) and `prospective_v1` (live) that decide when a result may be used |
| PL history | `ingest/openfootball_txt.py`, `ingest/openfootball.py`, `quality.py`, `pipeline.py`, `store.py`, `db.py`, `matches.py` | openfootball files pinned to a commit → reconciled canonical tables in DuckDB → the model-ready match frame. `verify` rebuilds from the snapshots and compares hashes |
| CL history | `cl/source.py`, `cl/parse.py`, `cl/build.py` | openfootball champions-league (pinned) → a CL frame with stages, legs, ties, neutral venues and 90-minute scores (extra time and penalties kept apart) |
| Current season | `ingest/football_data_org.py`, `cl/live.py` | football-data.org v4 client (key in a header only, rate limited, retries, snapshots), parsing, team reconciliation, competition profiles (PL: 20 clubs and 380 matches; CL: 36-club league phase and knockouts), freshness and completeness checks, merge with the history (football-data.org is authoritative for the current season) |
| Domestic strength | `cl/global_elo.py` | openfootball/football.json domestic leagues (pinned) for CL v2's `elo_global`, with a 30-day freshness rule |
| Models | `models/` (naive, Poisson, Dixon-Coles, Elo, totals), `cl/models.py`, `cl/global_elo.py` | Each model returns a full 0-10 × 0-10 score matrix, from which every market is derived, so markets are coherent. `NeutralGuard` makes models without a neutral-venue term abstain on the CL final in live use |
| Evaluation | `evaluation/walkforward.py`, `metrics.py`, `protocol.py`, `cl/evaluate.py` | Chronological walk-forward at T-24h with leakage assertions; log loss, Brier, RPS, totals and BTTS scores, calibration, week-block bootstrap intervals; frozen configs with hashes and a log of every test-split run |
| Prospective | `prospective.py`, `ledger.py`, `scheduled.py` | Inputs held before the forecast time, abstention rules, the append-only hash-chained ledger, outcomes, prospective metrics, and the unattended hourly run with locks, retries, logs and verified backups |
| Research context | `research.py`, `match_stats.py`, `audit/` | Imported team news (source required), football-data.co.uk statistics you downloaded (provenance-tracked, never a model input), live-data audits and field probes |
| Dashboard | `app/streamlit_app.py`, `app/cl_section.py`, `app/intel_data.py`, `app/dashboard_data.py` | Reads local files only. PL and CL pages, evaluation and ledger pages |

## Data flow

```
openfootball (CC0, pinned)      football-data.org (your key)      your football-data.co.uk CSVs
          │                                │                                   │
          ▼                                ▼                                   ▼
   snapshots (raw, immutable, sha256, retrieval time)                  research store (local)
          │                                │                                   │
   parsers + checks ─────────────► merge (provider wins for the current season)   │
          │                                │                                   │
          ▼                                ▼                                   │
   match frame (availability policy) ──► frozen models ──► forecasts ◄── context only
          │                                                │
   walk-forward backtests ─► reports        ledger (append-only) ─► prospective metrics
                                   └──────────► dashboard ◄─────┘
```

## Guarantees and where they are enforced

| Guarantee | Enforcement | Tests |
| --- | --- | --- |
| No look-ahead in backtests | `anchor_batches` asserts every training row was available before the anchor; `global_elo` asserts the same for domestic rows | `test_walkforward.py`, `test_cl_domestic.py` |
| Frozen models are not edited or tuned on test | Config hashes checked on load; test runs require `--confirm-frozen` and are logged in `config/test_runs*.jsonl` | `test_football_data_and_protocol.py`, `test_cl.py` |
| Forecasts precede kickoff and their inputs | Ledger checks the real clock (±10 min), kickoff, and that every input snapshot was observed before the forecast time | `test_ledger_prospective.py` |
| The ledger is append-only and tamper-evident | Hash chain verified before every append; one write + fsync per record; lock file with stale takeover; backups refused if the ledger shrank or was rewritten | `test_ledger_prospective.py`, `test_scheduled.py` |
| Inadequate inputs never produce silent forecasts | Freshness, completeness, identity and domestic-age checks become abstention records with reasons; the dashboard hides probabilities behind the same gate | `test_cl_live.py`, `test_football_data_org.py`, `test_app.py` |
| No credentials or third-party data in git | `.gitignore`, `scripts/check_staged.py`, hygiene tests, key redaction in errors | `test_repo_hygiene.py`, `test_football_data_org.py` |

## Versions

| Competition | Model set | Config hash | Status |
| --- | --- | --- | --- |
| PL | Baseline v1 (`config/models.json`) | `0d925f8ec499f73f` | frozen, reference |
| PL | Baseline v2.1 (`config/models_v2_1.json`) | `628cf4e238dd97f4` | frozen |
| CL | CL v1 (`config/models_cl_v1.json`) | `fbdb0585cfb75265` | frozen |
| CL | CL v2 (`config/models_cl_v2.json`) | `c83b00e6cf3e94bb` | frozen |

Every set is collected prospectively; none is declared the winner (docs/HANDOFF.md).
