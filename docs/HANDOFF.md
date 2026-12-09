# Handoff: M0 foundations

Date: 2026-12-09. Branch: `m0-foundations` (from `main` at `b3b8e05`). Status: **complete except
the network-blocked data checks; stopped for independent review. M1 not started.**

## What was done

1. **Plan v1.** The shared plan doc was updated in place to v1 with the review amendments; the
   code-relevant summary is in `docs/development_plan.md`.
2. **Data-source audit.** `docs/data_sources.md` covers football-data.co.uk, openfootball,
   StatsBomb, Kalshi, football-data.org, FBref and Understat, plus penaltyblog, soccerdata and
   withqwerty/open-football. Every claim is tagged [sample], [docs] or [unverified].
3. **Canonical schema v0.1.0.** `src/notadegen/schema.py`, documented in `docs/schema.md`
   (generated). Competition-agnostic, stable IDs, provider mappings, UTC timestamps, provenance,
   fixture status, separate result phases (FT, AET, PEN), long-format team stats, player tables,
   odds, prediction-market prices, snapshots, news and frozen forecasts.
4. **Snapshot infrastructure.** Immutable content-addressed raw store with observation,
   publication and event times; `available_as_of` and `assert_no_lookahead` enforce that a
   forecast only sees data observed before its forecast time.
5. **First parser.** openfootball JSON -> canonical rows, with validation that catches the real
   data errors found in the audit (tied shoot-outs, penalties without extra time, malformed
   scores, half-time above full time).
6. **Coverage profiler.** Field-by-season availability matrix for football-data.co.uk CSVs,
   tested on synthetic CSVs; `scripts/football_data_matrix.py` will run it on real files.
7. **Repo safeguards.** `.gitignore`, `.env.example`, uv lockfile, pytest, ruff, GitHub Actions
   CI, pre-commit scan script, licensing and security docs.

## Test and CI results

- Local: `uv run pytest` -> 65 passed; `uv run ruff check .` -> clean; schema doc in sync.
- GitHub Actions: run [48258993380](https://github.com/Sherap24/NotADegen/actions/runs/48258993380) on commit `ffcacc7` -> success (lint, schema-doc drift check, tests).

## Verified findings worth knowing

- openfootball UCL 2024/25 JSON records two round-of-16 shoot-outs as 4-4 and leaves the final's
  score empty; the text source has the correct values.
- openfootball EPL 2026/27 JSON (fetched 2026-12-09) has scores only up to 2026-09-20.
- openfootball club names change form across seasons; a provider mapping is required.
- StatsBomb has only 2 EPL seasons and mostly single UCL matches: not usable for baselines.

## Blocked or unverified

| Item | Why | Unblock |
| --- | --- | --- |
| football-data.co.uk field-by-season matrix, missingness, schema changes | Host refused by this session's environment network policy | Start the next session on the `notadegen` environment (allows the host), then run `scripts/football_data_matrix.py` |
| football-data.co.uk terms | "Private individuals only; not for commercial or data-training products using bots, scrapers or AI" | Owner confirms private, non-commercial research with a scripted download of season CSVs is acceptable |
| Kalshi soccer contract types, history depth, fees, data terms | API host refused by environment policy | Same environment; review in M4 |
| openfootball `time` time zone | 14:00 vs 15:00 kickoffs suggest mixed conventions | Cross-check against football-data.co.uk `Time` in M1 |
| penaltyblog licence | Not stated on PyPI; no LICENSE at repo root | Check repo or ask maintainer before depending on it |
| Code licence | Not chosen | Owner decision |

## Next steps (M1, after review and approval)

1. Unblock football-data.co.uk (environment + terms), build the real field-by-season matrix and
   commit it to `docs/data_sources.md`.
2. Loader for football-data.co.uk EPL 2000/01 to 2025/26 into the canonical tables via the
   snapshot store; team-name provider mappings.
3. Cross-check results against openfootball (target: at least 99.5% agreement, mismatches
   listed) and resolve the kickoff time-zone question.
4. Reproducibility test: rebuild from raw snapshots gives identical table hashes.
