"""audit-current on a synthetic league with a synthetic provider snapshot built from it."""

import json
from datetime import UTC, datetime, timedelta

import pandas as pd
import pytest
from test_app import built  # noqa: F401  (fixture)

from notadegen.audit.current import audit_current
from notadegen.availability import RETRO_V1
from notadegen.ingest import football_data_org as fdo
from notadegen.matches import match_frame

NOW = datetime(2030, 12, 1, 12, tzinfo=UTC)


def _provider_json(frame: pd.DataFrame) -> dict:
    ms = []
    for i, r in enumerate(frame.itertuples()):
        done = pd.notna(r.fthg)
        ko = r.kickoff_utc
        ft = {"home": int(r.fthg), "away": int(r.ftag)} if done else {"home": None, "away": None}
        if i == 0:
            ft = {"home": ft["home"] + 1, "away": ft["away"]}  # injected score conflict
        if i == 1:
            ko = ko + pd.Timedelta(hours=1)  # injected DST-like slip
        ms.append({"id": 1000 + i, "utcDate": ko.strftime("%Y-%m-%dT%H:%M:%SZ"),
                   "status": "FINISHED" if done else "TIMED", "matchday": 1,
                   "stage": "REGULAR_SEASON", "lastUpdated": "2030-11-30T08:00:00Z",
                   "season": {"startDate": "2030-08-09"},
                   "competition": {"code": "PL"},
                   "homeTeam": {"id": hash(r.home) % 9999, "name": f"{r.home} FC"},
                   "awayTeam": {"id": hash(r.away) % 9999, "name": f"{r.away} FC"},
                   "score": {"duration": "REGULAR", "fullTime": ft, "halfTime": ft}})
    return {"_notice": "SYNTHETIC", "matches": ms}


def test_audit_reports_conflicts_without_discarding(tmp_path, built):  # noqa: F811
    from notadegen.snapshots import SnapshotStore
    store = SnapshotStore(tmp_path)
    frame = match_frame(built.tables, RETRO_V1)
    frame = frame[frame["kickoff_utc"].notna()]
    body = json.dumps(_provider_json(frame)).encode()
    url = fdo.FootballDataOrgClient.url("competitions/PL/matches")
    store.save(body, url, NOW - timedelta(hours=1))
    rep = audit_current(built.tables, store, NOW)
    s = rep["summary"]
    assert s["result_conflicts"] == 1 and rep["result_conflicts"][0]["status"] == "FINISHED"
    assert s["kickoff_differences"] == 1
    # an August Saturday 15:00 fixture moved by an hour: far from a clock change, so not DST
    assert rep["kickoff_differences"][0]["likely"] != "time zone / DST"
    assert s["only_in_one_source"] == 0 and s["identity_collisions"] == 0
    assert s["temporal_integrity_ok"]
    assert all(t["method"] == "name" for t in rep["team_identity"])
    assert "ingest_issue_counts" in rep or not built.tables["data_issue"]


def test_audit_without_snapshot(tmp_path, built):  # noqa: F811
    from notadegen.snapshots import SnapshotStore
    rep = audit_current(built.tables, SnapshotStore(tmp_path), NOW)
    assert "no football-data.org snapshot" in rep["error"]


def test_audit_flags_future_results(tmp_path, built):  # noqa: F811
    from notadegen.snapshots import SnapshotStore
    store = SnapshotStore(tmp_path)
    frame = match_frame(built.tables, RETRO_V1)
    frame = frame[frame["kickoff_utc"].notna()].copy()
    frame["fthg"], frame["ftag"] = 1.0, 0.0  # claims every match is finished, even future ones
    url = fdo.FootballDataOrgClient.url("competitions/PL/matches")
    store.save(json.dumps(_provider_json(frame)).encode(), url, datetime(2030, 9, 1, tzinfo=UTC))
    rep = audit_current(built.tables, store, NOW)
    assert not rep["summary"]["temporal_integrity_ok"]
    assert any("after the observation time" in t for t in rep["temporal_integrity"])


pytest.importorskip("pandas")


def test_kickoff_cause_classifies_openfootball_placeholder():
    from notadegen.audit.current import PLACEHOLDER, kickoff_cause
    ts = pd.Timestamp
    sat3pm = ts("2026-11-07 15:00", tz="UTC")  # Saturday 15:00 UK (GMT)
    # Real cases from the owner's audit (2026-12-10): TV picks moved from the 15:00 slot
    assert kickoff_cause(sat3pm, ts("2026-11-08 14:00", tz="UTC")) == PLACEHOLDER
    assert kickoff_cause(sat3pm, ts("2026-11-06 20:00", tz="UTC")) == PLACEHOLDER
    assert kickoff_cause(ts("2026-11-21 15:00", tz="UTC"),
                         ts("2026-11-23 20:00", tz="UTC")) == PLACEHOLDER
    assert kickoff_cause(sat3pm, ts("2026-11-07 16:00", tz="UTC")) == "time zone / DST"
    sat_bst = ts("2026-09-12 14:00", tz="UTC")  # 15:00 BST
    assert kickoff_cause(sat_bst, ts("2026-09-13 15:30", tz="UTC")) == PLACEHOLDER
    # not a Saturday 15:00 slot, or moved by more than three days: unexplained
    assert kickoff_cause(ts("2026-11-08 14:00", tz="UTC"),
                         ts("2026-11-09 20:00", tz="UTC")) == "reschedule or data error"
    assert kickoff_cause(sat3pm, ts("2026-12-02 19:30", tz="UTC")) == "reschedule or data error"
    # Saturday slot moved to the following Tuesday or to the previous Thursday: unexplained
    assert kickoff_cause(sat3pm, ts("2026-11-10 19:45", tz="UTC")) == "reschedule or data error"
    assert kickoff_cause(sat3pm, ts("2026-11-05 19:45", tz="UTC")) == "reschedule or data error"


def test_one_hour_gap_is_dst_only_near_a_clock_change():
    from notadegen.audit.current import kickoff_cause
    ts = pd.Timestamp
    # Wednesday in mid-January, far from either UK clock change
    assert kickoff_cause(ts("2027-01-13 19:30", tz="UTC"),
                         ts("2027-01-13 20:30", tz="UTC")) == "reschedule or data error"
    # Wednesday three days after the October 2026 change
    assert kickoff_cause(ts("2026-10-28 19:30", tz="UTC"),
                         ts("2026-10-28 20:30", tz="UTC")) == "time zone / DST"
