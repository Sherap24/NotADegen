"""Validation, cross-source reconciliation and coverage/freshness reporting."""

from __future__ import annotations

import hashlib
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime

from notadegen.ingest.openfootball import ParseResult
from notadegen.timeutil import local_to_utc

RECONCILED = "reconciled"


def issue(check: str, severity: str, detail: str, *, season_id: str | None = None,
          fixture_id: str | None = None) -> dict:
    key = "|".join([check, severity, season_id or "", fixture_id or "", detail])
    return {"issue_id": hashlib.sha256(key.encode()).hexdigest()[:24], "check_name": check,
            "severity": severity, "season_id": season_id, "fixture_id": fixture_id,
            "detail": detail}


@dataclass
class ReconcileStats:
    compared_fixtures: int = 0
    ft_compared: int = 0
    ft_agree: int = 0
    ht_compared: int = 0
    ht_agree: int = 0
    date_conflicts: int = 0
    time_conflicts: int = 0
    only_primary: int = 0
    only_secondary: int = 0
    ft_from_secondary: int = 0

    @property
    def ft_agreement(self) -> float | None:
        return self.ft_agree / self.ft_compared if self.ft_compared else None


@dataclass
class SeasonBuild:
    fixtures: list[dict]
    results: list[dict]
    issues: list[dict] = field(default_factory=list)
    stats: ReconcileStats = field(default_factory=ReconcileStats)


def _by_phase(results: list[dict]) -> dict[tuple[str, str], tuple[int, int]]:
    return {(r["fixture_id"], r["phase"]): (r["home_goals"], r["away_goals"]) for r in results}


def reconcile_season(
    primary: ParseResult,
    secondary: ParseResult | None,
    *,
    season_id: str,
    tz: str,
    retrieved_at_utc: datetime,
    schema_version: str,
) -> SeasonBuild:
    """Merge two sources into one reconciled row per fixture.

    Precedence rules (documented in docs/data_sources.md):
    * Full-time score: must agree when both sources have it. A conflict is an ``error``: the
      fixture gets no reconciled result and is excluded from training and evaluation. A score in
      only one source is used and flagged (``warning``).
    * Half-time score: a conflict drops HT (``warning``).
    * Date: primary (text source); the JSON export mis-dates the 2019/20 restart by a year.
    * Kickoff time: secondary (JSON) when the dates agree; the 2025/26 text file gives some
      kickoffs in UTC rather than UK time.
    """
    out = SeasonBuild([], [])
    st = out.stats
    prov = {"source": RECONCILED, "snapshot_id": None, "retrieved_at_utc": retrieved_at_utc,
            "schema_version": schema_version}
    sec_fx = {f["fixture_id"]: f for f in (secondary.fixtures if secondary else [])}
    pri_res, sec_res = _by_phase(primary.results), _by_phase(secondary.results if secondary
                                                              else [])
    seen = set()
    for f in primary.fixtures:
        fid = f["fixture_id"]
        seen.add(fid)
        g = sec_fx.get(fid)
        day, hhmm = f["kickoff_date_local"], f["kickoff_time_local"]
        if secondary is not None and g is None:
            st.only_primary += 1
            out.issues.append(issue("reconcile_missing", "warning",
                                    "fixture only in primary source", season_id=season_id,
                                    fixture_id=fid))
        if g is not None:
            st.compared_fixtures += 1
            if g["kickoff_date_local"] != day:
                st.date_conflicts += 1
                out.issues.append(issue(
                    "reconcile_date", "warning",
                    f"date primary={day} secondary={g['kickoff_date_local']}; primary kept",
                    season_id=season_id, fixture_id=fid))
            elif g["kickoff_time_local"] != hhmm and g["kickoff_time_local"]:
                st.time_conflicts += 1
                out.issues.append(issue(
                    "reconcile_time", "warning",
                    f"kickoff primary={hhmm} secondary={g['kickoff_time_local']}; secondary kept",
                    season_id=season_id, fixture_id=fid))
                hhmm = g["kickoff_time_local"]
        phases = {}
        for phase in ("FT", "HT"):
            a, b = pri_res.get((fid, phase)), sec_res.get((fid, phase))
            if a is not None and b is not None:
                if phase == "FT":
                    st.ft_compared += 1
                else:
                    st.ht_compared += 1
                if a == b:
                    phases[phase] = a
                    if phase == "FT":
                        st.ft_agree += 1
                    else:
                        st.ht_agree += 1
                else:
                    sev = "error" if phase == "FT" else "warning"
                    out.issues.append(issue(f"reconcile_{phase.lower()}", sev,
                                            f"{phase} primary={a} secondary={b}; dropped",
                                            season_id=season_id, fixture_id=fid))
            elif a is not None or b is not None:
                phases[phase] = a if a is not None else b
                if phase == "FT" and secondary is not None:
                    st.ft_from_secondary += b is not None and a is None
                    out.issues.append(issue(
                        "ft_single_source", "warning",
                        f"FT only in {'primary' if a is not None else 'secondary'} source",
                        season_id=season_id, fixture_id=fid))
        disputed = any(i["fixture_id"] == fid and i["severity"] == "error" for i in out.issues)
        status = "played" if ("FT" in phases or disputed or f["status"] == "played"
                              or (g is not None and g["status"] == "played")) else "scheduled"
        rec = {**f, **prov, "kickoff_date_local": day, "kickoff_time_local": hhmm,
               "kickoff_time_known": hhmm is not None,
               "kickoff_utc": local_to_utc(day, hhmm, tz), "status": status}
        out.fixtures.append(rec)
        for phase, (hg, ag) in phases.items():
            out.results.append({"fixture_id": fid, "phase": phase, "home_goals": hg,
                                "away_goals": ag, **prov})
    for fid in sec_fx:
        if fid not in seen:
            st.only_secondary += 1
            out.issues.append(issue("reconcile_missing", "warning",
                                    "fixture only in secondary source; not loaded",
                                    season_id=season_id, fixture_id=fid))
    return out


def check_league_season(
    fixtures: list[dict], results: list[dict], *, season_id: str, label: str,
    expected_teams: int = 20,
) -> list[dict]:
    """Structural checks for a double round-robin league season."""
    issues = []
    teams = {f["home_team_id"] for f in fixtures} | {f["away_team_id"] for f in fixtures}
    if len(teams) != expected_teams:
        issues.append(issue("league_teams", "error",
                            f"{label}: {len(teams)} teams, expected {expected_teams}",
                            season_id=season_id))
    expected = expected_teams * (expected_teams - 1)
    if len(fixtures) != expected:
        issues.append(issue("league_fixtures", "error",
                            f"{label}: {len(fixtures)} fixtures, expected {expected}",
                            season_id=season_id))
    pairs = Counter((f["home_team_id"], f["away_team_id"]) for f in fixtures)
    for f in fixtures:  # every copy is flagged by its own id, so the build excludes them all
        n = pairs[(f["home_team_id"], f["away_team_id"])]
        if n > 1:
            issues.append(issue("duplicate_fixture", "error",
                                f"{label}: home/away pair appears {n} times ({f.get('round')})",
                                season_id=season_id, fixture_id=f["fixture_id"]))
    ids = Counter(f["fixture_id"] for f in fixtures)
    for fid, n in ids.items():
        if n > 1:
            issues.append(issue("duplicate_fixture_id", "error", f"{label}: id repeated {n}x",
                                season_id=season_id, fixture_id=fid))
    per_team = Counter()
    for f in fixtures:
        per_team[f["home_team_id"]] += 1
        per_team[f["away_team_id"]] += 1
    for t, n in per_team.items():
        if n != 2 * (expected_teams - 1):
            issues.append(issue("league_team_matches", "error",
                                f"{label}: team has {n} fixtures", season_id=season_id,
                                fixture_id=t))
    ft = {r["fixture_id"] for r in results if r["phase"] == "FT"}
    ht = {r["fixture_id"] for r in results if r["phase"] == "HT"}
    played = [f for f in fixtures if f["status"] == "played"]
    no_ht = sum(1 for f in played if f["fixture_id"] not in ht)
    if no_ht:
        issues.append(issue("ht_missing", "info",
                            f"{label}: half-time score missing for {no_ht} of {len(played)} "
                            "played matches", season_id=season_id))
    for f in played:
        if f["fixture_id"] not in ft:
            issues.append(issue("ft_missing", "error", f"{label}: played match without FT",
                                season_id=season_id, fixture_id=f["fixture_id"]))
    for r in results:
        if r["phase"] == "FT" and max(r["home_goals"], r["away_goals"]) > 9:
            issues.append(issue("ft_outlier", "warning",
                                f"{label}: FT {r['home_goals']}-{r['away_goals']}",
                                season_id=season_id, fixture_id=r["fixture_id"]))
    unknown_time = sum(1 for f in fixtures if not f["kickoff_time_known"])
    if unknown_time:
        issues.append(issue("kickoff_time_unknown", "warning",
                            f"{label}: {unknown_time} fixtures without kickoff time",
                            season_id=season_id))
    return issues


def stale_fixtures(fixtures: list[dict], results: list[dict], as_of: date) -> list[dict]:
    """Fixtures dated before ``as_of`` that still have no FT result (source lag)."""
    ft = {r["fixture_id"] for r in results if r["phase"] == "FT"}
    return [f for f in fixtures if f["kickoff_date_local"] < as_of and f["fixture_id"] not in ft]


def coverage_rows(tables: dict[str, list[dict]], stats: dict[str, ReconcileStats],
                  as_of: date) -> list[dict]:
    """One row per season: counts, field coverage, reconciliation and lag."""
    seasons = {s["season_id"]: s for s in tables["season"]}
    fx = defaultdict(list)
    for f in tables["fixture"]:
        if f["source"] == RECONCILED:
            fx[f["season_id"]].append(f)
    res = defaultdict(list)
    season_of = {f["fixture_id"]: f["season_id"] for fs in fx.values() for f in fs}
    for r in tables["result"]:
        if r["source"] == RECONCILED and r["fixture_id"] in season_of:
            res[season_of[r["fixture_id"]]].append(r)
    sources = defaultdict(set)
    for f in tables["fixture"]:
        if f["source"] != RECONCILED:
            sources[f["season_id"]].add(f["source"])
    errors = Counter(i["season_id"] for i in tables["data_issue"] if i["severity"] == "error")
    rows = []
    for sid, fs in sorted(fx.items(), key=lambda kv: seasons[kv[0]]["label"]):
        rs = res[sid]
        ft = {r["fixture_id"] for r in rs if r["phase"] == "FT"}
        ht = {r["fixture_id"] for r in rs if r["phase"] == "HT"}
        played = [f for f in fs if f["fixture_id"] in ft]
        stx = stats.get(sid)
        rows.append({
            "season": seasons[sid]["label"],
            "sources": ", ".join(sorted(sources[sid])),
            "fixtures": len(fs),
            "results_ft": len(ft),
            "ht_coverage": len(ht) / len(ft) if ft else None,
            "kickoff_time_known": sum(f["kickoff_time_known"] for f in fs) / len(fs),
            "first_date": min(f["kickoff_date_local"] for f in fs),
            "last_result_date": max((f["kickoff_date_local"] for f in played), default=None),
            "past_without_result": len(stale_fixtures(fs, rs, as_of)),
            "ft_agreement": stx.ft_agreement if stx else None,
            "ft_compared": stx.ft_compared if stx else 0,
            "errors": errors.get(sid, 0),
        })
    return rows
