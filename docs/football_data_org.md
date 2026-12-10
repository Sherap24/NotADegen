# football-data.org adapter (M3)

Module: `src/notadegen/ingest/football_data_org.py`. Commands: `notadegen fetch-current`,
`notadegen current-status`.

## Status

| Evidence | Who ran it | Result |
| --- | --- | --- |
| Unit and integration tests on synthetic files in the documented v4 format | Cloud development session and GitHub Actions | Pass |
| **Live authenticated run, 2026-12-09** | **Owner, Windows, local `.env` key (owner-reported)** | Pass, details below |
| **Live audit and field probe, 2026-12-10** | **Owner, Windows (owner-reported output)** | Pass, details below |
| Live run from the cloud session | Not possible | The session's proxy blocks `api.football-data.org`; no key is held there |

**Owner-reported live validation (2026-12-09).** The owner's report, not reproduced in the cloud development session:
- Authentication succeeded. `fetch-current` retrieved 380 fixtures and 20 standings rows in
  2 requests. The snapshot was retrieved at 2026-12-09 22:54:09 UTC.
- `current-status`: ok=True, fixtures=380, teams=20, played=140, postponed=0,
  results_pending=0, new_teams=[].
- All 20 club names reconciled with the historical team ids without aliases.
- The history build on the same machine reproduced content hash `ff72d212…` and the verify step
  passed from 44 snapshots.
- The Streamlit dashboard showed the upcoming fixtures and forecasts.

What this does **not** yet establish, and what the live-data audit checks next:
- agreement between football-data.org and openfootball scores on the 2026/27 matches both have;
- reschedule handling on real data;
- the response-header names used for rate limiting.

## Sources used for the schema (read 2026-12-09)

| Page | What it gave |
| --- | --- |
| https://docs.football-data.org/general/v4/competition.html | Endpoints `/v4/competitions/{code}/matches`, `/standings`, `/teams`; filters (`season`, `matchday`, `status`, `dateFrom`/`dateTo`, `stage`); response keys (`filters`, `resultSet`, `competition`, `matches`; `standings[].stage/type/group/table`); standings row fields |
| https://docs.football-data.org/general/v4/match.html | Match fields (`id`, `utcDate`, `status`, `matchday`, `stage`, `lastUpdated`, `season`, `homeTeam`, `awayTeam`, `score.winner/duration/fullTime/halfTime`) |
| https://docs.football-data.org/general/v4/lookup_tables.html | Status enum incl. `EXTRA_TIME`, `PENALTY_SHOOTOUT`; duration enum `REGULAR/EXTRA_TIME/PENALTY_SHOOTOUT`; competition codes (`PL`, `CL`, ...) |
| https://docs.football-data.org/general/v4/policies.html | 10 requests/minute on the free plan; `X-Auth-Token` header |

Not found in the official pages (handled defensively, label: secondary): response header names
for the request counter (`X-Requests-Available-Minute`, `X-RequestCounter-Reset`), the HTTP status
for an exceeded limit (429 assumed), which competitions and how much history the free tier
covers (third-party sources say 12 competitions, current season), and terms on storage and
attribution. **Read the football-data.org terms when you register.** Snapshots stay local under
`data/` (git-ignored), and nothing is redistributed.

## Behaviour

- **Credentials.** `FOOTBALL_DATA_ORG_API_KEY` from the environment or a local `.env` file
  (git-ignored). The key goes only into the `X-Auth-Token` header. Snapshot URLs, manifests,
  reports and error messages never contain it (`redact`, tested).
- **Requests.** One `matches` and one `standings` request per run. A local sliding window keeps
  requests at 9 per minute, and the server's counter headers are honoured when present.
- **Errors and caching.** Retries with exponential backoff and jitter on 429, 5xx and network
  errors or timeouts (20 s). It gives up after 5 attempts. 400, 401, 403 and 404 fail
  immediately. A 10-minute cache uses stored snapshots and never serves synthetic ones.
- **Snapshots and provenance.** Every response is saved as an immutable sha256 snapshot with its
  real retrieval time and a credential-free canonical URL before it is parsed. Forecasts cite
  snapshot ids.
- **Times.** `utcDate` and `lastUpdated` must carry a UTC designator, or the row is rejected with
  an error. `SCHEDULED` means the kickoff time is not confirmed. `TIMED` means it is.
- **Statuses.** `FINISHED` maps to played. `AWARDED` maps to awarded, and its score is used.
  `POSTPONED`, `SUSPENDED` and `CANCELLED` are excluded from forecasting.
  `IN_PLAY`, `PAUSED`, `EXTRA_TIME` and `PENALTY_SHOOTOUT` are live: their scores are never used
  as results. A final score with a duration other than `REGULAR` is flagged, because the league
  model uses 90-minute scores.
- **Reschedules.** Fixture identity is date-independent: competition, season, home and away.
  So a rescheduled match keeps its id. `kickoff_changes` lists every kickoff or status change
  across snapshots.
- **Team identity.** The name is normalised the same way as the historical data (strip FC/AFC,
  slugify), which gives the same deterministic team id. Exceptions go in
  `config/team_aliases_football_data_org.json`. A team with no history is reported as `new_team`
  and gets the promoted-team prior. It is never guessed to be a known club.
- **Freshness and completeness** (`assess`). A snapshot older than 24 h, a team count other
  than 20, or synthetic data is an error. A fixture count other than 380, fixtures past kickoff
  plus 6 h without a final result, and new teams are warnings.
- **Merging.** football-data.org is authoritative for the season it covers. Score
  disagreements with openfootball are reported, never silently overwritten. A result is usable
  from the later of kickoff + 3 h and the snapshot's real retrieval time.

## First live run (owner)

```powershell
# in the NotADegen folder, once you have a free key from https://www.football-data.org/client/register
Copy-Item .env.example .env      # then edit .env: FOOTBALL_DATA_ORG_API_KEY=<your key>
uv run notadegen fetch-current   # exit code 0 = checks passed, 2 = checks found problems
uv run notadegen current-status
```

Check that:
1. 380 fixtures and 20 teams parse.
2. No team is reported as `new_team`, except a club genuinely new to the Premier League since
   2000. Otherwise add an alias.
3. Finished scores match the dashboard.
4. `data/raw/manifest.jsonl` contains no key.

Report the output (not the key) so the integration can be marked verified. Done by the owner on
2026-12-09; see Status.

## Champions League (`--competition CL`)

- `COMPETITIONS` maps `CL` to `uefa.cl`. The league parser rejects CL data. CL data goes through
  `cl/live.py` instead (see [champions_league.md](champions_league.md#live-v10-current-season-from-football-dataorg)).
- **Profile** (`PROFILES["CL"]`).
  - 36 league-phase clubs.
  - Stage counts: `LEAGUE_STAGE` 144, `PLAYOFFS` 16, `LAST_16` 16, `QUARTER_FINALS` 8,
    `SEMI_FINALS` 4, `FINAL` 1.
  - At most 189 matches. There is no exact-count warning, because knockout fixtures appear as the
    draw is made.
- **Scores.** The 90-minute score is `fullTime` for `REGULAR` matches and `regularTime`
  otherwise. Extra time and penalties are stored separately. A missing `regularTime` leaves the
  90-minute score unknown, with an issue.
- **Identity.**
  - The alias file is `config/team_aliases_football_data_org_cl.json`.
  - The association comes from `competitions/CL/teams` `area.code`.
  - Newcomers are marked `new_team`, and ambiguous matches are errors.
- **Request budget.**

  | Run | Requests |
  |---|---|
  | PL fetch | 2 |
  | CL fetch | 2 (+1 for the teams list when it is more than 7 days old) |
  | `scheduled-run` | at most 5 |

  All runs stay well under the free tier's 10 requests a minute: the shared local window allows 9
  a minute.
- **Reports.** `reports/current_report_CL.json` and `reports/current_audit_CL.json`.
- **Commands.** The owner command sequence is in champions_league.md, under "Owner commands".

## Auditing live data against history (`audit-current`)

```
uv run notadegen audit-current
```

This compares the latest football-data.org snapshot with the openfootball history and writes
`data/reports/current_audit.json`. The report holds no credentials, so it can be shared. Nothing is
discarded or auto-corrected: every finding is listed for review.

| Check | What it reports |
|---|---|
| Team identity | provider name → historical name, match method, any two provider teams mapped to one name |
| Coverage | fixtures only in one source |
| Result conflicts | same fixture, different score in the two sources |
| One-sided results | finished only in football-data.org (expected while openfootball lags) vs finished only in openfootball (suspicious) |
| Kickoff differences | ~1 h is flagged "time zone / DST", anything else "reschedule or data error" |
| Changes across snapshots | kickoff/status changes between every held snapshot |
| Temporal integrity | snapshot in the future, `lastUpdated` after observation, finished matches with kickoff after observation |
| Ingest warnings | all `data_issue` rows from openfootball ingest, counted by kind, current season listed |

### First live audit (owner's run, 2026-12-10 01:05 UTC snapshot)

| Check | Result | Reading |
|---|---|---|
| Result conflicts | 0 | The two sources agree on every match both have finished |
| Finished only in football-data.org | 80 | Expected: the pinned openfootball file lags the live season |
| Finished only in openfootball | 0 | No result that the live source lacks |
| Fixtures only in one source, new teams, identity collisions | 0, none, 0 | Team mapping is complete |
| Temporal integrity | ok | No snapshot, `lastUpdated` or result after its observation time |
| Kickoff differences | 73 | All the listed ones had an openfootball kickoff of **Saturday 15:00 UK** |

**Why the kickoffs differ.** openfootball lists fixtures at the traditional Saturday 15:00 UK
slot until broadcast picks move them, and its file is not updated for every pick.
football-data.org then shows the confirmed slots: Friday 20:00, Saturday 12:30/17:30, and Sunday
or Monday. These are not reschedules or errors. Since this run, `audit-current` labels them
`openfootball provisional Saturday 15:00 slot` only when a Saturday 15:00 UK slot moved within
the same Friday-to-Monday weekend (v1.0 tightening; it was "within three days" before). Any other
difference, such as a move to another week or a midweek date, is reported as
`reschedule or data error` and counted in `kickoff_unexplained`. Those must be reviewed and are
never treated as harmless. The command prints the counts by cause and lists every unexplained
difference; the full list is in the JSON report.

**Authority for kickoff times.** football-data.org is authoritative for the current season:
`merge_current` replaces the whole current season's rows with the provider's, so forecasts,
forecast horizons and ledger keys use the confirmed kickoffs. Without a provider snapshot (no key,
or the fetch failed), openfootball's provisional times are used. In that case the dashboard and
`collect` flag the source as openfootball-only, and horizons for weekend fixtures may be off by up
to about three days.

### Field probe (owner's run, 2026-12-10, free plan, 1 request)

| Field | Status on the free plan |
|---|---|
| Lineups, bench, formation, coach | absent |
| Team match statistics (shots, corners) | absent |
| Goals, bookings, substitutions, penalty events | absent |
| Half-time score, referees | present |
| Odds | present (not used: paper-only project) |
| Venue | null; attendance absent |

**Verified: the free plan returns no lineups, player events or match statistics.** This confirms
the secondary claims recorded in docs/research/stats_coverage.md.
