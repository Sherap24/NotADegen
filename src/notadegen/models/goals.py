"""Independent Poisson and Dixon-Coles goal models (Maher 1982; Dixon & Coles 1997).

log E[home goals] = mu + hfa + attack[home] - defence[away]
log E[away goals] = mu + attack[away] - defence[home]

Dixon-Coles multiplies the four low-score cells by tau(x, y; rho). Fitting is weighted maximum
likelihood with exponential time decay and an L2 (ridge) penalty, which also identifies the
attack/defence parameters. Analytic gradients; L-BFGS-B.

Promoted teams: a team with little recent top-flight data is shrunk toward the average of the
three weakest established teams rather than toward the league average (which would overrate
newly promoted sides). A team never seen in the window gets that prior outright.

Baseline v2 safeguards (``safeguards=True``; v1 leaves them off so its forecasts are unchanged):
* the optimiser must reach a stationary point (``res.success`` or a small projected gradient),
  otherwise ``ConvergenceError`` and the caller abstains;
* Dixon-Coles rho is clipped per fixture to the range where every tau factor stays positive
  (tau(0,1) = 1 + lambda*rho needs rho > -1/lambda), and the clip is recorded instead of
  being hidden by the matrix renormalisation;
* rates whose truncated tail exceeds ``MAX_TAIL_MASS`` and any invalid matrix raise
  ``InvalidDistributionError``.
Convergence diagnostics are recorded in ``fit_info`` for every fit, v1 included.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd
from scipy.optimize import minimize

from notadegen.models.base import (
    MAX_GOALS,
    ConvergenceError,
    InvalidDistributionError,
    ScoreModel,
    check_rates,
    match_dates,
    normalize,
    poisson_matrix,
    time_weights,
    validate_matrix,
)

RHO_BOUNDS = (-0.25, 0.25)
GRAD_TOL = 1e-4  # converged if max |projected gradient| < GRAD_TOL * total weight
RECENT_DAYS = 400
FULL_SEASON = 19  # matches in the last RECENT_DAYS after which no prior shrinkage applies


@dataclass(frozen=True)
class GoalModelConfig:
    dixon_coles: bool = False
    half_life_days: float = 365.0
    ridge: float = 2.0
    window_days: int = 4 * 365
    promoted_prior: bool = True
    safeguards: bool = False  # Baseline v2: convergence, safe rho and distribution checks


class GoalModel(ScoreModel):
    def __init__(self, cfg: GoalModelConfig | None = None, **kw):
        self.cfg = cfg or GoalModelConfig(**kw)
        self.name = "dixon_coles" if self.cfg.dixon_coles else "poisson"
        self.params: dict | None = None
        self.fit_info: dict = {}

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
        val, grad = f(res.x)
        # Projected gradient: a component pinned at a bound may stay non-zero.
        lo = np.array([b[0] if b[0] is not None else -np.inf for b in bounds])
        hi = np.array([b[1] if b[1] is not None else np.inf for b in bounds])
        free = ~(((res.x <= lo + 1e-9) & (grad > 0)) | ((res.x >= hi - 1e-9) & (grad < 0)))
        grad_max = float(np.max(np.abs(grad[free]))) if free.any() else 0.0
        tol = GRAD_TOL * max(float(w.sum()), 1.0)
        info = {"success": bool(res.success), "message": str(res.message), "nit": int(res.nit),
                "grad_max": grad_max, "grad_tol": tol, "converged": bool(res.success)
                or grad_max < tol, "objective": float(val),
                "rho_at_bound": bool(self.cfg.dixon_coles and not free[-1])}
        self.fit_info = info
        if self.cfg.safeguards and not info["converged"]:
            raise ConvergenceError(f"goal model did not converge: {info['message']} "
                                   f"(max gradient {grad_max:.2e})")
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
        return self.matrix_from_rates(*self.rates(fixtures))

    def matrix_from_rates(self, lam_h: np.ndarray, lam_a: np.ndarray) -> np.ndarray:
        rho = self.params["rho"] if self.cfg.dixon_coles else None
        m, self.rho_clipped = score_matrix(lam_h, lam_a, rho, safeguards=self.cfg.safeguards)
        return m


def score_matrix(lam_h: np.ndarray, lam_a: np.ndarray, rho: float | None, *,
                 safeguards: bool) -> tuple[np.ndarray, np.ndarray]:
    """Poisson or Dixon-Coles score matrix and a per-fixture "rho was clipped" flag.

    ``safeguards=False`` is the frozen Baseline v1 construction (unchanged); ``True`` is v2.
    """
    lam_h, lam_a = np.asarray(lam_h, float), np.asarray(lam_a, float)
    clipped = np.zeros(len(lam_h), bool)
    if safeguards:
        check_rates(lam_h, lam_a)
    m = poisson_matrix(lam_h, lam_a)
    if rho is not None:
        r = np.full(len(lam_h), float(rho))
        if safeguards:
            safe = safe_rho(r, lam_h, lam_a)
            clipped = safe != r
            r = safe
        m = m.copy()
        m[:, 0, 0] *= 1 - lam_h * lam_a * r
        m[:, 0, 1] *= 1 + lam_h * r
        m[:, 1, 0] *= 1 + lam_a * r
        m[:, 1, 1] *= 1 - r
        if safeguards and np.any(m < 0):
            raise InvalidDistributionError("negative Dixon-Coles cell after rho clipping")
        m = normalize(m)
    assert m.shape[1] == MAX_GOALS + 1
    return (validate_matrix(m) if safeguards else m), clipped


def safe_rho(rho: np.ndarray, lam_h: np.ndarray, lam_a: np.ndarray,
             margin: float = 1e-6) -> np.ndarray:
    """Clip rho so all four tau factors stay strictly positive for these rates.

    tau(0,0) = 1 - lh*la*rho > 0  ->  rho < 1/(lh*la)
    tau(0,1) = 1 + lh*rho > 0     ->  rho > -1/lh
    tau(1,0) = 1 + la*rho > 0     ->  rho > -1/la
    tau(1,1) = 1 - rho > 0        ->  rho < 1
    """
    lo = -1.0 / np.maximum(lam_h, lam_a) + margin
    hi = np.minimum(1.0 / (lam_h * lam_a), 1.0) - margin
    return np.clip(rho, lo, hi)
