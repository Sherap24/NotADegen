"""Qualification probabilities for Champions League knockout ties (an approximation).

These are **not** 90-minute forecasts and are never written to the prospective ledger. They
combine the frozen models' 90-minute score matrices with simple, documented assumptions:

* Two-legged ties are decided on aggregate 90-minute goals (no away-goals rule since 2021/22).
* A level aggregate goes to extra time after the second leg. Extra-time goals are independent
  Poisson counts with rates equal to ``et_factor`` (default 1/3, i.e. 30 of 90 minutes) times
  the second leg's expected 90-minute goals for each club.
* A level extra time goes to penalties, won by either club with probability 1/2.
* The final is a single match at a neutral venue with the same extra-time and penalty rules.

Conventions: club A is the home club of the tie's first leg. ``leg1`` is either A's known
first-leg score ``(goals_A, goals_B)`` or A-home score matrix ``m[a, b]``. ``leg2`` is the
B-home score matrix ``m[b, a]``. The result is P(A advances).
"""

from __future__ import annotations

import numpy as np
from scipy.stats import poisson

ET_FACTOR = 1.0 / 3.0
MAX_ET_GOALS = 10


def expected_goals(m: np.ndarray) -> tuple[float, float]:
    """Mean home and away goals of one score matrix ``m[home, away]``."""
    g = np.arange(m.shape[0])
    return float((m.sum(axis=1) * g).sum()), float((m.sum(axis=0) * g).sum())


def _diff_dist(m: np.ndarray) -> dict[int, float]:
    """Distribution of (home goals - away goals) for one matrix."""
    out: dict[int, float] = {}
    for i in range(m.shape[0]):
        for j in range(m.shape[1]):
            out[i - j] = out.get(i - j, 0.0) + float(m[i, j])
    return out


def extra_time_win(lam_a: float, lam_b: float, et_factor: float = ET_FACTOR) -> float:
    """P(A wins after extra time and, if needed, penalties at 1/2)."""
    g = np.arange(MAX_ET_GOALS + 1)
    pa = poisson.pmf(g, lam_a * et_factor)
    pb = poisson.pmf(g, lam_b * et_factor)
    joint = np.outer(pa, pb)
    joint /= joint.sum()
    win = float(np.tril(joint, -1).sum())
    draw = float(np.trace(joint))
    return win + 0.5 * draw


def p_advance(leg1: np.ndarray | tuple[int, int], leg2: np.ndarray, *,
              et_factor: float = ET_FACTOR) -> float:
    """P(club A advances) in a two-legged tie (see module docstring for conventions)."""
    if isinstance(leg1, tuple):
        d1 = {int(leg1[0]) - int(leg1[1]): 1.0}
    else:
        d1 = _diff_dist(np.asarray(leg1, float))
    # leg 2 is B at home: A's goal difference there is away - home
    d2 = {-k: v for k, v in _diff_dist(np.asarray(leg2, float)).items()}
    lam_b, lam_a = expected_goals(np.asarray(leg2, float))
    et = extra_time_win(lam_a, lam_b, et_factor)
    p = 0.0
    for a, pa in d1.items():
        for b, pb in d2.items():
            t = a + b
            p += pa * pb * (1.0 if t > 0 else et if t == 0 else 0.0)
    return float(p)


def p_win_single(m: np.ndarray, *, et_factor: float = ET_FACTOR) -> float:
    """P(the first-listed club wins a single match, e.g. the final), incl. extra time and
    penalties."""
    m = np.asarray(m, float)
    lam_h, lam_a = expected_goals(m)
    home = float(np.tril(m, -1).sum())
    draw = float(np.trace(m))
    return home + draw * extra_time_win(lam_h, lam_a, et_factor)
