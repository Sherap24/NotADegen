# Release acceptance checklist: v1.0.0

Release acceptance for PR 1 (merged after these checks passed). Items marked **(CI)** are checked by
GitHub Actions on every push (Linux and `windows-latest`); the rest need your machine, your key
or your judgement.

## Already confirmed by the owner (b0f0494, 2026-12-10, owner-reported)

- [x] `uv sync`, tests, `verify`, CL hash `0d675e47…`, domestic `file_sha256` `92273e42…`.
- [x] CL v1 and v2 validation numbers match the documented values.
- [x] Ledger OK, 32 records, head `593702102ccb5754`.
- [x] Key check: 380 files scanned, 0 containing the key.
- [x] The registration script stops on failure instead of reporting success.
- [x] Dashboard: PL (all eight model rows, probabilities, expected goals, heatmaps, goal
      distributions) and CL (switching, model selection, standings, fixture selection,
      90-minute labels); CL global Elo abstains because domestic data ends 2026-09-20.

## Release blockers: all passed (owner-reported, daebcc4, 2026-12-10)

Results below are as reported by the owner from a non-admin Windows PC; they were not
reproduced in the cloud development session (it has no key and no Windows desktop).

- [x] (CI) `test`, `real-data` and `windows` jobs green on `daebcc4`, including registration
      by a standard (non-admin) local user.
- [x] Task registration: `Registered and verified`, all 16 hourly triggers plus the log-on
      trigger, no fallback, no admin rights. State `Ready`; wrapper exit 0.
- [x] `scheduled-run` (via the task): `ok=true`, `errors=[]`, `blocked_competitions={}` for PL
      and CL; automatic ledger backup created.
- [x] CL fresh fetch: 144 fixtures, 36 clubs, 108 completed, 0 overdue results.
- [x] CL audit: `assessment_ok=true`, `temporal_integrity_ok=true`, `errors=[]`,
      `suggested_aliases=0`; AEK alias resolved; six reviewed-newcomer notes as expected.
- [x] CL collection: `inputs_ok=true`; 0 eligible fixtures (next matches 19 January 2027).
- [x] Ledger `OK`: 32 records, head `593702102ccb5754` (unchanged).
- [x] Key check: 385 files scanned, 0 containing the key.
- [x] Dashboard: both competitions work; the sidebar separates task state, past execution,
      retrieval and forecast readiness; CL probabilities show without the override.
- [x] Override behaviour on blocked inputs (unticked by default, warning when ticked): covered
      by the automated dashboard test in CI; not exercised by the owner because no competition
      was blocked at the time.

## Open review items (visible, not blockers)

- **10 PL kickoff differences classed "reschedule or data error"** (owner audit 2026-12-10;
  73 differences, 63 provisional Saturday slots). They stay in `audit-current` output as
  `KICKOFF_UNEXPLAINED`; nothing suppresses or explains them. football-data.org's time is used.

## Upstream data limitations (not defects in this code)

- **football-data.org results can lag** (confirmed, owner-reported 2026-12-10): the nine CL
  matches of 9 December were still `TIMED` with null scores in the provider response hours after
  kickoff; a forced refresh later returned all nine as finished. While that happens, CL inputs
  are blocked by the unchanged 6-hour stale-results rule and forecasts abstain; the block clears
  on the next fetch that has the results. The earlier "6 played in standings" observation is
  consistent with the standings endpoint updating before the matches endpoint.
- Free domestic data ends 2026-09-20, so CL v2 `elo_global` abstains live by design.

## Documented limitations (future work, not blockers)

- The tie simulator's extra-time and penalty assumptions are not validated.
- football-data.org terms (storage, attribution) are unread.
- The shot-ratings experiment needs your football-data.co.uk CSVs.
- No model reliably beats the league rate on totals or BTTS.
- No resolved prospective forecasts yet; forecasts are made only while the PC is on.
- Tested vs untested registration: CI tests registration by an administrator and by a
  standard local account (both local accounts, task not run). A Microsoft or Entra (AzureAD)
  account, and running the task, are tested only on your PC.

## Future work noted by the owner (not blockers)

- Windows console encoding of accented club names (for example "Fenerbahçe") in command output.
- Clearer competition-specific retrieval timestamps in the sidebar (PL and CL separately).

## Validation sequence (completed)

The owner ran the incremental sequence from `b0f0494` to `daebcc4` on 2026-12-10 (results
above). It is kept in git history (`daebcc4:docs/release_checklist.md`); nothing remains to run
before the merge decision.
