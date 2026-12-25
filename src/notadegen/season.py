"""Season simulator: play the rest of a league season many times and count where clubs finish.

Each simulated season starts from the real table and draws a score for every remaining fixture.
Two things are uncertain: the scores themselves, and how good the clubs really are. The second is
covered by shifting every club's attack and defence by a normal amount (``strength_sd``, on the
log-goal scale) that stays fixed within one simulated season. Without it the chances are too
extreme, because a rating error would never persist from match to match.

``strength_sd`` was chosen on past seasons only (docs/season_simulator.md). Positions follow the
Premier League rule: points, goal difference, goals scored. Clubs still level are split at random,
standing in for head-to-head records and play-offs.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass

import numpy as np
import pandas as pd

from notadegen.models.base import MAX_GOALS, ScoreModel
from notadegen.models.goals import GoalModel

N_SIMS = 10_000
STRENGTH_SD = 0.15
TOP, BOTTOM = 4, 3


@dataclass(frozen=True)
class SeasonForecast:
    team_ids: list[str]
    positions: np.ndarray  # (teams, positions): share of simulated seasons, column 0 = first
    mean_points: np.ndarray
    points_range: np.ndarray  # (teams, 2): 10th and 90th percentile

    @property
    def champion(self) -> np.ndarray:
        return self.positions[:, 0]

    @property
    def top_four(self) -> np.ndarray:
        return self.positions[:, :TOP].sum(axis=1)

    @property
    def relegated(self) -> np.ndarray:
        return self.positions[:, -BOTTOM:].sum(axis=1)


def league_table(played: pd.DataFrame, team_ids: list[str],
                 adjustments: dict[str, int] | None = None) -> np.ndarray:
    """(teams, 3) integers: points, goal difference, goals scored."""
    idx = {t: i for i, t in enumerate(team_ids)}
    out = np.zeros((len(team_ids), 3), np.int64)
    for r in played.itertuples():
        h, a, x, y = idx[r.home_team_id], idx[r.away_team_id], int(r.fthg), int(r.ftag)
        out[h] += (3 * (x > y) + (x == y), x - y, x)
        out[a] += (3 * (y > x) + (x == y), y - x, y)
    for team, points in (adjustments or {}).items():
        out[idx[team], 0] += points
    return out


def order_key(points, diff, goals):
    """One number per club that sorts by points, then goal difference, then goals."""
    return points * 1e6 + diff * 1e3 + goals


def tie_split(shape: tuple[int, ...], rng: np.random.Generator) -> np.ndarray:
    return rng.random(shape) * 0.5


def rank(points: np.ndarray, diff: np.ndarray, goals: np.ndarray,
         rng: np.random.Generator) -> np.ndarray:
    """Position (0 = first) of every club in every simulated season; arrays are (teams, sims)."""
    key = order_key(points, diff, goals) + tie_split(points.shape, rng)
    return (-key).argsort(axis=0, kind="stable").argsort(axis=0, kind="stable")


def _draw_scores(lam_h: np.ndarray, lam_a: np.ndarray, rho: float,
                 rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    """Scores from the Dixon-Coles distribution, by accepting Poisson draws in proportion to tau."""
    x, y = rng.poisson(lam_h), rng.poisson(lam_a)
    if rho == 0:
        return x, y
    top = np.maximum.reduce([1 - lam_h * lam_a * rho, 1 + lam_h * rho, 1 + lam_a * rho,
                             np.full(len(lam_h), 1 - rho), np.ones(len(lam_h))])
    todo = np.arange(len(lam_h))
    while len(todo):
        lh, la, i, j = lam_h[todo], lam_a[todo], x[todo], y[todo]
        tau = np.ones(len(todo))
        tau = np.where((i == 0) & (j == 0), 1 - lh * la * rho, tau)
        tau = np.where((i == 0) & (j == 1), 1 + lh * rho, tau)
        tau = np.where((i == 1) & (j == 0), 1 + la * rho, tau)
        tau = np.where((i == 1) & (j == 1), 1 - rho, tau)
        todo = todo[rng.random(len(todo)) * top[todo] >= tau]
        x[todo], y[todo] = rng.poisson(lam_h[todo]), rng.poisson(lam_a[todo])
    return x, y


@dataclass
class SimulatedSeasons:
    """Every simulated season before ranking. ``kept`` holds, for the requested rows of
    ``remaining``: home and away club index, both scores, and the scoring rates (or the score grid)
    they were drawn from."""

    team_ids: list[str]
    points: np.ndarray  # these three are (teams, sims)
    diff: np.ndarray
    goals: np.ndarray
    rho: float
    kept: dict[int, tuple]
    rng: np.random.Generator  # as left by the scores; the tie split comes next


def simulate(model: ScoreModel, played: pd.DataFrame, remaining: pd.DataFrame, *,
             adjustments: dict[str, int] | None = None, strength_sd: float = STRENGTH_SD,
             n_sims: int = N_SIMS, seed: int = 20261224) -> SeasonForecast:
    """``played`` and ``remaining`` hold one season. The model must already be fitted on results
    known at the forecast time."""
    s = play_out(model, played, remaining, adjustments=adjustments, strength_sd=strength_sd,
                 n_sims=n_sims, seed=seed)
    place = rank(s.points, s.diff, s.goals, s.rng)
    positions = np.stack([np.bincount(p, minlength=len(place)) for p in place]) / n_sims
    return SeasonForecast(s.team_ids, positions, s.points.mean(axis=1),
                          np.percentile(s.points, [10, 90], axis=1).T)


def play_out(model: ScoreModel, played: pd.DataFrame, remaining: pd.DataFrame, *,
             adjustments: dict[str, int] | None = None, strength_sd: float = STRENGTH_SD,
             n_sims: int = N_SIMS, seed: int = 20261224,
             keep: Collection[int] = ()) -> SimulatedSeasons:
    """The seasons behind ``simulate``. ``keep`` never changes the draws."""
    fixtures = pd.concat([played, remaining])
    team_ids = sorted(set(fixtures["home_team_id"]) | set(fixtures["away_team_id"]))
    n = len(team_ids)
    if fixtures.duplicated(["home_team_id", "away_team_id"]).any() or len(fixtures) != n * (n - 1):
        raise ValueError(f"a season of {n} clubs needs every pairing once, got {len(fixtures)}")
    idx = {t: i for i, t in enumerate(team_ids)}
    rng = np.random.default_rng(seed)
    start = league_table(played, team_ids, adjustments)
    pts, diff, goals = (np.repeat(start[:, [k]], n_sims, axis=1) for k in range(3))
    rho, kept = 0.0, {}
    if len(remaining):
        blind = remaining.drop(columns=["fthg", "ftag"], errors="ignore")
        if isinstance(model, GoalModel):
            lam_h, lam_a = model.rates(blind)
            rho = model.params["rho"]
            attack, defence = rng.normal(0, strength_sd, (2, n, n_sims))
        else:
            grids = model.predict_matrix(blind)
        for k, (home, away) in enumerate(zip(remaining["home_team_id"],
                                             remaining["away_team_id"], strict=True)):
            h, a = idx[home], idx[away]
            if isinstance(model, GoalModel):
                source = (lam_h[k] * np.exp(attack[h] - defence[a]),
                          lam_a[k] * np.exp(attack[a] - defence[h]))
                x, y = _draw_scores(*source, rho, rng)
            else:
                source = grids[k]
                cell = rng.choice(source.size, n_sims, p=source.ravel())
                x, y = np.divmod(cell, MAX_GOALS + 1)
            pts[h] += 3 * (x > y) + (x == y)
            pts[a] += 3 * (y > x) + (x == y)
            diff[h] += x - y
            diff[a] += y - x
            goals[h] += x
            goals[a] += y
            if k in keep:
                kept[k] = (h, a, x, y, source)
    return SimulatedSeasons(team_ids, pts, diff, goals, rho, kept, rng)
