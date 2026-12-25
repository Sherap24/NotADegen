"""Match importance (invented clubs and results)."""

from itertools import permutations

import numpy as np
import pandas as pd
import pytest
from test_season import fitted, season

from notadegen.importance import importance, match_importance, ranked
from notadegen.models.base import MAX_GOALS, markets
from notadegen.season import (
    N_SIMS,
    SeasonForecast,
    _draw_scores,
    league_table,
    play_out,
    rank,
    simulate,
)

TITLE, RELEGATED = 0, 2


def tiny(first_round: dict[tuple[str, str], tuple[int, int]], left: set[tuple[str, str]]):
    """Eight clubs, every pairing once. Unnamed results are 0-0; ``left`` is still to play."""
    rows = [(h, a, *first_round.get((h, a), (0, 0))) for h, a in permutations("abcdefgh", 2)]
    d = pd.DataFrame(rows, columns=["home_team_id", "away_team_id", "fthg", "ftag"])
    todo = [(r.home_team_id, r.away_team_id) in left for r in d.itertuples()]
    return d[~np.array(todo)], d[todo].drop(columns=["fthg", "ftag"])


class Even:
    """Every score from 0-0 to 1-1 is equally likely."""

    def predict_matrix(self, fixtures):
        g = np.zeros((len(fixtures), MAX_GOALS + 1, MAX_GOALS + 1))
        g[:, :2, :2] = 0.25
        return g


def test_a_decider_is_one_and_a_dead_rubber_is_zero():
    # a and b are far ahead, c and d hold the last top-four places, g and h are bottom with f.
    # Before a v b, club a leads b by one point: only a defeat costs a the title.
    # e v d changes nothing, because nobody is within three points of either cut.
    wins = {}
    for top in "ab":
        for low in "cdefgh":
            wins[top, low] = wins[low, top] = None
    for low in "fgh":
        for mid in "cde":
            wins[mid, low] = wins[low, mid] = None
    order = "abcdefgh"
    res = {(h, a): (1, 0) if order.index(h) < order.index(a) else (0, 1) for h, a in wins}
    res["c", "e"], res["e", "c"], res["d", "e"] = (1, 0), (0, 1), (1, 0)  # e is well below d
    res["b", "h"] = (0, 1)
    res["b", "a"] = (1, 1)
    res["a", "h"] = (0, 0)
    done, left = tiny(res, {("a", "b"), ("e", "d")})
    table = dict(zip(order, league_table(done, list(order))[:, 0], strict=True))
    assert table["a"] == table["b"] + 1
    ids, ms = importance(Even(), done, left, range(2), n_sims=500)
    decider, rubber = ms
    assert (ids[decider.home], ids[rubber.home]) == ("a", "e")
    assert decider.decides == 1 and decider.decides_each[TITLE] == 1
    assert decider.chances[decider.home, :, TITLE].tolist() == [1, 1, 0]
    assert decider.chances[decider.away, :, TITLE].tolist() == [0, 0, 1]
    assert rubber.decides == 0 and rubber.standard_error == 0
    assert [(r, m.fixture) for r, m in ranked(ms)] == [(1, decider.fixture),
                                                       (None, rubber.fixture)]


def test_seasons_behind_the_forecast_are_unchanged():
    done, left = season(200)
    m = fitted("dixon_coles", done)
    a = play_out(m, done, left, n_sims=500)
    b = play_out(m, done, left, n_sims=500, keep=range(20))
    assert all(np.array_equal(getattr(a, k), getattr(b, k)) for k in ("points", "diff", "goals"))
    assert a.rng.random() == b.rng.random() and len(b.kept) == 20


@pytest.mark.parametrize("name", ["naive", "dixon_coles"])
def test_simulate_returns_the_same_bytes_as_before_importance(name):
    done, left = season(200)
    m = fitted(name, done)
    new, old = simulate(m, done, left), first_simulate(m, done, left)
    assert new.team_ids == old.team_ids
    for k in ("positions", "mean_points", "points_range"):
        assert getattr(new, k).tobytes() == getattr(old, k).tobytes()


def first_simulate(model, played, remaining, seed=20261224, n_sims=N_SIMS):
    """``simulate`` as first written, kept to prove that its random stream has not moved."""
    team_ids = sorted(set(played["home_team_id"]) | set(remaining["home_team_id"]))
    n, idx = len(team_ids), {t: i for i, t in enumerate(team_ids)}
    rng = np.random.default_rng(seed)
    start = league_table(played, team_ids)
    pts, diff, goals = (np.repeat(start[:, [k]], n_sims, axis=1) for k in range(3))
    if hasattr(model, "rates"):
        lam_h, lam_a = model.rates(remaining)
        attack, defence = rng.normal(0, 0.15, (2, n, n_sims))
    else:
        grids = model.predict_matrix(remaining)
    for k, r in enumerate(remaining.itertuples()):
        h, a = idx[r.home_team_id], idx[r.away_team_id]
        if hasattr(model, "rates"):
            x, y = _draw_scores(lam_h[k] * np.exp(attack[h] - defence[a]),
                                lam_a[k] * np.exp(attack[a] - defence[h]), model.params["rho"], rng)
        else:
            x, y = np.divmod(rng.choice(grids[k].size, n_sims, p=grids[k].ravel()), MAX_GOALS + 1)
        for club, f, g in ((h, x, y), (a, y, x)):
            pts[club] += 3 * (f > g) + (f == g)
            diff[club] += f - g
            goals[club] += f
    place = rank(pts, diff, goals, rng)
    positions = np.stack([np.bincount(p, minlength=n) for p in place]) / n_sims
    return SeasonForecast(team_ids, positions, pts.mean(axis=1),
                          np.percentile(pts, [10, 90], axis=1).T)


def test_chances_agree_with_the_season_and_winning_never_hurts():
    done, left = season(300)
    m = fitted("dixon_coles", done)
    f = simulate(m, done, left, n_sims=4000)
    ids, ms = importance(m, done, left, range(10), n_sims=4000)
    again = importance(m, done, left, range(3, 6), n_sims=4000)[1]
    assert ids == f.team_ids
    p = markets(m.predict_matrix(left.iloc[:10]))
    for r in ms:
        assert np.allclose(r.now, np.c_[f.champion, f.top_four, f.relegated])
        assert np.allclose(r.chances.sum(axis=0), [1, 4, 3])
        for club, sign in ((r.home, 1), (r.away, -1)):
            swing = sign * (r.chances[club, 0] - r.chances[club, 2]) * [1, 1, -1]
            assert (swing >= 0).all() and (swing <= r.decides_each + 1e-12).all()
        # The chance now lies between the chances after each result, weighted roughly by them.
        w = np.array([p.p_home[r.fixture], p.p_draw[r.fixture], p.p_away[r.fixture]])
        assert np.abs(np.einsum("r,tro->to", w, r.chances) - r.now).max() < 0.04
    for r in again:  # the same whichever other matches are asked for
        assert np.array_equal(r.changed, ms[r.fixture].changed)


def test_matches_inside_the_noise_share_a_rank():
    done, left = season(200)
    s = play_out(fitted("dixon_coles", done), done, left, n_sims=1000, keep=range(30))
    order = ranked(match_importance(s))
    shares = [m.decides for _, m in order]
    assert shares == sorted(shares, reverse=True)
    places = [p for p, _ in order if p]
    assert places == sorted(places) and len(set(places)) < len(places)
    for p, m in order:
        assert p is None or m.decides >= 0.01
