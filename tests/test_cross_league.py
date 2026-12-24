"""Cross-league experiment: availability of every feature and training row (synthetic data)."""

import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from conftest import make_synthetic_league

SCRIPT = Path(__file__).parents[1] / "scripts" / "experiment_cross_league.py"
spec = importlib.util.spec_from_file_location("experiment_cross_league", SCRIPT)
x = importlib.util.module_from_spec(spec)
spec.loader.exec_module(x)

SEASON = "2032/33"


def leagues() -> pd.DataFrame:
    frames = []
    for i, code in enumerate((x.PL, "xx.1")):
        df = make_synthetic_league(n_teams=8, seasons=3, seed=i).assign(league=code)
        for c in ("fixture_id", "home_team_id", "away_team_id"):
            df[c] = code + df[c]
        frames.append(df)
    return pd.concat(frames, ignore_index=True)


def altered(df: pd.DataFrame, cutoff: pd.Timestamp) -> pd.DataFrame:
    late = df["result_available_utc"] >= cutoff
    assert late.any() and not late.all()
    out = df.copy()
    out.loc[late, "fthg"] = 9.0 - out.loc[late, "fthg"]
    out.loc[late, "ftag"] = 7.0
    return out


@pytest.mark.parametrize("pick", [0, 20, 50])
def test_results_at_or_after_the_anchor_change_no_feature(pick):
    df = leagues()
    feats = x.build_features(df)
    target = feats[(feats["league"] == x.PL) & (feats["season"] == SEASON)].iloc[pick]
    changed = x.build_features(altered(df, target["anchor_utc"]))
    # every row, in either league, whose anchor is not later
    seen = feats["anchor_utc"] <= target["anchor_utc"]
    pd.testing.assert_frame_equal(feats.loc[seen, x.FEATURES], changed.loc[seen, x.FEATURES])
    # and earlier results do matter, so the check above is not empty
    early = df["result_available_utc"] < target["anchor_utc"]
    other = x.build_features(df.assign(fthg=df["fthg"].where(~early, df["fthg"] + 1)))
    assert not np.allclose(other.loc[target.name, x.FEATURES].astype(float),
                           target[x.FEATURES].astype(float))


def test_result_available_exactly_at_the_anchor_is_not_used():
    df = leagues()
    feats = x.build_features(df)
    target = feats[(feats["league"] == x.PL) & (feats["season"] == SEASON)].iloc[10]
    prev = df.index[(df["league"] == x.PL)
                    & (df["result_available_utc"] < target["anchor_utc"])][-1]
    df.loc[prev, "result_available_utc"] = target["anchor_utc"]
    at = x.build_features(df).loc[target.name, x.FEATURES]
    gone = x.build_features(df.drop(index=prev).reset_index(drop=True))
    gone = gone[gone["fixture_id"] == target["fixture_id"]].iloc[0][x.FEATURES]
    np.testing.assert_array_equal(at.astype(float), gone.astype(float))


def test_training_rows_are_available_before_the_season_starts():
    feats = x.build_features(leagues())
    both, target, as_of = x.split_season(feats, SEASON, pl_only=False)
    pl, _, _ = x.split_season(feats, SEASON, pl_only=True)
    assert (both["result_available_utc"] < as_of).all() and as_of == target["anchor_utc"].min()
    assert set(both["league"]) == {x.PL, "xx.1"} and set(pl["league"]) == {x.PL}
    assert set(both["season"]) == {"2031/32"}  # the first season only warms up


def test_forecasts_ignore_later_results_end_to_end(monkeypatch):
    pytest.importorskip("sklearn")
    df = leagues()
    feats = x.build_features(df)
    target = feats[(feats["league"] == x.PL) & (feats["season"] == SEASON)].iloc[5]
    changed = x.build_features(altered(df, target["anchor_utc"]))
    for name in x.CANDIDATES:
        a, b = (x.grid_forecasts(f, name, [SEASON])[SEASON] for f in (feats, changed))
        for setting in a:
            np.testing.assert_allclose(a[setting].sum(axis=1), 1)
            np.testing.assert_array_equal(a[setting][:6], b[setting][:6])


def test_losses_match_hand_values():
    got = x.losses(np.array([[0.5, 0.3, 0.2]]), np.array([2]))
    assert got["log loss"][0] == pytest.approx(-np.log(0.2))
    assert got["RPS"][0] == pytest.approx((0.25 + 0.64) / 2)
    assert got["Brier"][0] == pytest.approx(0.25 + 0.09 + 0.64)


def test_validation_rule_needs_both_conditions():
    mean = {"trees_multi": 0.97, "trees_pl": 0.98, "average v4": 0.98}
    assert x.rule_met({"mean": mean, "primary": [-0.01, -0.02, -0.001]})
    assert not x.rule_met({"mean": mean, "primary": [-0.01, -0.02, 0.001]})
    assert not x.rule_met({"mean": {**mean, "trees_pl": 0.96}, "primary": [-0.01, -0.02, -0.001]})
