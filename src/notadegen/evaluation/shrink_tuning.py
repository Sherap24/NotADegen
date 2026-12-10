"""Development-split selection of the totals-shrinkage parameters (Baseline v2).

One chronological walk-forward per base model records each fixture's base goal rates, the
Dixon-Coles rho and the league scoring level under several league half-lives. The grid of
shrinkage factors is then scored without refitting, because the shrinkage is a deterministic map
of those quantities (``models.totals.shrink_rates``). Selection criterion: mean exact-score log
loss, i.e. the joint likelihood of the observed (home, away) goals, which covers totals and BTTS
without targeting one market. Only development seasons are used.
"""

from __future__ import annotations

from datetime import timedelta

import numpy as np
import pandas as pd

from notadegen.availability import RETRO_V1
from notadegen.evaluation.metrics import per_match_losses
from notadegen.evaluation.walkforward import anchor_batches, prediction_rows
from notadegen.models import build_model
from notadegen.models.goals import score_matrix
from notadegen.models.totals import league_log_level, shrink_rates

K_GRID = tuple(round(x, 2) for x in np.linspace(0, 1, 11))
LEAGUE_HALF_LIVES = (180.0, 365.0, 730.0)


def base_rates_walk(df: pd.DataFrame, base_cfg: dict, seasons: list[str], *,
                    horizon: timedelta = timedelta(hours=24)) -> pd.DataFrame:
    rows = []
    for anchor, tgt, train, _ in anchor_batches(df, seasons, horizon=horizon, policy=RETRO_V1):
        model = build_model(base_cfg)
        try:
            model.fit(train, anchor)
            blind = tgt.drop(columns=["fthg", "ftag", "status", "result_available_utc"])
            lh, la = model.rates(blind)
            levels = {hl: league_log_level(train, anchor, hl, 4 * 365)
                      for hl in LEAGUE_HALF_LIVES}
        except (ValueError, FloatingPointError):
            continue  # abstention: excluded from every grid point alike
        rho = getattr(model, "params", None) or {}
        part = tgt[["fixture_id", "season", "kickoff_utc", "fthg", "ftag"]].copy()
        part["lam_h"], part["lam_a"] = lh, la
        part["rho"] = rho.get("rho", np.nan) if base_cfg["model"] == "dixon_coles" else np.nan
        for hl in LEAGUE_HALF_LIVES:
            part[f"m_{int(hl)}"] = levels[hl]
        rows.append(part)
    return pd.concat(rows, ignore_index=True)


def grid_losses(rates: pd.DataFrame, label: str, safeguards: bool = True) -> pd.DataFrame:
    out = []
    rho = rates["rho"].to_numpy()
    for hl in LEAGUE_HALF_LIVES:
        for k in K_GRID:
            if k == 1.0 and hl != LEAGUE_HALF_LIVES[0]:
                continue  # k = 1 is the base model whatever the half-life
            lh, la = shrink_rates(rates["lam_h"].to_numpy(), rates["lam_a"].to_numpy(),
                                  rates[f"m_{int(hl)}"].to_numpy(), k)
            mats = []
            for r in np.unique(rho[~np.isnan(rho)]) if not np.isnan(rho).all() else [None]:
                sel = np.isnan(rho) if r is None else rho == r
                mats.append((np.flatnonzero(sel), score_matrix(lh[sel], la[sel], r,
                                                               safeguards=safeguards)[0]))
            m = np.empty((len(rates), *mats[0][1].shape[1:]))
            for idx, mm in mats:
                m[idx] = mm
            pred = prediction_rows(label, rates, m)
            pred["fthg"], pred["ftag"] = rates["fthg"].to_numpy(), rates["ftag"].to_numpy()
            loss = per_match_losses(pred).mean()
            over = (rates["fthg"] + rates["ftag"] > 2.5).to_numpy(float)
            out.append({"model": label, "totals_shrink": k, "league_half_life_days": hl,
                        "n": len(rates), **loss.to_dict(),
                        "o25_calibration_slope": logit_slope(pred["p_over_2_5"].to_numpy(),
                                                             over)})
    return pd.DataFrame(out)


def logit_slope(p: np.ndarray, y: np.ndarray) -> float:
    """Slope of a logistic recalibration y ~ a + b*logit(p) (1 = calibrated spread)."""
    from scipy.optimize import minimize
    z = np.log(np.clip(p, 1e-9, 1 - 1e-9) / np.clip(1 - p, 1e-9, 1))

    def nll(ab):
        q = 1 / (1 + np.exp(-(ab[0] + ab[1] * z)))
        q = np.clip(q, 1e-12, 1 - 1e-12)
        return -np.sum(y * np.log(q) + (1 - y) * np.log(1 - q))
    return float(minimize(nll, np.array([0.0, 1.0]), method="Nelder-Mead").x[1])


def dispersion_ratio(rates: pd.DataFrame) -> float:
    """Mean of (T - E[T])^2 / Var[T] for total goals under independent Poisson base rates.
    About 1 means Poisson dispersion fits; > 1 over-dispersion, < 1 under-dispersion."""
    lam = rates["lam_h"] + rates["lam_a"]
    t = rates["fthg"] + rates["ftag"]
    return float((((t - lam) ** 2) / lam).mean())
