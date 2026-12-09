import numpy as np
import pandas as pd
import pytest
from scipy.optimize import check_grad

from notadegen.models import build_model
from notadegen.models.base import MAX_GOALS, markets, poisson_matrix
from notadegen.models.elo import EloModel
from notadegen.models.goals import GoalModel, GoalModelConfig


def _fixtures(df, n=5):
    return df.tail(n).reset_index(drop=True)


@pytest.mark.parametrize("name", ["naive", "poisson", "dixon_coles", "elo"])
def test_matrices_are_valid_and_markets_coherent(synthetic_league, name):
    df = synthetic_league
    as_of = df["result_available_utc"].iloc[-6] + pd.Timedelta(seconds=1)
    train = df[df["result_available_utc"] < as_of]
    m = build_model({"model": name}).fit(train, as_of).predict_matrix(_fixtures(df))
    assert m.shape == (5, MAX_GOALS + 1, MAX_GOALS + 1)
    assert np.all(m >= 0) and np.all(np.isfinite(m))
    np.testing.assert_allclose(m.sum(axis=(1, 2)), 1.0, atol=1e-12)
    mk = markets(m)
    np.testing.assert_allclose(mk.p_home + mk.p_draw + mk.p_away, 1.0, atol=1e-12)
    np.testing.assert_allclose(mk.total.sum(axis=1), 1.0, atol=1e-12)
    np.testing.assert_allclose(mk.over(2.5), mk.total[:, 3:].sum(axis=1), atol=1e-12)
    np.testing.assert_allclose(mk.p_btts, 1 - m[:, 0, :].sum(1) - m[:, :, 0].sum(1) + m[:, 0, 0],
                               atol=1e-12)
    np.testing.assert_allclose(mk.exp_home, (mk.home_goals * np.arange(MAX_GOALS + 1)).sum(1))


def test_poisson_matrix_is_stable_for_extreme_rates():
    m = poisson_matrix(np.array([1e-6, 8.0, 0.0001]), np.array([12.0, 1e-6, 0.0001]))
    assert np.all(np.isfinite(m))
    np.testing.assert_allclose(m.sum(axis=(1, 2)), 1.0)


@pytest.mark.parametrize("dc", [False, True])
def test_analytic_gradient_matches_numeric(synthetic_league, dc):
    df = synthetic_league
    teams = sorted(set(df["home_team_id"]))
    idx = {t: i for i, t in enumerate(teams)}
    n = len(teams)
    model = GoalModel(GoalModelConfig(dixon_coles=dc, ridge=1.5))
    f = model.objective(df["fthg"].to_numpy(), df["ftag"].to_numpy(),
                        df["home_team_id"].map(idx).to_numpy(),
                        df["away_team_id"].map(idx).to_numpy(),
                        np.linspace(0.3, 1, len(df)), n, np.full(n, 0.05), np.zeros(n))
    rng = np.random.default_rng(1)
    theta = rng.normal(0, 0.1, 2 + 2 * n + (1 if dc else 0))
    if dc:
        theta[-1] = -0.08
    err = check_grad(lambda t: f(t)[0], lambda t: f(t)[1], theta)
    assert err < 1e-3 * max(1.0, np.linalg.norm(f(theta)[1]))


def test_dixon_coles_with_zero_rho_equals_poisson(synthetic_league):
    df = synthetic_league
    as_of = df["result_available_utc"].max() + pd.Timedelta(seconds=1)
    dc = GoalModel(GoalModelConfig(dixon_coles=True)).fit(df, as_of)
    po = GoalModel(GoalModelConfig(dixon_coles=False)).fit(df, as_of)
    dc.params = {**po.params, "rho": 0.0}
    np.testing.assert_allclose(dc.predict_matrix(_fixtures(df)), po.predict_matrix(_fixtures(df)),
                               atol=1e-12)


def test_goal_model_recovers_team_order(synthetic_league):
    df = synthetic_league
    as_of = df["result_available_utc"].max() + pd.Timedelta(seconds=1)
    p = GoalModel(GoalModelConfig(half_life_days=None, ridge=0.5)).fit(df, as_of).params
    att = [p["attack"][f"team:{i:02d}"] for i in range(8)]
    assert np.corrcoef(att, np.arange(8))[0, 1] > 0.8
    assert p["hfa"] > 0


def test_unseen_team_gets_weak_prior(synthetic_league):
    df = synthetic_league
    as_of = df["result_available_utc"].max() + pd.Timedelta(seconds=1)
    model = GoalModel().fit(df, as_of)
    fx = pd.DataFrame({"home_team_id": ["team:new", "team:07"],
                       "away_team_id": ["team:07", "team:new"], "season": ["x", "x"]})
    lam_h, lam_a = model.rates(fx)
    assert lam_h[0] < lam_a[0] and lam_h[1] > lam_a[1]  # promoted side is the underdog both ways


def test_elo_ratings_follow_results(synthetic_league):
    df = synthetic_league
    as_of = df["result_available_utc"].max() + pd.Timedelta(seconds=1)
    elo = EloModel().fit(df, as_of)
    r = [elo.ratings[f"team:{i:02d}"] for i in range(8)]
    assert r[-1] > r[0]
    b0, b1, c0, c1 = elo.coef
    assert b1 > 0 > c1  # higher rating difference: more home goals, fewer away goals


def test_naive_is_identical_for_all_fixtures(synthetic_league):
    df = synthetic_league
    as_of = df["result_available_utc"].max() + pd.Timedelta(seconds=1)
    m = build_model({"model": "naive"}).fit(df, as_of).predict_matrix(_fixtures(df))
    np.testing.assert_allclose(m[0], m[-1])


def test_fit_is_deterministic(synthetic_league):
    df = synthetic_league
    as_of = df["result_available_utc"].max() + pd.Timedelta(seconds=1)
    a = build_model({"model": "dixon_coles"}).fit(df, as_of).predict_matrix(_fixtures(df))
    b = build_model({"model": "dixon_coles"}).fit(df, as_of).predict_matrix(_fixtures(df))
    np.testing.assert_array_equal(a, b)
