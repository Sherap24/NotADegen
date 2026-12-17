"""Research experiment: draw calibration for the PL team models, development split only.

The forecast review (docs/research/forecast_review_2026-12.md) found that draws are
under-forecast and never the most likely outcome. This script measures that on the development
split (2001/02-2022/23) and selects a draw adjustment there. Validation, test and the 2026/27
hold-out are not read here.

The adjustment (``notadegen.models.draws``) multiplies every diagonal cell of the score matrix by
exp(theta) and renormalises, so all markets stay coherent. theta is either a constant
(``draw_mode = "fixed"``) or tracks the league's recent draw rate (``"adaptive"``):

    theta = theta0 + beta * (logit(recent draw rate) - logit(long-run draw rate))

with both rates computed from the training matches only.

Step 1 (slow, ~10 min): run the v1 base models walk-forward over dev once per anchor and save the
full score matrices plus the training-only draw rates to ``build/draw_dev.npz``.
Step 2 (seconds): grid-search the adjustment on dev 2001/02-2014/15, score it on dev
2015/16-2022/23 (both inside the development split), and print the result.

Usage: uv run python scripts/experiment_draw_calibration.py --data-dir data [--collect]
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from notadegen.evaluation.metrics import _blocks, bootstrap  # noqa: E402
from notadegen.models.draws import apply_draw_theta, draw_rates  # noqa: E402

BASES = ("poisson", "dixon_coles", "elo")
SPLIT = "2015/16"
HALF_LIVES = (180, 365, 730)
OUT = ROOT / "build" / "draw_dev.npz"


def collect(data_dir: Path) -> None:
    from notadegen.availability import RETRO_V1
    from notadegen.cli import load_tables
    from notadegen.evaluation.protocol import SPLITS, load_config
    from notadegen.evaluation.walkforward import anchor_batches
    from notadegen.matches import match_frame
    from notadegen.models import build_model

    cfgs = {c["model"]: c for c in load_config(ROOT / "config" / "models.json")["models"]}
    df = match_frame(load_tables(argparse.Namespace(data_dir=str(data_dir))), RETRO_V1)
    mats = {b: [] for b in BASES}
    meta, rates = [], []
    for i, (anchor, tgt, train, _) in enumerate(anchor_batches(
            df, SPLITS["dev"], horizon=timedelta(hours=24), policy=RETRO_V1)):
        blind = tgt.drop(columns=["fthg", "ftag", "status", "result_available_utc"])
        for b in BASES:
            m = build_model(dict(cfgs[b])).fit(train, anchor).predict_matrix(blind)
            mats[b].append(m[:, :8, :8].astype(np.float32))  # >7 goals each: negligible mass
        r = {f"draw_{h}": draw_rates(train, anchor, h) for h in HALF_LIVES}
        r["draw_all"] = draw_rates(train, anchor, None)
        rates.append(pd.DataFrame([r] * len(tgt)))
        meta.append(tgt[["fixture_id", "season", "kickoff_utc", "fthg", "ftag"]])
        if i % 200 == 0:
            print(f"anchor {i} {anchor}", file=sys.stderr)
    m = pd.concat(meta, ignore_index=True)
    r = pd.concat(rates, ignore_index=True)
    OUT.parent.mkdir(exist_ok=True)
    np.savez_compressed(OUT, **{b: np.concatenate(v) for b, v in mats.items()},
                        fthg=m["fthg"].to_numpy(int), ftag=m["ftag"].to_numpy(int),
                        season=m["season"].to_numpy(str),
                        kickoff=m["kickoff_utc"].astype("int64").to_numpy(),
                        **{c: r[c].to_numpy(float) for c in r})


def logit(p):
    return np.log(p / (1 - p))


def ll_1x2(m: np.ndarray, hg: np.ndarray, ag: np.ndarray) -> np.ndarray:
    g = np.arange(m.shape[1])
    diff = g[:, None] - g[None, :]
    p = np.stack([m[:, diff > 0].sum(1), m[:, diff == 0].sum(1), m[:, diff < 0].sum(1)], 1)
    p /= p.sum(1, keepdims=True)
    y = np.where(hg > ag, 0, np.where(hg == ag, 1, 2))
    return -np.log(p[np.arange(len(p)), y]), p


def analyse() -> dict:
    z = np.load(OUT)
    hg, ag, season = z["fthg"], z["ftag"], z["season"]
    blocks = _blocks(pd.Series(pd.to_datetime(z["kickoff"], utc=True)))
    fit = season < SPLIT
    out = {"n_fit": int(fit.sum()), "n_score": int((~fit).sum()),
           "observed_draw_rate": {"fit": float((hg == ag)[fit].mean()),
                                  "score": float((hg == ag)[~fit].mean())}}
    thetas = np.round(np.arange(-0.1, 0.41, 0.02), 2)
    betas = np.round(np.arange(0, 2.01, 0.25), 2)
    for b in BASES:
        m = z[b].astype(float)
        base_ll, p = ll_1x2(m, hg, ag)
        res = {"mean_pred_draw": {"fit": float(p[fit, 1].mean()),
                                  "score": float(p[~fit, 1].mean())},
               "base_ll": {"fit": float(base_ll[fit].mean()), "score": float(base_ll[~fit].mean())}}
        # fixed theta
        best = min(thetas, key=lambda t: ll_1x2(apply_draw_theta(m[fit], t), hg[fit], ag[fit])[0]
                   .mean())
        res["fixed"] = {"theta": float(best)}
        # adaptive theta, for each half-life
        adaptive = {}
        for h in HALF_LIVES:
            gap = logit(z[f"draw_{h}"]) - logit(z["draw_all"])
            grid = [(t, be) for t in thetas for be in betas]
            def fit_loss(tb, gap=gap, m=m):
                th = tb[0] + tb[1] * gap[fit]
                return ll_1x2(apply_draw_theta(m[fit], th), hg[fit], ag[fit])[0].mean()
            t0, be = min(grid, key=fit_loss)
            adaptive[h] = (float(t0), float(be), fit_loss((t0, be)))
        h = min(adaptive, key=lambda k: adaptive[k][2])
        t0, be, _ = adaptive[h]
        res["adaptive"] = {"half_life_days": h, "theta0": t0, "beta": be}
        for name, th in (("fixed", np.full(len(hg), res["fixed"]["theta"])),
                         ("adaptive", t0 + be * (logit(z[f"draw_{h}"]) - logit(z["draw_all"])))):
            ll, pp = ll_1x2(apply_draw_theta(m, th), hg, ag)
            d = ll[~fit] - base_ll[~fit]
            lo, hi = bootstrap(d, blocks[~fit])
            res[name].update({
                "ll_fit": float(ll[fit].mean()), "ll_score": float(ll[~fit].mean()),
                "score_minus_base": [float(d.mean()), float(lo), float(hi)],
                "mean_pred_draw_score": float(pp[~fit, 1].mean()),
                "draw_top_pick_share_score": float((pp[~fit].argmax(1) == 1).mean())})
        out[b] = res
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--collect", action="store_true")
    args = ap.parse_args(argv)
    if args.collect or not OUT.exists():
        collect(Path(args.data_dir))
    print(json.dumps(analyse(), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
