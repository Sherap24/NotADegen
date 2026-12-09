# Development plan v1 (summary)

The full plan, with diagrams and sources, is the shared doc "NotADegen development plan v1"
(approved with amendments on 2026-12-09 after an independent ChatGPT review). This file keeps the
parts the code depends on, so the repository stays the source of truth.

## Scope

Soccer analytics, statistical forecasting and paper-only research. No automated wagering, order
execution, stake sizing or betting-recommendation optimisation.

## Competitions

- First statistical baseline: **English Premier League** (longest free history with odds).
- **Champions League** modelling at M5; data feasibility researched in M0 (openfootball: 189
  matches per season in 2024/25 and 2025/26). The schema is competition-agnostic from M0.

## Milestones

| Milestone | Acceptance criteria |
| --- | --- |
| **M0 Foundations** | Real samples where permitted, audit marking verified vs unverified; multi-competition schema with provenance, UTC and snapshots; public-repo safeguards, pytest and CI on a dedicated branch; HANDOFF.md. Stops for review. |
| M1 EPL data pipeline | EPL 2000/01 to 2025/26 loaded from football-data.co.uk; a rebuild from raw gives identical hashes; results agree with openfootball on at least 99.5% of shared matches, mismatches listed; 380 matches a season, no duplicates, every team mapped; field-by-season matrix from real files. |
| M2 Chronological baselines | Naive, independent Poisson, Dixon-Coles and Elo on identical fixtures and horizons; walk-forward development to 2022/23, validation 2023/24-2024/25, **2025/26 untouched** until a model is frozen; log loss, Brier, RPS, calibration with bootstrap intervals; gap to de-vigged odds only for seasons whose odds columns support it. |
| M3 Fixtures and dashboard | Upcoming fixtures with source, fetch time and freshness; local Streamlit dashboard; abstain on missing or stale inputs; permitted current-data snapshot collection running. |
| M4 Paper-only comparison | Forecasts frozen and hashed before kickoff; Kalshi prices captured read-only after its terms and fees are confirmed; report net of fees with volume and spread. |
| M5 Champions League | UCL results with cross-league ratings; beats an Elo-only baseline on log loss in walk-forward. |
| M6 Event-data feasibility | Licence and coverage report for corners, cards and player events; models only where data passes the M1 quality checks. |

Each milestone ends with an updated `docs/HANDOFF.md`, review by ChatGPT for major milestones, and
the owner's approval before the next starts.

## Evaluation protocol

- Expanding-window walk-forward by matchday; untouched final test season; 2026/27 as the
  prospective paper-only test.
- Identical fixture sets and documented forecast horizons (for example T-24h) for every model;
  abstentions reported, never silently dropped.
- Metrics: log loss (primary), Brier, RPS, calibration; match-level bootstrap and paired model
  comparisons.
- Versioned model configs, data hashes and seeds.
- Explicit handling of promoted teams, postponed fixtures, missing kickoff times, leakage (as-of
  snapshots) and distribution shift (per-season metrics).
- If Dixon-Coles fails to beat naive rates, investigate before declaring success; independent
  infrastructure work continues.
