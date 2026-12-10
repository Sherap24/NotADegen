"""Audit of the live football-data.org data against the openfootball history (``audit-current``).

Nothing is discarded or corrected here: every finding is listed with its evidence so the owner
(and reviewers) can see it. Checks:

* **Result conflicts.** Final scores that disagree between the providers on matches both report
  as finished; finished in one source but not the other.
* **Kickoff differences.** For the same fixture identity: the date or time differs between
  providers (openfootball times are UK local and were converted to UTC; a 1 h gap usually means a
  time-zone or DST slip, anything else a reschedule or an error).
* **Coverage.** Fixtures present in only one source (a team-identity mismatch shows up here).
* **Team identity.** Every provider club with its resolved internal id and method; clubs absent
  from the history; provider ids that map to more than one id or vice versa.
* **Freshness.** Snapshot age, past-kickoff fixtures without a result, postponements, and every
  kickoff or status change seen across all held snapshots (reschedules).
* **Temporal integrity.** Snapshot observation times are real retrieval times: none may lie in
  the future or before the snapshot's own ``lastUpdated`` values; result availability in the
  prospective frame is never before the snapshot that carried the result.
* **Historical ingest warnings.** The openfootball ``data_issue`` rows for the current season, and
  counts for all seasons, are carried into the report rather than dropped.
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime

import pandas as pd

from notadegen.availability import RETRO_V1
from notadegen.ingest import football_data_org as fdo
from notadegen.matches import match_frame
from notadegen.snapshots import SnapshotStore

PLACEHOLDER = "openfootball provisional Saturday 15:00 slot"
UK_TZ = "Europe/London"


def kickoff_cause(openfootball_utc: pd.Timestamp, provider_utc: pd.Timestamp) -> str:
    """Most likely reason two kickoff times differ.

    openfootball lists a fixture at the traditional Saturday 15:00 UK slot until the broadcast
    picks move it; its file is not updated for every pick. Seen on the owner's first live audit
    (2026-12-10): all 73 differences had an openfootball kickoff of Saturday 15:00 UK, and the
    provider moved them to Friday-Monday TV slots. Only moves within that Friday-Monday weekend
    are explained this way; every other difference is reported as unexplained. football-data.org
    is the authority for
    current-season kickoffs (``merge_current`` already replaces those rows).
    """
    gap = (provider_utc - openfootball_utc).total_seconds() / 3600
    if abs(abs(gap) - 1) < 0.01:
        # a one-hour gap is a DST conversion slip only near a clock change; elsewhere it is an
        # unexplained move like any other
        near = [(openfootball_utc + pd.Timedelta(days=d)).tz_convert(UK_TZ).utcoffset()
                for d in (-14, 14)]
        if near[0] != near[1]:
            return "time zone / DST"
    local = openfootball_utc.tz_convert(UK_TZ)
    moved = provider_utc.tz_convert(UK_TZ)
    # Only a move inside the same football weekend (Friday to Monday) is explained by TV picks;
    # anything else (another week, a midweek date) stays unexplained and must be reviewed.
    days = (moved.normalize() - local.normalize()).days
    if local.weekday() == 5 and (local.hour, local.minute) == (15, 0) and -1 <= days <= 2:
        return PLACEHOLDER
    return "reschedule or data error"


def audit_current(tables: dict, store: SnapshotStore, now: datetime, *,
                  competition: str = "PL") -> dict:
    url = fdo.FootballDataOrgClient.url(f"competitions/{competition}/matches")
    snap = fdo.latest_snapshot(store, url, before=now)
    out: dict = {"generated_at_utc": now.isoformat(), "competition": competition}
    if snap is None:
        out["error"] = "no football-data.org snapshot held; run `notadegen fetch-current`"
        return out
    known = {t["team_id"]: t["canonical_name"] for t in tables["team"]}
    rec = fdo.TeamReconciler(set(known))
    cur, issues = fdo.parse_matches(json.loads(store.read(snap)), snap, rec)
    a = fdo.assess(cur, issues, now)
    out["snapshot"] = {"snapshot_id": snap.snapshot_id, "observed_at_utc":
                       snap.observed_at_utc.isoformat(), "bytes": snap.bytes}
    out["assessment"] = a.as_dict()
    out["parse_issues"] = issues

    # identity
    ids = pd.DataFrame(rec.mapping_rows())
    out["team_identity"] = [
        {**r, "historical_name": known.get(r["internal_id"])} for r in rec.mapping_rows()]
    many = ids.groupby("internal_id")["provider_key"].nunique()
    out["identity_collisions"] = many[many > 1].index.tolist()

    hist = match_frame(tables, RETRO_V1)
    season = cur["season"].iloc[0] if len(cur) else None
    h = hist[hist["season"] == season].set_index("fixture_id")
    c = cur.set_index("fixture_id")
    both = h.index.intersection(c.index)
    out["coverage"] = {"season": season, "football_data_org": len(c), "openfootball": len(h),
                       "both": len(both),
                       "only_football_data_org": _names(c, c.index.difference(h.index)),
                       "only_openfootball": _names(h, h.index.difference(c.index))}
    conflicts, one_sided, kickoff = [], [], []
    for fid in both:
        x, y = h.loc[fid], c.loc[fid]
        fin_h = pd.notna(x["fthg"])
        fin_c = y["status"] in fdo.FINAL_STATUSES
        label = f"{x['home']} v {x['away']}"
        if fin_h and fin_c and (int(x["fthg"]), int(x["ftag"])) != (int(y["fthg"]),
                                                                    int(y["ftag"])):
            conflicts.append({"fixture": label, "openfootball": f"{int(x['fthg'])}-"
                              f"{int(x['ftag'])}", "football_data_org": f"{int(y['fthg'])}-"
                              f"{int(y['ftag'])}", "status": y["provider_status"]})
        elif fin_h != fin_c:
            one_sided.append({"fixture": label, "openfootball_finished": bool(fin_h),
                              "football_data_org_status": y["provider_status"],
                              "kickoff_utc": str(y["kickoff_utc"])})
        if pd.notna(x["kickoff_utc"]) and pd.notna(y["kickoff_utc"]):
            gap = (y["kickoff_utc"] - x["kickoff_utc"]).total_seconds() / 3600
            if abs(gap) > 0.01:
                kickoff.append({"fixture": label, "openfootball_utc": str(x["kickoff_utc"]),
                                "football_data_org_utc": str(y["kickoff_utc"]),
                                "hours": round(gap, 2),
                                "likely": kickoff_cause(x["kickoff_utc"], y["kickoff_utc"])})
    out["result_conflicts"] = conflicts
    out["finished_in_one_source_only"] = one_sided
    out["kickoff_differences"] = kickoff

    # reschedules across every held snapshot of this URL
    obs = []
    for s in store.list():
        if s.source_url == url and not s.is_synthetic and s.observed_at_utc < now:
            try:
                obs.append(fdo.parse_matches(json.loads(store.read(s)), s,
                                             fdo.TeamReconciler(set(known)))[0])
            except (fdo.SchemaError, ValueError) as exc:
                out.setdefault("unreadable_snapshots", []).append(f"{s.snapshot_id}: {exc}")
    out["snapshots_held"] = len(obs)
    ch = fdo.kickoff_changes(pd.concat(obs)) if obs else pd.DataFrame()
    out["changes_across_snapshots"] = [] if ch.empty else ch.astype(str).to_dict("records")

    # temporal integrity
    temporal = []
    if snap.observed_at_utc > now:
        temporal.append("latest snapshot observed in the future")
    lu = cur["last_updated_utc"].max()
    if pd.notna(lu) and lu > pd.Timestamp(snap.observed_at_utc):
        temporal.append(f"lastUpdated {lu} is after the observation time")
    mf = fdo.to_match_frame(cur)
    bad = mf[mf["fthg"].notna() & (mf["result_available_utc"]
                                  < pd.Timestamp(snap.observed_at_utc))]
    if len(bad):
        temporal.append(f"{len(bad)} results usable before their snapshot was observed")
    future = cur[cur["status"].isin(fdo.FINAL_STATUSES)
                 & (cur["kickoff_utc"] > pd.Timestamp(snap.observed_at_utc))]
    if len(future):
        temporal.append(f"{len(future)} finished matches kick off after the observation time")
    out["temporal_integrity"] = temporal or ["ok"]

    # historical ingest warnings, not discarded
    sid = {s["label"]: s["season_id"] for s in tables["season"]}.get(season)
    di = pd.DataFrame(tables.get("data_issue", []))
    if not di.empty:
        out["ingest_issue_counts"] = (di.groupby(["check_name", "severity"]).size()
                                      .rename("n").reset_index().to_dict("records"))
        cur_issues = di[di.get("season_id") == sid] if "season_id" in di else di.iloc[:0]
        out["ingest_issues_current_season"] = cur_issues.astype(str).to_dict("records")
    out["summary"] = {
        "result_conflicts": len(conflicts),
        # expected while openfootball lags:
        "finished_only_in_football_data_org": sum(not r["openfootball_finished"]
                                                  for r in one_sided),
        # suspicious (a result the live source does not have):
        "finished_only_in_openfootball": sum(r["openfootball_finished"] for r in one_sided),
        "kickoff_differences": len(kickoff),
        "kickoff_differences_by_cause": dict(Counter(k["likely"] for k in kickoff)),
        "kickoff_unexplained": sum(k["likely"] == "reschedule or data error" for k in kickoff),
        "only_in_one_source": len(out["coverage"]["only_football_data_org"])
        + len(out["coverage"]["only_openfootball"]),
        "new_teams": a.new_teams, "identity_collisions": len(out["identity_collisions"]),
        "temporal_integrity_ok": out["temporal_integrity"] == ["ok"],
        "assessment_ok": a.ok}
    return out


def _names(df: pd.DataFrame, idx) -> list[str]:
    return [f"{df.loc[i, 'home']} v {df.loc[i, 'away']}" for i in idx]
