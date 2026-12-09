"""Independent Poisson and Dixon-Coles goal models (Maher 1982; Dixon & Coles 1997).

log E[home goals] = mu + hfa + attack[home] - defence[away]
log E[away goals] = mu + attack[away] - defence[home]

Dixon-Coles multiplies the four low-score cells by tau(x, y; rho). Fitting is weighted maximum
likelihood with exponential time decay and an L2 (ridge) penalty, which also identifies the
attack/defence parameters. Analytic gradients; L-BFGS-B.

Promoted teams: a team with little recent top-flight data is shrunk toward the average of the
three weakest established teams rather than toward the league average (which would overrate
newly promoted sides). A team never seen in the window gets that prior outright.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd
from scipy.optimize import minimize

from notadegen.models.base import (
    MAX_GOALS,
    ScoreModel,
    match_dates,
    normalize,
    poisson_matrix,
    time_weights,
)

RHO_BOUNDS = (-0.25, 0.25)
RECENT_DAYS = 400
FULL_SEASON = 19  # matches in the last RECENT_DAYS after which no prior shrinkage applies


@dataclass(frozen=True)
class GoalModelConfig:
    dixon_coles: bool = False
    half_life_days: float = 365.0
    ridge: float = 2.0
    window_days: int = 4 * 365
    promoted_prior: bool = True


class GoalModel(ScoreModel):
    def __init__(self, cfg: GoalModelConfig | None = None, **kw):
        self.cfg = cfg or GoalModelConfig(**kw)
        self.name = "dixon_coles" if self.cfg.dixon_coles else "poisson"
        self.params: dict | None = None

    def config(self) -> dict:
        return {"model": self.name, **asdict(self.cfg)}

    # -- fitting ---------------------------------------------------------------------------
    def fit(self, train: pd.DataFrame, as_of: pd.Timestamp) -> GoalModel:
        dates = match_dates(train)
        keep = dates >= as_of - pd.Timedelta(days=self.cfg.window_days)
        tr, dates = train[keep], dates[keep]
        if len(tr) < 50:
            raise ValueError(f"too little training data ({len(tr)} matches)")
        teams = sorted(set(tr["home_team_id"]) | set(tr["away_team_id"]))
        idx = {t: i for i, t in enumerate(teams)}
        hi = tr["home_team_id"].map(idx).to_numpy()
        ai = tr["away_team_id"].map(idx).to_numpy()
        x = tr["fthg"].to_numpy(dtype=float)
        y = tr["ftag"].to_numpy(dtype=float)
        w = time_weights(dates, as_of, self.cfg.half_life_days)
        n = len(teams)

        recent = dates >= as_of - pd.Timedelta(days=RECENT_DAYS)
        n_recent = (np.bincount(hi[recent.to_numpy()], minlength=n)
                    + np.bincount(ai[recent.to_numpy()], minlength=n))

        theta0 = np.zeros(2 + 2 * n + (1 if self.cfg.dixon_coles else 0))
        theta0[0] = np.log(max((x.mean() + y.mean()) / 2, 0.1))
        theta0[1] = 0.2
        zeros = np.zeros(n)
        theta = self._optimize(theta0, x, y, hi, ai, w, n, zeros, zeros)
        prior = np.zeros(2)
        if self.cfg.promoted_prior:
            a, d = theta[2:2 + n], theta[2 + n:2 + 2 * n]
            established = np.flatnonzero(n_recent >= FULL_SEASON)
            if len(established) >= 6:
                weakest = established[np.argsort((a + d)[established])[:3]]
                prior = np.array([a[weakest].mean(), d[weakest].mean()])
                shrink = np.clip(1 - n_recent / FULL_SEASON, 0, 1)
                theta = self._optimize(theta, x, y, hi, ai, w, n, shrink * prior[0],
                                       shrink * prior[1])
        self.params = {
            "mu": theta[0], "hfa": theta[1],
            "attack": dict(zip(teams, theta[2:2 + n], strict=True)),
            "defence": dict(zip(teams, theta[2 + n:2 + 2 * n], strict=True)),
            "rho": theta[-1] if self.cfg.dixon_coles else 0.0,
            "prior": prior, "n_train": len(tr), "as_of": as_of,
        }
        return self

    def _optimize(self, theta0, x, y, hi, ai, w, n, ca, cd):
        f = self.objective(x, y, hi, ai, w, n, ca, cd)
        bounds = [(None, None)] * (2 + 2 * n) + ([RHO_BOUNDS] if self.cfg.dixon_coles else [])
        res = minimize(f, theta0, jac=True, method="L-BFGS-B", bounds=bounds,
                       options={"maxiter": 2000, "gtol": 1e-7})
        if not np.all(np.isfinite(res.x)):
            raise FloatingPointError("goal model fit diverged")
        return res.x

    def objective(self, x, y, hi, ai, w, n, ca, cd):
        """Penalised weighted negative log-likelihood and its gradient."""
        dc = self.cfg.dixon_coles
        ridge = self.cfg.ridge
        m00, m01 = (x == 0) & (y == 0), (x == 0) & (y == 1)
        m10, m11 = (x == 1) & (y == 0), (x == 1) & (y == 1)

        def f(th):
            mu, hfa = th[0], th[1]
            a, d = th[2:2 + n], th[2 + n:2 + 2 * n]
            eh = mu + hfa + a[hi] - d[ai]
            ea = mu + a[ai] - d[hi]
            lh, la = np.exp(eh), np.exp(ea)
            ll = x * eh - lh + y * ea - la
            gh, ga = x - lh, y - la
            grad = np.zeros_like(th)
            if dc:
                rho = th[-1]
                tau = np.ones_like(x)
                tau[m00] = 1 - lh[m00] * la[m00] * rho
                tau[m01] = 1 + lh[m01] * rho
                tau[m10] = 1 + la[m10] * rho
                tau[m11] = 1 - rho
                tau = np.maximum(tau, 1e-10)
                ll = ll + np.log(tau)
                dh = np.zeros_like(x)
                da = np.zeros_like(x)
                dr = np.zeros_like(x)
                dh[m00] = -lh[m00] * la[m00] * rho / tau[m00]
                da[m00] = dh[m00]
                dh[m01] = lh[m01] * rho / tau[m01]
                da[m10] = la[m10] * rho / tau[m10]
                dr[m00] = -lh[m00] * la[m00] / tau[m00]
                dr[m01] = lh[m01] / tau[m01]
                dr[m10] = la[m10] / tau[m10]
                dr[m11] = -1 / tau[m11]
                gh, ga = gh + dh, ga + da
                grad[-1] = -np.sum(w * dr)
            wgh, wga = w * gh, w * ga
            pen = 0.5 * ridge * (np.sum((a - ca) ** 2) + np.sum((d - cd) ** 2))
            grad[0] = -np.sum(wgh + wga)
            grad[1] = -np.sum(wgh)
            grad[2:2 + n] = (-(np.bincount(hi, wgh, n) + np.bincount(ai, wga, n))
                             + ridge * (a - ca))
            grad[2 + n:2 + 2 * n] = (np.bincount(ai, wgh, n) + np.bincount(hi, wga, n)
                                     + ridge * (d - cd))
            return -np.sum(w * ll) + pen, grad

        return f

    # -- prediction ------------------------------------------------------------------------
    def rates(self, fixtures: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
        p = self.params
        if p is None:
            raise RuntimeError("model not fitted")
        pa, pd_ = p["prior"]
        a_h = fixtures["home_team_id"].map(lambda t: p["attack"].get(t, pa)).to_numpy(float)
        a_a = fixtures["away_team_id"].map(lambda t: p["attack"].get(t, pa)).to_numpy(float)
        d_h = fixtures["home_team_id"].map(lambda t: p["defence"].get(t, pd_)).to_numpy(float)
        d_a = fixtures["away_team_id"].map(lambda t: p["defence"].get(t, pd_)).to_numpy(float)
        lam_h = np.exp(p["mu"] + p["hfa"] + a_h - d_a)
        lam_a = np.exp(p["mu"] + a_a - d_h)
        return lam_h, lam_a

    def predict_matrix(self, fixtures: pd.DataFrame) -> np.ndarray:
        lam_h, lam_a = self.rates(fixtures)
        m = poisson_matrix(lam_h, lam_a)
        if self.cfg.dixon_coles:
            rho = self.params["rho"]
            m = m.copy()
            m[:, 0, 0] *= 1 - lam_h * lam_a * rho
            m[:, 0, 1] *= 1 + lam_h * rho
            m[:, 1, 0] *= 1 + lam_a * rho
            m[:, 1, 1] *= 1 - rho
            m = normalize(m)
        assert m.shape[1] == MAX_GOALS + 1
        return m
