"""Chronological walk-forward forecasting with explicit availability checks.

For each target fixture the forecast cut-off is ``kickoff - horizon``. Models are refitted at
anchors on a daily grid (00:00 UTC on the forecast day, never later than any cut-off they serve),
using only played matches whose results were available before the anchor under the given
availability policy. Every fit asserts this; a violation raises ``LookaheadError``.

All models forecast the identical fixture set. A model that cannot fit records an abstention
(never a silent drop).
"""

from __future__ import annotations

from datetime import timedelta

import numpy as np
import pandas as pd

from notadegen.availability import RETRO_V1, AvailabilityPolicy, assert_available, forecast_time_for
from notadegen.matches import available_before, played
from notadegen.models import build_model
from notadegen.models.base import markets
from notadegen.snapshots import LookaheadError

TOTAL_BINS = 8  # 0..6, 7+
TEAM_BINS = 6  # 0..4, 5+


def add_forecast_times(df: pd.DataFrame, horizon: timedelta) -> pd.DataFrame:
    ft = [forecast_time_for(None if pd.isna(k) else k.to_pydatetime(), d, tz, horizon)
          for k, d, tz in zip(df["kickoff_utc"], df["kickoff_date_local"], df["kickoff_tz"],
                              strict=True)]
    out = df.copy()
    out["forecast_time_utc"] = pd.to_datetime(ft, utc=True)
    out["anchor_utc"] = out["forecast_time_utc"].dt.floor("D")
    return out


def _binned(dist: np.ndarray, nbins: int) -> np.ndarray:
    out = dist[:, :nbins].copy()
    out[:, nbins - 1] = dist[:, nbins - 1:].sum(axis=1)
    return out


def prediction_rows(model_name: str, targets: pd.DataFrame, m: np.ndarray) -> pd.DataFrame:
    mk = markets(m)
    out = pd.DataFrame({
        "model": model_name, "fixture_id": targets["fixture_id"].to_numpy(),
        "p_home": mk.p_home, "p_draw": mk.p_draw, "p_away": mk.p_away,
        "exp_home": mk.exp_home, "exp_away": mk.exp_away,
        "p_over_1_5": mk.over(1.5), "p_over_2_5": mk.over(2.5), "p_over_3_5": mk.over(3.5),
        "p_btts": mk.p_btts,
    })
    tot = _binned(mk.total, TOTAL_BINS)
    hg, ag = _binned(mk.home_goals, TEAM_BINS), _binned(mk.away_goals, TEAM_BINS)
    for k in range(TOTAL_BINS):
        out[f"p_total_{k}"] = tot[:, k]
    for k in range(TEAM_BINS):
        out[f"p_hg_{k}"] = hg[:, k]
        out[f"p_ag_{k}"] = ag[:, k]
    if "fthg" in targets and targets["fthg"].notna().all():
        g = m.shape[1] - 1
        x = np.clip(targets["fthg"].to_numpy(int), 0, g)
        y = np.clip(targets["ftag"].to_numpy(int), 0, g)
        out["p_score_actual"] = m[np.arange(len(m)), x, y]
    return out


def anchor_batches(df: pd.DataFrame, eval_seasons: list[str], *, horizon: timedelta,
                   policy: AvailabilityPolicy):
    """Yield (anchor, targets at that anchor, training rows, all targets), asserting that no
    training row became available at or after the anchor and no target is in its training set."""
    if policy.mode != "retrospective":
        raise ValueError("walk-forward backtests use a retrospective availability policy")
    targets = add_forecast_times(played(df[df["season"].isin(eval_seasons)]), horizon)
    for anchor in sorted(targets["anchor_utc"].unique()):
        tgt = targets[targets["anchor_utc"] == anchor]
        train = available_before(df, anchor)
        assert_available(train["result_available_utc"], anchor)
        if not (tgt["forecast_time_utc"] >= anchor).all():
            raise LookaheadError("anchor after a forecast cut-off")
        kick = tgt["kickoff_utc"].dropna()
        if (kick <= anchor).any():
            raise LookaheadError("target kicked off before its model anchor")
        if tgt["fixture_id"].isin(train["fixture_id"]).any():
            raise LookaheadError("a target fixture is in its own training set")
        yield anchor, tgt, train, targets


def walk_forward(
    df: pd.DataFrame,
    model_cfgs: list[dict],
    eval_seasons: list[str],
    *,
    horizon: timedelta = timedelta(hours=24),
    policy: AvailabilityPolicy = RETRO_V1,
    progress: bool = False,
) -> pd.DataFrame:
    out = []
    targets = None
    for i, (anchor, tgt, train, all_targets) in enumerate(
            anchor_batches(df, eval_seasons, horizon=horizon, policy=policy)):
        targets = all_targets
        for cfg in model_cfgs:
            name = cfg.get("label", cfg["model"])
            model = build_model({k: v for k, v in cfg.items() if k != "label"})
            try:
                model.fit(train, anchor)
                # Models never see the targets' outcomes, even by accident.
                blind = tgt.drop(columns=["fthg", "ftag", "status", "result_available_utc"])
                rows = prediction_rows(name, tgt, model.predict_matrix(blind))
                rows["abstained"] = False
                rows["abstain_reason"] = None
            except (ValueError, FloatingPointError) as exc:  # incl. Convergence/InvalidDistribution
                rows = pd.DataFrame({"model": name, "fixture_id": tgt["fixture_id"].to_numpy(),
                                     "abstained": True, "abstain_reason": str(exc)})
            rows["n_train"] = len(train)
            out.append(rows)
        if progress and i % 100 == 0:
            print(f"  anchor {i} {anchor}")
    if targets is None:
        raise ValueError(f"no played fixtures in {eval_seasons}")
    preds = pd.concat(out, ignore_index=True)
    meta = targets[["fixture_id", "season", "kickoff_utc", "forecast_time_utc", "anchor_utc",
                    "home", "away", "home_team_id", "away_team_id", "fthg", "ftag"]]
    return preds.merge(meta, on="fixture_id", how="left")
