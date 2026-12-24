"""Equal-weight average of several score models.

The full score matrices are averaged, so every market still comes from one coherent distribution
and each probability is the plain mean of the members' probabilities. There are no weights to tune.
If any member cannot forecast, the average does not either.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from notadegen.models.base import ScoreModel, validate_matrix


class AverageModel(ScoreModel):
    name = "average"

    def __init__(self, members: list[ScoreModel]):
        if len(members) < 2:
            raise ValueError("an average needs at least two models")
        self.members = members

    def config(self) -> dict:
        return {"model": self.name, "members": [m.config() for m in self.members]}

    def fit(self, train: pd.DataFrame, as_of: pd.Timestamp) -> AverageModel:
        for m in self.members:
            m.fit(train, as_of)
        return self

    def predict_matrix(self, fixtures: pd.DataFrame) -> np.ndarray:
        return validate_matrix(np.mean([m.predict_matrix(fixtures) for m in self.members], axis=0))
