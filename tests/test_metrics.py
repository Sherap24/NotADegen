import numpy as np
import pandas as pd

from notadegen.evaluation.metrics import bootstrap, calibration, per_match_losses, summarize
from notadegen.evaluation.walkforward import TEAM_BINS, TOTAL_BINS, walk_forward


def _row(ph, pd_, pa, hg, ag):
    r = {"p_home": ph, "p_draw": pd_, "p_away": pa, "fthg": hg, "ftag": ag,
         "p_over_2_5": 0.5, "p_btts": 0.5, "p_score_actual": 0.1}
    for k in range(TOTAL_BINS):
        r[f"p_total_{k}"] = 1 / TOTAL_BINS
    for k in range(TEAM_BINS):
        r[f"p_hg_{k}"] = r[f"p_ag_{k}"] = 1 / TEAM_BINS
    return r


def test_known_scores():
    p = pd.DataFrame([_row(1 / 3, 1 / 3, 1 / 3, 2, 1), _row(0.5, 0.3, 0.2, 0, 0)])
    L = per_match_losses(p)
    np.testing.assert_allclose(L["logloss_1x2"], [np.log(3), -np.log(0.3)])
    np.testing.assert_allclose(L["brier_1x2"][1], 0.5**2 + 0.7**2 + 0.2**2)
    # RPS for a draw with (0.5, 0.3, 0.2): cumulative (0.5, 0.8) vs (0, 1)
    np.testing.assert_allclose(L["rps_1x2"][1], 0.5 * (0.5**2 + 0.2**2))
    np.testing.assert_allclose(L["logloss_total"], np.log(TOTAL_BINS))


def test_bootstrap_interval_contains_mean():
    rng = np.random.default_rng(0)
    v = rng.normal(1.0, 0.5, 2000)
    lo, hi = bootstrap(v, np.repeat(np.arange(200), 10), n_boot=300)
    assert lo < v.mean() < hi and hi - lo < 0.2


def test_calibration_of_calibrated_forecasts():
    rng = np.random.default_rng(1)
    p = rng.uniform(0.05, 0.95, 20000)
    obs = (rng.uniform(size=p.size) < p).astype(float)
    c = calibration(p, obs)
    assert c["ece"] < 0.02
    assert abs(c["slope"] - 1) < 0.1 and abs(c["intercept"]) < 0.1


def test_summary_compares_identical_fixtures(synthetic_league):
    preds = walk_forward(synthetic_league, [{"model": "naive"}, {"model": "poisson"}],
                         ["2031/32", "2032/33"])
    s = summarize(preds, n_boot=50)
    ok = preds[~preds["abstained"]]
    both = set(ok.loc[ok["model"] == "naive", "fixture_id"]) & set(
        ok.loc[ok["model"] == "poisson", "fixture_id"])
    assert s["n_fixtures"] == len(both)
    assert set(s["models"]) == {"naive", "poisson"}
    assert "diff_vs_naive" in s["models"]["poisson"]["logloss_1x2"]
    assert "diff_vs_naive" not in s["models"]["naive"]["logloss_1x2"]


def test_fully_abstained_model_is_reported_not_dropped(synthetic_league):
    preds = walk_forward(synthetic_league, [{"model": "naive"}, {"model": "poisson"}],
                         ["2032/33"])
    ghost = preds[preds["model"] == "naive"].copy()
    ghost["model"], ghost["abstained"] = "ghost", True
    ghost["abstain_reason"] = "needs a missing file"
    s = summarize(pd.concat([preds, ghost], ignore_index=True), n_boot=20)
    assert "ghost" not in s["models"]
    assert s["abstentions"]["ghost"] == ghost["fixture_id"].nunique()
    assert "missing file" in s["excluded_models"]["ghost"]
