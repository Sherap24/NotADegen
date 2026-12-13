# Codex handoff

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
2. Review the offline Bundesliga pilot below before any wider rollout. Use local CL Elo
   shadow runs to measure coverage and abstentions when the domestic spine is ready.

## M1 offline Bundesliga pilot

This work started at `4ca9f99f73b2b0c46deeda980c15c4c2ce6dacd9`. The CLI reads
`<season>/de.1.json` directly from local Git objects at openfootball/football.json revision
`e0819dc1af0f2e38c95e7c402529725d16316b71`. The pinned `LICENSE.md` declares CC0 1.0.
The default range covers 2010/11–2025/26. Narrower ranges use `--first-season` and
`--last-season` with season start years. The profile uses Europe/Berlin, July-to-July date
boundaries, 18 clubs and 306 full-time results for each season. Fixture IDs use the canonical
competition, season and ordered club pair. Team IDs use the existing reviewed German aliases
from the domestic Elo configuration and an explicit list of other reviewed source spellings.

Both commands require an explicit `--data-dir`. `bl1-build` reports rejected input or
coverage issues as JSON and exits nonzero. A successful build replaces `bl1/current.json` with
the accepted manifest in one filesystem operation. The manifest selects an immutable directory
containing `history.json`, a copy of the manifest, the license and raw snapshots. Use the
bundle named in one read of the current manifest when opening those files. `bl1-audit` checks
the published manifest, output, license and raw input bytes and prints recorded coverage.
An interrupted publication can leave an unreferenced directory. Older bundles also remain
available for inspection. Acquisition times record local reads. Upstream publication and
event timestamps for the source snapshots are unavailable.

### PowerShell reproduction

Run from the development worktree. Use a fresh scratch directory for each test run because
pytest manages and clears its `--basetemp`. The clone is the acquisition step. Both BL1 commands
operate offline from that point.

```powershell
$pilot = Join-Path (Get-Location) ('.m1-bl1-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $pilot | Out-Null
$python = '.venv/Scripts/python.exe'
$source = Join-Path $pilot 'football.json'
$isolated = Join-Path $pilot 'isolated-final'
git clone --no-checkout https://github.com/openfootball/football.json $source

& $python -m notadegen.cli --data-dir $isolated bl1-build --source-dir $source |
    Set-Content -Encoding utf8 (Join-Path $pilot 'build-final.json')
if ($LASTEXITCODE) { throw 'BL1 build failed' }
& $python -m notadegen.cli --data-dir $isolated bl1-build --source-dir $source |
    Set-Content -Encoding utf8 (Join-Path $pilot 'rebuild-final.json')
if ($LASTEXITCODE) { throw 'BL1 rebuild failed' }
& $python -m notadegen.cli --data-dir $isolated bl1-audit |
    Set-Content -Encoding utf8 (Join-Path $pilot 'audit-final.json')
if ($LASTEXITCODE) { throw 'BL1 audit failed' }
$first = Get-Content (Join-Path $pilot 'build-final.json') -Raw | ConvertFrom-Json
$current = Get-Content (Join-Path $isolated 'bl1/current.json') -Raw | ConvertFrom-Json
if ($first.output_sha256 -ne $current.output_sha256) { throw 'Output hashes differ' }
if (Compare-Object $first.inputs.sha256 $current.inputs.sha256 -SyncWindow 0) {
    throw 'Input hashes differ'
}
Get-FileHash -Algorithm SHA256 (Join-Path $isolated "bl1/$($current.bundle)/history.json")
$current.inputs | Select-Object season, sha256
$current.coverage | Format-Table

& $python -m pytest tests/test_bl1_history.py tests/test_pipeline.py tests/test_store_cli.py tests/test_snapshots.py tests/test_openfootball.py --basetemp (Join-Path $pilot 'pytest-targeted-final') --tb=short
& $python -m ruff check .
& $python -m pytest --basetemp (Join-Path $pilot 'pytest-full-final') --tb=short
git diff --check
```

### Real-input verification

- Both builds reproduced output SHA-256
  `85b17aecec8bbc10111b152f59731d0ab1af17473e8a810e452503f1d43ef462`.
  The audit verified all 16 raw hashes and the published output. The manifest includes every
  input hash and observation. License SHA-256 is
  `36ffd9dc085d529a7e60e1276d73ae5a030b020313e6c5408593a6ae2af39673`.
  The effective identity map SHA-256 is
  `1008e67f708c0daa2c6676048e62eac16de3045e0dffb0c6f1e5d0391a84a260`.
  The verified manifest was retained at
  `build/m1-bl1-942e774cd5664ff4ab206c909d843ccb/isolated-final/bl1/current.json`
  in the ignored local build directory and passed audit after the move.
- All 16 seasons passed with 18 clubs and 306 full-time results each, for 4,896 total.
  All source rows carried kickoff times. Half-time coverage ranged from 90.8% to 96.1%.
  The last result was dated 2026-05-16. There were zero unresolved names, fixture collisions,
  score conflicts or full-time gaps in the accepted seasons. The checks establish internal
  consistency for one pinned source.
- Seasons before 2010/11 stay outside the pilot. The pinned 2026/27 file has 36 scored fixtures
  out of 306 and stays outside the completed-season profile. Live collection, cross-provider
  reconciliation and CL Elo integration remain future work.

### Synthetic verification

- The targeted CLI, pipeline, store, snapshot and parser checks passed all 26 tests. They
  cover pinned Git objects, rebuilds, unresolved spellings, identity and fixture collisions,
  score conflicts, result gaps, output tampering and an injected failure at manifest replacement.
- The final full synthetic suite passed 328 tests in 200.78 seconds. Ruff and
  `git diff --check` passed.
- The existing synthetic dual-source PL fixture produced identical tables and hashes with
  the starting and updated builders. Its content SHA-256 was
  `0d1d47270198be9d238175f18785ae915a3a29537c55270a1b3c10000f0abcfb`.

### Independent review

The review used isolated synthetic data. Two seasons built through the CLI from local Git
objects reproduced the same output hash after a checkout edit. Removing a season from the
synthetic pinned tree made the rebuild fail, and the prior build still passed audit.
A populated-directory rename returned Windows access denied during a repeat build.
Publication now reserves the bundle directory up front and replaces only `current.json`.
An injected replacement failure preserved the prior accepted bundle.

The audit now requires the declared season inventory and checks it against the raw snapshot
manifest. The BL1 build rejects ambiguous or nonexistent Berlin kickoff times and reports
malformed score containers with match context. The shared builder again rejects an empty
parsed PL season, as it did at `4ca9f99`. Synthetic coverage also checks that a reschedule
across the summer and winter UTC offsets and a reviewed club alias preserve fixture IDs.

After the fixes, 89 targeted synthetic tests passed across BL1, PL, CL, the shared parser,
snapshots and time handling. Ruff and `git diff --check` passed. The synthetic PL tables and
hashes matched the baseline, and the synthetic CL CLI matched its baseline exit status,
stdout and CSV bytes. The review did not rerun the full suite or the real CC0 build.

### Post-review Windows verification

The existing isolated openfootball clone contained commit
`e0819dc1af0f2e38c95e7c402529725d16316b71` and its CC0 1.0 license. The following
PowerShell commands use that clone and a fresh output directory. For another run,
choose a new value for `$run` so pytest gets fresh temporary directories.

```powershell
$python = '.venv/Scripts/python.exe'
$run = 'build/m1-bl1-post-review-1797142566298'
$source = 'build/m1-bl1-942e774cd5664ff4ab206c909d843ccb/football.json'
$revision = 'e0819dc1af0f2e38c95e7c402529725d16316b71'
$isolated = Join-Path $run 'history'
New-Item -ItemType Directory -Path $run
git -C $source cat-file -t $revision
git -C $source show "${revision}:LICENSE.md" | Select-Object -First 1

& $python -m pytest --basetemp (Join-Path $run 'pytest-full') --tb=short
& $python -m pytest tests/test_bl1_history.py::test_failed_publication_keeps_verified_build --basetemp (Join-Path $run 'pytest-publication') --tb=short
& $python -m ruff check .
git diff --check

foreach ($number in 1, 2) {
    & $python -m notadegen.cli --data-dir $isolated bl1-build --source-dir $source |
        Set-Content -Encoding utf8 (Join-Path $run "build-$number.json")
    if ($LASTEXITCODE) { throw "BL1 build $number failed" }
    & $python -m notadegen.cli --data-dir $isolated bl1-audit |
        Set-Content -Encoding utf8 (Join-Path $run "audit-$number.json")
    if ($LASTEXITCODE) { throw "BL1 audit $number failed" }
}
$first = Get-Content (Join-Path $run 'audit-1.json') -Raw | ConvertFrom-Json
$second = Get-Content (Join-Path $run 'audit-2.json') -Raw | ConvertFrom-Json
$current = Get-Content (Join-Path $isolated 'bl1/current.json') -Raw | ConvertFrom-Json
if ($first.output_sha256 -ne $second.output_sha256) { throw 'Output hashes differ' }
if (Compare-Object $first.inputs.sha256 $second.inputs.sha256 -SyncWindow 0) {
    throw 'Input hashes differ'
}
if ($first.bundle -eq $second.bundle -or $current.bundle -ne $second.bundle) {
    throw 'Rebuild did not publish the audited bundle'
}
foreach ($audit in $first, $second) {
    if (-not $audit.accepted) { throw 'Audit selected an unaccepted build' }
    $file = Join-Path $isolated "bl1/$($audit.bundle)/history.json"
    $hash = (Get-FileHash -Algorithm SHA256 $file).Hash
    if ($hash -ne $audit.output_sha256) { throw 'Published history hash differs' }
    $audit | Select-Object source_revision,bundle,accepted,output_sha256
}
$second.coverage | Measure-Object -Property results_ft -Sum
$second.coverage | Measure-Object -Property ht_coverage -Minimum -Maximum
$second.coverage | Select-Object season,teams,fixtures,results_ft,kickoff_time_known,last_result_date
$second.issues | Group-Object check_name,severity | Select-Object Name,Count
```

- The full synthetic suite passed 336 tests in 198.03 seconds. The publication fault test
  also passed on its own in 0.55 seconds. Ruff and `git diff --check` passed.
- Build 1 and audit 1 succeeded against `bundle-3dkr51ib`. Build 2 and audit 2 succeeded
  against `bundle-bfcueemm`, which `current.json` selected after the rebuild. The audit
  reports matched their respective build and bundle manifests. Both used the same 16
  input hashes and produced output SHA-256
  `85b17aecec8bbc10111b152f59731d0ab1af17473e8a810e452503f1d43ef462`.
- Each of the 16 seasons from 2010/11 to 2025/26 contained 18 clubs and 306 full-time
  results, for 4,896 results through 2026-05-16. All fixtures carried kickoff times.
  Half-time coverage ranged from 90.8% to 96.1%. The only audit findings were informational
  half-time gaps, one finding per season. No unresolved identities, fixture collisions,
  score conflicts, or full-time gaps were reported.
- The injected publication test changed a result in the candidate build and raised
  `PermissionError` at `os.replace`. The rebuild returned failure, `current.json` matched
  its prior bytes, and a fresh audit returned the prior accepted manifest. This verifies
  recovery from a failed manifest replacement. Abrupt power-loss durability remains unverified.
