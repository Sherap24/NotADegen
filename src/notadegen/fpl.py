"""Fixture ratings for the FPL picks page: how many goals each club should score in its coming
matches, and how likely it is to keep a clean sheet.

The match model does this part. Players, prices and injuries are not modelled: they come from
published reports (docs/fpl_picks.md) and never enter a forecast.
"""

from __future__ import annotations

import pandas as pd

from notadegen.matches import available_before
from notadegen.models import build_model
from notadegen.prospective import Inputs

DAYS_AHEAD = 45  # enough for five matches per club, even across a cup or winter break
NOT_ON = ("postponed", "cancelled", "suspended")


def fixture_ratings(inputs: Inputs, model_config: dict) -> list[dict]:
    """Coming matches in kickoff order, rated from the results known at ``inputs.as_of``."""
    if inputs.errors:
        raise ValueError("; ".join(inputs.errors))
    now = pd.Timestamp(inputs.as_of)
    f = inputs.frame
    f = f[(f["season"] == f["season"].max()) & f["fthg"].isna() & ~f["status"].isin(NOT_ON)
          & (f["kickoff_utc"] > now) & (f["kickoff_utc"] <= now + pd.Timedelta(days=DAYS_AHEAD))]
    f = f.sort_values(["kickoff_utc", "fixture_id"]).drop(columns=["fthg", "ftag"])
    if f.empty:
        return []
    grids = build_model(model_config).fit(available_before(inputs.frame, now), now) \
        .predict_matrix(f)
    goals = range(grids.shape[1])
    return [{"kickoff_utc": r.kickoff_utc.isoformat(), "home": r.home, "away": r.away,
             "goals": [round(float(g.sum(axis=1) @ goals), 2),
                       round(float(g.sum(axis=0) @ goals), 2)],
             "clean_sheet": [round(float(g[:, 0].sum()), 3), round(float(g[0].sum()), 3)]}
            for r, g in zip(f.itertuples(), grids, strict=True)]
