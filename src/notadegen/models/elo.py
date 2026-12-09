"""Elo ratings mapped to goal rates.

Ratings are replayed in kickoff order over every training match (World Football Elo style:
home advantage in rating points, K scaled by goal difference, partial regression to the mean at
each new season). A newly seen team starts at the mean of the three lowest current ratings, the
usual stand-in for a promoted side.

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

from notadegen.models.base import ScoreModel, match_dates, poisson_matrix, time_weights


@dataclass(frozen=True)
class EloConfig:
    k: float = 20.0
    hfa: float = 60.0
    season_regression: float = 0.2
    goal_window_days: int = 4 * 365
    goal_half_life_days: float = 730.0


def _gd_mult(gd: int) -> float:
    gd = abs(gd)
    return 1.0 if gd <= 1 else 1.5 if gd == 2 else (11 + gd) / 8


class EloModel(ScoreModel):
    name = "elo"

    def __init__(self, cfg: EloConfig | None = None, **kw):
        self.cfg = cfg or EloConfig(**kw)
        self.ratings: dict[str, float] = {}
        self.coef: np.ndarray | None = None

    def config(self) -> dict:
        return {"model": self.name, **asdict(self.cfg)}

    def _new_rating(self) -> float:
        if len(self.ratings) < 3:
            return 1500.0
        return float(np.mean(sorted(self.ratings.values())[:3]))

    def replay(self, train: pd.DataFrame) -> np.ndarray:
        """Process matches in order; return the pre-match rating difference d for each row."""
        c = self.cfg
        self.ratings = {}
        d_pre = np.empty(len(train))
        season = None
        rows = zip(train["season"], train["home_team_id"], train["away_team_id"],
                   train["fthg"], train["ftag"], strict=True)
        for i, (s, h, a, x, y) in enumerate(rows):
            if s != season:
                if season is not None and self.ratings:
                    mean = float(np.mean(list(self.ratings.values())))
                    self.ratings = {t: r + c.season_regression * (mean - r)
                                    for t, r in self.ratings.items()}
                season = s
            for t in (h, a):
                if t not in self.ratings:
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
        self.coef = res.x
        return self

    def rates(self, fixtures: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
        if self.coef is None:
            raise RuntimeError("model not fitted")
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

    def predict_matrix(self, fixtures: pd.DataFrame) -> np.ndarray:
        return poisson_matrix(*self.rates(fixtures))
