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
from notadegen.prospective import COHORT_FIELDS, MODEL_SETS, forecast_cohorts
from notadegen.research import EvidenceStore

WINDOWS = (5, 10, 20)
VERSION_LABELS = {"baseline_v1": "v1 (frozen)", "baseline_v2": "v2", "baseline_v2_1": "v2.1",
                  "candidate_v3_draw": "v3 draw (shadow)",
                  "candidate_v4_average": "v4 average (shadow)"}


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


# --- availability scenario ----------------------------------------------------------------------
def _evidence_frame(base: Path) -> pd.DataFrame:
    return EvidenceStore(Path(base) / "research" / "evidence.jsonl").frame()


def team_availability(base: Path, team: str, kickoff, as_of) -> tuple[pd.DataFrame, dict]:
    """Usable absence items for ``team`` at ``kickoff`` as known at ``as_of``, and their impact."""
    from notadegen.absences import team_absences, team_impact
    ab = team_absences(_evidence_frame(base), team, kickoff, as_of=as_of)
    cols = ["player", "availability", "status", "position", "start_share", "weight",
            "source_name", "source_url", "stats_source_url", "retrieved_at_utc"]
    return ab[cols], team_impact(ab)


def availability_outlook(base: Path, fixtures: pd.DataFrame, as_of) -> pd.DataFrame:
    from notadegen.absences import outlook
    if fixtures.empty:
        return pd.DataFrame()
    o = outlook(_evidence_frame(base), fixtures, as_of=as_of)
    o["kickoff_utc"] = pd.to_datetime(o["kickoff_utc"]).dt.strftime("%a %d %b %H:%M")
    return o


# --- prospective ledger ---------------------------------------------------------------------------
def ledger_overview(base: Path, competition: str = "PL") -> dict:
    led = Ledger(Path(base) / "ledger" / "forecasts.jsonl")
    ok, msg, head = led.verify()
    f = led.forecasts()
    scored = led.scored() if ok else pd.DataFrame()
    if not f.empty:
        f = forecast_cohorts(f)
        f = f[f["competition"] == competition]
    if not scored.empty:
        scored = forecast_cohorts(scored)
        scored = scored[scored["competition"] == competition]
    out = {"exists": led.path.exists(), "ok": ok, "message": msg, "head": head[:16],
           "n_records": len(led.records()), "forecasts": f, "outcomes": len(led.outcomes()),
           "scored": scored}
    if not f.empty:
        out["counts"] = (f.assign(state=np.where(f["abstained"].astype(bool), "abstained",
                                                 "forecast"))
                         .groupby([*COHORT_FIELDS[1:], "model_version", "state"]).size()
                         .rename("n").reset_index())
    return out


def ledger_table(f: pd.DataFrame, limit: int = 200) -> pd.DataFrame:
    if f.empty:
        return f
    cols = [c for c in ["forecast_time_utc", "kickoff_utc", "home", "away", "horizon", "model",
                        "model_version", "policy", "code_fingerprint", "abstained",
                        "abstain_reasons", "p_home", "p_draw", "p_away",
                        "p_over_2_5", "p_btts", "n_warnings", "snapshot_ids"] if c in f]
    return f.sort_values("forecast_time_utc", ascending=False)[cols].head(limit)


# --- v1.0 match intelligence helpers ----------------------------------------------------------
def head_to_head(df: pd.DataFrame, team_a: str, team_b: str, before: pd.Timestamp,
                 n: int = 10) -> pd.DataFrame:
    """Last ``n`` played meetings (either venue) that kicked off before ``before``."""
    m = df[(((df["home_team_id"] == team_a) & (df["away_team_id"] == team_b))
            | ((df["home_team_id"] == team_b) & (df["away_team_id"] == team_a)))
           & df["fthg"].notna() & (df["kickoff_utc"] < before)]
    m = m.sort_values("kickoff_utc", ascending=False).head(n)
    if m.empty:
        return pd.DataFrame()
    return pd.DataFrame({"Date": m["kickoff_utc"].dt.strftime("%Y-%m-%d"),
                         "Season": m["season"], "Home": m["home"],
                         "Score": [f"{int(h)}-{int(a)}" for h, a in zip(m["fthg"], m["ftag"],
                                                                         strict=True)],
                         "Away": m["away"]})


def h2h_summary(h2h: pd.DataFrame, team_a_name: str) -> str:
    if h2h.empty:
        return "No previous meetings in the data."
    w = d = l_ = 0
    for _, r in h2h.iterrows():
        hg, ag = (int(x) for x in r["Score"].split("-"))
        own, opp = (hg, ag) if r["Home"] == team_a_name else (ag, hg)
        w, d, l_ = w + (own > opp), d + (own == opp), l_ + (own < opp)
    return f"Last {len(h2h)} meetings, from {team_a_name}'s side: {w} W, {d} D, {l_} L."


def standings_from_frame(df: pd.DataFrame, season: str, before: pd.Timestamp) -> pd.DataFrame:
    """League table from the results held before ``before`` (3 points per win). Used when no
    provider standings are available; it reflects only the results in the inputs."""
    s = df[(df["season"] == season) & df["fthg"].notna() & (df["kickoff_utc"] < before)]
    rows: dict[str, dict] = {}
    for _, r in s.iterrows():
        for side, gf, ga in (("home", r["fthg"], r["ftag"]), ("away", r["ftag"], r["fthg"])):
            t = rows.setdefault(r[f"{side}_team_id"], {"Team": r[side], "P": 0, "W": 0, "D": 0,
                                                       "L": 0, "GF": 0, "GA": 0})
            t["P"] += 1
            t["GF"] += int(gf)
            t["GA"] += int(ga)
            t["W" if gf > ga else "D" if gf == ga else "L"] += 1
    if not rows:
        return pd.DataFrame()
    t = pd.DataFrame(rows.values())
    t["GD"] = t["GF"] - t["GA"]
    t["Pts"] = 3 * t["W"] + t["D"]
    t = t.sort_values(["Pts", "GD", "GF", "Team"], ascending=[False, False, False, True])
    t.insert(0, "Pos", range(1, len(t) + 1))
    return t.reset_index(drop=True)


def model_spread(table: pd.DataFrame) -> pd.DataFrame:
    """Lowest and highest probability across models for each headline market, so the overview
    shows disagreement instead of a single falsely precise number."""
    cols = ["P(home)", "P(draw)", "P(away)", "P(over 2.5)", "P(BTTS)"]
    if table.empty:
        return pd.DataFrame()
    return pd.DataFrame({"Market": cols,
                         "Lowest": [f"{table[c].min():.0%}" for c in cols],
                         "Highest": [f"{table[c].max():.0%}" for c in cols]})


def market_table_from_rows(rows: pd.DataFrame) -> pd.DataFrame:
    """Prediction rows (``prediction_rows`` layout) to the dashboard market table."""
    if rows.empty:
        return pd.DataFrame()
    return pd.DataFrame({"Model": rows["model"], "P(home)": rows["p_home"],
                         "P(draw)": rows["p_draw"], "P(away)": rows["p_away"],
                         "Exp. home goals": rows["exp_home"], "Exp. away goals": rows["exp_away"],
                         "P(over 1.5)": rows["p_over_1_5"], "P(over 2.5)": rows["p_over_2_5"],
                         "P(over 3.5)": rows["p_over_3_5"], "P(BTTS)": rows["p_btts"]})


def filter_fixtures(up: pd.DataFrame, query: str) -> pd.DataFrame:
    q = (query or "").strip().lower()
    if not q:
        return up
    hit = up["home"].str.lower().str.contains(q, regex=False) | \
        up["away"].str.lower().str.contains(q, regex=False)
    return up[hit]
