"""Draw calibration for score models (PL candidate v3).

The forecast review (docs/research/forecast_review_2026-12.md) found that the goal models
under-forecast draws: no model ever made a draw the most likely result, and observed draw rates
rose to 27% in 2025/26 against about 23% forecast.

The adjustment multiplies every diagonal cell (0-0, 1-1, ...) of the score matrix by exp(theta)
and renormalises. theta = 0 returns the base model exactly. Because the whole matrix is adjusted,
1X2, totals, team goals and BTTS stay coherent. Two modes:

* ``fixed``: theta = ``draw_theta``.
* ``adaptive``: theta = ``draw_theta`` + ``draw_beta`` * (logit r_recent - logit r_long), where
  r_recent is the league draw rate in the training matches weighted with half-life
  ``draw_half_life_days`` and r_long the unweighted rate over ``draw_window_days``. Both come from
  training data only, so the adjustment follows league-wide shifts in the draw rate without
  seeing the target matches.

Parameters are chosen on the development split only (scripts/experiment_draw_calibration.py).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from notadegen.models.base import ScoreModel, match_dates, normalize, time_weights

DRAW_KEYS = ("draw_mode", "draw_theta", "draw_beta", "draw_half_life_days", "draw_window_days")


@dataclass(frozen=True)
class DrawConfig:
    draw_mode: str = "fixed"
    draw_theta: float = 0.0
    draw_beta: float = 0.0
    draw_half_life_days: float = 365.0
    draw_window_days: int = 10 * 365


def draw_rates(train: pd.DataFrame, as_of: pd.Timestamp, half_life_days: float | None,
               window_days: int = 10 * 365) -> float:
    """Training-only league draw rate, smoothed toward 0.25 with 20 pseudo-matches."""
    dates = match_dates(train)
    keep = (dates >= as_of - pd.Timedelta(days=window_days)).to_numpy()
    if keep.sum() < 50:
        raise ValueError(f"too little data for the league draw rate ({int(keep.sum())})")
    w = time_weights(dates[keep], as_of, half_life_days)
    d = (train["fthg"].to_numpy()[keep] == train["ftag"].to_numpy()[keep]).astype(float)
    return float((np.sum(w * d) + 20 * 0.25) / (w.sum() + 20))


def apply_draw_theta(m: np.ndarray, theta) -> np.ndarray:
    """Scale the diagonal of each score matrix by exp(theta) (scalar or per-fixture array)."""
    theta = np.broadcast_to(np.asarray(theta, float), (m.shape[0],))
    out = m.copy()
    idx = np.arange(m.shape[1])
    out[:, idx, idx] *= np.exp(theta)[:, None]
    return normalize(out)


def _logit(p: float) -> float:
    return float(np.log(p / (1 - p)))


class DrawAdjustModel(ScoreModel):
    def __init__(self, base: ScoreModel, cfg: DrawConfig):
        if cfg.draw_mode not in ("fixed", "adaptive"):
            raise ValueError(f"unknown draw_mode {cfg.draw_mode}")
        if not -1.0 <= cfg.draw_theta <= 1.0:
            raise ValueError("draw_theta must be in [-1, 1]")
        self.base, self.cfg = base, cfg
        self.name = base.name
        self.theta: float | None = None

    @property
    def fit_info(self) -> dict:
        return {**getattr(self.base, "fit_info", {}), "draw_theta_applied": self.theta}

    def config(self) -> dict:
        return {**self.base.config(), **{k: getattr(self.cfg, k) for k in DRAW_KEYS}}

    def fit(self, train: pd.DataFrame, as_of: pd.Timestamp) -> DrawAdjustModel:
        self.base.fit(train, as_of)
        theta = self.cfg.draw_theta
        if self.cfg.draw_mode == "adaptive":
            recent = draw_rates(train, as_of, self.cfg.draw_half_life_days,
                                self.cfg.draw_window_days)
            long = draw_rates(train, as_of, None, self.cfg.draw_window_days)
            theta += self.cfg.draw_beta * (_logit(recent) - _logit(long))
        self.theta = float(np.clip(theta, -1.0, 1.0))
        return self

    def predict_matrix(self, fixtures: pd.DataFrame) -> np.ndarray:
        if self.theta is None:
            raise RuntimeError("model not fitted")
        return apply_draw_theta(self.base.predict_matrix(fixtures), self.theta)
