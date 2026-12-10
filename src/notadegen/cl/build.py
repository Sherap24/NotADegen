"""Build the Champions League match frame from cl.txt snapshots.

Output: one row per match with the **90-minute** score in ``fthg``/``ftag`` (the target of every
model), extra time and penalties kept in separate columns, plus stage, round, leg, tie and
neutral-venue fields. The frame has the same core columns as the Premier League frame so the
shared walk-forward and metrics code can run on it, but it is stored and evaluated separately.

Leg and venue rules (derived from the data, not assumed):

* Knockout and play-off ties are the matches of one round between the same two clubs, ordered by
  date: leg 1 and leg 2.
* A tie with a single match is played at a neutral venue: every final, and the 2019/20
  quarter-finals and semi-finals (single matches in Lisbon, August 2020).
* Not marked: 2020/21 knockout legs moved to third countries by COVID travel rules (for example
  in Budapest). No verified list was available, so these are treated as home matches.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

from notadegen import ids
from notadegen.availability import RETRO_V1, AvailabilityPolicy
from notadegen.cl.parse import parse_cl_txt
from notadegen.cl.source import CL_KICKOFF_TZ
from notadegen.ingest.openfootball import normalize_team_name
from notadegen.matches import COLUMNS
from notadegen.timeutil import local_to_utc

ROOT = Path(__file__).resolve().parents[3]
ALIAS_PATH = ROOT / "config" / "team_aliases_openfootball_cl.json"
COMPETITION_KEY = "uefa.cl"
CL_COLUMNS = COLUMNS + ["stage", "round", "leg", "tie_id", "neutral", "home_country",
                        "away_country", "home_assoc", "away_assoc", "decided_by", "aet_h",
                        "aet_a", "pen_h", "pen_a", "ht_h", "ht_a"]
HASH_EXCLUDE = ("result_available_utc",)


def load_aliases(path: Path = ALIAS_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def team_key(canonical: str) -> tuple[str, str]:
    """(team id, country code). Same id rule as the Premier League path, so English clubs share
    their PL team id (``Arsenal FC (ENG)`` and PL ``Arsenal FC`` are one team)."""
    name, country = normalize_team_name(canonical)
    return ids.make_id("team", ids.slugify(name)), country


def build_frame(seasons: list[tuple[str, bytes]], *, aliases: dict | None = None,
                policy: AvailabilityPolicy = RETRO_V1) -> tuple[pd.DataFrame, dict]:
    """Parse every (season label, raw bytes) pair. Returns (frame, report)."""
    aliases = aliases or load_aliases()
    amap, assoc_override = aliases["aliases"], aliases.get("association_override", {})
    issues: list[dict] = []
    rows: list[dict] = []
    alias_used: dict[str, int] = defaultdict(int)
    names_by_id: dict[str, set[str]] = defaultdict(set)
    for season, raw in sorted(seasons):
        ps = parse_cl_txt(raw, season)
        issues += [{"season": season, "severity": "warning", "message": m} for m in ps.issues]
        for m in ps.matches:
            ids_c = []
            for side in ("home_raw", "away_raw"):
                canon = amap.get(m[side], m[side])
                if canon != m[side]:
                    alias_used[m[side]] += 1
                tid, country = team_key(canon)
                names_by_id[tid].add(canon)
                ids_c.append((tid, country, normalize_team_name(canon)[0]))
            (h, hc, hn), (a, ac, an) = ids_c
            rows.append({**m, "home_team_id": h, "away_team_id": a, "home": hn, "away": an,
                         "home_country": hc, "away_country": ac,
                         "home_assoc": assoc_override.get(hc, hc),
                         "away_assoc": assoc_override.get(ac, ac)})
    raw_by_season: dict[str, set[str]] = defaultdict(set)
    for r in rows:
        raw_by_season[r["season"]].update((r["home_raw"], r["away_raw"]))
    for season, names in raw_by_season.items():
        for old, new in amap.items():
            if old in names and new in names:
                issues.append({"season": season, "severity": "error",
                               "message": f"alias {old!r} -> {new!r}: both names in one season"})
    for names in names_by_id.values():
        if len(names) > 1:
            issues.append({"season": None, "severity": "error",
                           "message": f"two canonical names share one team id: {sorted(names)}"})
    _assign_ties(rows, issues)
    frame = _to_frame(rows, policy)
    report = {
        "n_matches": len(frame), "n_played": int(frame["fthg"].notna().sum()),
        "seasons": sorted(frame["season"].unique().tolist()),
        "by_stage": frame.groupby("stage").size().to_dict(),
        "decided_by": frame["decided_by"].value_counts().to_dict(),
        "neutral_matches": int(frame["neutral"].sum()),
        "n_teams": int(pd.concat([frame["home_team_id"], frame["away_team_id"]]).nunique()),
        "aliases_used": dict(sorted(alias_used.items())),
        "issues": issues, "content_hash": content_hash(frame),
    }
    return frame, report


def _assign_ties(rows: list[dict], issues: list[dict]) -> None:
    ties: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        r.update(leg=None, tie_id=None, neutral=False)
        if r["stage"] in ("knockout", "final", "playoff"):
            rnd = "playoff" if r["stage"] == "playoff" else r["round"]
            pair = tuple(sorted((r["home_team_id"], r["away_team_id"])))
            ties[(r["season"], rnd, pair)].append(r)
    for (season, rnd, pair), ms in ties.items():
        ms.sort(key=lambda r: (r["date"], r["time"] or ""))
        # Ties are local to this module; the shared schema's entity types are left unchanged.
        key = f"tie|{COMPETITION_KEY}|{season}|{rnd}|{pair[0]}|{pair[1]}"
        tie_id = f"tie:{uuid.uuid5(ids.NAMESPACE, key)}"
        if len(ms) > 2:
            issues.append({"season": season, "severity": "error",
                           "message": f"{rnd}: {len(ms)} matches between the same clubs"})
        for i, r in enumerate(ms, start=1):
            r["tie_id"] = tie_id
            r["leg"] = None if len(ms) == 1 else i
            r["neutral"] = len(ms) == 1
            if len(ms) == 2 and i == 2 and ms[0]["home_team_id"] == r["home_team_id"]:
                issues.append({"season": season, "severity": "warning",
                               "message": f"{rnd}: same home club in both legs"})
        _check_extra_time(season, rnd, ms, issues)


def _check_extra_time(season: str, rnd: str, ms: list[dict], issues: list[dict]) -> None:
    """Extra time only after a level aggregate at 90 minutes; penalties only after level AET."""
    played = [m for m in ms if m.get("ft90")]
    if not played:
        return
    for i, m in enumerate(played):
        if not m.get("aet"):
            continue
        where = f"{season} {rnd} {m['home_raw']} v {m['away_raw']}"
        if i != len(played) - 1:
            issues.append({"season": season, "severity": "error",
                           "message": f"{where}: extra time in a first leg"})
            continue
        agg = {m["home_team_id"]: 0, m["away_team_id"]: 0}
        for x in played:
            agg[x["home_team_id"]] += x["ft90"][0]
            agg[x["away_team_id"]] += x["ft90"][1]
        if len(set(agg.values())) != 1:
            issues.append({"season": season, "severity": "error",
                           "message": f"{where}: extra time after an unequal 90-minute aggregate"})
        if m.get("pen") and m["aet"][0] - m["ft90"][0] != m["aet"][1] - m["ft90"][1]:
            issues.append({"season": season, "severity": "error",
                           "message": f"{where}: penalties after unequal extra time"})
        if m["aet"][0] < m["ft90"][0] or m["aet"][1] < m["ft90"][1]:
            issues.append({"season": season, "severity": "error",
                           "message": f"{where}: a.e.t. score below the 90-minute score"})


def _to_frame(rows: list[dict], policy: AvailabilityPolicy) -> pd.DataFrame:
    out = []
    for r in rows:
        ft = r.get("ft90")
        kick = local_to_utc(r["date"], r["time"], CL_KICKOFF_TZ)
        fid = ids.make_id("fixture", ids.fixture_key(
            ids.make_id("competition", COMPETITION_KEY),
            ids.make_id("season", f"{COMPETITION_KEY}|{r['season']}"),
            r["home_team_id"], r["away_team_id"],
            "playoff" if r["stage"] == "playoff" else
            r["round"] if r["stage"] in ("knockout", "final") else r["stage"]))
        def pair(k: str, i: int, r: dict = r) -> float:
            return r[k][i] if r.get(k) else np.nan
        out.append({
            "fixture_id": fid, "season": r["season"],
            "season_id": ids.make_id("season", f"{COMPETITION_KEY}|{r['season']}"),
            "kickoff_utc": kick, "kickoff_date_local": r["date"],
            "kickoff_time_known": r["time"] is not None, "kickoff_tz": CL_KICKOFF_TZ,
            "home_team_id": r["home_team_id"], "away_team_id": r["away_team_id"],
            "home": r["home"], "away": r["away"],
            "status": "played" if ft else "scheduled",
            "fthg": pair("ft90", 0), "ftag": pair("ft90", 1),
            "result_available_utc": policy.result_available_at(kick, r["date"], CL_KICKOFF_TZ),
            "stage": r["stage"], "round": r["round"], "leg": r["leg"], "tie_id": r["tie_id"],
            "neutral": r["neutral"], "home_country": r["home_country"],
            "away_country": r["away_country"], "home_assoc": r["home_assoc"],
            "away_assoc": r["away_assoc"],
            "decided_by": None if not ft else "penalties" if r.get("pen") else
            "extra_time" if r.get("aet") else "90",
            "aet_h": pair("aet", 0), "aet_a": pair("aet", 1),
            "pen_h": pair("pen", 0), "pen_a": pair("pen", 1),
            "ht_h": pair("ht", 0), "ht_a": pair("ht", 1),
        })
    df = pd.DataFrame(out, columns=CL_COLUMNS)
    df["kickoff_utc"] = pd.to_datetime(df["kickoff_utc"], utc=True)
    df["result_available_utc"] = pd.to_datetime(df["result_available_utc"], utc=True)
    df["leg"] = df["leg"].astype("Int64")
    dup = df["fixture_id"].duplicated(keep=False)
    if dup.any():
        raise ValueError(f"duplicate CL fixture ids: {df.loc[dup, ['season', 'home', 'away']]}")
    return df.sort_values(["kickoff_utc", "fixture_id"]).reset_index(drop=True)


def content_hash(frame: pd.DataFrame) -> str:
    cols = [c for c in CL_COLUMNS if c not in HASH_EXCLUDE]
    # Explicit LF: pandas otherwise uses os.linesep, so Windows produced a different hash
    # (CRLF) for identical data.
    body = frame[cols].to_csv(index=False, date_format="%Y-%m-%dT%H:%M:%S%z", lineterminator="\n")
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def save_frame(frame: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False, date_format="%Y-%m-%dT%H:%M:%S%z", lineterminator="\n",
                 encoding="utf-8")


def load_frame(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, dtype={"leg": "Int64"})
    for c in ("kickoff_utc", "result_available_utc"):
        df[c] = pd.to_datetime(df[c], utc=True)
    df["kickoff_date_local"] = pd.to_datetime(df["kickoff_date_local"]).dt.date
    return df
