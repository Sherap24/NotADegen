"""Baseline v2 defect fixes and regression tests; Baseline v1 must stay unchanged."""

import numpy as np
import pandas as pd
import pytest

from notadegen.evaluation.walkforward import walk_forward
from notadegen.models import build_model
from notadegen.models.base import (
    MAX_GOALS,
    ConvergenceError,
    InvalidDistributionError,
    poisson_matrix,
    validate_matrix,
)
from notadegen.models.elo import EloConfig, EloModel
from notadegen.models.goals import GoalModel, safe_rho, score_matrix
from notadegen.models.totals import shrink_rates

V1 = [{"model": "naive", "window_days": 1095},
      {"model": "poisson", "half_life_days": 365, "ridge": 4.0},
      {"model": "dixon_coles", "half_life_days": 365, "ridge": 4.0},
      {"model": "elo", "k": 15.0, "hfa": 50.0}]
# Computed with the reviewed M1/M2 code at commit 418d999 (git archive), same synthetic league:
# per-fixture mass in the 0-2 x 0-2 corner, and total expected home goals over 5 fixtures.
GOLDEN_V1 = {
    "naive": ([0.612702811441] * 5, 8.190184048862),
    "poisson": ([0.723246640941, 0.590612053155, 0.858122182351, 0.719074963671,
                 0.689488241091], 6.723902321217),
    "dixon_coles": ([0.722710825617, 0.589065941502, 0.858066083287, 0.717895310937,
                     0.68874400894], 6.739989689536),
    "elo": ([0.529375154364, 0.48632885797, 0.697168304834, 0.561185097799,
             0.699414086527], 8.056010037945),
}


def _split(df):
    as_of = df["result_available_utc"].iloc[-6] + pd.Timedelta(seconds=1)
    return df[df["result_available_utc"] < as_of], as_of, df.tail(5).reset_index(drop=True)


@pytest.mark.parametrize("cfg", V1, ids=lambda c: c["model"])
def test_baseline_v1_forecasts_unchanged(synthetic_league, cfg):
    train, as_of, fx = _split(synthetic_league)
    m = build_model(cfg).fit(train, as_of).predict_matrix(fx)
    corner, exp_home = GOLDEN_V1[cfg["model"]]
    np.testing.assert_allclose(m[:, :3, :3].reshape(5, -1).sum(1), corner, atol=1e-10)
    assert abs((m * np.arange(16)[None, :, None]).sum() - exp_home) < 1e-9


# --- Elo between-season regression --------------------------------------------------------------
def _league_with_returning_team():
    """Season 1: A-F (F weak). Season 2: F relegated, G promoted. Season 3: F returns."""
    rows = []
    rng = np.random.default_rng(1)
    strength = {"A": 0.5, "B": 0.3, "C": 0.1, "D": 0.0, "E": -0.2, "F": -0.6, "G": -0.4}
    seasons = {"2030/31": "ABCDEF", "2031/32": "ABCDEG", "2032/33": "ABCDEF"}
    t = pd.Timestamp("2030-08-01 15:00", tz="UTC")
    for label, teams in seasons.items():
        for h in teams:
            for a in teams:
                if h == a:
                    continue
                lh = np.exp(0.3 + strength[h] - strength[a])
                la = np.exp(0.1 + strength[a] - strength[h])
                rows.append({"season": label, "home_team_id": h, "away_team_id": a,
                             "fthg": float(rng.poisson(lh)), "ftag": float(rng.poisson(la)),
                             "kickoff_utc": t, "kickoff_date_local": t.date()})
                t += pd.Timedelta(days=2)
        t += pd.Timedelta(days=60)
    return pd.DataFrame(rows)


def test_elo_v2_regresses_toward_active_league_mean():
    df = _league_with_returning_team()
    s1 = df[df["season"] == "2030/31"]
    m = EloModel(EloConfig(season_model="active_league"))
    m.replay(s1)
    active_mean = np.mean([m.ratings[t] for t in "ABCDEF"])
    # The boundary step must keep the mean of the clubs that played season 1 (regression toward
    # their own mean preserves it); v1 instead pulls toward the all-time pool.
    m2_s1 = EloModel(EloConfig(season_model="active_league"))
    m2_s1.replay(s1)
    m2_s1._start_season_active()
    assert np.isclose(np.mean([m2_s1.ratings[t] for t in "ABCDEF"]), active_mean)


def test_elo_v2_returning_team_starts_as_promoted_not_stale():
    df = _league_with_returning_team()
    upto = df[df["season"] != "2032/33"]
    v1 = EloModel(EloConfig(season_model="all_time_mean"))
    v1.replay(upto)
    v2 = EloModel(EloConfig(season_model="active_league"))
    v2.replay(upto)
    fx = pd.DataFrame({"season": ["2032/33"], "home_team_id": ["F"], "away_team_id": ["A"]})
    # v2: F did not play 2031/32, so it is rated as a promoted side: the mean of the three
    # lowest regressed 2031/32 ratings.
    r = v2.cfg.season_regression
    act = {t: v2.ratings[t] for t in "ABCDEG"}
    mean = np.mean(list(act.values()))
    reg = sorted(x + r * (mean - x) for x in act.values())
    rh, _ = v2._ratings_active(fx)
    assert np.isclose(rh[0], np.mean(reg[:3]))
    # v1 kept F's stale rating and kept regressing it toward the all-time pool, so it differs.
    v1.coef = np.zeros(4)
    v1_rating = v1.ratings["F"] + r * (np.mean(list(v1.ratings.values())) - v1.ratings["F"])
    assert not np.isclose(v1_rating, rh[0])


def test_elo_v2_replay_uses_promoted_prior_inside_a_season():
    df = _league_with_returning_team()
    m = EloModel(EloConfig(season_model="active_league"))
    d = m.replay(df)
    first_f_s3 = df.index[(df["season"] == "2032/33")
                          & ((df["home_team_id"] == "F") | (df["away_team_id"] == "F"))][0]
    assert np.isfinite(d).all() and first_f_s3 > 0
    assert m._prev_active == set("ABCDEG") and m._active == set("ABCDEF")


def test_unknown_elo_season_model_rejected():
    with pytest.raises(ValueError):
        EloModel(EloConfig(season_model="nope"))


# --- Dixon-Coles convergence and safe rho --------------------------------------------------------
def test_convergence_is_recorded_and_enforced(synthetic_league, monkeypatch):
    train, as_of, fx = _split(synthetic_league)
    m = GoalModel(dixon_coles=True, safeguards=True).fit(train, as_of)
    assert m.fit_info["converged"] and m.fit_info["grad_max"] < m.fit_info["grad_tol"]

    import notadegen.models.goals as goals
    real = goals.minimize

    def one_step(*a, **k):
        k["options"] = {"maxiter": 1}
        return real(*a, **k)
    monkeypatch.setattr(goals, "minimize", one_step)
    with pytest.raises(ConvergenceError):
        GoalModel(dixon_coles=True, safeguards=True).fit(train, as_of)
    # v1 keeps its old behaviour (no exception) but records the failure
    v1 = GoalModel(dixon_coles=True).fit(train, as_of)
    assert v1.fit_info["converged"] is False


def test_walk_forward_abstains_on_non_convergence(synthetic_league, monkeypatch):
    import notadegen.models.goals as goals
    real = goals.minimize
    monkeypatch.setattr(goals, "minimize",
                        lambda *a, **k: real(*a, **{**k, "options": {"maxiter": 1}}))
    df = synthetic_league
    preds = walk_forward(df, [{"model": "dixon_coles", "safeguards": True}],
                         [df["season"].iloc[-1]])
    assert preds["abstained"].all()
    assert preds["abstain_reason"].str.contains("did not converge").all()


def test_safe_rho_keeps_every_tau_positive():
    lam_h, lam_a = np.array([6.0, 1.2, 0.2]), np.array([0.5, 1.0, 7.0])
    r = safe_rho(np.full(3, -0.25), lam_h, lam_a)
    assert np.all(1 + lam_h * r > 0) and np.all(1 + lam_a * r > 0)
    assert np.all(1 - lam_h * lam_a * r > 0) and np.all(1 - r > 0)
    assert r[1] == -0.25  # untouched where already safe


def test_v1_silently_zeroed_a_negative_cell_v2_does_not():
    lam_h, lam_a = np.array([5.0]), np.array([0.8])
    v1, _ = score_matrix(lam_h, lam_a, -0.25, safeguards=False)
    assert v1[0, 0, 1] == 0.0  # tau(0,1) = 1 + 5*(-0.25) < 0, clipped to 0 by normalize
    v2, clipped = score_matrix(lam_h, lam_a, -0.25, safeguards=True)
    assert clipped[0] and v2[0, 0, 1] > 0
    validate_matrix(v2)


# --- score-matrix tails and invalid distributions ---------------------------------------------
def test_tail_truncation_guard():
    lam = np.array([8.0])
    m = poisson_matrix(lam, np.array([1.0]))  # v1 path: renormalised silently
    assert np.isclose(m.sum(), 1)
    with pytest.raises(InvalidDistributionError, match="beyond"):
        score_matrix(lam, np.array([1.0]), None, safeguards=True)
    ok, _ = score_matrix(np.array([5.4]), np.array([1.0]), None, safeguards=True)
    validate_matrix(ok)


@pytest.mark.parametrize("bad", ["nan", "neg", "sum", "shape"])
def test_validate_matrix_rejects(bad):
    m = poisson_matrix(np.array([1.5]), np.array([1.1]))
    if bad == "nan":
        m[0, 0, 0] = np.nan
    elif bad == "neg":
        m[0, 0, 0] = -1e-3
    elif bad == "sum":
        m = m * 1.01
    else:
        m = m[:, :5, :5]
    with pytest.raises(InvalidDistributionError):
        validate_matrix(m)


def test_non_finite_rates_rejected():
    with pytest.raises(InvalidDistributionError):
        score_matrix(np.array([np.inf]), np.array([1.0]), None, safeguards=True)


# --- totals shrinkage -------------------------------------------------------------------------
def test_shrink_identity_and_limits():
    lh, la = np.array([2.0, 0.8]), np.array([0.9, 1.6])
    h1, a1 = shrink_rates(lh, la, 0.2, 1.0)
    np.testing.assert_allclose([h1, a1], [lh, la])
    h0, a0 = shrink_rates(lh, la, 0.2, 0.0)
    np.testing.assert_allclose(0.5 * (np.log(h0) + np.log(a0)), 0.2)  # league level
    np.testing.assert_allclose(np.log(h0) - np.log(a0), np.log(lh) - np.log(la))  # split kept


def test_shrink_model_k1_equals_base(synthetic_league):
    train, as_of, fx = _split(synthetic_league)
    base = build_model({"model": "dixon_coles", "safeguards": True}).fit(train, as_of)
    wrapped = build_model({"model": "dixon_coles", "safeguards": True, "totals_shrink": 1.0})
    wrapped.fit(train, as_of)
    np.testing.assert_allclose(base.predict_matrix(fx), wrapped.predict_matrix(fx), atol=1e-12)
    half = build_model({"model": "elo", "season_model": "active_league", "safeguards": True,
                        "totals_shrink": 0.5}).fit(train, as_of).predict_matrix(fx)
    assert half.shape == (5, MAX_GOALS + 1, MAX_GOALS + 1)
    validate_matrix(half)


def test_shrink_rejects_bad_k_and_rateless_base():
    with pytest.raises(ValueError):
        build_model({"model": "poisson", "totals_shrink": 1.5})
    with pytest.raises(ValueError):
        build_model({"model": "naive", "totals_shrink": 0.5})


def test_shrink_tuning_grid_on_synthetic(synthetic_league):
    from notadegen.evaluation.shrink_tuning import K_GRID, base_rates_walk, grid_losses
    df = synthetic_league
    r = base_rates_walk(df, {"model": "poisson", "safeguards": True}, [df["season"].iloc[-1]])
    g = grid_losses(r, "poisson")
    assert len(g) == len(K_GRID) * 3 - 2
    assert g["logloss_exact_score"].notna().all()
    # k = 1 reproduces the plain model's walk-forward exactly
    wf = walk_forward(df, [{"model": "poisson", "safeguards": True}], [df["season"].iloc[-1]])
    from notadegen.evaluation.metrics import per_match_losses
    base_loss = per_match_losses(wf[~wf["abstained"]])["logloss_exact_score"].mean()
    assert np.isclose(g.loc[g["totals_shrink"] == 1.0, "logloss_exact_score"].iloc[0], base_loss)


def test_elo_v21_keeps_ratings_of_clubs_yet_to_play_this_season():
    """Review finding: in v2 a club from last season that had not yet played in the new season
    was given the promoted prior. v2.1 keeps its regressed rating."""
    df = _league_with_returning_team()
    s3 = df[df["season"] == "2032/33"]
    upto = pd.concat([df[df["season"] != "2032/33"], s3.iloc[:1]])  # one s3 match played
    played = set(s3.iloc[0][["home_team_id", "away_team_id"]])
    waiting = next(t for t in "ABCDE" if t not in played)  # in 2031/32, not yet in 2032/33
    fx = pd.DataFrame({"season": ["2032/33"], "home_team_id": [waiting],
                       "away_team_id": ["F" if "F" not in played else "G"]})
    v2 = EloModel(EloConfig(season_model="active_league"))
    v2.replay(upto)
    v21 = EloModel(EloConfig(season_model="active_league_v21"))
    v21.replay(upto)
    assert np.isclose(v21._ratings_active(fx)[0][0], v21.ratings[waiting])
    assert np.isclose(v2._ratings_active(fx)[0][0], v2._promoted)  # the frozen v2 defect
    assert not np.isclose(v21.ratings[waiting], v2._promoted)
