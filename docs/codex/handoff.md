# Codex handoff

> Merged on 2026-12-24 with changes to locks and backup status. See the milestone 1 section of
> [the main handoff](../HANDOFF.md). Manual lock recovery described below no longer applies.

2026-12-12. Audit and feasibility planning completed in `C:\Users\asahi\NotADegen-dev`. Scope was documentation and synthetic checks. No production state, credentials, frozen configs or historical test logs were accessed for execution or changed.

## Verified baseline

- Clean starting worktree on `codex/v1.1-data-intelligence`, tracking `origin/main`, at `ca9c82b59851f585b639a606a2fa41654e7bcfdc`. GitHub confirms PR #1 merged at that commit, and read-only remote ref inspection found the same remote `main`. Local `main` points to the older initial commit `b3b8e05`. No local tags or remote `v1*` tags were listed. The documented v1.0.0 is a merged PR and package version. [PR #1](https://github.com/Sherap24/NotADegen/pull/1)
- Windows PowerShell, Git for Windows 2.47.1, uv 0.12.21 and workspace Python 3.12.6. The existing venv ran pytest 9.2.0 and Ruff.
- `.venv/Scripts/python.exe -m ruff check .` passed. Initial pytest run with its default temp directory produced 164 passes and 116 setup permission errors. With a fresh workspace-local `--basetemp`, the full suite passed **280 tests in 96.70 seconds**. No frozen holdouts were run. CI workflows were inspected. Production operation is backed by the earlier owner-reported [release checklist](../release_checklist.md).
- Documentation changes are in [AGENTS.md](../../AGENTS.md), [audit.md](audit.md), [roadmap.md](roadmap.md), this file and the active roadmap pointer in [development_plan.md](../development_plan.md).

## M0 reliability hardening

Implementation commit `c1d6c3e74dc507bcfcb66185881c544c2934b111` on `codex/v1.1-data-intelligence`. No push or production rollout. The implementation checks forecast timing at append, checks continuity against verified backups, reports backup status per destination, and prevents stale outcomes from superseding newer observations. PL and CL use `prospective_v2` when assembling updated live input evidence. PL uses a single cutoff for the forecast and reliability display. The CL live builder fits the captured domestic bytes and verifies history against its report. Qualification requires an eligible final or the complete two-leg state. Frozen configurations and historical test-run logs were preserved.

- Targeted checks passed across ledger/scheduler/CL live (71), PL/dashboard/provider/CLI (56), and CL live/domestic/store (41). Counts overlap.
- Final `.venv/Scripts/python.exe -m pytest --basetemp <isolated workspace directory> --tb=short` passed **319 tests in 76.45 seconds**. An earlier full run caught the injected file-open timing regression before its fix. Ruff, staged hygiene and diff whitespace checks passed. No retrospective holdouts, live API calls or Windows task changes were part of validation.
- A fresh reviewer found stale outcome ordering, split PL build reads, mismatched CL report/frame, invalid archived observations and failed scheduler lock initialization. The changes address all five, with synthetic regressions for each area.

## Compatibility and remaining limits

- Existing valid ledger records and DuckDB files remain readable. The next normal PL ingest adds the active-run metadata pointer transactionally. Historical build timestamps with missing source observations retain the legacy fallback with a warning. Forecast reporting can distinguish the input policy on each record. Existing ledger deduplication keys are preserved.
- A crashed collector can leave a lock that requires manual recovery after all writers stop. Continuity detects intact-prefix loss only against surviving trusted evidence. A forecast timestamp marks the pre-write check while the lock is held. An OS stall during the write cannot be ruled out. See the updated [recovery guide](../prospective.md#recovery).
- The domestic CL input still depends on the pinned artifact and its existing publication metadata. Exact bytes are bound during each fit. Long-term immutable archives and per-association freshness belong to the domestic ingestion milestone. The old openfootball-only PL kickoff fallback remains a prospective eligibility risk to address before wider collection. No prediction quality gain is claimed.

## Next engineering steps

The pushed M0 baseline at `17695e0` passed `test`, `real-data` and `windows` in
[GitHub Actions](https://github.com/Sherap24/NotADegen/actions/runs/48945228068).
The follow-up changes require a provider-confirmed PL kickoff for forecasts, keep fixture-level
abstentions retryable and report prospective metrics by policy and code fingerprint. The CLI's
`by_cohort` report includes resolved coverage by model. The existing ledger schema and keys
still apply. The synthetic recovery test checks a staged file replacement and chain verification,
and tests clear inherited data, backup and credential environment variables.

1. With owner permission, commit and push the follow-up to the development branch for
   cross-platform CI. Validate these changes on Windows using the synthetic tests. Keep the
   working installation on its current release during review.
2. Build the Bundesliga pilot using pinned CC0 inputs and a provider profile, then roll out PD,
   SA and FL1 after source-rights and data-quality checks. Use local CL Elo shadow runs to
   measure coverage and abstentions.
