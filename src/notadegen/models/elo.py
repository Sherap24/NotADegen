"""Elo ratings mapped to goal rates.

Ratings are replayed in kickoff order over every training match (World Football Elo style:
home advantage in rating points, K scaled by goal difference, partial regression to the mean at
each new season). A newly seen team starts at the mean of the three lowest current ratings, the
usual stand-in for a promoted side.

Two between-season variants (``season_model``):

``all_time_mean`` (Baseline v1, frozen)
    Every rating ever seen is regressed toward the mean of *all* ratings ever seen, including
    clubs relegated years ago; new teams start at the three lowest ratings of that all-time pool,
    and a club returning after years away resumes its stale rating. This is the documented bias:
    the regression target and the promoted-team prior drift with clubs that are no longer in
    the league, and returning clubs are rated near the all-time mean instead of as promoted.
``active_league`` (Baseline v2)
    Only clubs that played in the season just ended are regressed, toward *their* mean. Any club
    that did not play in the previous season (newly or re-promoted) starts at the mean of the
    three lowest regressed ratings of that season's clubs.
    Known defect (found in the Sprint 2 independent review, kept only so the frozen v2 reports
    stay reproducible): when forecasting a current-season fixture, a club from last season that
    has not yet played this season gets the promoted-team prior instead of its own rating. This
    affects opening-weekend forecasts once any match of the new season is in training.
``active_league_v21`` (Baseline v2.1)
    ``active_league`` with that defect fixed: last season's clubs keep their regressed rating.

To give a full score distribution (and so coherent totals and BTTS), the pre-match rating
difference d = (R_home + HFA - R_away) / 400 is mapped to goal rates with two Poisson
regressions fitted on the recent training window:
    log E[home goals] = b0 + b1 d,   log E[away goals] = c0 + c1 d.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd
from scipy.optimize import minimize

from notadegen.models.base import (
    ConvergenceError,
    ScoreModel,
    check_rates,
    match_dates,
    poisson_matrix,
    time_weights,
    validate_matrix,
)


@dataclass(frozen=True)
class EloConfig:
    k: float = 20.0
    hfa: float = 60.0
    season_regression: float = 0.2
    goal_window_days: int = 4 * 365
    goal_half_life_days: float = 730.0
    season_model: str = "all_time_mean"  # v1; "active_league" (v2); "active_league_v21" (v2.1)
    safeguards: bool = False  # Baseline v2: convergence and distribution checks


def _gd_mult(gd: int) -> float:
    gd = abs(gd)
    return 1.0 if gd <= 1 else 1.5 if gd == 2 else (11 + gd) / 8


class EloModel(ScoreModel):
    name = "elo"

    def __init__(self, cfg: EloConfig | None = None, **kw):
        self.cfg = cfg or EloConfig(**kw)
        if self.cfg.season_model not in ("all_time_mean", "active_league", "active_league_v21"):
            raise ValueError(f"unknown season_model {self.cfg.season_model}")
        self.ratings: dict[str, float] = {}
        self.coef: np.ndarray | None = None
        self._active: set[str] = set()  # clubs seen in the current (latest) season
        self._prev_active: set[str] = set()
        self._promoted: float = 1500.0
        self.fit_info: dict = {}

    def config(self) -> dict:
        return {"model": self.name, **asdict(self.cfg)}

    def _new_rating(self) -> float:
        if len(self.ratings) < 3:
            return 1500.0
        return float(np.mean(sorted(self.ratings.values())[:3]))

    def replay(self, train: pd.DataFrame) -> np.ndarray:
        """Process matches in order; return the pre-match rating difference d for each row."""
        c = self.cfg
        active_model = c.season_model != "all_time_mean"
        self.ratings = {}
        self._active, self._prev_active = set(), set()
        self._promoted = 1500.0
        d_pre = np.empty(len(train))
        season = None
        rows = zip(train["season"], train["home_team_id"], train["away_team_id"],
                   train["fthg"], train["ftag"], strict=True)
        for i, (s, h, a, x, y) in enumerate(rows):
            if s != season:
                if season is not None and self.ratings:
                    if active_model:
                        self._start_season_active()
                    else:
                        mean = float(np.mean(list(self.ratings.values())))
                        self.ratings = {t: r + c.season_regression * (mean - r)
                                        for t, r in self.ratings.items()}
                season = s
            for t in (h, a):
                if active_model:
                    if t not in self._active:
                        if t not in self._prev_active:
                            self.ratings[t] = self._promoted if self._prev_active else 1500.0
                        self._active.add(t)
                elif t not in self.ratings:
                    self.ratings[t] = self._new_rating()
            diff = self.ratings[h] + c.hfa - self.ratings[a]
            d_pre[i] = diff / 400.0
            expected = 1.0 / (1.0 + 10 ** (-diff / 400.0))
            score = 1.0 if x > y else 0.5 if x == y else 0.0
            delta = c.k * _gd_mult(int(x - y)) * (score - expected)
            self.ratings[h] += delta
            self.ratings[a] -= delta
        self._season = season
        return d_pre

    def _start_season_active(self) -> None:
        """v2 season boundary: regress last season's clubs toward their own mean."""
        r = self.cfg.season_regression
        prev = self._active
        mean = float(np.mean([self.ratings[t] for t in prev]))
        for t in prev:
            self.ratings[t] += r * (mean - self.ratings[t])
        low = sorted(self.ratings[t] for t in prev)[:3]
        self._promoted = float(np.mean(low))
        self._prev_active, self._active = prev, set()

    def fit(self, train: pd.DataFrame, as_of: pd.Timestamp) -> EloModel:
        if len(train) < 50:
            raise ValueError(f"too little training data ({len(train)} matches)")
        dates = match_dates(train)
        order = np.argsort(dates.to_numpy(), kind="stable")
        tr, dates = train.iloc[order], dates.iloc[order]
        d_pre = self.replay(tr)
        keep = (dates >= as_of - pd.Timedelta(days=self.cfg.goal_window_days)).to_numpy()
        w = time_weights(dates[keep], as_of, self.cfg.goal_half_life_days)
        d, x, y = d_pre[keep], tr["fthg"].to_numpy(float)[keep], tr["ftag"].to_numpy(float)[keep]

        def nll(beta):
            b0, b1, c0, c1 = beta
            eh, ea = b0 + b1 * d, c0 + c1 * d
            lh, la = np.exp(eh), np.exp(ea)
            v = -np.sum(w * (x * eh - lh + y * ea - la))
            g = -np.array([np.sum(w * (x - lh)), np.sum(w * (x - lh) * d),
                           np.sum(w * (y - la)), np.sum(w * (y - la) * d)])
            return v, g

        res = minimize(nll, np.array([0.3, 0.5, 0.1, -0.5]), jac=True, method="L-BFGS-B")
        grad_max = float(np.max(np.abs(nll(res.x)[1])))
        self.fit_info = {"converged": bool(res.success) or grad_max < 1e-3 * max(w.sum(), 1.0),
                         "message": str(res.message), "grad_max": grad_max}
        if not np.all(np.isfinite(res.x)):
            raise FloatingPointError("Elo goal mapping diverged")
        if self.cfg.safeguards and not self.fit_info["converged"]:
            raise ConvergenceError(f"Elo goal mapping did not converge: {res.message}")
        self.coef = res.x
        return self

    def rates(self, fixtures: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
        if self.coef is None:
            raise RuntimeError("model not fitted")
        if self.cfg.season_model != "all_time_mean":
            rh, ra = self._ratings_active(fixtures)
        else:
            new = self._new_rating()
            rh = fixtures["home_team_id"].map(lambda t: self.ratings.get(t, new)).to_numpy(float)
            ra = fixtures["away_team_id"].map(lambda t: self.ratings.get(t, new)).to_numpy(float)
            # A fixture in a season not yet seen applies the between-season regression first.
            mean = float(np.mean(list(self.ratings.values())))
            new_season = (fixtures["season"] != self._season).to_numpy()
            r = self.cfg.season_regression
            rh = np.where(new_season, rh + r * (mean - rh), rh)
            ra = np.where(new_season, ra + r * (mean - ra), ra)
        d = (rh + self.cfg.hfa - ra) / 400.0
        b0, b1, c0, c1 = self.coef
        return np.exp(b0 + b1 * d), np.exp(c0 + c1 * d)

    def _ratings_active(self, fixtures: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
        r = self.cfg.season_regression
        active = self._active
        known = active | self._prev_active if self.cfg.season_model == "active_league_v21" \
            else active
        mean = float(np.mean([self.ratings[t] for t in active]))
        regressed = {t: self.ratings[t] + r * (mean - self.ratings[t]) for t in active}
        promoted_next = float(np.mean(sorted(regressed.values())[:3]))
        out = []
        for col in ("home_team_id", "away_team_id"):
            vals = []
            for s, t in zip(fixtures["season"], fixtures[col], strict=True):
                if s == self._season:  # current season: club's rating, or promoted prior
                    vals.append(self.ratings[t] if t in known else
                                self._promoted if self._prev_active else 1500.0)
                else:  # a later season: apply the boundary step first
                    vals.append(regressed.get(t, promoted_next))
            out.append(np.asarray(vals, float))
        return out[0], out[1]

    def matrix_from_rates(self, lam_h: np.ndarray, lam_a: np.ndarray) -> np.ndarray:
        if self.cfg.safeguards:
            check_rates(lam_h, lam_a)
            return validate_matrix(poisson_matrix(lam_h, lam_a))
        return poisson_matrix(lam_h, lam_a)

    def predict_matrix(self, fixtures: pd.DataFrame) -> np.ndarray:
        return self.matrix_from_rates(*self.rates(fixtures))
