"""Post-mortem of past forecasts: where the frozen models were right or wrong, and why.

Paper-only research. Nothing here places, sizes or ranks bets. Market odds, when supplied, are a
benchmark for probability quality, never a signal to act on.

Three evidence sources, always reported separately and never pooled:

1. ``retro``: the frozen Premier League model sets (Baseline v1 and v2.1) re-run walk-forward on
   seasons they were not tuned on (validation 2023/24-2024/25, test 2025/26, hold-out 2026/27).
   This re-runs ``walk_forward`` directly and does **not** call ``notadegen evaluate``, so it never
   appends to ``config/test_runs.jsonl``. The 2025/26 test season was already opened once for
   Baseline v1; the numbers here are a diagnostic reproduction of that run, and nothing in this
   script selects or tunes a model on them.
2. ``ledger``: genuinely prospective forecasts from ``data/ledger/forecasts.jsonl`` (frozen before
   kickoff, scored on recorded outcomes). Optional; the ledger lives on the owner's machine.
3. ``market``: optional closing 1X2 odds from the owner's hand-downloaded football-data.co.uk
   files (``data/research_stats/match_stats.csv`` from ``import-match-stats``). Probabilities are
   de-vigged proportionally. Joined by ``fixture_id``.

Usage::

    uv run python scripts/review_past_forecasts.py --data-dir data --out build/review
    uv run python scripts/review_past_forecasts.py --data-dir data --out build/review \
        --ledger data/ledger/forecasts.jsonl --match-stats data/research_stats/match_stats.csv

Outputs ``review.json`` and ``predictions_<source>.csv`` in ``--out`` (git-ignored ``build/``
by default; derived data stays local because the source terms restrict redistribution).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import UTC, date, datetime
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from notadegen.evaluation.metrics import (  # noqa: E402
    METRICS,
    _blocks,
    bootstrap,
    calibration,
    outcome_index,
    per_match_losses,
)

RETRO_SPLITS = ["validation", "test", "holdout_2026"]
RETRO_VERSIONS = ["baseline_v1", "baseline_v2_1"]
FAV_BANDS = [(0.0, 0.45), (0.45, 0.55), (0.55, 0.65), (0.65, 0.75), (0.75, 1.01)]
N_BOOT = 1000
MIN_WEEKS_FOR_CI = 8  # fewer ISO-week blocks than this gives meaningless bootstrap intervals


# --------------------------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------------------------

def retro_predictions(data_dir: Path, versions=RETRO_VERSIONS, splits=RETRO_SPLITS) -> pd.DataFrame:
    from notadegen.availability import RETRO_V1
    from notadegen.cli import load_tables
    from notadegen.evaluation.protocol import SPLITS, guard_test, load_config
    from notadegen.evaluation.walkforward import walk_forward
    from notadegen.matches import match_frame
    from notadegen.prospective import ALL_MODEL_SETS

    df = match_frame(load_tables(argparse.Namespace(data_dir=str(data_dir))), RETRO_V1)
    out = []
    for v in versions:
        cfg = load_config(ALL_MODEL_SETS[v])
        guard_test(cfg)  # refuses an edited frozen config
        for s in splits:
            p = walk_forward(df, cfg["models"], SPLITS[s])
            p = p[~p["abstained"].astype(bool) & p["fthg"].notna()].copy()
            p["source"], p["split"], p["model_version"] = "retro", s, v
            p["config_hash"] = cfg["config_hash"]
            out.append(p)
            print(f"retro {v} {s}: {p['fixture_id'].nunique()} fixtures", file=sys.stderr)
    preds = pd.concat(out, ignore_index=True)
    teams = df[["fixture_id", "season", "home", "away", "home_team_id", "away_team_id"]]
    keep = [c for c in teams.columns if c == "fixture_id" or c not in preds.columns]
    return preds.merge(teams[keep], on="fixture_id", how="left")


def cl_predictions(data_dir: Path, version: str = "cl_v1") -> pd.DataFrame:
    """Champions League frozen set, 90-minute result, validation and test seasons."""
    from notadegen.cl.build import load_frame
    from notadegen.cl.evaluate import CL_SPLITS, cl_walk_forward, load_cl_config
    from notadegen.cl.live import CL_MODEL_SETS

    cfg = load_cl_config(CL_MODEL_SETS[version])
    df = load_frame(data_dir / "cl" / "cl_matches.csv")
    out = []
    for s in ("validation", "test"):
        p = cl_walk_forward(df, cfg["models"], CL_SPLITS[s])
        p = p[~p["abstained"].astype(bool) & p["fthg"].notna()].copy()
        p["source"], p["split"], p["model_version"] = "retro_cl", s, version
        out.append(p)
        print(f"retro CL {version} {s}: {p['fixture_id'].nunique()} fixtures", file=sys.stderr)
    preds = pd.concat(out, ignore_index=True)
    meta = [c for c in ("fixture_id", "season", "home", "away") if c in df]
    keep = [c for c in meta if c == "fixture_id" or c not in preds.columns]
    return preds.merge(df[keep], on="fixture_id", how="left")


def ledger_predictions(path: Path) -> pd.DataFrame:
    from notadegen.ledger import Ledger
    led = Ledger(path)
    s = led.scored()
    if s.empty:
        return s
    s = s.copy()
    s["source"] = "ledger"
    s["split"] = s["competition"].fillna("PL") + " " + s["horizon"] if "competition" in s \
        else "PL " + s["horizon"]
    return s


def in_window(preds: pd.DataFrame, first: str | None, last: str | None) -> pd.DataFrame:
    """Rows whose kickoff date (UTC) is within [first, last]; either bound may be None."""
    day = pd.to_datetime(preds["kickoff_utc"], utc=True).dt.strftime("%Y-%m-%d")
    keep = pd.Series(True, index=preds.index)
    if first:
        keep &= day >= first
    if last:
        keep &= day <= last
    return preds[keep]


# football-data.co.uk warns that its Pinnacle odds are unreliable from this date.
PINNACLE_UNRELIABLE_FROM = "2025-07-23"


def market_probs(match_stats: Path) -> pd.DataFrame:
    """De-vigged closing 1X2 probabilities: Pinnacle closing while the source vouches for it, else
    market-average closing."""
    ms = pd.read_csv(match_stats)
    rows = []
    for book in ("pinnacle", "avg"):
        cols = [f"odds_1x2_close_{book}_{s}" for s in ("home", "draw", "away")]
        if not all(c in ms for c in cols):
            continue
        usable = ms if book == "avg" else ms[ms["match_date"] < PINNACLE_UNRELIABLE_FROM]
        o = usable[["fixture_id", *cols]].dropna()
        o = o[(o[cols] > 1.0).all(axis=1)]
        inv = 1.0 / o[cols].to_numpy(float)
        over = inv.sum(axis=1)
        p = inv / over[:, None]
        rows.append(pd.DataFrame({"fixture_id": o["fixture_id"].to_numpy(),
                                  "mkt_home": p[:, 0], "mkt_draw": p[:, 1], "mkt_away": p[:, 2],
                                  "mkt_overround": over, "mkt_book": book,
                                  "odds_home": o[cols[0]].to_numpy(),
                                  "odds_draw": o[cols[1]].to_numpy(),
                                  "odds_away": o[cols[2]].to_numpy()}))
    if not rows:
        return pd.DataFrame()
    m = pd.concat(rows, ignore_index=True)
    return m.drop_duplicates("fixture_id", keep="first")  # Pinnacle first


# --------------------------------------------------------------------------------------------
# Diagnostics
# --------------------------------------------------------------------------------------------

def _ci(values: np.ndarray, blocks: np.ndarray) -> list | None:
    if len(np.unique(blocks)) < MIN_WEEKS_FOR_CI:
        return None
    lo, hi = bootstrap(values, blocks, n_boot=N_BOOT)
    return [_r(lo), _r(hi)]


def _r(x, k=4):
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return None
    return round(float(x), k)


def diagnose(g: pd.DataFrame, naive: pd.DataFrame | None) -> dict:
    """All diagnostics for one (source, split, model@version) group of scored forecasts."""
    g = g.sort_values("fixture_id").reset_index(drop=True)
    loss = per_match_losses(g)
    probs = g[["p_home", "p_draw", "p_away"]].to_numpy()
    y = outcome_index(g["fthg"].to_numpy(int), g["ftag"].to_numpy(int))
    onehot = np.eye(3)[y]
    pick = probs.argmax(axis=1)
    blocks = _blocks(pd.to_datetime(g["kickoff_utc"], utc=True))
    out = {"n": len(g), "first_kickoff": str(pd.to_datetime(g["kickoff_utc"]).min())[:10],
           "last_kickoff": str(pd.to_datetime(g["kickoff_utc"]).max())[:10]}
    out["n_weeks"] = int(len(np.unique(blocks)))
    for m in METRICS:
        v = loss[m].to_numpy()
        out[m] = {"mean": _r(v.mean()), "ci95": _ci(v, blocks)}
    if naive is not None:
        nv = naive.set_index("fixture_id").loc[g["fixture_id"]].reset_index()
        nl = per_match_losses(nv)
        for m in ("logloss_1x2", "brier_1x2", "logloss_over_2_5", "logloss_btts"):
            d = loss[m].to_numpy() - nl[m].to_numpy()
            out[f"{m}_vs_naive"] = {"mean": _r(d.mean()), "ci95": _ci(d, blocks)}
    hit = (pick == y).astype(float)
    out["hit_rate"] = {"mean": _r(hit.mean()), "ci95": _ci(hit, blocks)}
    out["outcome_share"] = {"observed": [_r(x) for x in onehot.mean(axis=0)],
                            "mean_predicted": [_r(x) for x in probs.mean(axis=0)],
                            "argmax_share": [_r((pick == k).mean()) for k in range(3)]}
    # Pooled one-vs-rest reliability over H, D, A (each fixture contributes three points).
    cal = calibration(probs.ravel(), onehot.ravel(), n_bins=10)
    out["calibration_1x2_pooled"] = {"ece": _r(cal["ece"]), "slope": _r(cal["slope"]),
                                     "intercept": _r(cal["intercept"]),
                                     "table": [{k: _r(v) for k, v in t.items()}
                                               for t in cal["table"]]}
    for k, name in enumerate(("home", "draw", "away")):
        c = calibration(probs[:, k], onehot[:, k], n_bins=10)
        out[f"calibration_{name}"] = {"ece": _r(c["ece"]), "slope": _r(c["slope"])}
    over = ((g["fthg"] + g["ftag"]) > 2.5).astype(float).to_numpy()
    c = calibration(g["p_over_2_5"].to_numpy(), over, n_bins=10)
    out["over_2_5"] = {"observed": _r(over.mean()), "mean_predicted": _r(g["p_over_2_5"].mean()),
                       "ece": _r(c["ece"]), "slope": _r(c["slope"])}
    btts = ((g["fthg"] > 0) & (g["ftag"] > 0)).astype(float).to_numpy()
    out["btts"] = {"observed": _r(btts.mean()), "mean_predicted": _r(g["p_btts"].mean())}
    out["goals"] = {"home_obs": _r(g["fthg"].mean()), "home_pred": _r(g["exp_home"].mean()),
                    "away_obs": _r(g["ftag"].mean()), "away_pred": _r(g["exp_away"].mean())}
    # Favourite strength bands: how often the most likely outcome happened.
    top = probs.max(axis=1)
    bands = []
    for lo_, hi_ in FAV_BANDS:
        m = (top >= lo_) & (top < hi_)
        if m.sum():
            bands.append({"band": f"{lo_:.2f}-{min(hi_, 1):.2f}", "n": int(m.sum()),
                          "mean_top_prob": _r(top[m].mean()), "top_hit_rate": _r(hit[m].mean()),
                          "logloss_1x2": _r(loss["logloss_1x2"].to_numpy()[m].mean())})
    out["favourite_bands"] = bands
    # Season phase: first 6 weeks of each season vs the rest (team strength is staler early).
    ko = pd.to_datetime(g["kickoff_utc"], utc=True)
    start = ko.groupby(g["season"]).transform("min") if "season" in g else ko.min()
    early = ((ko - start).dt.days < 42).to_numpy()
    out["season_phase"] = {
        "early_n": int(early.sum()), "late_n": int((~early).sum()),
        "early_logloss_1x2": _r(loss["logloss_1x2"].to_numpy()[early].mean()) if early.any()
        else None,
        "late_logloss_1x2": _r(loss["logloss_1x2"].to_numpy()[~early].mean()) if (~early).any()
        else None}
    # Biggest misses: lowest probability on what happened.
    p_act = probs[np.arange(len(g)), y]
    worst = np.argsort(p_act)[:8]
    out["biggest_misses"] = [
        {"date": str(ko.iloc[i])[:10], "home": g.get("home", g["fixture_id"]).iloc[i],
         "away": g.get("away", pd.Series([""] * len(g))).iloc[i],
         "score": f"{int(g['fthg'].iloc[i])}-{int(g['ftag'].iloc[i])}",
         "p_home": _r(probs[i, 0], 3), "p_draw": _r(probs[i, 1], 3), "p_away": _r(probs[i, 2], 3)}
        for i in worst]
    return out


def team_breakdown(g: pd.DataFrame) -> list[dict]:
    """Mean 1X2 log loss and goal bias for each team (home and away appearances pooled)."""
    loss = per_match_losses(g)["logloss_1x2"].to_numpy()
    rows = []
    for side, gf, ga, xf, xa in (("home", "fthg", "ftag", "exp_home", "exp_away"),
                                 ("away", "ftag", "fthg", "exp_away", "exp_home")):
        rows.append(pd.DataFrame({"team": g[side].to_numpy(), "loss": loss,
                                  "gf_minus_xgf": (g[gf] - g[xf]).to_numpy(),
                                  "ga_minus_xga": (g[ga] - g[xa]).to_numpy()}))
    t = pd.concat(rows).groupby("team").agg(n=("loss", "size"), logloss=("loss", "mean"),
                                            gf_minus_pred=("gf_minus_xgf", "mean"),
                                            ga_minus_pred=("ga_minus_xga", "mean"))
    t = t.sort_values("logloss", ascending=False).reset_index()
    return [{k: (_r(v, 3) if isinstance(v, float) else v) for k, v in r.items()}
            for r in t.to_dict("records")]


def promoted_effect(g: pd.DataFrame, history: pd.DataFrame) -> dict | None:
    """Loss on fixtures involving a club that was not in the previous top-flight season."""
    if "season" not in g or history is None:
        return None
    seasons = sorted(history["season"].unique())
    prev = {s: set(history.loc[history["season"] == p, "home"]) |
            set(history.loc[history["season"] == p, "away"])
            for p, s in zip(seasons, seasons[1:], strict=False)}
    loss = per_match_losses(g)["logloss_1x2"].to_numpy()
    new = np.array([(h not in prev.get(s, {h})) or (a not in prev.get(s, {a}))
                    for h, a, s in zip(g["home"], g["away"], g["season"], strict=True)])
    if not new.any():
        return None
    return {"n_with_promoted": int(new.sum()), "logloss_with_promoted": _r(loss[new].mean()),
            "n_other": int((~new).sum()), "logloss_other": _r(loss[~new].mean())}


def market_comparison(g: pd.DataFrame, mkt: pd.DataFrame, edge_threshold: float = 0.05) -> dict:
    """Model vs de-vigged closing prices on the same fixtures, plus a paper-only disagreement
    audit. A flat one-unit paper return at the quoted closing odds is shown only to answer
    'was there an exploitable edge in hindsight'; it is not a recommendation or a strategy."""
    j = g.merge(mkt, on="fixture_id", how="inner").sort_values("fixture_id")
    if j.empty:
        return {"n": 0}
    y = outcome_index(j["fthg"].to_numpy(int), j["ftag"].to_numpy(int))
    pm = j[["p_home", "p_draw", "p_away"]].to_numpy()
    pk = j[["mkt_home", "mkt_draw", "mkt_away"]].to_numpy()
    odds = j[["odds_home", "odds_draw", "odds_away"]].to_numpy()
    idx = np.arange(len(j))
    ll_m, ll_k = -np.log(np.clip(pm[idx, y], 1e-15, 1)), -np.log(np.clip(pk[idx, y], 1e-15, 1))
    br_m = ((pm - np.eye(3)[y]) ** 2).sum(axis=1)
    br_k = ((pk - np.eye(3)[y]) ** 2).sum(axis=1)
    blocks = _blocks(pd.to_datetime(j["kickoff_utc"], utc=True))
    d = ll_m - ll_k
    db = br_m - br_k
    out = {"n": len(j), "books": j["mkt_book"].value_counts().to_dict(),
           "mean_overround": _r(j["mkt_overround"].mean()),
           "logloss_model": _r(ll_m.mean()), "logloss_market": _r(ll_k.mean()),
           "logloss_model_minus_market": {"mean": _r(d.mean()), "ci95": _ci(d, blocks)},
           "brier_model": _r(br_m.mean()), "brier_market": _r(br_k.mean()),
           "brier_model_minus_market": {"mean": _r(db.mean()), "ci95": _ci(db, blocks)},
           "mean_abs_prob_gap": _r(np.abs(pm - pk).mean())}
    # Disagreements: outcomes where the model is at least `edge_threshold` above the market.
    sel = (pm - pk) >= edge_threshold
    r, c = np.nonzero(sel)
    if len(r):
        won = (y[r] == c).astype(float)
        ret = won * odds[r, c] - 1.0
        out["disagreements"] = {
            "threshold": edge_threshold, "n": int(len(r)),
            "mean_model_prob": _r(pm[r, c].mean()), "mean_market_prob": _r(pk[r, c].mean()),
            "observed_rate": _r(won.mean()),
            "by_outcome": {n: int((c == k).sum()) for k, n in enumerate(("home", "draw", "away"))},
            "paper_flat_return_per_unit": {"mean": _r(ret.mean()),
                                           "ci95": _ci(ret, blocks[r])}}
    return out


# --------------------------------------------------------------------------------------------

def review(preds: pd.DataFrame, history: pd.DataFrame | None, mkt: pd.DataFrame | None) -> dict:
    preds = preds.copy()
    preds["key"] = preds["model"] + "@" + preds["model_version"]
    res: dict = {}
    for (src, split), gs in preds.groupby(["source", "split"], sort=False):
        naive = {v: x for v, x in gs[gs["model"] == "naive"].groupby("model_version")}
        block = {}
        for key, g in gs.groupby("key", sort=False):
            ver = g["model_version"].iloc[0]
            nv = naive.get(ver)
            d = diagnose(g, None if key.startswith("naive@") or nv is None else nv)
            if "home" in g:
                d["teams_worst"] = team_breakdown(g)[:6]
            pe = promoted_effect(g, history)
            if pe:
                d["promoted"] = pe
            if mkt is not None and not mkt.empty:
                d["market"] = market_comparison(g, mkt)
            block[key] = d
        res[f"{src}:{split}"] = block
    return res


def _iso_date(text: str) -> str:
    return date.fromisoformat(text).isoformat()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--out", default="build/review")
    ap.add_argument("--ledger", help="data/ledger/forecasts.jsonl (optional)")
    ap.add_argument("--ledger-from", type=_iso_date, help="first ledger kickoff date, YYYY-MM-DD")
    ap.add_argument("--ledger-to", type=_iso_date, help="last ledger kickoff date, YYYY-MM-DD")
    ap.add_argument("--match-stats", help="data/research_stats/match_stats.csv (optional)")
    ap.add_argument("--skip-retro", action="store_true")
    ap.add_argument("--cl", action="store_true", help="also re-run CL v1 (needs cl-ingest)")
    args = ap.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    frames, history = [], None
    meta = {"generated_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
            "label": "paper-only post-mortem; retrospective and prospective kept separate"}
    if not args.skip_retro:
        from notadegen.availability import RETRO_V1
        from notadegen.cli import load_tables
        from notadegen.matches import match_frame
        history = match_frame(load_tables(argparse.Namespace(data_dir=args.data_dir)), RETRO_V1)
        history = history[history["fthg"].notna()]
        rep = json.loads((Path(args.data_dir) / "reports" / "ingest_report.json").read_text())
        meta["data_content_hash"] = rep["run"]["content_hash"]
        r = retro_predictions(Path(args.data_dir))
        r.to_csv(out / "predictions_retro.csv", index=False)
        frames.append(r)
    if args.cl:
        c = cl_predictions(Path(args.data_dir))
        c.to_csv(out / "predictions_retro_cl.csv", index=False)
        frames.append(c)
    if args.ledger:
        p = Path(args.ledger)
        meta["ledger_sha256"] = hashlib.sha256(p.read_bytes()).hexdigest()
        led = ledger_predictions(p)
        if not led.empty and (args.ledger_from or args.ledger_to):
            led = in_window(led, args.ledger_from, args.ledger_to)
            meta["ledger_window"] = [args.ledger_from, args.ledger_to]
        meta["ledger_scored_rows"] = len(led)
        if not led.empty:
            led.to_csv(out / "predictions_ledger.csv", index=False)
            frames.append(led)
    mkt = None
    if args.match_stats:
        p = Path(args.match_stats)
        meta["match_stats_sha256"] = hashlib.sha256(p.read_bytes()).hexdigest()
        mkt = market_probs(p)
        meta["market_rows"] = len(mkt)
    result = {"meta": meta,
              "groups": review(pd.concat(frames, ignore_index=True), history, mkt) if frames
              else {}}
    (out / "review.json").write_text(json.dumps(result, indent=1, default=str), encoding="utf-8")
    print(f"wrote {out / 'review.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
