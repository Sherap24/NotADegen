"""Season simulator (invented clubs and results)."""

import numpy as np
import pandas as pd
import pytest

from notadegen.models import build_model
from notadegen.models.base import markets
from notadegen.models.goals import score_matrix
from notadegen.season import _draw_scores, league_table, rank, simulate

CLUBS = [f"club-{i:02d}" for i in range(20)]


def season(n_played: int, seed: int = 0) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Every pairing once; club-00 is the strongest and club-19 the weakest."""
    rng = np.random.default_rng(seed)
    pairs = [(h, a) for h in range(20) for a in range(20) if h != a]
    rng.shuffle(pairs)
    rows = [{"home_team_id": CLUBS[h], "away_team_id": CLUBS[a],
             "fthg": float(rng.poisson(1.5 * np.exp((a - h) / 25))),
             "ftag": float(rng.poisson(1.2 * np.exp((h - a) / 25))),
             "kickoff_utc": pd.Timestamp("2030-08-10", tz="UTC") + pd.Timedelta(hours=12 * k),
             "kickoff_date_local": pd.Timestamp("2030-08-10")} for k, (h, a) in enumerate(pairs)]
    d = pd.DataFrame(rows)
    left = d.iloc[n_played:].copy()
    left[["fthg", "ftag"]] = np.nan
    return d.iloc[:n_played], left


def fitted(name: str, played: pd.DataFrame):
    return build_model({"model": name}).fit(played, pd.Timestamp("2031-03-01", tz="UTC"))


def test_table_uses_points_then_goal_difference_then_goals():
    d = pd.DataFrame([("a", "b", 2, 0), ("c", "a", 1, 1), ("b", "c", 3, 1)],
                     columns=["home_team_id", "away_team_id", "fthg", "ftag"])
    t = league_table(d, ["a", "b", "c"], {"b": -2})
    assert t.tolist() == [[4, 2, 3], [1, 0, 3], [1, -2, 2]]
    place = rank(*(t[:, [k]].astype(float) for k in range(3)), np.random.default_rng(0))
    assert place[:, 0].tolist() == [0, 1, 2]


def test_level_clubs_are_split_at_random():
    flat = np.ones((2, 4000))
    first = (rank(flat, flat, flat, np.random.default_rng(0))[0] == 0).mean()
    assert 0.45 < first < 0.55


def test_chances_add_up_and_follow_strength():
    done, left = season(200)
    f = simulate(fitted("dixon_coles", done), done, left, n_sims=2000)
    assert np.allclose(f.positions.sum(axis=1), 1) and np.allclose(f.positions.sum(axis=0), 1)
    assert f.champion.sum() == pytest.approx(1) and f.top_four.sum() == pytest.approx(4)
    assert f.relegated.sum() == pytest.approx(3)
    assert f.mean_points[0] > f.mean_points[19] + 20
    again = simulate(fitted("dixon_coles", done), done, left, n_sims=2000)
    assert np.array_equal(f.positions, again.positions)


def test_finished_season_is_certain():
    done, left = season(380)
    f = simulate(fitted("dixon_coles", done), done, left, n_sims=100)
    assert set(np.unique(f.positions)) <= {0.0, 1.0}
    assert np.array_equal(f.mean_points, league_table(done, f.team_ids)[:, 0])


def test_strength_uncertainty_widens_the_range():
    done, left = season(190)
    m = fitted("dixon_coles", done)
    width = [np.ptp(simulate(m, done, left, strength_sd=sd, n_sims=2000).points_range, axis=1)
             .mean() for sd in (0.0, 0.25)]
    assert width[1] > width[0] + 2


def test_deduction_lowers_a_club():
    done, left = season(200)
    m = fitted("dixon_coles", done)
    plain = simulate(m, done, left, n_sims=1000)
    cut = simulate(m, done, left, n_sims=1000, adjustments={CLUBS[0]: -10})
    assert cut.mean_points[0] == pytest.approx(plain.mean_points[0] - 10)


@pytest.mark.parametrize("rho", [-0.15, 0.1])
def test_score_draws_match_the_published_grid(rho):
    n = 200_000
    x, y = _draw_scores(np.full(n, 1.5), np.full(n, 1.1), rho, np.random.default_rng(1))
    grid = score_matrix(np.array([1.5]), np.array([1.1]), rho, safeguards=False)[0]
    want = markets(grid)
    assert (x == y).mean() == pytest.approx(want.p_draw[0], abs=0.004)
    assert ((x == 0) & (y == 0)).mean() == pytest.approx(grid[0, 0, 0], abs=0.004)
    assert (x > y).mean() == pytest.approx(want.p_home[0], abs=0.004)


def test_incomplete_or_repeated_fixtures_are_refused():
    done, left = season(200)
    m = fitted("naive", done)
    with pytest.raises(ValueError, match="every pairing once"):
        simulate(m, done, left.iloc[1:], n_sims=10)
    with pytest.raises(ValueError, match="every pairing once"):
        simulate(m, done, pd.concat([left.iloc[1:], left.iloc[[1]]]), n_sims=10)
