"""Pure helpers for the current-fixture intelligence pages (no Streamlit).

Everything here is descriptive and computed only from results available before the chosen
cut-off. Rest days and congestion count *league* matches only: cup and European fixtures are not
in the data, which the UI states next to the numbers.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from notadegen.evaluation.protocol import config_hash
from notadegen.ledger import Ledger
from notadegen.matches import available_before
from notadegen.prospective import MODEL_SETS
from notadegen.research import EvidenceStore

WINDOWS = (5, 10, 20)
VERSION_LABELS = {"baseline_v1": "v1 (frozen)", "baseline_v2": "v2", "baseline_v2_1": "v2.1"}


# --- model sets ---------------------------------------------------------------------------------
def model_configs(paths: dict[str, Path] = MODEL_SETS) -> tuple[list[dict], list[str]]:
    """All frozen model sets as one list with display labels like 'poisson · v2'."""
    out, warnings = [], []
    for version, p in paths.items():
        try:
            doc = json.loads(Path(p).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            warnings.append(f"{Path(p).name} is missing or unreadable; {version} not shown.")
            continue
        if doc.get("config_hash") != config_hash(doc.get("models", [])):
            warnings.append(f"{Path(p).name} was edited after freezing (hash mismatch).")
        for cfg in doc.get("models", []):
            name = cfg.get("label", cfg["model"])
            out.append({**cfg, "label": f"{name} · {VERSION_LABELS.get(version, version)}"})
    return out, warnings


# --- form, venue splits, opponent adjustment ------------------------------------------------------
def _team_rows(hist: pd.DataFrame, team_id: str) -> pd.DataFrame:
    p = hist[(hist["home_team_id"] == team_id) | (hist["away_team_id"] == team_id)]
    home = (p["home_team_id"] == team_id).to_numpy()
    out = pd.DataFrame({
        "kickoff": p["kickoff_utc"].to_numpy(), "season": p["season"].to_numpy(),
        "venue": np.where(home, "H", "A"),
        "opponent_id": np.where(home, p["away_team_id"], p["home_team_id"]),
        "opponent": np.where(home, p["away"], p["home"]),
        "gf": np.where(home, p["fthg"], p["ftag"]).astype(int),
        "ga": np.where(home, p["ftag"], p["fthg"]).astype(int)})
    out["pts"] = np.where(out["gf"] > out["ga"], 3, np.where(out["gf"] == out["ga"], 1, 0))
    return out.sort_values("kickoff").reset_index(drop=True)


def form_table(df: pd.DataFrame, team_id: str, cutoff: pd.Timestamp,
               windows: tuple[int, ...] = WINDOWS) -> pd.DataFrame:
    """Points and goals per game over the last N league matches (all, home only, away only)."""
    rows = _team_rows(available_before(df, cutoff), team_id)
    out = []
    for venue, sub in (("All", rows), ("Home", rows[rows["venue"] == "H"]),
                       ("Away", rows[rows["venue"] == "A"])):
        for n in windows:
            t = sub.tail(n)
            if t.empty:
                continue
            out.append({"Venue": venue, "Last N": n, "Matches": len(t),
                        "Pts/game": round(t["pts"].mean(), 2),
                        "GF/game": round(t["gf"].mean(), 2), "GA/game": round(t["ga"].mean(), 2),
                        "Record": f"{(t['pts'] == 3).sum()}-{(t['pts'] == 1).sum()}-"
                                  f"{(t['pts'] == 0).sum()}"})
    return pd.DataFrame(out)


def opponent_adjusted(df: pd.DataFrame, team_id: str, cutoff: pd.Timestamp, n: int = 10,
                      baseline_days: int = 365) -> dict | None:
    """Goals for/against over the last ``n`` matches relative to what each opponent typically
    concedes/scores (their per-game averages over the ``baseline_days`` before the cut-off).
    Positive attack and negative defence values are better than opponents' usual."""
    hist = available_before(df, cutoff)
    recent = hist[hist["kickoff_utc"] >= cutoff - pd.Timedelta(days=baseline_days)]
    if recent.empty:
        return None
    long = pd.concat([
        pd.DataFrame({"team": recent["home_team_id"], "gf": recent["fthg"], "ga": recent["ftag"]}),
        pd.DataFrame({"team": recent["away_team_id"], "gf": recent["ftag"], "ga": recent["fthg"]}),
    ])
    avg = long.groupby("team")[["gf", "ga"]].mean()
    rows = _team_rows(hist, team_id).tail(n)
    rows = rows[rows["opponent_id"].isin(avg.index)]
    if len(rows) < 3:
        return None
    opp_ga = avg.loc[rows["opponent_id"], "ga"].to_numpy()
    opp_gf = avg.loc[rows["opponent_id"], "gf"].to_numpy()
    return {"matches": len(rows),
            "attack_vs_opp_avg": round(float((rows["gf"].to_numpy() - opp_ga).mean()), 2),
            "defence_vs_opp_avg": round(float((rows["ga"].to_numpy() - opp_gf).mean()), 2)}


def rest_and_congestion(df: pd.DataFrame, team_id: str, kickoff: pd.Timestamp) -> dict:
    """Days since the previous league match and league matches in the previous 14/28 days.
    Uses fixtures (played or not) kicking off before this one; league matches only."""
    f = df[((df["home_team_id"] == team_id) | (df["away_team_id"] == team_id))
           & df["kickoff_utc"].notna() & (df["kickoff_utc"] < kickoff)]
    if f.empty:
        return {"rest_days": None, "matches_14d": 0, "matches_28d": 0}
    last = f["kickoff_utc"].max()
    return {"rest_days": round((kickoff - last).total_seconds() / 86400, 1),
            "matches_14d": int((f["kickoff_utc"] >= kickoff - pd.Timedelta(days=14)).sum()),
            "matches_28d": int((f["kickoff_utc"] >= kickoff - pd.Timedelta(days=28)).sum())}


def ratings(fits, team_ids: list[str]) -> pd.DataFrame:
    """Attack/defence multipliers (Poisson/Dixon-Coles, 1 = league average) and Elo ratings."""
    rows = []
    for f in fits:
        model = getattr(f.model, "base", f.model)
        params = getattr(model, "params", None)
        if params and "attack" in params:
            pa, pd_ = params["prior"]
            for t in team_ids:
                rows.append({"Model": f.name, "team_id": t,
                             "Attack (x avg)": round(float(np.exp(params["attack"].get(t, pa))), 3),
                             "Defence (x avg, <1 better)": round(
                                 float(np.exp(-params["defence"].get(t, pd_))), 3),
                             "Elo": None})
        elif hasattr(model, "ratings") and model.ratings:
            for t in team_ids:
                r = model.ratings.get(t)
                rows.append({"Model": f.name, "team_id": t, "Attack (x avg)": None,
                             "Defence (x avg, <1 better)": None,
                             "Elo": None if r is None else round(r, 1)})
    return pd.DataFrame(rows)


# --- upcoming fixture summary ---------------------------------------------------------------------
def upcoming_table(df: pd.DataFrame, now: pd.Timestamp, days: int = 14) -> pd.DataFrame:
    f = df[df["fthg"].isna() & df["kickoff_utc"].notna() & (df["kickoff_utc"] > now)
           & (df["kickoff_utc"] <= now + pd.Timedelta(days=days))
           & ~df["status"].isin(["postponed", "cancelled", "suspended"])]
    return f.sort_values("kickoff_utc").reset_index(drop=True)


def postponed_table(df: pd.DataFrame) -> pd.DataFrame:
    p = df[df["status"].isin(["postponed", "suspended", "cancelled"])]
    return p[["season", "home", "away", "kickoff_utc", "status"]].reset_index(drop=True)


# --- research evidence ----------------------------------------------------------------------------
def evidence_view(base: Path, home: str, away: str, date) -> dict[str, pd.DataFrame]:
    """Imported research for the fixture, split by status (confirmed / reported / unverified)."""
    st = EvidenceStore(Path(base) / "research" / "evidence.jsonl")
    f = st.for_fixture(home, away, str(date))
    cols = ["team", "player", "category", "claim", "source_name", "source_url",
            "published_at_utc", "retrieved_at_utc", "collected_by"]
    out = {}
    for s in ("confirmed", "reported", "unverified"):
        sub = f[f["status"] == s] if not f.empty else f
        out[s] = sub[cols].reset_index(drop=True) if not sub.empty else pd.DataFrame(columns=cols)
    return out


# --- prospective ledger ---------------------------------------------------------------------------
def ledger_overview(base: Path) -> dict:
    led = Ledger(Path(base) / "ledger" / "forecasts.jsonl")
    ok, msg, head = led.verify()
    f = led.forecasts()
    out = {"exists": led.path.exists(), "ok": ok, "message": msg, "head": head[:16],
           "n_records": len(led.records()), "forecasts": f, "outcomes": len(led.outcomes()),
           "scored": led.scored() if ok else pd.DataFrame()}
    if not f.empty:
        out["counts"] = (f.assign(state=np.where(f["abstained"].astype(bool), "abstained",
                                                 "forecast"))
                         .groupby(["model_version", "horizon", "state"]).size()
                         .rename("n").reset_index())
    return out


def ledger_table(f: pd.DataFrame, limit: int = 200) -> pd.DataFrame:
    if f.empty:
        return f
    cols = [c for c in ["forecast_time_utc", "kickoff_utc", "home", "away", "horizon", "model",
                        "model_version", "abstained", "p_home", "p_draw", "p_away",
                        "p_over_2_5", "p_btts", "n_warnings", "snapshot_ids"] if c in f]
    return f.sort_values("forecast_time_utc", ascending=False)[cols].head(limit)
