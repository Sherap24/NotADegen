"""Research experiment (not a model version): linear pool of the v2.1 Elo and Dixon-Coles
score distributions, on the PL development split only.

Uses the saved dev walk-forward base rates (``data/reports/v2_dev_rates_*.csv``, written by
``notadegen tune-v2``) and applies the frozen v2.1 totals shrinkage, so each component equals the
v2.1 forecast. The pool weight is chosen on dev seasons 2001/02-2014/15 and scored on dev seasons
2015/16-2022/23 (both inside the development split; validation and test are not touched).

Usage: uv run python scripts/experiment_ensemble.py [--data-dir data]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from notadegen.evaluation.metrics import _blocks, bootstrap
from notadegen.models.base import MAX_GOALS, normalize, poisson_matrix
from notadegen.models.goals import safe_rho
from notadegen.models.totals import shrink_rates

V21 = {"elo": ("v2_dev_rates_elo_v21.csv", 0.8, "m_180"),
       "dixon_coles": ("v2_dev_rates_dixon_coles.csv", 0.5, "m_730")}
SPLIT = "2015/16"
WEIGHTS = np.round(np.linspace(0, 1, 21), 2)


def matrices(path: Path, k: float, mcol: str) -> tuple[pd.DataFrame, np.ndarray]:
    df = pd.read_csv(path)
    lh, la = shrink_rates(df["lam_h"].to_numpy(), df["lam_a"].to_numpy(), df[mcol].to_numpy(), k)
    m = poisson_matrix(lh, la)
    if df["rho"].notna().any():
        r = safe_rho(df["rho"].to_numpy(float), lh, la)
        m = m.copy()
        m[:, 0, 0] *= 1 - lh * la * r
        m[:, 0, 1] *= 1 + lh * r
        m[:, 1, 0] *= 1 + la * r
        m[:, 1, 1] *= 1 - r
        m = normalize(m)
    return df, m


def losses(m: np.ndarray, x: np.ndarray, y: np.ndarray) -> dict[str, np.ndarray]:
    g = np.arange(MAX_GOALS + 1)
    home = np.tril(np.ones((len(g), len(g))), -1)  # i > j
    p = np.stack([(m * home).sum((1, 2)), np.trace(m, axis1=1, axis2=2),
                  (m * home.T).sum((1, 2))], 1)
    out = np.where(x > y, 0, np.where(x == y, 1, 2))
    tot = np.add.outer(g, g)
    over = (m * (tot > 2.5)).sum((1, 2))
    o = (x + y > 2.5).astype(float)
    xi, yi = np.clip(x, 0, MAX_GOALS).astype(int), np.clip(y, 0, MAX_GOALS).astype(int)
    eps = 1e-15
    return {"logloss_1x2": -np.log(np.clip(p[np.arange(len(p)), out], eps, 1)),
            "logloss_over_2_5": -(o * np.log(np.clip(over, eps, 1))
                                  + (1 - o) * np.log(np.clip(1 - over, eps, 1))),
            "logloss_exact_score": -np.log(np.clip(m[np.arange(len(m)), xi, yi], eps, 1))}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data")
    rep_dir = Path(ap.parse_args().data_dir) / "reports"
    (de, me), (dd, md) = (matrices(rep_dir / f, k, c) for f, k, c in V21.values())
    if not (de["fixture_id"] == dd["fixture_id"]).all():
        raise SystemExit("rate files are not aligned")
    x, y = de["fthg"].to_numpy(), de["ftag"].to_numpy()
    fit = (de["season"] < SPLIT).to_numpy()
    blocks = _blocks(pd.to_datetime(de["kickoff_utc"], utc=True))[~fit]
    result = {"fit_seasons": f"2001/02-{sorted(de.loc[fit, 'season'])[-1]}",
              "score_seasons": f"{SPLIT}-2022/23", "n_fit": int(fit.sum()),
              "n_score": int((~fit).sum()), "markets": {}}
    for market in ("logloss_1x2", "logloss_over_2_5", "logloss_exact_score"):
        fit_loss = {w: losses(w * me[fit] + (1 - w) * md[fit], x[fit], y[fit])[market].mean()
                    for w in WEIGHTS}
        w = float(min(fit_loss, key=fit_loss.get))
        pool = losses(w * me[~fit] + (1 - w) * md[~fit], x[~fit], y[~fit])[market]
        elo = losses(me[~fit], x[~fit], y[~fit])[market]
        dc = losses(md[~fit], x[~fit], y[~fit])[market]
        best_name, best = min((("elo", elo), ("dixon_coles", dc)), key=lambda t: t[1].mean())
        d = pool - best
        result["markets"][market] = {
            "weight_on_elo": w, "pool": float(pool.mean()), "elo_v2_1": float(elo.mean()),
            "dixon_coles_v2_1": float(dc.mean()), "best_single": best_name,
            "pool_minus_best_single": float(d.mean()),
            "ci95": bootstrap(d, blocks)}
    print(json.dumps(result, indent=1))
    (rep_dir / "experiment_ensemble_dev.json").write_text(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
