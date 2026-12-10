# Data availability policies

Implemented in `src/notadegen/availability.py`; enforced in `evaluation/walkforward.py` and the
dashboard; tested in `tests/test_availability.py` and `tests/test_walkforward.py`.

## Why two modes

M0 required a snapshot's *observation* time to precede the forecast time. That is right for live
forecasts but rules out every backtest on files downloaded today. Back-dating observation times
would fabricate evidence, so instead the two cases are separated:

| Mode | Used for | A result is usable at forecast time `t` when |
| --- | --- | --- |
| `prospective_v1` | Live forecasts (2026/27 onward) | its snapshot was really retrieved before `t` **and** the match was final and published before `t` |
| `retrospective_v1` | Historical walk-forward backtests | the match would have been final and published before `t` under the assumptions below; the snapshot keeps its real (later) retrieval time |

Every retrospective output is labelled "retrospective backtest on data downloaded after the
fact" (evaluation JSON `label`, dashboard banner). The walk-forward harness refuses a prospective
policy, and the dashboard's scheduled-fixture mode uses results final before *now*.

## Assumptions of `retrospective_v1`

1. **Match completion.** A match with a known kickoff is final 2h30 after kickoff (90 minutes,
   half-time, stoppage time and a margin; league matches have no extra time).
2. **Publication delay.** The result is usable 30 minutes after that.
3. **Unknown kickoff time.** The result becomes usable only at the end of the local calendar day
   (Europe/London) plus the publication delay. The forecast cut-off for such a fixture is measured
   from the start of its local day, which is earlier than any possible kickoff.
4. **Revisions.** Results are the source's current values. Corrections or awarded results made
   after the event cannot be reconstructed from today's files. In 2000/01-2026/27 the two
   openfootball sources agree on every shared full-time score (6,130 of 6,130), so the practical
   effect is believed small, but it is not measurable from these sources.
5. **Fixture lists.** Knowing which clubs are in a season and the date a fixture was actually
   played is treated as available. Postponements are recorded at their played date; the original
   date is not in these sources.
6. **Kickoff times.** Times are UK local (Europe/London), converted to UTC with DST. Evidence:
   every 14:00 kickoff in 2021/22 and 2024/25 is on a Sunday, final-day kickoffs are 16:00, and
   spot checks match published kickoffs. In 2025/26 the text source gives 23 kickoffs in UTC; the
   JSON value (UK time) is used and the conflicts are logged in `data_issue`.

## Walk-forward mechanics

- Forecast cut-off = kickoff − 24h (`T-24h`).
- Models are refitted at an anchor = the cut-off floored to 00:00 UTC on that day, so one fit
  serves every fixture whose cut-off falls on that day; the anchor is never later than any cut-off
  it serves.
- Training rows = played matches with `result_available_utc < anchor`. Each fit asserts this
  (`assert_available`), that no target kicked off before its anchor, and that no target is in its
  own training set; any violation raises `LookaheadError`.

## Regression tests

- History downloaded in 2026 is usable for a 2015 retrospective forecast; the same file is not
  usable for a 2015 prospective forecast.
- A result is unusable 80 minutes and 2h59 after kickoff and usable at 3h00m01s.
- Unknown kickoffs become usable only after the local day.
- A match that kicked off one hour before an anchor does not enter that anchor's training set.
- Replacing every result after a fixture's cut-off with 9-0 leaves all four models' forecasts for
  that fixture bit-for-bit unchanged.
- A deliberately leaky training view (all played matches) is caught with `LookaheadError`.


## Prospective use in Sprint 2 (`prospective_v1`)

Implemented in `src/notadegen/prospective.py` and `src/notadegen/ledger.py`; details in
[prospective.md](prospective.md).
- **football-data.org results** are usable from the later of kickoff + 3 h and the real retrieval
  time of the snapshot that contains them.
- **Only snapshots observed before the forecast time** are read. A back-fill of an old season
  is never taken for current data.
- **openfootball rows** count as observed at the build's ingest time. The history build must
  predate the forecast.
- **The ledger enforces timing on its own:**
  - the forecast must be written before kickoff;
  - no input snapshot may be observed at or after the forecast time;
  - the claimed forecast time must be within 10 minutes of the real clock;
  - synthetic inputs are refused.
