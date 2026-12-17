"""Retrospective backtest of the availability scenario on API-Football injury lists.

Research only. Paper-only scope: nothing here places, sizes or ranks bets.

Data (owner's free API-Football plan, cached by ``notadegen apifootball-backfill``, never
committed): pre-match injury lists for Premier League 2023/24 and 2024/25, and 2022/23-2023/24
player season statistics. Player importance for season S is the player's Premier League
**starts in season S-1 / 38**, so it is known before season S starts (no look-ahead). Players
without a previous Premier League season (most of a promoted club's squad, new signings from
abroad) are "not quantified", exactly as in the live scenario.

Forecasts: the frozen Baseline v1 and v2.1 model sets, re-run walk-forward at T-24h with the
retrospective availability policy (``anchor_batches``). This never calls ``notadegen evaluate``
and never touches ``config/test_runs.jsonl``. 2023/24-2024/25 is the validation split; the
availability prior was fixed before this run (docs/research/injury_impact.md) and is not tuned
here. The scale curve at the end is an in-sample diagnostic, labelled as such.

Caveat: the provider does not say when each list was published or whether it was revised after
kickoff, so the backtest may overstate what was knowable at T-24h.

Usage::

    uv run python scripts/backtest_availability.py --data-dir data --out build/availability
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from notadegen.absences import DEFAULT_PRIOR, adjust_matrix, team_impact  # noqa: E402
from notadegen.availability import RETRO_V1  # noqa: E402
from notadegen.evaluation.metrics import _blocks, bootstrap  # noqa: E402
from notadegen.evaluation.walkforward import anchor_batches  # noqa: E402
from notadegen.ingest import api_football as af  # noqa: E402
from notadegen.matches import match_frame  # noqa: E402
from notadegen.models import build_model  # noqa: E402
from notadegen.models.base import markets  # noqa: E402
from notadegen.prospective import load_model_sets  # noqa: E402
from notadegen.store import DB_NAME, read_tables  # noqa: E402

SEASONS = {2023: "2023/24", 2024: "2024/25"}
VERSIONS = ("baseline_v1", "baseline_v2_1")
SCALES = (0.0, 0.5, 1.0, 1.5, 2.0, 3.0)


def map_teams(inj: pd.DataFrame, fx: pd.DataFrame) -> dict[int, str]:
    """API team id -> our team id. Each API fixture votes, with weight 1/k, for the teams of the
    k fixtures of ours that kick off within an hour of it; an optimal one-to-one assignment on
    the votes then pairs the clubs. Refuses unless every pairing is clearly supported."""
    from scipy.optimize import linear_sum_assignment
    api_fx = inj.drop_duplicates(["api_fixture_id", "api_team_id"])
    api_ids = sorted(api_fx["api_team_id"].unique())
    our_ids = sorted(set(fx["home_team_id"]) | set(fx["away_team_id"]))
    votes = np.zeros((len(api_ids), len(our_ids)))
    ai, oi = {a: i for i, a in enumerate(api_ids)}, {o: i for i, o in enumerate(our_ids)}
    for _, g in api_fx.groupby("api_fixture_id"):
        ko = g["kickoff_utc"].iloc[0]
        near = fx[(fx["kickoff_utc"] - ko).abs() <= pd.Timedelta(hours=1)]
        if near.empty:
            continue
        teams = set(near["home_team_id"]) | set(near["away_team_id"])
        for a in g["api_team_id"]:
            for t in teams:
                votes[ai[a], oi[t]] += 1 / len(near)
    rows, cols = linear_sum_assignment(-votes)
    out = {}
    for r, c in zip(rows, cols, strict=True):
        best, second = votes[r, c], np.partition(votes[r], -2)[-2]
        if best >= 3 and best >= 1.5 * second:
            out[int(api_ids[r])] = our_ids[c]
    return out


def map_fixtures(inj: pd.DataFrame, fx: pd.DataFrame, teams: dict[int, str]) -> dict[int, str]:
    """API fixture id -> our fixture id: same mapped teams, kickoff within 36 hours."""
    out = {}
    for fid, g in inj.groupby("api_fixture_id"):
        ids = {teams.get(t) for t in g["api_team_id"].unique()} - {None}
        ko = g["kickoff_utc"].iloc[0]
        near = fx[(fx["kickoff_utc"] - ko).abs() <= pd.Timedelta(hours=36)]
        cand = near[near["home_team_id"].isin(ids) | near["away_team_id"].isin(ids)]
        if len(ids) == 2:
            cand = cand[cand["home_team_id"].isin(ids) & cand["away_team_id"].isin(ids)]
        if len(cand) == 1:
            out[fid] = cand["fixture_id"].iloc[0]
    return out


def importance(prev: pd.DataFrame) -> pd.DataFrame:
    g = prev.groupby("api_player_id").agg(starts=("starts", "sum"),
                                         position=("position", "first"))
    g["start_share"] = (g["starts"] / 38).clip(upper=1.0)
    return g


def absences_for(rows: pd.DataFrame, imp: pd.DataFrame, prior) -> pd.DataFrame:
    out = []
    for _, r in rows.iterrows():
        if r["availability"] not in ("out", "doubtful"):
            continue
        p = imp.loc[r["api_player_id"]] if r["api_player_id"] in imp.index else None
        if p is None or pd.isna(p["position"]) or p["starts"] == 0:
            out.append({"status": "not quantified", "weight": 0.0, "position": None})
            continue
        w = p["start_share"] * (prior.doubtful_weight if r["availability"] == "doubtful" else 1)
        out.append({"status": "applied", "weight": float(w), "position": p["position"]})
    return pd.DataFrame(out, columns=["status", "weight", "position"])


def fresh_only(inj: pd.DataFrame, n: int) -> pd.DataFrame:
    """Keep each player's absence only for the first ``n`` consecutive team fixtures on which
    he is listed. Long absences are then left to the team ratings, which have already seen the
    results played without him."""
    keep = []
    for _, g in inj.sort_values("kickoff_utc").groupby("team_id"):
        order = {f: i for i, f in enumerate(g.drop_duplicates("fixture_id")["fixture_id"])}
        run: dict[int, tuple[int, int]] = {}
        for idx, r in g.iterrows():
            k = order[r["fixture_id"]]
            last, length = run.get(r["api_player_id"], (-2, 0))
            length = length + 1 if last == k - 1 else 1
            run[r["api_player_id"]] = (k, length)
            if length <= n:
                keep.append(idx)
    return inj.loc[keep]


def walk_matrices(df: pd.DataFrame, seasons: list[str]) -> dict[tuple[str, str], np.ndarray]:
    sets = load_model_sets()
    cfgs = [(v, c) for v in VERSIONS for c in sets[v]["models"]]
    out = {}
    for _, tgt, train, _ in anchor_batches(df, seasons, horizon=timedelta(hours=24),
                                           policy=RETRO_V1):
        blind = tgt.drop(columns=["fthg", "ftag", "status", "result_available_utc"])
        for v, cfg in cfgs:
            name = f"{cfg.get('label', cfg['model'])} · {v}"
            try:
                m = build_model({k: x for k, x in cfg.items() if k != "label"}) \
                    .fit(train, tgt["anchor_utc"].iloc[0]).predict_matrix(blind)
            except (ValueError, FloatingPointError):
                continue
            for i, fid in enumerate(tgt["fixture_id"]):
                out[(fid, name)] = m[i]
    return out


def logloss(p: np.ndarray) -> np.ndarray:
    return -np.log(np.clip(p, 1e-15, None))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--out", default="build/availability")
    ap.add_argument("--seasons", default="2023,2024", help="API seasons (2023 = 2023/24)")
    ap.add_argument("--fresh-matches", type=int, default=0,
                    help="exploratory variant: count an absence only for the first N of the "
                         "team's consecutive listed matches (0 = every listed match)")
    a = ap.parse_args()
    seasons = {int(x): SEASONS[int(x)] for x in a.seasons.split(",")}
    data_dir, out_dir = Path(a.data_dir), Path(a.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    df = match_frame(read_tables(data_dir / DB_NAME), RETRO_V1)
    prior = DEFAULT_PRIOR

    per_fixture, coverage = [], {}
    for s, label in seasons.items():
        inj = af.injuries(data_dir, s)
        prev = af.player_season_stats(data_dir, s - 1)
        imp = importance(prev)
        fx = df[(df["season"] == label) & df["fthg"].notna()]
        teams = map_teams(inj, fx)
        fmap = map_fixtures(inj, fx, teams)
        inj = inj[inj["api_fixture_id"].isin(fmap)].copy()
        inj["fixture_id"] = inj["api_fixture_id"].map(fmap)
        inj["team_id"] = inj["api_team_id"].map(teams)
        if a.fresh_matches:
            inj = fresh_only(inj, a.fresh_matches)
        coverage[label] = {"injury_records": int(len(inj)), "teams_mapped": len(teams),
                           "fixtures_with_lists": len(set(fmap.values())),
                           "fixtures_played": int(len(fx)),
                           "prior_season_clubs": prev.attrs.get("clubs"),
                           "prior_season_clubs_truncated": prev.attrs.get("truncated")}
        for _, r in fx.iterrows():
            sub = inj[inj["fixture_id"] == r["fixture_id"]]
            per_fixture.append({"fixture_id": r["fixture_id"], "season": label,
                                "has_list": r["fixture_id"] in set(fmap.values()),
                                "home": absences_for(sub[sub["team_id"] == r["home_team_id"]],
                                                     imp, prior),
                                "away": absences_for(sub[sub["team_id"] == r["away_team_id"]],
                                                     imp, prior)})
        q = pd.concat([x[side] for x in per_fixture if x["season"] == label
                       for side in ("home", "away")])
        coverage[label]["absences"] = int(len(q))
        coverage[label]["quantified_share"] = round(float((q["status"] == "applied").mean()), 3)
    print(json.dumps(coverage, indent=1))

    mats = walk_matrices(df, list(seasons.values()))
    meta = df.set_index("fixture_id")
    rows = []
    for x in per_fixture:
        if not x["has_list"]:
            continue
        r = meta.loc[x["fixture_id"]]
        res = int(np.sign(r["fthg"] - r["ftag"]))
        idx = {1: 0, 0: 1, -1: 2}[res]
        for (fid, name), m in ((k, v) for k, v in mats.items() if k[0] == x["fixture_id"]):
            row = {"fixture_id": fid, "season": x["season"], "model": name,
                   "kickoff_utc": r["kickoff_utc"], "result": idx}
            for scale in SCALES:
                pr = replace(prior, gd_per_starter={k: v * scale
                                                    for k, v in prior.gd_per_starter.items()})
                hi, ai = team_impact(x["home"], pr), team_impact(x["away"], pr)
                for sc in (("low", "central", "high") if scale == 1.0 else ("central",)):
                    adj, _, _ = adjust_matrix(m, hi, ai, sc, pr)
                    mk = markets(adj[None])
                    p = np.array([mk.p_home[0], mk.p_draw[0], mk.p_away[0]])
                    key = sc if scale == 1.0 else f"x{scale}"
                    row[f"ll_{key}"] = float(logloss(p[idx]))
                    if scale == 1.0 and sc == "central":
                        row["net_gd"] = (ai["scenarios"]["central"]["gd"]
                                         - hi["scenarios"]["central"]["gd"])
                        row["n_applied"] = hi["n_applied"] + ai["n_applied"]
            rows.append(row)
    res = pd.DataFrame(rows)
    res.to_csv(out_dir / "per_forecast.csv", index=False, lineterminator="\n")

    report = {"coverage": coverage, "fresh_matches": a.fresh_matches, "prior": {k: v for k, v in vars(prior).items()},
              "label": "retrospective backtest; provider injury lists, publication time unknown",
              "models": {}, "scale_curve_in_sample": {}}
    for name, g in res.groupby("model"):
        g = g.sort_values("kickoff_utc")
        blocks = _blocks(g["kickoff_utc"])
        base = g["ll_x0.0"].to_numpy()
        entry = {"n": int(len(g)), "n_with_applied": int((g["n_applied"] > 0).sum()),
                 "logloss_unadjusted": float(base.mean())}
        for sc in ("low", "central", "high"):
            d = g[f"ll_{sc}"].to_numpy() - base
            lo, hi = bootstrap(d, blocks)
            entry[sc] = {"logloss": float(g[f"ll_{sc}"].mean()), "diff": float(d.mean()),
                         "ci95": [lo, hi]}
        report["models"][name] = entry
        report["scale_curve_in_sample"][name] = {
            str(s): float((g["ll_central" if s == 1.0 else f"ll_x{s}"] - base).mean())
            for s in SCALES}
    (out_dir / "report.json").write_text(json.dumps(report, indent=1, default=str),
                                         encoding="utf-8")
    for name, e in report["models"].items():
        c = e["central"]
        print(f"{name:40s} n={e['n']} unadj {e['logloss_unadjusted']:.4f} "
              f"central diff {c['diff']:+.4f} [{c['ci95'][0]:+.4f}, {c['ci95'][1]:+.4f}]")
    print(f"written {out_dir / 'report.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
