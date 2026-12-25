"""Synthetic checks for scripts/review_past_forecasts.py (no real data)."""

import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from notadegen.evaluation.walkforward import TEAM_BINS, TOTAL_BINS

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def rv():
    spec = importlib.util.spec_from_file_location(
        "review_past_forecasts", ROOT / "scripts" / "review_past_forecasts.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _preds(n: int, weeks: int, model="poisson", seed=0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    ph = rng.uniform(0.2, 0.7, n)
    pdw = np.full(n, 0.25)
    pa = 1 - ph - pdw
    ko = pd.Timestamp("2025-08-16", tz="UTC") + pd.to_timedelta(
        np.arange(n) % weeks * 7, unit="D")
    df = pd.DataFrame({
        "model": model, "model_version": "v", "source": "retro", "split": "s",
        "fixture_id": [f"f{i:04d}" for i in range(n)], "kickoff_utc": ko,
        "season": "2025/26", "home": [f"H{i % 5}" for i in range(n)],
        "away": [f"A{i % 7}" for i in range(n)],
        "p_home": ph, "p_draw": pdw, "p_away": pa, "exp_home": 1.5, "exp_away": 1.2,
        "p_over_2_5": 0.5, "p_btts": 0.5, "p_score_actual": 0.08,
        "fthg": rng.integers(0, 4, n), "ftag": rng.integers(0, 3, n)})
    for k in range(TOTAL_BINS):
        df[f"p_total_{k}"] = 1 / TOTAL_BINS
    for k in range(TEAM_BINS):
        df[f"p_hg_{k}"] = df[f"p_ag_{k}"] = 1 / TEAM_BINS
    return df


def test_market_probs_devig_and_pinnacle_first(rv, tmp_path):
    ms = pd.DataFrame({
        "fixture_id": ["a", "b", "c"], "match_date": ["2025-05-25", "2025-05-25", "2025-08-15"],
        "odds_1x2_close_pinnacle_home": [2.0, None, 2.0],
        "odds_1x2_close_pinnacle_draw": [3.5, None, 3.5],
        "odds_1x2_close_pinnacle_away": [4.0, None, 4.0],
        "odds_1x2_close_avg_home": [1.9, 2.5, 1.9], "odds_1x2_close_avg_draw": [3.4, 3.2, 3.4],
        "odds_1x2_close_avg_away": [3.8, 2.9, 3.8]})
    path = tmp_path / "ms.csv"
    ms.to_csv(path, index=False)
    m = rv.market_probs(path).set_index("fixture_id")
    assert m.loc["a", "mkt_book"] == "pinnacle" and m.loc["b", "mkt_book"] == "avg"
    assert m.loc["c", "mkt_book"] == "avg"  # the source calls its Pinnacle odds unreliable by then
    np.testing.assert_allclose(m[["mkt_home", "mkt_draw", "mkt_away"]].sum(axis=1), 1.0)
    assert m.loc["a", "mkt_overround"] == pytest.approx(1 / 2 + 1 / 3.5 + 1 / 4)


def test_diagnose_suppresses_intervals_for_few_weeks(rv):
    d = rv.diagnose(_preds(20, weeks=2), None)
    assert d["n"] == 20 and d["n_weeks"] == 2
    assert d["logloss_1x2"]["ci95"] is None and d["hit_rate"]["ci95"] is None
    big = rv.diagnose(_preds(400, weeks=38), _preds(400, weeks=38, model="naive", seed=1))
    assert big["logloss_1x2"]["ci95"] is not None
    assert "logloss_1x2_vs_naive" in big
    assert sum(b["n"] for b in big["favourite_bands"]) == 400


def test_market_comparison_identical_probs(rv):
    p = _preds(200, weeks=20)
    mkt = pd.DataFrame({"fixture_id": p["fixture_id"], "mkt_home": p["p_home"],
                        "mkt_draw": p["p_draw"], "mkt_away": p["p_away"],
                        "mkt_overround": 1.05, "mkt_book": "pinnacle",
                        "odds_home": 1 / p["p_home"], "odds_draw": 1 / p["p_draw"],
                        "odds_away": 1 / p["p_away"]})
    r = rv.market_comparison(p, mkt)
    assert r["n"] == 200
    assert r["logloss_model_minus_market"]["mean"] == pytest.approx(0.0, abs=1e-9)
    assert "disagreements" not in r  # no outcome is 5 points above the market


def test_in_window_bounds_are_inclusive(rv):
    p = _preds(4, weeks=4)  # kickoffs on 16, 23 and 30 August and 6 September 2025
    assert len(rv.in_window(p, "2025-08-23", "2025-08-30")) == 2
    assert len(rv.in_window(p, None, "2025-08-16")) == 1
    assert len(rv.in_window(p, "2025-08-23", None)) == 3
    assert rv.in_window(p, "2026-01-01", None).empty
