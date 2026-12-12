"""Live Champions League data from football-data.org (competition code ``CL``).

The current season comes from football-data.org; history from the openfootball CL build
(``data/cl/cl_matches.csv``, written by ``notadegen cl-ingest``). Both use the CL frame layout
of ``notadegen.cl.build`` so the frozen CL models (``config/models_cl_v1.json``) and the
leakage-checked prospective machinery run unchanged.

Provider specifics handled here (football-data.org v4, lookup_tables.html):

* ``stage``: LEAGUE_STAGE, PLAYOFFS, LAST_16, QUARTER_FINALS, SEMI_FINALS, FINAL (GROUP_STAGE for
  seasons before 2024/25) -> the CL frame's stage and round labels.
* **90-minute score.** ``score.duration`` is REGULAR, EXTRA_TIME or PENALTY_SHOOTOUT. For REGULAR
  the 90-minute score is ``fullTime``. Otherwise it is ``regularTime`` only; ``fullTime`` is never
  used then (it includes extra time). The a.e.t. score is regularTime + extraTime and the
  shoot-out is ``penalties``. Missing ``regularTime`` after extra time leaves the 90-minute score
  unknown (reported, not guessed).
* Knockout fixtures whose clubs are not decided yet (null team) are skipped and counted.
* **Team identity.** Provider names are matched to the CL history's team ids with the same
  normalisation as the history (``cl.build.team_key``), after an explicit alias table
  (``config/team_aliases_football_data_org_cl.json``). A club absent from the history is a
  ``new_team`` (allowed in a cup; the Elo association prior applies). Two provider clubs on one
  id is an error. No fuzzy matching is applied; possible aliases are only suggested.
* **Association** (league country) for clubs new to the history comes from
  ``competitions/CL/teams`` (``area.code``, ISO-3166 alpha-3 or the UK nations), mapped to the
  football codes used in cl.txt (``AREA_TO_ASSOC``). Clubs with history keep their history
  country.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from notadegen import ids
from notadegen.cl.build import (
    CL_COLUMNS,
    COMPETITION_KEY,
    _assign_ties,
    content_hash,
    load_frame,
    team_key,
)
from notadegen.cl.source import CL_KICKOFF_TZ
from notadegen.ingest import football_data_org as fdo
from notadegen.ingest.openfootball import normalize_team_name
from notadegen.ledger import LedgerError
from notadegen.prospective import PROSPECTIVE_V2, Inputs
from notadegen.snapshots import Snapshot, SnapshotStore
from notadegen.timeutil import require_utc

CODE = "CL"
ROOT = Path(__file__).resolve().parents[3]
ALIAS_PATH = ROOT / "config" / "team_aliases_football_data_org_cl.json"
CL_MODEL_SETS = {"cl_v1": ROOT / "config" / "models_cl_v1.json",
                 "cl_v2": ROOT / "config" / "models_cl_v2.json"}
RESULT_GRACE = timedelta(hours=6)
PUBLICATION_DELAY = timedelta(hours=3)
TEAMS_MAX_AGE = timedelta(days=7)

# provider stage -> (frame stage, round label)
STAGES = {
    "LEAGUE_STAGE": ("league", "League phase"),
    "GROUP_STAGE": ("group", "Group stage"),
    "PLAYOFFS": ("playoff", "Knockout play-off"),
    "LAST_16": ("knockout", "Round of 16"),
    "QUARTER_FINALS": ("knockout", "Quarter-finals"),
    "SEMI_FINALS": ("knockout", "Semi-finals"),
    "FINAL": ("final", "Final"),
}
# ISO-3166 alpha-3 (football-data.org areas) -> the football codes used in cl.txt
AREA_TO_ASSOC = {
    "DEU": "GER", "NLD": "NED", "PRT": "POR", "CHE": "SUI", "HRV": "CRO", "GRC": "GRE",
    "DNK": "DEN", "BGR": "BUL", "MCO": "FRA", "SVN": "SVN", "SVK": "SVK", "CZE": "CZE",
    "SRB": "SRB", "ROU": "ROU", "MDA": "MDA", "KAZ": "KAZ", "AZE": "AZE", "CYP": "CYP",
    "ISR": "ISR", "HUN": "HUN", "NOR": "NOR", "SWE": "SWE", "POL": "POL", "UKR": "UKR",
    "TUR": "TUR", "AUT": "AUT", "BLR": "BLR", "BEL": "BEL", "RUS": "RUS", "ESP": "ESP",
    "ITA": "ITA", "FRA": "FRA", "ENG": "ENG", "SCO": "SCO", "WAL": "WAL", "IRL": "IRL",
    "NIR": "NIR", "GEO": "GEO", "ARM": "ARM", "LVA": "LVA", "LTU": "LTU", "EST": "EST",
    "FIN": "FIN", "ISL": "ISL", "FRO": "FRO", "ALB": "ALB", "MKD": "MKD", "MNE": "MNE",
    "BIH": "BIH", "KOS": "KOS", "LUX": "LUX", "MLT": "MLT", "GIB": "GIB", "AND": "AND",
    "SMR": "SMR",
}
_STOP = {"fc", "cf", "club", "de", "sk", "fk", "ac", "as", "sc", "sv", "cd", "sl", "ss", "ssc",
         "afc", "bc", "kv", "the", "and", "pae", "sfp", "gnk", "nk", "bsc", "real"}


def matches_url(season: int | None = None) -> str:
    return fdo.FootballDataOrgClient.url(f"competitions/{CODE}/matches",
                                         {"season": season} if season else None)


def standings_url(season: int | None = None) -> str:
    return fdo.FootballDataOrgClient.url(f"competitions/{CODE}/standings",
                                         {"season": season} if season else None)


def teams_url(season: int | None = None) -> str:
    return fdo.FootballDataOrgClient.url(f"competitions/{CODE}/teams",
                                         {"season": season} if season else None)


# --- history --------------------------------------------------------------------------------
def history_path(data_dir: Path) -> Path:
    return Path(data_dir) / "cl" / "cl_matches.csv"


def load_history(data_dir: Path, store: SnapshotStore | None = None
                 ) -> tuple[pd.DataFrame, dict]:
    """CL history frame and a ledger snapshot entry saying when we held it.

    The held time is the latest observation of the cl.txt snapshots listed in
    ``data/reports/cl_ingest.json`` (real retrieval times), else the file's modification time."""
    path = history_path(data_dir)
    if not path.exists():
        raise FileNotFoundError(f"no Champions League history at {path}: run "
                                "`notadegen cl-ingest` first")
    frame = load_frame(path)
    rep_path = Path(data_dir) / "reports" / "cl_ingest.json"
    held = None
    content = content_hash(frame)
    if rep_path.exists():
        rep = json.loads(rep_path.read_text(encoding="utf-8"))
        if rep.get("content_hash") != content:
            raise LedgerError("the CL history does not match its ingest report; rerun cl-ingest")
        wanted = set(rep.get("snapshot_ids") or [])
        if store is not None and wanted:
            obs = [s.observed_at_utc for s in store.list() if s.snapshot_id in wanted]
            held = max(obs) if obs else None
    if held is None:
        held = datetime.fromtimestamp(path.stat().st_mtime, UTC)
    entry = {"snapshot_id": content,
             "source": "openfootball/champions-league (CC0) build",
             "observed_at_utc": require_utc(held).isoformat()}
    return frame, entry


def history_index(frame: pd.DataFrame) -> dict[str, dict]:
    """team_id -> {name, country, assoc} from the latest appearance in the history."""
    out: dict[str, dict] = {}
    for side in ("home", "away"):
        cols = [f"{side}_team_id", side, f"{side}_country", f"{side}_assoc"]
        for tid, name, c, a in frame[cols].itertuples(index=False):
            out[tid] = {"name": name, "country": c, "assoc": a}
    return out


# --- identity ---------------------------------------------------------------------------------
@dataclass
class ClIdentity(fdo.TeamIdentity):
    country: str | None = None
    assoc: str | None = None
    suggestion: str | None = None


def _tokens(name: str) -> set[str]:
    return {t for t in ids.slugify(normalize_team_name(name)[0]).split("-")
            if len(t) >= 4 and t not in _STOP}


class ClTeamReconciler:
    """Provider team -> CL team id (interface compatible with ``fdo.TeamReconciler``)."""

    def __init__(self, known: dict[str, dict], aliases: dict[str, str] | None = None,
                 areas: dict | None = None, confirmed_new: set[str] | None = None):
        self.known = known
        doc = json.loads(ALIAS_PATH.read_text(encoding="utf-8")) if ALIAS_PATH.exists() else {}
        if aliases is None:
            aliases = doc.get("aliases", {})
        # provider names reviewed by the owner as genuinely new clubs despite a look-alike
        self.confirmed_new = set(doc.get("confirmed_new", [])) if confirmed_new is None \
            else set(confirmed_new)
        self.aliases = aliases
        self.areas = areas or {}
        self.seen: dict = {}
        self.by_team: dict[str, int | str] = {}
        self.warned: set[str] = set()

    def resolve(self, team: dict) -> ClIdentity:
        name = team.get("name") or team.get("shortName")
        if not name:
            raise fdo.SchemaError(f"team without a name: {team}")
        key = team.get("id", name)
        if key in self.seen:
            return self.seen[key]
        if name in self.aliases:
            tid, country = team_key(self.aliases[name])
            method = "alias"
        else:
            tid, country = team_key(name)
            method = "name"
        hist = self.known.get(tid)
        suggestion = None
        if hist is None:
            method = "new_team"
            area = self.areas.get(team.get("id"))
            country = AREA_TO_ASSOC.get(area, area) if area else None
            assoc = country
            toks = _tokens(name)
            cands = sorted(h["name"] for h in self.known.values()
                           if (assoc is None or h["assoc"] == assoc) and toks & _tokens(h["name"]))
            suggestion = cands[0] if len(cands) == 1 else None
        else:
            country, assoc = hist["country"], hist["assoc"]
        other = self.by_team.get(tid)
        if other is not None and other != key:
            raise fdo.SchemaError(f"ambiguous identity: provider teams {other!r} and {key!r} "
                                  f"both resolve to {tid}")
        self.by_team[tid] = key
        ident = ClIdentity(tid, method, team.get("id"), name, country, assoc, suggestion)
        self.seen[key] = ident
        return ident

    def mapping_rows(self) -> list[dict]:
        return [{"entity_type": "team", "internal_id": i.team_id, "provider": fdo.PROVIDER,
                 "provider_key": str(i.provider_id or i.provider_name),
                 "provider_name": i.provider_name, "method": i.method, "country": i.country,
                 "historical_name": self.known.get(i.team_id, {}).get("name"),
                 "suggested_alias": i.suggestion} for i in self.seen.values()]


def parse_team_areas(data: dict) -> dict:
    """provider team id -> area code from a competitions/CL/teams response."""
    out = {}
    for t in data.get("teams") or []:
        code = (t.get("area") or {}).get("code")
        if t.get("id") is not None and code:
            out[t["id"]] = code
    return out


# --- parsing ----------------------------------------------------------------------------------
PARSED_COLUMNS = fdo.MATCH_COLUMNS + [
    "cl_stage", "round", "group", "ft90_h", "ft90_a", "aet_h", "aet_a", "pen_h", "pen_a",
    "home_country", "away_country", "home_assoc", "away_assoc"]


def _pair(d: dict | None) -> tuple[int, int] | None:
    if not d or d.get("home") is None or d.get("away") is None:
        return None
    return int(d["home"]), int(d["away"])


def parse_cl_matches(data: dict, snapshot: Snapshot, teams: ClTeamReconciler
                     ) -> tuple[pd.DataFrame, list[str]]:
    """Normalise a competitions/CL/matches response. Returns (rows, issues)."""
    if "matches" not in data or not isinstance(data["matches"], list):
        raise fdo.SchemaError("response has no 'matches' list")
    issues: list[str] = []
    rows, undecided = [], 0
    for m in data["matches"]:
        if not (m.get("homeTeam") or {}).get("name") or not (m.get("awayTeam") or {}).get("name"):
            undecided += 1
            continue
        try:
            rows.append(_cl_row(m, snapshot, teams, issues))
        except (fdo.SchemaError, KeyError, TypeError, ValueError) as exc:
            issues.append(f"error: match {m.get('id')}: {exc}")
    if undecided:
        issues.append(f"info: {undecided} knockout fixtures without decided clubs skipped")
    df = pd.DataFrame(rows, columns=PARSED_COLUMNS)
    dup = df["fixture_id"].duplicated(keep=False)
    if dup.any():
        issues.append(f"error: {int(dup.sum())} rows share a fixture identity "
                      f"(provider ids {sorted(df.loc[dup, 'provider_match_id'])[:6]})")
    for col in ("kickoff_utc", "last_updated_utc", "observed_at_utc"):
        df[col] = pd.to_datetime(df[col], utc=True)
    return df, issues


def _cl_row(m: dict, snap: Snapshot, teams: ClTeamReconciler, issues: list[str]) -> dict:
    code = (m.get("competition") or {}).get("code", CODE)
    if code != CODE:
        raise fdo.SchemaError(f"competition {code!r} in a CL response")
    season = m.get("season") or {}
    if not season.get("startDate"):
        raise fdo.SchemaError("season.startDate missing")
    label = fdo.season_label(season["startDate"])
    pstage = m.get("stage")
    if pstage not in STAGES:
        raise fdo.SchemaError(f"unknown stage {pstage!r}")
    stage, rnd = STAGES[pstage]
    group = None
    if stage == "league" and m.get("matchday"):
        rnd = f"League phase MD{m['matchday']}"
    if stage == "group" and m.get("group"):
        group = str(m["group"]).replace("GROUP_", "Group ")
        rnd = group
    home, away = teams.resolve(m["homeTeam"]), teams.resolve(m["awayTeam"])
    if home.team_id == away.team_id:
        raise fdo.SchemaError("home and away resolve to the same team")
    pstatus = m.get("status")
    if pstatus not in fdo.STATUS_MAP:
        raise fdo.SchemaError(f"unknown status {pstatus!r}")
    status = fdo.STATUS_MAP[pstatus]
    score = m.get("score") or {}
    duration = score.get("duration") or "REGULAR"
    ft90 = aet = pen = None
    ht = _pair(score.get("halfTime"))
    ft = _pair(score.get("fullTime"))
    if status in fdo.FINAL_STATUSES:
        if duration == "REGULAR":
            if ft is None:
                raise fdo.SchemaError(f"{pstatus} without a full-time score")
            ft90 = ft
        else:
            ft90 = _pair(score.get("regularTime"))
            et = _pair(score.get("extraTime"))
            if ft90 is None:
                issues.append(f"warning: match {m.get('id')} ({pstage}) went to {duration} "
                              "without regularTime: its 90-minute score is unknown and it is "
                              "not used as a result")
            elif et is not None:
                aet = (ft90[0] + et[0], ft90[1] + et[1])
            if duration == "PENALTY_SHOOTOUT":
                pen = _pair(score.get("penalties"))
        if ft90 is not None and min(ft90) < 0:
            raise fdo.SchemaError("negative score")
    else:
        ht = None
    comp_id = ids.make_id("competition", COMPETITION_KEY)
    sid = fdo.season_id_for(label, COMPETITION_KEY)
    key_round = "playoff" if stage == "playoff" else rnd if stage in ("knockout", "final") \
        else stage
    fixture_id = ids.make_id("fixture", ids.fixture_key(comp_id, sid, home.team_id,
                                                        away.team_id, key_round))
    for ident in (home, away):
        if ident.method == "new_team" and ident.team_id not in teams.warned:
            teams.warned.add(ident.team_id)
            if ident.suggestion and ident.provider_name not in teams.confirmed_new:
                # a known club under another name would restart from a newcomer rating
                issues.append(
                    f"error: club {ident.provider_name!r} matches no history name but resembles "
                    f"{ident.suggestion!r}; add an alias or list it under confirmed_new in "
                    f"config/{ALIAS_PATH.name}")
            elif ident.provider_name in teams.confirmed_new:
                issues.append(f"note: club {ident.provider_name!r} is a reviewed newcomer (no "
                              "Champions League history since 2011/12)")
            else:
                issues.append(f"warning: club {ident.provider_name!r} has no Champions League "
                              "history (newcomer or an unmapped name)")
    return {
        "fixture_id": fixture_id, "provider_match_id": m.get("id"), "competition_code": CODE,
        "season": label, "season_id": sid, "matchday": m.get("matchday"), "stage": pstage,
        "status": status, "provider_status": pstatus,
        "kickoff_utc": fdo.parse_utc(m.get("utcDate")),
        "kickoff_time_confirmed": pstatus != "SCHEDULED",
        "home_team_id": home.team_id, "away_team_id": away.team_id,
        "home": normalize_team_name(home.provider_name)[0],
        "away": normalize_team_name(away.provider_name)[0],
        "home_provider_id": home.provider_id, "away_provider_id": away.provider_id,
        "home_identity": home.method, "away_identity": away.method,
        "fthg": ft90[0] if ft90 else None, "ftag": ft90[1] if ft90 else None,
        "hthg": ht[0] if ht else None, "htag": ht[1] if ht else None, "duration": duration,
        "last_updated_utc": fdo.parse_utc(m.get("lastUpdated")),
        "snapshot_id": snap.snapshot_id, "observed_at_utc": snap.observed_at_utc,
        "is_synthetic": snap.is_synthetic,
        "cl_stage": stage, "round": rnd, "group": group,
        "ft90_h": ft90[0] if ft90 else None, "ft90_a": ft90[1] if ft90 else None,
        "aet_h": aet[0] if aet else None, "aet_a": aet[1] if aet else None,
        "pen_h": pen[0] if pen else None, "pen_a": pen[1] if pen else None,
        "home_country": home.country, "away_country": away.country,
        "home_assoc": home.assoc, "away_assoc": away.assoc,
    }


def to_cl_frame(parsed: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """Parsed provider rows -> CL frame rows (legs, ties, neutral venues, availability)."""
    if parsed.empty:
        return pd.DataFrame(columns=CL_COLUMNS), []
    rows = []
    for r in parsed.itertuples(index=False):
        ko = r.kickoff_utc
        local = ko.tz_convert(CL_KICKOFF_TZ) if pd.notna(ko) else None
        ft90 = None if pd.isna(r.ft90_h) else (int(r.ft90_h), int(r.ft90_a))
        aet = None if pd.isna(r.aet_h) else (int(r.aet_h), int(r.aet_a))
        pen = None if pd.isna(r.pen_h) else (int(r.pen_h), int(r.pen_a))
        rows.append({"season": r.season, "stage": r.cl_stage, "round": r.round,
                     "date": local.date() if local is not None else None,
                     "time": local.strftime("%H:%M") if local is not None else None,
                     "home_raw": r.home, "away_raw": r.away, "ft90": ft90, "aet": aet,
                     "pen": pen, "home_team_id": r.home_team_id, "away_team_id": r.away_team_id,
                     "_r": r})
    tie_issues: list[dict] = []
    _assign_ties(rows, tie_issues)
    out = []
    for row in rows:
        r = row["_r"]
        played = r.status in fdo.FINAL_STATUSES and row["ft90"] is not None
        rnd = r.round
        if r.cl_stage == "playoff" and row["leg"]:
            rnd = f"Knockout play-off MD{row['leg']}"
        ht = (r.hthg, r.htag) if pd.notna(r.hthg) else (np.nan, np.nan)
        out.append({
            "fixture_id": r.fixture_id, "season": r.season, "season_id": r.season_id,
            "kickoff_utc": r.kickoff_utc, "kickoff_date_local": row["date"],
            "kickoff_time_known": bool(r.kickoff_time_confirmed), "kickoff_tz": CL_KICKOFF_TZ,
            "home_team_id": r.home_team_id, "away_team_id": r.away_team_id,
            "home": r.home, "away": r.away, "status": r.status,
            "fthg": float(row["ft90"][0]) if played else np.nan,
            "ftag": float(row["ft90"][1]) if played else np.nan,
            "result_available_utc": max(r.kickoff_utc + PUBLICATION_DELAY, r.observed_at_utc)
            if played else pd.NaT,
            "stage": r.cl_stage, "round": rnd, "leg": row["leg"], "tie_id": row["tie_id"],
            # Provider seasons list both legs of every tie, so only the final is neutral.
            "neutral": r.cl_stage == "final",
            "home_country": r.home_country, "away_country": r.away_country,
            "home_assoc": r.home_assoc, "away_assoc": r.away_assoc,
            "decided_by": None if not played else "penalties" if row["pen"] else
            "extra_time" if r.duration != "REGULAR" else "90",
            "aet_h": r.aet_h, "aet_a": r.aet_a, "pen_h": r.pen_h, "pen_a": r.pen_a,
            "ht_h": ht[0], "ht_a": ht[1],
        })
    df = pd.DataFrame(out, columns=CL_COLUMNS)
    df["kickoff_utc"] = pd.to_datetime(df["kickoff_utc"], utc=True)
    df["result_available_utc"] = pd.to_datetime(df["result_available_utc"], utc=True)
    df["leg"] = df["leg"].astype("Int64")
    for c in ("fthg", "ftag", "aet_h", "aet_a", "pen_h", "pen_a", "ht_h", "ht_a"):
        df[c] = pd.to_numeric(df[c], errors="coerce").astype(float)
    issues = [f"{i['severity']}: {i['season']}: {i['message']}" for i in tie_issues]
    return df, issues


def merge_cl(history: pd.DataFrame, current: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """History with the provider's seasons replaced by the provider's rows (authoritative for
    the seasons it covers). Score disagreements are reported, not silently overwritten."""
    issues: list[str] = []
    seasons = set(current["season"])
    old = history[history["season"].isin(seasons)].set_index("fixture_id")
    cur = current.set_index("fixture_id")
    for fid in old.index.intersection(cur.index):
        a, b = old.loc[fid], cur.loc[fid]
        if pd.notna(a["fthg"]) and pd.notna(b["fthg"]) and (
                a["fthg"] != b["fthg"] or a["ftag"] != b["ftag"]):
            issues.append(f"warning: 90-minute score conflict {a['home']} v {a['away']}: "
                          f"openfootball {int(a['fthg'])}-{int(a['ftag'])}, {fdo.PROVIDER} "
                          f"{int(b['fthg'])}-{int(b['ftag'])}")
    only_old = old.index.difference(cur.index)
    if len(only_old):
        issues.append(f"error: {len(only_old)} openfootball CL fixtures in {sorted(seasons)} "
                      f"are absent from {fdo.PROVIDER} (identity mismatch?)")
    keep = history[~history["season"].isin(seasons)]
    out = pd.concat([keep, current[CL_COLUMNS]], ignore_index=True)
    out["leg"] = out["leg"].astype("Int64")
    out["neutral"] = out["neutral"].astype(bool)
    order = out["kickoff_utc"].fillna(pd.to_datetime(out["kickoff_date_local"])
                                      .dt.tz_localize("UTC"))
    out = (out.assign(_o=order).sort_values(["_o", "fixture_id"]).drop(columns="_o")
           .reset_index(drop=True))
    return out, issues


# --- fetching -------------------------------------------------------------------------------
def _fresh(store: SnapshotStore, url: str, now: datetime, max_age: timedelta) -> Snapshot | None:
    s = fdo.latest_snapshot(store, url, before=now + timedelta(seconds=1))
    return s if s is not None and now - s.observed_at_utc <= max_age else None


def fetch_cl_current(client: fdo.FootballDataOrgClient, history: pd.DataFrame, *,
                     season: int | None = None, use_cache: bool = True) -> fdo.CurrentData:
    """Two requests (matches + standings), plus the club list when ours is older than
    ``TEAMS_MAX_AGE`` (one more request, about weekly)."""
    store = client.store
    now = client.now()
    snaps = []
    areas: dict = {}
    issues: list[str] = []
    tsnap = _fresh(store, teams_url(season), now, TEAMS_MAX_AGE) if use_cache else None
    try:
        if tsnap is None:
            tres = client.get(f"competitions/{CODE}/teams",
                              {"season": season} if season else None, use_cache=use_cache)
            tsnap, tdata = tres.snapshot, tres.data
        else:
            tdata = json.loads(store.read(tsnap))
        areas = parse_team_areas(tdata)
        snaps.append(tsnap)
    except (fdo.ApiError, fdo.SchemaError) as exc:
        issues.append(f"warning: club list unavailable ({exc}); newcomers get no association")
    rec = ClTeamReconciler(history_index(history), areas=areas)
    params = {"season": season} if season else None
    mres = client.get(f"competitions/{CODE}/matches", params, use_cache=use_cache)
    matches, mi = parse_cl_matches(mres.data, mres.snapshot, rec)
    issues += mi
    snaps.append(mres.snapshot)
    standings = pd.DataFrame(columns=fdo.STANDING_COLUMNS)
    try:
        sres = client.get(f"competitions/{CODE}/standings", params, use_cache=use_cache)
        standings = fdo.parse_standings(sres.data, sres.snapshot, rec)
        snaps.append(sres.snapshot)
    except (fdo.ApiError, fdo.SchemaError) as exc:
        issues.append(f"warning: standings unavailable: {exc}")
    a = fdo.assess(matches, issues, now, profile=fdo.PROFILES[CODE])
    return fdo.CurrentData(matches, standings, issues, a, snaps, rec.mapping_rows())


def parse_held(store: SnapshotStore, history: pd.DataFrame, as_of: datetime, *,
               allow_synthetic: bool = False):
    """Latest held CL snapshots before ``as_of``: (matches snapshot, parsed rows, issues,
    reconciler, standings) or None when no matches snapshot is held."""
    snap = fdo.latest_snapshot(store, matches_url(), before=as_of,
                               allow_synthetic=allow_synthetic)
    if snap is None:
        return None
    tsnap = fdo.latest_snapshot(store, teams_url(), before=as_of,
                                allow_synthetic=allow_synthetic)
    areas = parse_team_areas(json.loads(store.read(tsnap))) if tsnap else {}
    rec = ClTeamReconciler(history_index(history), areas=areas)
    parsed, issues = parse_cl_matches(json.loads(store.read(snap)), snap, rec)
    if tsnap is None:
        issues.append("warning: no club list held; newcomers get no association prior")
    std = None
    if (ss := fdo.latest_snapshot(store, standings_url(), before=as_of,
                                  allow_synthetic=allow_synthetic)) is not None:
        try:
            std = fdo.parse_standings(json.loads(store.read(ss)), ss, rec)
        except fdo.SchemaError as exc:
            issues.append(f"warning: standings unreadable: {exc}")
    return snap, parsed, issues, rec, std, tsnap


# --- prospective inputs ---------------------------------------------------------------------
@dataclass
class ClInputs(Inputs):
    domestic_content: bytes | None = field(default=None, repr=False)


def build_cl_inputs(data_dir: Path, store: SnapshotStore, as_of: datetime):
    """Inputs for CL forecasts held at ``as_of`` (same contract as ``prospective.build_inputs``)."""
    as_of = require_utc(as_of)
    history, held = load_history(data_dir, store)
    if not pd.Timestamp(held["observed_at_utc"]) < pd.Timestamp(as_of):
        raise LedgerError("the CL history was retrieved after the forecast time")
    snaps = [held]
    errors: list[str] = []
    warnings: list[str] = []
    got = parse_held(store, history, as_of)
    if got is None:
        frame, source, parsed, std = history, "openfootball-only", None, None
        warnings.append("no football-data.org CL snapshot: the history has no current-season "
                        "fixtures, so nothing can be forecast")
    else:
        snap, parsed, issues, rec, std, tsnap = got
        a = fdo.assess(parsed, issues, as_of, profile=fdo.PROFILES[CODE])
        errors += a.errors
        warnings += a.warnings
        cur, tie_issues = to_cl_frame(parsed)
        snaps.append({"snapshot_id": snap.snapshot_id, "source": snap.source_url,
                      "observed_at_utc": snap.observed_at_utc.isoformat()})
        if not parsed.empty:
            def score_observations(rows):
                return rows.rename(columns={"ft90_h": "fthg", "ft90_a": "ftag"})

            def prior_matches():
                prior = sorted(
                    (s for s in store.list() if s.source_url == snap.source_url
                     and not s.is_synthetic and s.observed_at_utc < snap.observed_at_utc),
                    key=lambda s: s.observed_at_utc, reverse=True)
                for older in prior:
                    try:
                        rows, prior_issues = parse_cl_matches(
                            json.loads(store.read(older)), older, rec)
                        if any(issue.startswith("error:") for issue in prior_issues):
                            raise fdo.SchemaError("archived matches contain parse errors")
                    except (OSError, RuntimeError, fdo.SchemaError, json.JSONDecodeError):
                        warnings.append("warning: archived CL snapshot unavailable or invalid; "
                                        "using only newer verified result observations")
                        break
                    snaps.append({"snapshot_id": older.snapshot_id, "source": older.source_url,
                                  "observed_at_utc": older.observed_at_utc.isoformat()})
                    yield score_observations(rows)

            first_held = fdo.continuous_result_observations(
                score_observations(parsed), prior_matches())
            first_held = first_held.fillna(parsed["observed_at_utc"])
            available = pd.concat([cur["kickoff_utc"] + PUBLICATION_DELAY, first_held],
                                  axis=1).max(axis=1)
            cur["result_available_utc"] = available.where(cur["fthg"].notna())
        for m in tie_issues:
            (errors if m.startswith("error") else warnings).append(m)
        frame, merge_issues = merge_cl(history, cur)
        for m in merge_issues:
            (errors if m.startswith("error") else warnings).append(m)
        if tsnap is not None:
            snaps.append({"snapshot_id": tsnap.snapshot_id, "source": tsnap.source_url,
                          "observed_at_utc": tsnap.observed_at_utc.isoformat()})
        source = fdo.PROVIDER
    dom = Path(data_dir) / "cl" / "domestic_matches.csv"
    domestic_content = None
    try:
        with dom.open("rb") as file:
            before = os.fstat(file.fileno())
            mtime = datetime.fromtimestamp(before.st_mtime, UTC)
            if mtime < as_of:
                content = file.read()
                after = os.fstat(file.fileno())
                if (before.st_mtime_ns == after.st_mtime_ns
                        and before.st_size == after.st_size == len(content)):
                    domestic_content = content
                    snaps.append({"snapshot_id": "sha256:" + hashlib.sha256(content).hexdigest(),
                                  "source": "derived:cl/domestic_matches.csv (cl-ingest-domestic)",
                                  "observed_at_utc": mtime.isoformat()})
    except FileNotFoundError:
        pass
    newest = frame["season"].max()
    season = frame[frame["season"] == newest]
    ko = season["kickoff_utc"]
    pending = season[~season["status"].isin(["played", "awarded", "postponed", "cancelled",
                                             "suspended"])
                     & ko.notna() & (ko < pd.Timestamp(as_of) - RESULT_GRACE)]
    if len(pending):
        # name the fixtures, their provider status and the snapshot time so the cause (provider
        # not yet updated, an old snapshot, a status we do not treat as final) can be seen
        held_at = snap.observed_at_utc.isoformat() if got is not None else "none held"
        listed = "; ".join(
            f"{r.home} v {r.away} {r.kickoff_utc:%Y-%m-%d %H:%M} UTC status={r.status}"
            for r in pending.head(12).itertuples())
        more = f"; +{len(pending) - 12} more" if len(pending) > 12 else ""
        errors.append(f"error: {len(pending)} CL fixtures of {newest} kicked off more than "
                      f"{RESULT_GRACE} ago without a result in the inputs (stale data; "
                      f"provider snapshot observed {held_at}): {listed}{more}")
    unknown90 = season[season["status"].isin(["played", "awarded"]) & season["fthg"].isna()]
    if len(unknown90):
        warnings.append(f"warning: {len(unknown90)} finished CL matches have no 90-minute "
                        "score and are left out of the training data")
    return ClInputs(frame, as_of, source, snaps, errors, warnings, parsed, std,
                    competition=CODE, policy=PROSPECTIVE_V2, domestic_content=domestic_content)


def load_cl_model_sets() -> dict[str, dict]:
    from notadegen.prospective import load_model_sets
    return load_model_sets(CL_MODEL_SETS)


def _live_model(inputs: ClInputs, cfg: dict):
    from notadegen.cl.global_elo import DomesticDataMissing, build_global_elo
    from notadegen.cl.models import build_cl_live_model

    if cfg["model"] == "elo_global":
        if inputs.domestic_content is None:
            raise DomesticDataMissing("elo_global: no stable domestic build held before cutoff. "
                                      "Run cl-ingest-domestic before forecasting.")
        return build_global_elo(cfg, domestic_content=inputs.domestic_content)
    return build_cl_live_model(cfg)


def collect_cl(ledger, inputs: ClInputs) -> dict:
    from notadegen.cl.evaluate import cl_code_fingerprint
    from notadegen.prospective import collect
    return collect(ledger, inputs, load_cl_model_sets(),
                   builder=lambda cfg: _live_model(inputs, cfg),
                   fingerprint=cl_code_fingerprint)


# --- dashboard helper ----------------------------------------------------------------------
@dataclass
class ClView:
    """Everything the dashboard needs for upcoming CL fixtures. All forecasts are 90-minute
    score forecasts; ``ties`` holds qualification probabilities (an approximation, see
    ``notadegen.cl.ties``), which are a different quantity."""
    inputs: object
    fixtures: pd.DataFrame
    forecasts: pd.DataFrame  # one row per (fixture_id, model): prediction_rows columns
    matrices: dict = field(default_factory=dict)  # (fixture_id, model) -> score matrix
    ties: pd.DataFrame = field(default_factory=pd.DataFrame)
    model_errors: dict = field(default_factory=dict)
    version: str = "cl_v1"
    config_hash: str | None = None


def cl_dashboard_view(data_dir: Path, as_of: datetime, *, days_ahead: int = 14,
                      version: str = "cl_v1") -> ClView:
    """Upcoming CL fixtures (next ``days_ahead`` days) with the frozen CL model set's
    (``version``: cl_v1 or cl_v2) 90-minute forecasts,
    knockout qualification probabilities and the data assessment (``view.inputs.errors`` /
    ``.warnings``: forecasts are still computed when inputs are inadequate; the caller must
    show the abstention reasons). Reads local files only."""
    from notadegen.cl.models import NEUTRAL_AWARE
    from notadegen.evaluation.walkforward import prediction_rows
    from notadegen.matches import available_before
    from notadegen.prospective import OUTCOME_COLUMNS, upcoming

    store = SnapshotStore(data_dir)
    inputs = build_cl_inputs(data_dir, store, as_of)
    doc = load_cl_model_sets()[version]
    now = pd.Timestamp(inputs.as_of)
    eligible = upcoming(inputs)
    up = eligible[eligible["kickoff_utc"] <= now + pd.Timedelta(days=days_ahead)]
    up = up.reset_index(drop=True)
    view = ClView(inputs, up, pd.DataFrame(), version=version, config_hash=doc["config_hash"])
    if up.empty:
        return view
    # Fixtures whose tie needs both legs: also forecast the not-yet-played sibling legs.
    season = inputs.frame[inputs.frame["season"] == inputs.frame["season"].max()]
    tie_ids = set(up["tie_id"].dropna())
    ko_future = eligible[eligible["tie_id"].isin(tie_ids)]
    targets = pd.concat([up, ko_future]).drop_duplicates("fixture_id").reset_index(drop=True)
    train = available_before(inputs.frame, now)
    blind = targets.drop(columns=[c for c in OUTCOME_COLUMNS if c in targets])
    rows = []
    for cfg in doc["models"]:
        name = cfg.get("label", cfg["model"])
        # models without a neutral-venue term skip the final (see NeutralGuard)
        keep = np.ones(len(targets), bool) if cfg["model"] in NEUTRAL_AWARE else \
            ~targets["neutral"].astype(bool).to_numpy()
        if not keep.all():
            view.model_errors.setdefault(
                f"{name} (neutral venue)", "no neutral-venue term: the final is not forecast")
        if not keep.any():
            continue
        tk = targets[keep].reset_index(drop=True)
        try:
            model = _live_model(inputs, cfg).fit(train, now)
            m = model.predict_matrix(blind[keep].reset_index(drop=True))
        except (ValueError, FloatingPointError) as exc:
            view.model_errors[name] = str(exc)
            continue
        pr = prediction_rows(name, tk.drop(columns=["fthg"]), m)
        rows.append(pr)
        for i, fid in enumerate(tk["fixture_id"]):
            view.matrices[(fid, name)] = m[i]
    if rows:
        allp = pd.concat(rows, ignore_index=True)
        view.forecasts = allp[allp["fixture_id"].isin(set(up["fixture_id"]))].reset_index(
            drop=True)
    view.ties = tie_table(season, view.matrices, [c.get("label", c["model"])
                                                  for c in doc["models"]], tie_ids, as_of=now)
    return view


def tie_table(season: pd.DataFrame, matrices: dict, models: list[str],
              tie_ids: set, *, as_of: pd.Timestamp | None = None) -> pd.DataFrame:
    """P(advance) per model for undecided knockout ties and the final."""
    from notadegen.cl.ties import p_advance, p_win_single
    out = []
    for tid in sorted(tie_ids):
        legs = season[season["tie_id"] == tid].sort_values("kickoff_utc")
        if legs.empty:
            continue
        first = legs.iloc[0]
        row = {"tie_id": tid, "round": first["round"], "stage": first["stage"],
               "club_a": first["home"], "club_b": first["away"], "legs": len(legs),
               "leg1_score": None, "note": None}
        final = first["stage"] == "final"
        expected_legs = 1 if final else 2
        if len(legs) != expected_legs or legs["stage"].nunique() != 1:
            row["note"] = f"expected {expected_legs} fixture(s), held {len(legs)}"
            out.append(row)
            continue
        if final and not first.get("neutral", False):
            row["note"] = "neutral final not established"
            out.append(row)
            continue
        if as_of is not None:
            scored = legs["fthg"].notna() & legs["ftag"].notna()
            result_held = legs["result_available_utc"].lt(as_of)
            future = legs["kickoff_utc"].gt(as_of)
            if "kickoff_time_known" in legs:
                future &= legs["kickoff_time_known"].eq(True)
            if not ((scored & result_held) | (~scored & future)).all():
                row["note"] = "tie result or future kickoff not established at cutoff"
                out.append(row)
                continue
        hk, ak = ("home_team_id", "away_team_id") if "home_team_id" in legs else ("home", "away")
        if len(legs) == 2 and legs["kickoff_utc"].nunique() != 2:
            row["note"] = "two distinct leg kickoffs are required"
            out.append(row)
            continue
        if len(legs) == 2 and (legs.iloc[1][hk] != first[ak] or legs.iloc[1][ak] != first[hk]):
            row["note"] = "legs do not mirror each other; not computed"
            out.append(row)
            continue
        for name in models:
            p = np.nan
            if len(legs) == 1 and pd.isna(first["fthg"]):
                m = matrices.get((first["fixture_id"], name))
                if m is not None:
                    p = p_win_single(m)
            elif len(legs) == 2:
                second = legs.iloc[1]
                m2 = matrices.get((second["fixture_id"], name))
                if pd.notna(first["fthg"]) and pd.isna(second["fthg"]) and m2 is not None:
                    row["leg1_score"] = f"{int(first['fthg'])}-{int(first['ftag'])}"
                    p = p_advance((int(first["fthg"]), int(first["ftag"])), m2)
                elif pd.isna(first["fthg"]):
                    m1 = matrices.get((first["fixture_id"], name))
                    if m1 is not None and m2 is not None:
                        p = p_advance(m1, m2)
            row[f"p_advance_a::{name}"] = p
        if all(pd.isna(row[f"p_advance_a::{name}"]) for name in models):
            row["note"] = "eligible forecasts for the remaining fixtures are unavailable"
        out.append(row)
    return pd.DataFrame(out)


# --- audit ----------------------------------------------------------------------------------
def audit_cl_current(data_dir: Path, store: SnapshotStore, now: datetime) -> dict:
    """CL counterpart of ``audit-current``: identity, stages, 90-minute handling, conflicts
    with the history where seasons overlap, changes across snapshots, temporal integrity."""
    out: dict = {"generated_at_utc": now.isoformat(), "competition": CODE}
    history, _held = load_history(data_dir, store)
    got = parse_held(store, history, now)
    if got is None:
        out["error"] = ("no football-data.org CL snapshot held; run "
                        "`notadegen fetch-current --competition CL`")
        return out
    snap, parsed, issues, rec, _std, tsnap = got
    a = fdo.assess(parsed, issues, now, profile=fdo.PROFILES[CODE])
    out["snapshot"] = {"snapshot_id": snap.snapshot_id,
                       "observed_at_utc": snap.observed_at_utc.isoformat(),
                       "club_list_held": tsnap is not None}
    out["assessment"] = a.as_dict()
    out["team_identity"] = rec.mapping_rows()
    out["new_clubs"] = sorted(r["provider_name"] for r in out["team_identity"]
                              if r["method"] == "new_team")
    out["suggested_aliases"] = {r["provider_name"]: r["suggested_alias"]
                                for r in out["team_identity"] if r.get("suggested_alias")}
    out["by_stage"] = parsed["stage"].value_counts().to_dict()
    out["decided_after_90"] = parsed[parsed["duration"] != "REGULAR"][
        ["home", "away", "stage", "duration", "ft90_h", "ft90_a", "aet_h", "aet_a", "pen_h",
         "pen_a"]].astype(str).to_dict("records")
    cur, tie_issues = to_cl_frame(parsed)
    _, merge_issues = merge_cl(history, cur)
    out["tie_issues"] = tie_issues
    out["history_overlap_issues"] = merge_issues
    obs = []
    for s in store.list():
        if s.source_url == snap.source_url and not s.is_synthetic and s.observed_at_utc < now:
            try:
                obs.append(parse_cl_matches(json.loads(store.read(s)), s,
                                            ClTeamReconciler(history_index(history)))[0])
            except (fdo.SchemaError, ValueError) as exc:
                out.setdefault("unreadable_snapshots", []).append(f"{s.snapshot_id}: {exc}")
    out["snapshots_held"] = len(obs)
    ch = fdo.kickoff_changes(pd.concat(obs)) if obs else pd.DataFrame()
    out["changes_across_snapshots"] = [] if ch.empty else ch.astype(str).to_dict("records")
    temporal = []
    if snap.observed_at_utc > now:
        temporal.append("latest snapshot observed in the future")
    lu = parsed["last_updated_utc"].max() if len(parsed) else pd.NaT
    if pd.notna(lu) and lu > pd.Timestamp(snap.observed_at_utc):
        temporal.append(f"lastUpdated {lu} is after the observation time")
    bad = cur[cur["fthg"].notna() & (cur["result_available_utc"]
                                    < pd.Timestamp(snap.observed_at_utc))]
    if len(bad):
        temporal.append(f"{len(bad)} results usable before their snapshot was observed")
    fut = parsed[parsed["status"].isin(fdo.FINAL_STATUSES)
                 & (parsed["kickoff_utc"] > pd.Timestamp(snap.observed_at_utc))]
    if len(fut):
        temporal.append(f"{len(fut)} finished matches kick off after the observation time")
    out["temporal_integrity"] = temporal or ["ok"]
    out["summary"] = {
        "fixtures": len(parsed), "clubs": a.n_teams, "played": a.n_played,
        "results_pending": a.results_pending, "new_clubs": len(out["new_clubs"]),
        "suggested_aliases": len(out["suggested_aliases"]),
        "decided_after_90": len(out["decided_after_90"]),
        "unknown_90_minute_scores": int((parsed["status"].isin(fdo.FINAL_STATUSES)
                                         & parsed["fthg"].isna()).sum()),
        "history_conflicts": len(merge_issues), "tie_issues": len(tie_issues),
        "temporal_integrity_ok": out["temporal_integrity"] == ["ok"],
        "assessment_ok": a.ok, "errors": a.errors, "warnings": a.warnings[:20],
    }
    return out
