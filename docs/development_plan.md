# Development plan v1 (summary)

The [active Codex roadmap](codex/roadmap.md) records the confirmed owner preferences and
supersedes the competition and deployment assumptions in this historical plan.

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
| M1 EPL data pipeline (**done**, amended) | EPL 2000/01 to 2025/26 (+2026/27 to date) from openfootball (CC0) instead of football-data.co.uk, whose terms exclude automated collection; a rebuild from raw gives identical hashes (also across machines in CI); text and JSON sources agree on 100% of 6,130 shared full-time scores, conflicts in dates/times listed; 380 matches a season, no duplicates, every team mapped. football-data.co.uk only as a manual local reconciliation. |
| M2 Chronological baselines (**done**) | Naive, independent Poisson, Dixon-Coles and Elo on identical fixtures at T-24h; development 2001/02-2022/23, validation 2023/24-2024/25, 2025/26 test evaluated once after freezing; log loss, Brier, RPS, calibration, week-block bootstrap intervals (docs/evaluation.md). No odds comparison: no permitted odds source. |
| M3 Fixtures and dashboard | Upcoming fixtures with source, fetch time and freshness; local Streamlit dashboard; abstain on missing or stale inputs; permitted current-data snapshot collection running. |
| M4 Paper-only comparison | Forecasts frozen and hashed before kickoff; Kalshi prices captured read-only after its terms and fees are confirmed; report net of fees with volume and spread. |
| M5 Champions League | UCL results with cross-league ratings; beats an Elo-only baseline on log loss in walk-forward. |
| M6 Event-data feasibility | Licence and coverage report for corners, cards and player events; models only where data passes the M1 quality checks. |

Each milestone ends with an updated `docs/HANDOFF.md`. For M1/M2 the owner authorised proceeding
through both milestones without an intermediate review (2026-12-09); a minimal Streamlit
dashboard was delivered early (part of M3's scope).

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
