"""Shared model interface and score-matrix utilities.

Every model predicts a full joint score distribution ``P[h, a]`` (h, a = 0..MAX_GOALS) for each
fixture. All markets (1X2, totals, team goals, both-teams-to-score) are derived from that one
matrix, so the probabilities are mutually coherent by construction.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.stats import poisson

MAX_GOALS = 15  # tail beyond this is < 1e-6 for any rate the models produce in practice
# Baseline v2: a matrix whose untruncated tail (mass beyond MAX_GOALS for either side) exceeds
# this is rejected instead of silently renormalised. 1e-3 corresponds to a rate of about 7.1;
# the largest rate seen in development walk-forwards was 5.36 (tail 1.5e-4), docs/model_versions.md.
MAX_TAIL_MASS = 1e-3


class InvalidDistributionError(FloatingPointError):
    """A forecast distribution is not a valid probability distribution (callers abstain)."""


class ConvergenceError(ValueError):
    """An optimiser did not reach a stationary point (callers abstain)."""


class ScoreModel(ABC):
    name: str = "model"

    @abstractmethod
    def fit(self, train: pd.DataFrame, as_of: pd.Timestamp) -> ScoreModel:
        """Fit on played matches available before ``as_of`` (caller guarantees availability)."""

    @abstractmethod
    def predict_matrix(self, fixtures: pd.DataFrame) -> np.ndarray:
        """Array (n, MAX_GOALS+1, MAX_GOALS+1); each slice sums to 1."""

    def config(self) -> dict:
        return {}


def poisson_matrix(lam_h: np.ndarray, lam_a: np.ndarray) -> np.ndarray:
    g = np.arange(MAX_GOALS + 1)
    ph = poisson.pmf(g[None, :], np.asarray(lam_h)[:, None])
    pa = poisson.pmf(g[None, :], np.asarray(lam_a)[:, None])
    m = ph[:, :, None] * pa[:, None, :]
    return normalize(m)


def poisson_tail_mass(lam: np.ndarray) -> np.ndarray:
    """P(X > MAX_GOALS) for Poisson rates ``lam``: the mass the truncated grid drops."""
    return poisson.sf(MAX_GOALS, np.asarray(lam, float))


def check_rates(lam_h: np.ndarray, lam_a: np.ndarray, max_tail: float = MAX_TAIL_MASS) -> None:
    """Baseline v2 guard: finite, positive rates whose truncated tail is negligible."""
    for lam in (np.asarray(lam_h, float), np.asarray(lam_a, float)):
        if not np.all(np.isfinite(lam)) or np.any(lam <= 0):
            raise InvalidDistributionError("non-finite or non-positive goal rate")
        tail = poisson_tail_mass(lam)
        if np.any(tail > max_tail):
            raise InvalidDistributionError(
                f"goal rate {float(lam.max()):.2f} leaves {float(tail.max()):.1e} probability "
                f"beyond {MAX_GOALS} goals")


def validate_matrix(m: np.ndarray, atol: float = 1e-9) -> np.ndarray:
    """Raise unless every slice is finite, non-negative and sums to 1."""
    if m.ndim != 3 or m.shape[1:] != (MAX_GOALS + 1, MAX_GOALS + 1):
        raise InvalidDistributionError(f"unexpected matrix shape {m.shape}")
    if not np.all(np.isfinite(m)):
        raise InvalidDistributionError("non-finite probabilities")
    if np.any(m < 0):
        raise InvalidDistributionError("negative probabilities")
    s = m.sum(axis=(1, 2))
    if np.any(np.abs(s - 1) > atol):
        raise InvalidDistributionError(f"probabilities sum to {float(s.min())}..{float(s.max())}")
    return m


def normalize(m: np.ndarray) -> np.ndarray:
    m = np.clip(m, 0.0, None)
    s = m.sum(axis=(1, 2), keepdims=True)
    if np.any(~np.isfinite(s)) or np.any(s <= 0):
        raise FloatingPointError("score matrix has no mass")
    return m / s


@dataclass(frozen=True)
class Markets:
    p_home: np.ndarray
    p_draw: np.ndarray
    p_away: np.ndarray
    exp_home: np.ndarray
    exp_away: np.ndarray
    total: np.ndarray  # (n, 2*MAX_GOALS+1) distribution of total goals
    home_goals: np.ndarray  # (n, MAX_GOALS+1)
    away_goals: np.ndarray
    p_btts: np.ndarray

    def over(self, line: float) -> np.ndarray:
        k = np.arange(self.total.shape[1])
        return self.total[:, k > line].sum(axis=1)


def markets(m: np.ndarray) -> Markets:
    n, g, _ = m.shape
    h = np.arange(g)
    diff = h[:, None] - h[None, :]
    tot_idx = h[:, None] + h[None, :]
    total = np.zeros((n, 2 * g - 1))
    for t in range(2 * g - 1):
        total[:, t] = m[:, tot_idx == t].sum(axis=1)
    hg, ag = m.sum(axis=2), m.sum(axis=1)
    return Markets(
        p_home=m[:, diff > 0].sum(axis=1), p_draw=m[:, diff == 0].sum(axis=1),
        p_away=m[:, diff < 0].sum(axis=1), exp_home=hg @ h, exp_away=ag @ h, total=total,
        home_goals=hg, away_goals=ag, p_btts=m[:, 1:, 1:].sum(axis=(1, 2)),
    )


def time_weights(dates: pd.Series, as_of: pd.Timestamp, half_life_days: float | None) -> np.ndarray:
    if not half_life_days:
        return np.ones(len(dates))
    age = (as_of - dates).dt.total_seconds().to_numpy() / 86400.0
    return np.power(0.5, np.clip(age, 0, None) / half_life_days)


def match_dates(df: pd.DataFrame) -> pd.Series:
    """Kickoff time, or the local date at 00:00 UTC when the time is unknown."""
    fallback = pd.to_datetime(df["kickoff_date_local"]).dt.tz_localize("UTC")
    return df["kickoff_utc"].fillna(fallback)
