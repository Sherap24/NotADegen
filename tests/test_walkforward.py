"""Walk-forward leakage guards, on a synthetic league."""

from datetime import timedelta

import numpy as np
import pandas as pd
import pytest

from notadegen.availability import PROSPECTIVE_V1
from notadegen.evaluation import walkforward as wf
from notadegen.snapshots import LookaheadError

MODELS = [{"model": "naive"}, {"model": "poisson"}, {"model": "dixon_coles"}, {"model": "elo"}]


def test_every_forecast_uses_only_earlier_results(synthetic_league):
    df = synthetic_league
    preds = wf.walk_forward(df, MODELS, ["2032/33"])
    assert set(preds["model"]) == {m["model"] for m in MODELS}
    assert not preds["abstained"].any()
    assert (preds["anchor_utc"] <= preds["forecast_time_utc"]).all()
    assert (preds["forecast_time_utc"] == preds["kickoff_utc"] - pd.Timedelta(hours=24)).all()
    for _, r in preds.drop_duplicates("fixture_id").iterrows():
        expected = ((df["result_available_utc"] < r["anchor_utc"]) & df["fthg"].notna()).sum()
        assert r["n_train"] == expected


def test_future_results_cannot_change_a_forecast(synthetic_league):
    df = synthetic_league
    base = wf.walk_forward(df, MODELS, ["2032/33"])
    target = base[base["model"] == "dixon_coles"].iloc[10]
    tampered = df.copy()
    future = tampered["kickoff_utc"] >= target["forecast_time_utc"]
    tampered.loc[future, "fthg"] = 9.0
    tampered.loc[future, "ftag"] = 0.0
    again = wf.walk_forward(tampered, MODELS, ["2032/33"])
    cols = ["p_home", "p_draw", "p_away", "exp_home", "exp_away", "p_btts"]
    for m in MODELS:
        a = base[(base["model"] == m["model"]) & (base["fixture_id"] == target["fixture_id"])]
        b = again[(again["model"] == m["model"]) & (again["fixture_id"] == target["fixture_id"])]
        np.testing.assert_allclose(a[cols].to_numpy(), b[cols].to_numpy(), rtol=0, atol=1e-12)


def test_leaky_training_view_is_caught(synthetic_league, monkeypatch):
    monkeypatch.setattr(wf, "available_before", lambda df, cutoff: wf.played(df))
    with pytest.raises(LookaheadError):
        wf.walk_forward(synthetic_league, [{"model": "naive"}], ["2032/33"])


def test_result_published_after_the_anchor_is_excluded(synthetic_league):
    df = synthetic_league
    first = wf.walk_forward(df, [{"model": "naive"}], ["2032/33"]).iloc[0]
    anchor = first["anchor_utc"]
    # A match that kicked off one hour before the anchor is not final until after it.
    late = df.iloc[[0]].copy()
    late["fixture_id"] = "fixture:late"
    late["kickoff_utc"] = anchor - pd.Timedelta(hours=1)
    late["result_available_utc"] = anchor + pd.Timedelta(hours=2)
    late["season"] = "2031/32"
    with_late = pd.concat([df, late], ignore_index=True)
    again = wf.walk_forward(with_late, [{"model": "naive"}], ["2032/33"])
    row = again[again["fixture_id"] == first["fixture_id"]].iloc[0]
    assert row["n_train"] == first["n_train"]


def test_prospective_policy_is_refused_for_backtests(synthetic_league):
    with pytest.raises(ValueError):
        wf.walk_forward(synthetic_league, [{"model": "naive"}], ["2032/33"], policy=PROSPECTIVE_V1)


def test_too_little_history_abstains_not_drops(synthetic_league):
    preds = wf.walk_forward(synthetic_league, [{"model": "poisson"}], ["2030/31"],
                            horizon=timedelta(hours=24))
    assert preds["abstained"].any()
    assert preds["fixture_id"].nunique() == 56
    assert preds.loc[preds["abstained"], "abstain_reason"].str.contains("too little").all()
