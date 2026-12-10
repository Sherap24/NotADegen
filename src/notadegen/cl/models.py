"""Champions League model set.

``elo_cl`` is Elo for a cup competition where most clubs play 6-13 matches a season and many
appear once:

* A club seen for the first time starts at ``global mean + newcomer_offset``, moved toward the
  mean rating of clubs from its association (league country) that played in the last three
  seasons, with ``assoc_weight`` pseudo-clubs of shrinkage: weight n / (n + assoc_weight).
  ``assoc_weight = null`` turns the association prior off.
* At each new season every rating regresses toward the mean of all ratings by
  ``season_regression``.
* No home advantage at neutral venues (``neutral`` column), in replay and in forecasts.

The 90-minute score is the target (extra time and penalties are not goals in the model). The
goal mapping is the same Poisson regression on the rating difference as the league Elo.

Poisson, Dixon-Coles and naive are the shared league models fitted on CL matches only; they apply
home advantage to neutral-venue matches, so evaluation scores non-neutral matches only.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

from notadegen.models import build_model
from notadegen.models.base import ScoreModel
from notadegen.models.elo import EloConfig, EloModel, _gd_mult

ASSOC_LOOKBACK_SEASONS = 3


@dataclass(frozen=True)
class CLEloConfig:
    k: float = 30.0
    hfa: float = 60.0
    season_regression: float = 0.2
    newcomer_offset: float = -100.0
    assoc_weight: float | None = 2.0
    goal_window_days: int = 6 * 365
    goal_half_life_days: float = 1095.0
    safeguards: bool = True


class CLEloModel(EloModel):
    name = "elo_cl"

    def __init__(self, cfg: CLEloConfig | None = None, **kw):
        self.ccfg = cfg or CLEloConfig(**kw)
        c = self.ccfg
        super().__init__(EloConfig(k=c.k, hfa=c.hfa, season_regression=c.season_regression,
                                   goal_window_days=c.goal_window_days,
                                   goal_half_life_days=c.goal_half_life_days,
                                   safeguards=c.safeguards))
        self.assoc: dict[str, str] = {}
        self.last_season: dict[str, int] = {}
        self._season_idx = -1

    def config(self) -> dict:
        return {"model": self.name, **asdict(self.ccfg)}

    def _prior(self, assoc: str | None, season_idx: int) -> float:
        if not self.ratings:
            return 1500.0
        base = float(np.mean(list(self.ratings.values()))) + self.ccfg.newcomer_offset
        if self.ccfg.assoc_weight is None or assoc is None:
            return base
        peers = [r for t, r in self.ratings.items() if self.assoc.get(t) == assoc
                 and season_idx - self.last_season.get(t, -99) <= ASSOC_LOOKBACK_SEASONS]
        if not peers:
            return base
        n = len(peers)
        mean_all = base - self.ccfg.newcomer_offset
        return base + n / (n + self.ccfg.assoc_weight) * (float(np.mean(peers)) - mean_all)

    def _hfa(self, frame: pd.DataFrame) -> np.ndarray:
        neutral = frame["neutral"].astype(bool).to_numpy() if "neutral" in frame else \
            np.zeros(len(frame), bool)
        return np.where(neutral, 0.0, self.ccfg.hfa)

    def replay(self, train: pd.DataFrame) -> np.ndarray:
        c = self.ccfg
        self.ratings, self.assoc, self.last_season = {}, {}, {}
        hfa = self._hfa(train)
        d_pre = np.empty(len(train))
        season, idx = None, -1
        rows = zip(train["season"], train["home_team_id"], train["away_team_id"],
                   train["home_assoc"], train["away_assoc"], train["fthg"], train["ftag"],
                   strict=True)
        for i, (s, h, a, ha, aa, x, y) in enumerate(rows):
            if s != season:
                if season is not None and self.ratings:
                    mean = float(np.mean(list(self.ratings.values())))
                    self.ratings = {t: r + c.season_regression * (mean - r)
                                    for t, r in self.ratings.items()}
                season, idx = s, idx + 1
            for t, asc in ((h, ha), (a, aa)):
                if t not in self.ratings:
                    self.ratings[t] = self._prior(asc, idx)
                self.assoc[t] = asc
                self.last_season[t] = idx
            diff = self.ratings[h] + hfa[i] - self.ratings[a]
            d_pre[i] = diff / 400.0
            expected = 1.0 / (1.0 + 10 ** (-diff / 400.0))
            score = 1.0 if x > y else 0.5 if x == y else 0.0
            delta = c.k * _gd_mult(int(x - y)) * (score - expected)
            self.ratings[h] += delta
            self.ratings[a] -= delta
        self._season, self._season_idx = season, idx
        return d_pre

    def rates(self, fixtures: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
        if self.coef is None:
            raise RuntimeError("model not fitted")
        mean = float(np.mean(list(self.ratings.values())))
        r = self.ccfg.season_regression
        out = []
        for team_col, assoc_col in (("home_team_id", "home_assoc"),
                                    ("away_team_id", "away_assoc")):
            vals = []
            for s, t, asc in zip(fixtures["season"], fixtures[team_col], fixtures[assoc_col],
                                 strict=True):
                new_season = s != self._season
                idx = self._season_idx + (1 if new_season else 0)
                if t in self.ratings:
                    v = self.ratings[t]
                    vals.append(v + r * (mean - v) if new_season else v)
                else:
                    vals.append(self._prior(asc, idx))
            out.append(np.asarray(vals, float))
        d = (out[0] + self._hfa(fixtures) - out[1]) / 400.0
        b0, b1, c0, c1 = self.coef
        return np.exp(b0 + b1 * d), np.exp(c0 + c1 * d)


# Models with an explicit neutral-venue term. The others (naive, poisson, dixon_coles) always
# apply a home advantage and favour whichever club the provider lists first.
NEUTRAL_AWARE = frozenset({"elo_cl", "elo_global"})


class NeutralGuard(ScoreModel):
    """Live wrapper: refuses neutral-venue fixtures (the final) for models without a
    neutral term, so they abstain instead of forecasting a home advantage nobody has."""

    def __init__(self, inner: ScoreModel, model: str):
        self.inner, self.name = inner, getattr(inner, "name", model)
        self._model = model

    def fit(self, train, as_of):
        self.inner.fit(train, as_of)
        return self

    def predict_matrix(self, fixtures):
        if "neutral" in fixtures and fixtures["neutral"].astype(bool).any():
            raise ValueError(f"{self._model} has no neutral-venue term; it does not forecast "
                             "matches at a neutral venue (the final)")
        return self.inner.predict_matrix(fixtures)

    def config(self):
        return self.inner.config()


def build_cl_live_model(cfg: dict) -> ScoreModel:
    """``build_cl_model`` for live use (ledger and dashboard). Backtests keep the plain models
    because evaluation already excludes neutral targets."""
    m = build_cl_model(cfg)
    return m if cfg.get("model") in NEUTRAL_AWARE else NeutralGuard(m, cfg["model"])


def build_cl_model(cfg: dict) -> ScoreModel:
    cfg = {k: v for k, v in cfg.items() if k not in ("label", "version")}
    if cfg.get("model") == "elo_cl":
        cfg.pop("model")
        return CLEloModel(CLEloConfig(**cfg))
    if cfg.get("model") == "elo_global":  # experiment: notadegen.cl.global_elo
        from notadegen.cl.global_elo import build_global_elo
        return build_global_elo(cfg)
    return build_model(cfg)
