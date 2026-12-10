"""Model-ready match frame built from reconciled canonical rows.

One row per reconciled fixture with its FT score (NaN when unplayed or excluded), and the time
from which its result may be used under an availability policy.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from notadegen.availability import AvailabilityPolicy
from notadegen.quality import RECONCILED

COLUMNS = ["fixture_id", "season", "season_id", "kickoff_utc", "kickoff_date_local",
           "kickoff_time_known", "kickoff_tz", "home_team_id", "away_team_id", "home", "away",
           "status", "fthg", "ftag", "result_available_utc"]


def match_frame(tables: dict[str, list[dict]], policy: AvailabilityPolicy) -> pd.DataFrame:
    seasons = {s["season_id"]: s["label"] for s in tables["season"]}
    names = {t["team_id"]: t["canonical_name"] for t in tables["team"]}
    ft = {r["fixture_id"]: (r["home_goals"], r["away_goals"])
          for r in tables["result"] if r["source"] == RECONCILED and r["phase"] == "FT"}
    rows = []
    for f in tables["fixture"]:
        if f["source"] != RECONCILED:
            continue
        hg, ag = ft.get(f["fixture_id"], (np.nan, np.nan))
        rows.append({
            "fixture_id": f["fixture_id"], "season": seasons[f["season_id"]],
            "season_id": f["season_id"], "kickoff_utc": f["kickoff_utc"],
            "kickoff_date_local": f["kickoff_date_local"],
            "kickoff_time_known": f["kickoff_time_known"], "kickoff_tz": f["kickoff_tz"],
            "home_team_id": f["home_team_id"], "away_team_id": f["away_team_id"],
            "home": names.get(f["home_team_id"]), "away": names.get(f["away_team_id"]),
            "status": f["status"], "fthg": hg, "ftag": ag,
            "result_available_utc": policy.result_available_at(
                f["kickoff_utc"], f["kickoff_date_local"], f["kickoff_tz"]),
        })
    df = pd.DataFrame(rows, columns=COLUMNS)
    df["kickoff_utc"] = pd.to_datetime(df["kickoff_utc"], utc=True)
    df["result_available_utc"] = pd.to_datetime(df["result_available_utc"], utc=True)
    df["fthg"] = df["fthg"].astype(float)
    df["ftag"] = df["ftag"].astype(float)
    order = df["kickoff_utc"].fillna(pd.to_datetime(df["kickoff_date_local"]).dt.tz_localize("UTC"))
    return (df.assign(_o=order).sort_values(["_o", "fixture_id"]).drop(columns="_o")
            .reset_index(drop=True))


def played(df: pd.DataFrame) -> pd.DataFrame:
    return df[df["fthg"].notna() & df["ftag"].notna()]


def available_before(df: pd.DataFrame, cutoff: pd.Timestamp) -> pd.DataFrame:
    """Played matches whose results were available strictly before ``cutoff``."""
    p = played(df)
    return p[p["result_available_utc"] < cutoff]
