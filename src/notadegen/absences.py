"""Availability scenario: how much reported absences could move a forecast.

This is a labelled, experimental *scenario layer* on top of the frozen models. It is never part
of a frozen model set and never written to the prospective ledger. It reads the source-linked
research store (``research/evidence.jsonl``) and uses only items that carry the structured
availability fields (docs/research_import.md):

* ``availability`` = ``out`` or ``doubtful`` (``available`` cancels an earlier item),
* ``position`` (GK, DEF, MID, FWD),
* ``season_starts`` and ``team_matches_played``, read from a cited stats page.

Method (docs/research/injury_impact.md):

1. **Size.** A regular starter's absence lowers the team's expected goal difference by
   ``gd_per_starter`` goals (central 0.12, range 0.02-0.26), scaled by the player's share of
   league starts. The central value and range come from Jedelhauser, Flepp & Franck (2023),
   who estimate -0.138 (SE 0.061) goal difference per game for an injured player and about -0.12
   for injured "second-tier stars", with no detectable effect for the remaining squad (+0.002).
   Starts share stands in for "star" status because market values are not available from a
   permitted source; this proxy is an assumption.
2. **Doubtful** players count with weight ``doubtful_weight`` (0.5, an assumption).
3. **Split.** The loss is split between the team's own attack and the opponent's attack by
   position (GK 0/100, DEF 30/70, MID 50/50, FWD 70/30; an assumption).
4. **Cap.** A team's total loss is capped at ``cap_gd`` (0.5 goals) because the effects of
   many simultaneous absences are not additive in any published estimate.
5. **Apply.** The score matrix of any model is tilted, ``P'[h, a] ~ P[h, a] x^h y^a``, so its
   expected goals hit the adjusted targets. For independent Poisson matrices this is exactly a
   change of the two goal rates; for Dixon-Coles it keeps the low-score correction.

What is never done: absences are never inferred from missing news. A team without usable items
is *unadjusted* and is reported as "no availability data", not as "full squad". Items without
position or starts are listed as "not quantified" and change nothing.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

from notadegen.models.base import markets, normalize

SPLIT = {"GK": (0.0, 1.0), "DEF": (0.3, 0.7), "MID": (0.5, 0.5), "FWD": (0.7, 0.3)}
SCENARIOS = ("low", "central", "high")
LABEL = ("Availability scenario: frozen-model forecast tilted by source-linked absences. In a "
         "backtest on 2023/24-2024/25 injury lists this adjustment did not improve the forecasts, "
         "so treat it as a what-if, not a better forecast. Never recorded in the ledger.")


@dataclass(frozen=True)
class Prior:
    gd_per_starter: dict  # scenario -> goal-difference loss for a 100% starter
    doubtful_weight: float = 0.5
    cap_gd: float = 0.5
    max_news_age_days: float = 10.0
    min_rate: float = 0.1
    citation: str = ("Jedelhauser, Flepp & Franck (2023), Journal of Sports Economics, "
                     "doi:10.1177/15270025231187880, Table 2")


DEFAULT_PRIOR = Prior(gd_per_starter={"low": 0.02, "central": 0.12, "high": 0.26})


# --- selecting usable items ---------------------------------------------------------------------
def _norm(name: str) -> str:
    from notadegen.research import _norm as research_norm
    return research_norm(name)


def _return_date(text) -> pd.Timestamp | None:
    if text in (None, "") or (isinstance(text, float) and np.isnan(text)):
        return None
    try:
        ts = pd.Timestamp(str(text))
    except (ValueError, TypeError):
        return None  # free text such as "unknown" or "weeks": no date assumed
    return ts if ts.tzinfo else ts.tz_localize("UTC")


def team_absences(evidence: pd.DataFrame, team: str, kickoff, *, as_of=None,
                  prior: Prior = DEFAULT_PRIOR) -> pd.DataFrame:
    """Latest availability item per player for ``team``, usable for a match at ``kickoff``.

    Usable means: retrieved before ``as_of`` (default: kickoff) and imported before ``as_of``
    when an import time is recorded; retrieved no more than ``max_news_age_days`` before kickoff;
    and the expected return (when it is a date) is after the kickoff date. Each player's latest
    item wins, so a later ``available`` cancels an earlier ``out``.
    Returns one row per player with ``weight`` and ``status`` (``applied``, ``not quantified``,
    ``stale``, ``returned``)."""
    cols = ["player", "availability", "position", "season_starts", "team_matches_played",
            "start_share", "weight", "status", "source_name", "source_url", "stats_source_url",
            "retrieved_at_utc", "evidence_id"]
    if evidence is None or evidence.empty or "availability" not in evidence:
        return pd.DataFrame(columns=cols)
    kickoff = pd.Timestamp(kickoff)
    kickoff = kickoff if kickoff.tzinfo else kickoff.tz_localize("UTC")
    as_of = pd.Timestamp(as_of) if as_of is not None else kickoff
    as_of = as_of if as_of.tzinfo else as_of.tz_localize("UTC")
    as_of = min(as_of, kickoff)
    f = evidence[evidence["availability"].notna() & evidence["player"].notna()].copy()
    if f.empty:
        return pd.DataFrame(columns=cols)
    f = f[f["team"].map(_norm) == _norm(team)]
    f["_ret"] = pd.to_datetime(f["retrieved_at_utc"], utc=True)
    f = f[f["_ret"] <= as_of]
    if "imported_at_utc" in f:
        imp = pd.to_datetime(f["imported_at_utc"], utc=True)
        f = f[imp.isna() | (imp <= as_of)]
    if f.empty:
        return pd.DataFrame(columns=cols)
    f["_player"] = f["player"].str.strip().str.lower()
    f = f.sort_values(["_ret", "evidence_id"]).groupby("_player", as_index=False).tail(1)
    rows = []
    for _, r in f.iterrows():
        starts, played = r.get("season_starts"), r.get("team_matches_played")
        share = (float(starts) / float(played)
                 if pd.notna(starts) and pd.notna(played) and float(played) > 0 else None)
        ret = _return_date(r.get("expected_return"))
        age_days = (kickoff - r["_ret"]).total_seconds() / 86400
        if r["availability"] == "available":
            status, weight = "available", 0.0
        elif ret is not None and ret.date() <= kickoff.date():
            status, weight = "returned", 0.0
        elif age_days > prior.max_news_age_days:
            status, weight = "stale", 0.0
        elif share is None or pd.isna(r.get("position")):
            status, weight = "not quantified", 0.0
        else:
            status = "applied"
            weight = share * (prior.doubtful_weight if r["availability"] == "doubtful" else 1.0)
        rows.append({"player": r["player"], "availability": r["availability"],
                     "position": r.get("position"), "season_starts": starts,
                     "team_matches_played": played,
                     "start_share": round(share, 3) if share is not None else None,
                     "weight": round(weight, 3), "status": status,
                     "source_name": r.get("source_name"), "source_url": r.get("source_url"),
                     "stats_source_url": r.get("stats_source_url"),
                     "retrieved_at_utc": r["retrieved_at_utc"],
                     "evidence_id": r.get("evidence_id")})
    out = pd.DataFrame(rows, columns=cols)
    order = {"applied": 0, "not quantified": 1, "stale": 2, "returned": 3, "available": 4}
    return out.sort_values(["status", "weight"], key=lambda s: s.map(order) if s.name ==
                           "status" else -s).reset_index(drop=True)


# --- impact --------------------------------------------------------------------------------------
def team_impact(absences: pd.DataFrame, prior: Prior = DEFAULT_PRIOR) -> dict:
    """Goal-difference loss per scenario, split into own-attack loss and opponent-attack gain.

    ``{"has_data": bool, "n_applied": int, "n_unquantified": int,
       "scenarios": {s: {"gd": .., "attack": .., "defence": ..}}}``"""
    applied = absences[absences["status"] == "applied"] if not absences.empty else absences
    att = sum(r["weight"] * SPLIT[r["position"]][0] for _, r in applied.iterrows())
    dfn = sum(r["weight"] * SPLIT[r["position"]][1] for _, r in applied.iterrows())
    out = {"has_data": not absences.empty, "n_applied": int(len(applied)),
           "n_unquantified": int((absences["status"] == "not quantified").sum())
           if not absences.empty else 0, "capped": False, "scenarios": {}}
    for s in SCENARIOS:
        size = prior.gd_per_starter[s]
        a, d = att * size, dfn * size
        total = a + d
        if total > prior.cap_gd:
            a, d = a * prior.cap_gd / total, d * prior.cap_gd / total
            out["capped"] = True
        out["scenarios"][s] = {"gd": round(a + d, 4), "attack": round(a, 4),
                               "defence": round(d, 4)}
    return out


def tilt_matrix(m: np.ndarray, target_home: float, target_away: float,
                iters: int = 60) -> np.ndarray:
    """Exponentially tilt one score matrix so its expected goals equal the targets."""
    m = np.asarray(m, float)
    g = np.arange(m.shape[0])
    x = y = 1.0
    out = m
    for _ in range(iters):
        out = m * np.power(x, g)[:, None] * np.power(y, g)[None, :]
        out = out / out.sum()
        eh, ea = out.sum(axis=1) @ g, out.sum(axis=0) @ g
        if abs(eh - target_home) < 1e-9 and abs(ea - target_away) < 1e-9:
            break
        x *= target_home / eh
        y *= target_away / ea
    return out


def adjust_matrix(m: np.ndarray, home: dict, away: dict, scenario: str = "central",
                  prior: Prior = DEFAULT_PRIOR) -> tuple[np.ndarray, float, float]:
    """(adjusted matrix, target home goals, target away goals) for one scenario."""
    m = np.asarray(m, float)
    g = np.arange(m.shape[0])
    eh, ea = m.sum(axis=1) @ g, m.sum(axis=0) @ g
    hs = home.get("scenarios", {}).get(scenario, {"attack": 0, "defence": 0})
    as_ = away.get("scenarios", {}).get(scenario, {"attack": 0, "defence": 0})
    th = max(prior.min_rate, eh - hs["attack"] + as_["defence"])
    ta = max(prior.min_rate, ea - as_["attack"] + hs["defence"])
    if abs(th - eh) < 1e-12 and abs(ta - ea) < 1e-12:
        return m, eh, ea
    return normalize(tilt_matrix(m, th, ta)[None])[0], th, ta


def scenario_table(matrices: dict[str, np.ndarray], home: dict, away: dict,
                   prior: Prior = DEFAULT_PRIOR) -> pd.DataFrame:
    """Per model: unadjusted 1X2 and expected goals, and the three availability scenarios."""
    rows = []
    for name, m in matrices.items():
        base = markets(np.asarray(m)[None])
        row = {"Model": name, "Home (unadj.)": base.p_home[0], "Draw (unadj.)": base.p_draw[0],
               "Away (unadj.)": base.p_away[0]}
        for s in SCENARIOS:
            adj, _, _ = adjust_matrix(m, home, away, s, prior)
            mk = markets(adj[None])
            row.update({f"Home ({s})": mk.p_home[0], f"Draw ({s})": mk.p_draw[0],
                        f"Away ({s})": mk.p_away[0], f"xG home ({s})": mk.exp_home[0],
                        f"xG away ({s})": mk.exp_away[0]})
        rows.append(row)
    return pd.DataFrame(rows)


# --- upcoming fixtures ---------------------------------------------------------------------------
def outlook(evidence: pd.DataFrame, fixtures: pd.DataFrame, *, as_of,
            prior: Prior = DEFAULT_PRIOR) -> pd.DataFrame:
    """Availability impact for each side of each upcoming fixture, as known at ``as_of``.

    Goal-difference effect is from each side's point of view (negative = weakened), net of the
    opponent's absences. Teams without usable items are marked, never assumed at full strength."""
    rows = []
    for _, fx in fixtures.iterrows():
        imp = {}
        for side in ("home", "away"):
            ab = team_absences(evidence, fx[side], fx["kickoff_utc"], as_of=as_of, prior=prior)
            imp[side] = (team_impact(ab, prior), ab)
        for side, other in (("home", "away"), ("away", "home")):
            mine, theirs = imp[side][0], imp[other][0]
            row = {"kickoff_utc": fx["kickoff_utc"], "team": fx[side], "opponent": fx[other],
                   "venue": "H" if side == "home" else "A",
                   "team_news": "yes" if mine["has_data"] else "no availability data",
                   "opponent_news": "yes" if theirs["has_data"] else "no availability data",
                   "out_or_doubtful_applied": mine["n_applied"],
                   "not_quantified": mine["n_unquantified"]}
            for s in SCENARIOS:
                row[f"net_gd_{s}"] = round(-mine["scenarios"][s]["gd"]
                                           + theirs["scenarios"][s]["gd"], 3)
            row["players"] = ", ".join(
                f"{r['player']} ({r['availability']}, {r['status']})"
                for _, r in imp[side][1].iterrows() if r["status"] != "available")
            rows.append(row)
    return pd.DataFrame(rows)


# --- prospective scoring -------------------------------------------------------------------------
def evaluate_ledger(scored: pd.DataFrame, matrices: dict, evidence: pd.DataFrame, *,
                    prior: Prior = DEFAULT_PRIOR, n_boot: int = 1000, seed: int = 0) -> dict:
    """Score the central scenario against the unadjusted ledger forecast it was derived from.

    ``scored`` is ``Ledger.scored()``; ``matrices`` maps a forecast's ``record_hash`` (or index)
    to its stored score matrix. Only absences retrieved *and imported* before each forecast's
    own forecast time are used, so nothing learned after the forecast can leak in. Fixtures
    where neither side had an applied absence are excluded (the adjustment is zero there)."""
    rows = []
    for key, r in scored.iterrows():
        m = matrices.get(r.get("record_hash", key))
        if m is None:
            continue
        ft = r["forecast_time_utc"]
        hi = team_impact(team_absences(evidence, r["home"], r["kickoff_utc"], as_of=ft,
                                       prior=prior), prior)
        ai = team_impact(team_absences(evidence, r["away"], r["kickoff_utc"], as_of=ft,
                                       prior=prior), prior)
        if hi["n_applied"] + ai["n_applied"] == 0:
            continue
        m = np.asarray(m, float)
        adj, _, _ = adjust_matrix(m, hi, ai, "central", prior)
        b, a = markets(m[None]), markets(adj[None])
        res = int(np.sign(int(r["fthg"]) - int(r["ftag"])))
        idx = {1: "p_home", 0: "p_draw", -1: "p_away"}[res]
        rows.append({"fixture_id": r["fixture_id"], "model": r["model"],
                     "model_version": r["model_version"], "horizon": r["horizon"],
                     "logloss_unadjusted": -np.log(max(getattr(b, idx)[0], 1e-15)),
                     "logloss_adjusted": -np.log(max(getattr(a, idx)[0], 1e-15))})
    df = pd.DataFrame(rows)
    out = {"n_forecasts": len(df), "prior": asdict(prior),
           "note": "central scenario vs the same ledger forecast unadjusted; 1X2 log loss"}
    if df.empty:
        out["verdict"] = "no scored forecast had usable absence data yet"
        return out
    diff = (df["logloss_adjusted"] - df["logloss_unadjusted"]).to_numpy()
    out["n_fixtures"] = int(df["fixture_id"].nunique())
    out["mean_diff"] = float(diff.mean())
    # Bootstrap over fixtures (forecasts of one fixture are not independent).
    per_fx = df.assign(d=diff).groupby("fixture_id")["d"].mean().to_numpy()
    rng = np.random.default_rng(seed)
    boots = [rng.choice(per_fx, len(per_fx)).mean() for _ in range(n_boot)]
    out["ci95"] = [float(np.quantile(boots, 0.025)), float(np.quantile(boots, 0.975))]
    out["verdict"] = ("too few fixtures for any conclusion (need about 100)"
                      if out["n_fixtures"] < 100 else
                      "adjusted better" if out["ci95"][1] < 0 else
                      "adjusted worse" if out["ci95"][0] > 0 else "no reliable difference")
    out["by_model"] = (df.assign(d=diff).groupby(["model_version", "model", "horizon"])["d"]
                       .agg(["count", "mean"]).reset_index().to_dict("records"))
    return out
