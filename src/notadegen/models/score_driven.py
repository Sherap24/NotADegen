"""Score-driven goal ratings (after Koopman & Lit 2019, Int. J. Forecasting 35(2), 797-809).

log E[home goals] = home + attack[home club] - defence[away club]
log E[away goals] =        attack[away club] - defence[home club]

After every match, attack and defence move by a fixed step times the forecast miss (goals scored
minus goals expected), which is the gradient of the Poisson log-likelihood. The home advantage
moves the same way, more slowly, so it can follow the long decline seen in the Premier League.

Simplified from the paper: independent Poisson goals, steps shared by all clubs, and no reversion
between matches. Instead, between seasons every club moves part of the way back to the league mean,
and a club that was not in the league last season starts at the mean of its three weakest clubs, as
in our Elo v2.1. The five settings are constants, chosen on past seasons by
scripts/experiment_score_driven.py.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

from notadegen.models.base import (
    ScoreModel,
    check_rates,
    match_dates,
    poisson_matrix,
    validate_matrix,
)

START_LEVEL = 0.13  # log goals of an average away side, used only before any match is seen


@dataclass(frozen=True)
class ScoreDrivenConfig:
    attack_step: float = 0.013
    defence_step: float = 0.013
    carryover: float = 0.95  # share of a club's distance from the league mean kept each summer
    home_start: float = 0.4
    home_step: float = 0.004


class ScoreDrivenModel(ScoreModel):
    name = "score_driven"

    def __init__(self, cfg: ScoreDrivenConfig | None = None, **kw):
        self.cfg = cfg or ScoreDrivenConfig(**kw)
        c = self.cfg
        if min(c.attack_step, c.defence_step, c.home_step) < 0 or not 0 <= c.carryover <= 1:
            raise ValueError("steps must be non-negative and carryover between 0 and 1")
        self._season: str | None = None

    def config(self) -> dict:
        return {"model": self.name, **asdict(self.cfg)}

    def _next_season(self) -> tuple[dict, dict, tuple[float, float]]:
        """Ratings of the last season's clubs after the summer, and the promoted-club rating."""
        clubs = sorted(self._active)
        out = []
        for rating in (self.attack, self.defence):
            mean = float(np.mean([rating[t] for t in clubs]))
            out.append({t: mean + self.cfg.carryover * (rating[t] - mean) for t in clubs})
        attack, defence = out
        weakest = sorted(clubs, key=lambda t: attack[t] + defence[t])[:3]
        promoted = (float(np.mean([attack[t] for t in weakest])),
                    float(np.mean([defence[t] for t in weakest])))
        return attack, defence, promoted

    def replay(self, train: pd.DataFrame) -> np.ndarray:
        """Process matches in the order given; return the (n, 2) goal rates before each match."""
        c = self.cfg
        self.attack: dict[str, float] = {}
        self.defence: dict[str, float] = {}
        self.promoted = (START_LEVEL, 0.0)
        self.home = c.home_start
        self._active: set[str] = set()  # clubs seen in the season being replayed
        self._season = None
        rates = np.empty((len(train), 2))
        rows = zip(train["season"], train["home_team_id"], train["away_team_id"],
                   train["fthg"].to_numpy(float), train["ftag"].to_numpy(float), strict=True)
        for i, (season, h, a, x, y) in enumerate(rows):
            if season != self._season:
                if self._season is not None:
                    self.attack, self.defence, self.promoted = self._next_season()
                    self._active = set()
                self._season = season
            for t in (h, a):
                if t not in self.attack:
                    self.attack[t], self.defence[t] = self.promoted
                self._active.add(t)
            lam_h = float(np.exp(self.home + self.attack[h] - self.defence[a]))
            lam_a = float(np.exp(self.attack[a] - self.defence[h]))
            rates[i] = lam_h, lam_a
            miss_h, miss_a = x - lam_h, y - lam_a
            self.attack[h] += c.attack_step * miss_h
            self.defence[a] -= c.defence_step * miss_h
            self.attack[a] += c.attack_step * miss_a
            self.defence[h] -= c.defence_step * miss_a
            self.home += c.home_step * (miss_h - miss_a) / 2
        return rates

    def fit(self, train: pd.DataFrame, as_of: pd.Timestamp) -> ScoreDrivenModel:
        if len(train) < 50:
            raise ValueError(f"too little training data ({len(train)} matches)")
        self.replay(train.iloc[np.argsort(match_dates(train).to_numpy(), kind="stable")])
        return self

    def rates(self, fixtures: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
        if self._season is None:
            raise RuntimeError("model not fitted")
        now = (self.attack, self.defence, self.promoted)
        later = self._next_season()
        lam_h, lam_a = [], []
        for s, h, a in zip(fixtures["season"], fixtures["home_team_id"], fixtures["away_team_id"],
                           strict=True):
            attack, defence, promoted = now if s == self._season else later
            lam_h.append(self.home + attack.get(h, promoted[0]) - defence.get(a, promoted[1]))
            lam_a.append(attack.get(a, promoted[0]) - defence.get(h, promoted[1]))
        return np.exp(lam_h), np.exp(lam_a)

    def predict_matrix(self, fixtures: pd.DataFrame) -> np.ndarray:
        lam_h, lam_a = self.rates(fixtures)
        check_rates(lam_h, lam_a)
        return validate_matrix(poisson_matrix(lam_h, lam_a))
