"""Proper scoring rules, calibration and block-bootstrap uncertainty.

Per-match loss vectors are computed once; aggregate metrics are their means, so bootstrap
intervals and paired model differences resample the same blocks for every model. Blocks are
ISO weeks (matches in the same round are correlated through shared conditions), resampled with
replacement.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from notadegen.evaluation.walkforward import TEAM_BINS, TOTAL_BINS

EPS = 1e-15


def outcome_index(fthg: np.ndarray, ftag: np.ndarray) -> np.ndarray:
    return np.where(fthg > ftag, 0, np.where(fthg == ftag, 1, 2))


def per_match_losses(p: pd.DataFrame) -> pd.DataFrame:
    """Loss columns (lower is better) for each forecast row."""
    hg, ag = p["fthg"].to_numpy(int), p["ftag"].to_numpy(int)
    probs = p[["p_home", "p_draw", "p_away"]].to_numpy()
    y = outcome_index(hg, ag)
    onehot = np.eye(3)[y]
    cum_p, cum_o = np.cumsum(probs, axis=1)[:, :2], np.cumsum(onehot, axis=1)[:, :2]
    tot = np.minimum(hg + ag, TOTAL_BINS - 1)
    over = (hg + ag > 2.5).astype(float)
    btts = ((hg > 0) & (ag > 0)).astype(float)
    p_tot = p[[f"p_total_{k}" for k in range(TOTAL_BINS)]].to_numpy()
    p_hg = p[[f"p_hg_{k}" for k in range(TEAM_BINS)]].to_numpy()
    p_ag = p[[f"p_ag_{k}" for k in range(TEAM_BINS)]].to_numpy()
    idx = np.arange(len(p))
    po, pb = p["p_over_2_5"].to_numpy(), p["p_btts"].to_numpy()

    def bll(prob, obs):
        return -(obs * np.log(np.clip(prob, EPS, 1))
                 + (1 - obs) * np.log(np.clip(1 - prob, EPS, 1)))

    return pd.DataFrame({
        "logloss_1x2": -np.log(np.clip(probs[idx, y], EPS, 1)),
        "brier_1x2": ((probs - onehot) ** 2).sum(axis=1),
        "rps_1x2": 0.5 * ((cum_p - cum_o) ** 2).sum(axis=1),
        "logloss_total": -np.log(np.clip(p_tot[idx, tot], EPS, 1)),
        "logloss_home_goals": -np.log(np.clip(p_hg[idx, np.minimum(hg, TEAM_BINS - 1)], EPS, 1)),
        "logloss_away_goals": -np.log(np.clip(p_ag[idx, np.minimum(ag, TEAM_BINS - 1)], EPS, 1)),
        "brier_over_2_5": (po - over) ** 2,
        "logloss_over_2_5": bll(po, over),
        "brier_btts": (pb - btts) ** 2,
        "logloss_btts": bll(pb, btts),
        "logloss_exact_score": -np.log(np.clip(p["p_score_actual"].to_numpy(), EPS, 1)),
    }, index=p.index)


METRICS = ["logloss_1x2", "brier_1x2", "rps_1x2", "logloss_total", "logloss_home_goals",
           "logloss_away_goals", "brier_over_2_5", "logloss_over_2_5", "brier_btts",
           "logloss_btts", "logloss_exact_score"]


def _blocks(kickoff: pd.Series) -> np.ndarray:
    iso = kickoff.dt.isocalendar()
    return (iso["year"].astype(int) * 100 + iso["week"].astype(int)).to_numpy()


def bootstrap(values: np.ndarray, blocks: np.ndarray, *, n_boot: int = 1000,
              seed: int = 20261209) -> tuple[float, float]:
    """95% percentile interval of the mean, resampling whole blocks."""
    uniq, inv = np.unique(blocks, return_inverse=True)
    sums = np.bincount(inv, weights=values, minlength=len(uniq))
    counts = np.bincount(inv, minlength=len(uniq))
    rng = np.random.default_rng(seed)
    draws = rng.integers(0, len(uniq), size=(n_boot, len(uniq)))
    means = sums[draws].sum(axis=1) / counts[draws].sum(axis=1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    return float(lo), float(hi)


def calibration(prob: np.ndarray, obs: np.ndarray, n_bins: int = 10) -> dict:
    """Reliability table, expected calibration error and logistic recalibration slope."""
    edges = np.linspace(0, 1, n_bins + 1)
    b = np.clip(np.digitize(prob, edges) - 1, 0, n_bins - 1)
    table = []
    ece = 0.0
    for k in range(n_bins):
        m = b == k
        if m.any():
            table.append({"bin_lo": edges[k], "bin_hi": edges[k + 1], "n": int(m.sum()),
                          "mean_pred": float(prob[m].mean()), "obs_rate": float(obs[m].mean())})
            ece += m.mean() * abs(prob[m].mean() - obs[m].mean())
    # Calibration slope/intercept: logistic regression of the outcome on logit(p) (Newton).
    z = np.log(np.clip(prob, 1e-6, 1 - 1e-6) / np.clip(1 - prob, 1e-6, 1))
    if np.std(z) < 0.05:  # near-constant forecasts (e.g. naive): slope is not identifiable
        return {"ece": float(ece), "intercept": None, "slope": None, "table": table}
    beta = np.array([0.0, 1.0])
    X = np.column_stack([np.ones_like(z), z])
    for _ in range(50):
        mu = 1 / (1 + np.exp(-X @ beta))
        g = X.T @ (obs - mu)
        H = X.T @ (X * (mu * (1 - mu))[:, None]) + 1e-9 * np.eye(2)
        step = np.linalg.solve(H, g)
        beta = beta + step
        if np.abs(step).max() < 1e-10:
            break
    return {"ece": float(ece), "intercept": float(beta[0]), "slope": float(beta[1]),
            "table": table}


def _first_reason(preds: pd.DataFrame, model: str) -> str:
    col = "abstain_reason" if "abstain_reason" in preds else None
    if col is None:
        return "abstained on every fixture"
    r = preds.loc[preds["model"] == model, col].dropna()
    return f"abstained on every fixture: {r.iloc[0]}" if len(r) else "abstained on every fixture"


def summarize(preds: pd.DataFrame, *, baseline: str = "naive", n_boot: int = 1000) -> dict:
    """Metrics per model on the fixtures every model forecast (identical sets)."""
    ok = preds[~preds["abstained"]]
    if ok.duplicated(["model", "fixture_id"]).any():
        raise ValueError("more than one forecast per (model, fixture): pairing would be wrong")
    models = sorted(ok["model"].unique())
    # a model that abstained on every fixture must not vanish from the report silently
    excluded = sorted(set(preds["model"].unique()) - set(models))
    if not models:
        raise ValueError("every model abstained on every fixture")
    common = set.intersection(*(set(ok.loc[ok["model"] == m, "fixture_id"]) for m in models))
    abst = preds[preds["abstained"]].groupby("model")["fixture_id"].nunique().to_dict()
    ok = ok[ok["fixture_id"].isin(common)].sort_values(["model", "fixture_id"])
    losses = {m: per_match_losses(ok[ok["model"] == m]).reset_index(drop=True) for m in models}
    first = ok[ok["model"] == models[0]].reset_index(drop=True)
    blocks = _blocks(first["kickoff_utc"])
    hg, ag = first["fthg"].to_numpy(int), first["ftag"].to_numpy(int)
    y = outcome_index(hg, ag)
    out = {"n_fixtures": len(common), "seasons": sorted(first["season"].unique()),
           "abstentions": {m: int(abst.get(m, 0)) for m in [*models, *excluded]},
           "excluded_models": {m: _first_reason(preds, m) for m in excluded}, "models": {},
           "observed": {"home": float((y == 0).mean()), "draw": float((y == 1).mean()),
                        "away": float((y == 2).mean()),
                        "over_2_5": float((hg + ag > 2.5).mean()),
                        "btts": float(((hg > 0) & (ag > 0)).mean()),
                        "mean_goals": float((hg + ag).mean())}}
    for m in models:
        L = losses[m]
        pm = ok[ok["model"] == m].reset_index(drop=True)
        res = {}
        for k in METRICS:
            v = L[k].to_numpy()
            lo, hi = bootstrap(v, blocks, n_boot=n_boot)
            res[k] = {"mean": float(v.mean()), "ci95": [lo, hi]}
            if m != baseline and baseline in losses:
                d = v - losses[baseline][k].to_numpy()
                dlo, dhi = bootstrap(d, blocks, n_boot=n_boot)
                res[k]["diff_vs_" + baseline] = {"mean": float(d.mean()), "ci95": [dlo, dhi]}
        res["pairwise_logloss_1x2"] = {}
        for other in models:
            if baseline in (m, other) or other <= m:
                continue
            d = L["logloss_1x2"].to_numpy() - losses[other]["logloss_1x2"].to_numpy()
            dlo, dhi = bootstrap(d, blocks, n_boot=n_boot)
            res["pairwise_logloss_1x2"][f"minus_{other}"] = {"mean": float(d.mean()),
                                                             "ci95": [dlo, dhi]}
        cal = {}
        for col, obs in (("p_home", y == 0), ("p_draw", y == 1), ("p_away", y == 2),
                         ("p_over_2_5", hg + ag > 2.5), ("p_btts", (hg > 0) & (ag > 0))):
            cal[col] = calibration(pm[col].to_numpy(), obs.astype(float))
        res["calibration"] = cal
        res["by_season_logloss_1x2"] = (
            pd.Series(L["logloss_1x2"].to_numpy(), index=pm["season"]).groupby(level=0).mean()
            .round(4).to_dict())
        res["mean_pred"] = {"exp_goals": float((pm["exp_home"] + pm["exp_away"]).mean()),
                            "p_draw": float(pm["p_draw"].mean())}
        out["models"][m] = res
    return out
