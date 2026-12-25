"""What does this match decide? Rank fixtures by how often their result alone changes the season.

Take one simulated season (season.py) and change the result of one match, leaving every other
score as it was. Do this for a home win, a draw and an away win, and rank the clubs each time.
If the champion, the top four or the relegated clubs are not the same all three times, that match
decided something in that season. ``decides`` is the share of simulated seasons where this happens.

This swaps results inside a season instead of sorting seasons by the result they happened to
contain. Sorting would mix two effects: the points, and the fact that a club that wins in a
simulation is more often one that was drawn stronger (``strength_sd``) and also wins its other
matches. It would also leave few seasons for rare results. Here every match uses every season.

Among a match's own two clubs, winning instead of losing can only help, so a club's swing (chance
after a win minus chance after a defeat) equals the share of seasons where that swap changes its
fate. Definition, check on past seasons and limits: docs/match_importance.md.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from notadegen.models.base import MAX_GOALS, ScoreModel
from notadegen.season import (
    BOTTOM,
    N_SIMS,
    STRENGTH_SD,
    TOP,
    SimulatedSeasons,
    order_key,
    play_out,
    tie_split,
)

OUTCOMES = ("title", "top_four", "relegated")
MIN_SHARE = 0.01  # below this a match is listed without a rank
TIE_Z = 3.0  # two matches share a rank unless their gap is this many standard errors
SCORE_SEED = 40998

_I, _J = np.divmod(np.arange((MAX_GOALS + 1) ** 2), MAX_GOALS + 1)
_CELLS = (np.flatnonzero(_I > _J), np.flatnonzero(_I == _J), np.flatnonzero(_I < _J))
_LOG_FACT = np.cumsum(np.log(np.maximum(np.arange(MAX_GOALS + 1), 1)))


@dataclass(frozen=True)
class MatchImportance:
    fixture: int  # row number in ``remaining``
    home: int  # index into team_ids
    away: int
    changed: np.ndarray = field(repr=False)  # (outcomes, sims): did the result change who?
    chances: np.ndarray = field(repr=False)  # (teams, home/draw/away, outcomes), result swapped
    sorted_chances: np.ndarray = field(repr=False)  # the same from the seasons with that result
    now: np.ndarray = field(repr=False)  # (teams, outcomes)

    @property
    def decides(self) -> float:
        return float(self.changed.any(axis=0).mean())

    @property
    def decides_each(self) -> np.ndarray:
        return self.changed.mean(axis=1)

    @property
    def standard_error(self) -> float:
        return float(np.sqrt(self.decides * (1 - self.decides) / self.changed.shape[1]))


def _scores_given_result(source, rho: float, n: int,
                         rng: np.random.Generator) -> list[tuple[np.ndarray, np.ndarray]]:
    """For a home win, draw and away win: a score for each simulated season, drawn from the same
    rates as the season's own score but limited to that result."""
    if isinstance(source, np.ndarray):
        pmf = np.broadcast_to(source.ravel(), (n, source.size))
    else:
        lam_h, lam_a = source
        g = np.arange(MAX_GOALS + 1)
        x, y = (np.exp(np.log(lam)[:, None] * g - _LOG_FACT) for lam in (lam_h, lam_a))
        grid = x[:, :, None] * y[:, None, :]
        grid[:, 0, 0] *= np.maximum(1 - lam_h * lam_a * rho, 0)
        grid[:, 0, 1] *= np.maximum(1 + lam_h * rho, 0)
        grid[:, 1, 0] *= np.maximum(1 + lam_a * rho, 0)
        grid[:, 1, 1] *= max(1 - rho, 0)
        pmf = grid.reshape(n, -1)
    out = []
    for cells in _CELLS:
        cum = np.cumsum(pmf[:, cells], axis=1)
        pick = (cum <= (rng.random(n) * cum[:, -1])[:, None]).sum(axis=1)
        cell = cells[np.minimum(pick, len(cells) - 1)]
        out.append((_I[cell], _J[cell]))
    return out


def _fates(key: np.ndarray) -> np.ndarray:
    """(outcomes, teams, sims): who is champion, in the top four, relegated."""
    n = len(key)
    fourth, last_safe = max(n - TOP, 0), min(BOTTOM, n) - 1
    cut = np.partition(key, sorted({fourth, last_safe, n - 1}), axis=0)
    return np.stack([key >= cut[n - 1], key >= cut[fourth], key <= cut[last_safe]])


def match_importance(seasons: SimulatedSeasons) -> list[MatchImportance]:
    """One entry for each match kept by ``play_out``."""
    s = seasons
    n = s.points.shape[1]
    key = order_key(s.points, s.diff, s.goals) + tie_split(s.points.shape, s.rng)
    now = _fates(key).mean(axis=2).T
    out = []
    for k, (h, a, x, y, source) in sorted(s.kept.items()):
        rng = np.random.default_rng([SCORE_SEED, k])
        own = (x > y, x == y, x < y)
        before = [key[i] - order_key(3 * w + own[1], d, g)
                  for i, w, d, g in ((h, own[0], x - y, x), (a, own[2], y - x, y))]
        fates = []
        for r, (i, j) in enumerate(_scores_given_result(source, s.rho, n, rng)):
            i, j = np.where(own[r], x, i), np.where(own[r], y, j)  # keep the season's own score
            swapped = key.copy()
            swapped[h] = before[0] + order_key((3, 1, 0)[r], i - j, i)
            swapped[a] = before[1] + order_key((0, 1, 3)[r], j - i, j)
            fates.append(_fates(swapped))
        changed = ((fates[0] != fates[1]) | (fates[1] != fates[2])).any(axis=1)
        chances = np.stack([f.mean(axis=2).T for f in fates], axis=1)
        by_sorting = np.stack([f[:, :, w].mean(axis=2).T if w.any() else np.full(now.shape, np.nan)
                               for f, w in zip(fates, own, strict=True)], axis=1)
        out.append(MatchImportance(k, h, a, changed, chances, by_sorting, now))
    return out


def importance(model: ScoreModel, played: pd.DataFrame, remaining: pd.DataFrame,
               fixtures: Sequence[int], *, adjustments: dict[str, int] | None = None,
               strength_sd: float = STRENGTH_SD, n_sims: int = N_SIMS,
               seed: int = 20261224) -> tuple[list[str], list[MatchImportance]]:
    """Club ids and one entry per row number of ``remaining`` in ``fixtures``. With the same inputs
    and seed, the chances before each match are the ones ``simulate`` returns."""
    s = play_out(model, played, remaining, adjustments=adjustments, strength_sd=strength_sd,
                 n_sims=n_sims, seed=seed, keep=set(fixtures))
    return s.team_ids, match_importance(s)


def ranked(matches: Sequence[MatchImportance]) -> list[tuple[int | None, MatchImportance]]:
    """Most decisive first. A match shares the rank of the first match above it that it cannot be
    told apart from; matches that almost never decide anything get no rank."""
    out: list[tuple[int | None, MatchImportance]] = []
    lead, lead_rank = None, None
    for i, m in enumerate(sorted(matches, key=lambda m: (-m.decides, m.fixture)), 1):
        if m.decides < MIN_SHARE:
            out.append((None, m))
            continue
        if lead is None or _apart(lead, m):
            lead, lead_rank = m, i
        out.append((lead_rank, m))
    return out


def _apart(a: MatchImportance, b: MatchImportance) -> bool:
    gap = a.changed.any(axis=0).astype(float) - b.changed.any(axis=0)
    return gap.mean() > TIE_Z * gap.std() / np.sqrt(len(gap))
