"""Totals shrinkage toward a recency-weighted league scoring level (Baseline v2 goal models).

Motivation (docs/research/track_c_open_source_research.md, docs/model_versions.md): team-strength
models beat naive rates on 1X2 but not on total goals or BTTS, and their totals are
over-confident (development calibration slope about 0.5). The team effects on the *sum* of the
two rates are estimated from few noisy matches, so their spread is inflated.

Write each fixture's rates as
    t = (log lam_h + log lam_a) / 2      (log scoring level of the match)
    d =  log lam_h - log lam_a           (log ratio; carries home advantage and team difference)
and replace t by  m + k (t - m),  where m is the league's log scoring level from training matches
weighted with their own half-life (separate from the team-strength decay, so league scoring
trends are tracked). k = 1 returns the base model exactly; k = 0 gives every fixture the league
scoring level while keeping the team-specific split d. k is one parameter, chosen on the
development split only.

The adjusted rates go through the base model's own matrix construction (Dixon-Coles tau included),
so all markets stay coherent.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from notadegen.models.base import ScoreModel, match_dates, time_weights


@dataclass(frozen=True)
class TotalsShrinkConfig:
    totals_shrink: float = 1.0
    league_half_life_days: float = 365.0
    league_window_days: int = 4 * 365


def league_log_level(train: pd.DataFrame, as_of: pd.Timestamp, half_life_days: float,
                     window_days: int) -> float:
    dates = match_dates(train)
    keep = (dates >= as_of - pd.Timedelta(days=window_days)).to_numpy()
    if keep.sum() < 50:
        raise ValueError(f"too little data for the league scoring level ({int(keep.sum())})")
    w = time_weights(dates[keep], as_of, half_life_days)
    x = train["fthg"].to_numpy(float)[keep]
    y = train["ftag"].to_numpy(float)[keep]
    lh, la = np.sum(w * x) / w.sum(), np.sum(w * y) / w.sum()
    return 0.5 * (np.log(lh) + np.log(la))


def shrink_rates(lam_h: np.ndarray, lam_a: np.ndarray, m: float, k: float
                 ) -> tuple[np.ndarray, np.ndarray]:
    lh, la = np.log(lam_h), np.log(lam_a)
    t, d = 0.5 * (lh + la), lh - la
    t2 = m + k * (t - m)
    return np.exp(t2 + d / 2), np.exp(t2 - d / 2)


class TotalsShrinkModel(ScoreModel):
    def __init__(self, base: ScoreModel, cfg: TotalsShrinkConfig):
        if not 0.0 <= cfg.totals_shrink <= 1.0:
            raise ValueError("totals_shrink must be in [0, 1]")
        if not hasattr(base, "rates") or not hasattr(base, "matrix_from_rates"):
            raise ValueError(f"{base.name} does not expose goal rates")
        self.base, self.cfg = base, cfg
        self.name = base.name
        self.m: float | None = None

    @property
    def fit_info(self) -> dict:
        return getattr(self.base, "fit_info", {})

    def config(self) -> dict:
        return {**self.base.config(), "totals_shrink": self.cfg.totals_shrink,
                "league_half_life_days": self.cfg.league_half_life_days,
                "league_window_days": self.cfg.league_window_days}

    def fit(self, train: pd.DataFrame, as_of: pd.Timestamp) -> TotalsShrinkModel:
        self.base.fit(train, as_of)
        self.m = league_log_level(train, as_of, self.cfg.league_half_life_days,
                                  self.cfg.league_window_days)
        return self

    def rates(self, fixtures: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
        if self.m is None:
            raise RuntimeError("model not fitted")
        lam_h, lam_a = self.base.rates(fixtures)
        return shrink_rates(lam_h, lam_a, self.m, self.cfg.totals_shrink)

    def matrix_from_rates(self, lam_h: np.ndarray, lam_a: np.ndarray) -> np.ndarray:
        return self.base.matrix_from_rates(lam_h, lam_a)

    def predict_matrix(self, fixtures: pd.DataFrame) -> np.ndarray:
        return self.matrix_from_rates(*self.rates(fixtures))
