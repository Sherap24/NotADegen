"""Naive baseline: the league's recent empirical score distribution, the same for every fixture.

Joint score frequencies from the last ``window_days``, smoothed toward the independent Poisson
product of the league's home and away scoring rates (``smoothing`` pseudo-matches). It knows home
advantage and the league's scoring level but nothing about the teams.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

from notadegen.models.base import MAX_GOALS, ScoreModel, match_dates, normalize, poisson_matrix


@dataclass(frozen=True)
class NaiveConfig:
    window_days: int = 3 * 365
    smoothing: float = 20.0


class NaiveModel(ScoreModel):
    name = "naive"

    def __init__(self, cfg: NaiveConfig | None = None, **kw):
        self.cfg = cfg or NaiveConfig(**kw)
        self.matrix: np.ndarray | None = None

    def config(self) -> dict:
        return {"model": self.name, **asdict(self.cfg)}

    def fit(self, train: pd.DataFrame, as_of: pd.Timestamp) -> NaiveModel:
        tr = train[match_dates(train) >= as_of - pd.Timedelta(days=self.cfg.window_days)]
        if len(tr) < 50:
            raise ValueError(f"too little training data ({len(tr)} matches)")
        g = MAX_GOALS + 1
        x = np.clip(tr["fthg"].to_numpy(int), 0, MAX_GOALS)
        y = np.clip(tr["ftag"].to_numpy(int), 0, MAX_GOALS)
        counts = np.zeros((g, g))
        np.add.at(counts, (x, y), 1.0)
        base = poisson_matrix(np.array([x.mean()]), np.array([y.mean()]))[0]
        self.matrix = normalize((counts + self.cfg.smoothing * base)[None])[0]
        return self

    def predict_matrix(self, fixtures: pd.DataFrame) -> np.ndarray:
        if self.matrix is None:
            raise RuntimeError("model not fitted")
        return np.repeat(self.matrix[None], len(fixtures), axis=0)
