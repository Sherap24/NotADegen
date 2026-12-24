"""Score-driven ratings and the model average (shadow candidate v4)."""

import json

import numpy as np
import pandas as pd
import pytest

from notadegen.evaluation.protocol import ROOT, config_hash
from notadegen.models import build_model
from notadegen.models.base import markets
from notadegen.models.score_driven import START_LEVEL, ScoreDrivenConfig, ScoreDrivenModel

SD = {"model": "score_driven", "attack_step": 0.02, "defence_step": 0.01, "carryover": 0.8,
      "home_start": 0.3, "home_step": 0.004}
MEMBERS = [{"model": "naive"}, {"model": "elo"}, SD]


def _split(df):
    as_of = df["result_available_utc"].iloc[-6] + pd.Timedelta(seconds=1)
    return df[df["result_available_utc"] < as_of], as_of, df.tail(5).reset_index(drop=True)


def _matches(*rows):
    return pd.DataFrame(rows, columns=["season", "home_team_id", "away_team_id", "fthg", "ftag"])


def test_one_match_moves_ratings_by_step_times_miss():
    m = ScoreDrivenModel(ScoreDrivenConfig(0.02, 0.01, 0.8, 0.3, 0.004))
    (lam_h, lam_a), = m.replay(_matches(("s1", "a", "b", 3, 0)))
    assert (lam_h, lam_a) == pytest.approx((np.exp(0.3 + START_LEVEL), np.exp(START_LEVEL)))
    miss_h, miss_a = 3 - lam_h, 0 - lam_a
    assert m.attack["a"] == pytest.approx(START_LEVEL + 0.02 * miss_h)
    assert m.defence["b"] == pytest.approx(-0.01 * miss_h)
    assert m.attack["b"] == pytest.approx(START_LEVEL + 0.02 * miss_a)
    assert m.defence["a"] == pytest.approx(-0.01 * miss_a)
    assert m.home == pytest.approx(0.3 + 0.004 * (miss_h - miss_a) / 2)


def test_summer_shrinks_to_the_mean_and_promoted_clubs_start_with_the_weakest():
    season = [("s1", "a", "b", 4, 0), ("s1", "c", "d", 2, 1), ("s1", "d", "a", 0, 3)]
    m = ScoreDrivenModel(ScoreDrivenConfig(0.02, 0.01, 0.8, 0.3, 0.004))
    m.replay(_matches(*season))
    attack, defence, home = dict(m.attack), dict(m.defence), m.home
    ma, md = np.mean(list(attack.values())), np.mean(list(defence.values()))
    kept = {t: (ma + 0.8 * (attack[t] - ma), md + 0.8 * (defence[t] - md)) for t in attack}
    weak = sorted(kept, key=lambda t: sum(kept[t]))[:3]
    new = np.mean([kept[t] for t in weak], axis=0)

    # A fixture of the next season is forecast exactly as if that season had started.
    lam_h, lam_a = m.rates(pd.DataFrame({"season": ["s2"], "home_team_id": ["a"],
                                         "away_team_id": ["new"]}))
    want = np.exp([home + kept["a"][0] - new[1], new[0] - kept["a"][1]])
    np.testing.assert_allclose([lam_h[0], lam_a[0]], want)
    before = m.replay(_matches(*season, ("s2", "a", "new", 1, 1)))
    np.testing.assert_allclose(before[-1], want)


def test_forecast_ignores_target_results_and_training_row_order(synthetic_league):
    train, as_of, tgt = _split(synthetic_league)
    p = build_model(SD).fit(train, as_of).predict_matrix(tgt)
    blind = tgt.assign(fthg=np.nan, ftag=np.nan)
    np.testing.assert_array_equal(build_model(SD).fit(train, as_of).predict_matrix(blind), p)
    shuffled = train.sample(frac=1, random_state=1)
    np.testing.assert_allclose(build_model(SD).fit(shuffled, as_of).predict_matrix(tgt), p)


def test_ratings_find_the_stronger_club(synthetic_league):
    train, as_of, _ = _split(synthetic_league)
    m = build_model(SD).fit(train, as_of)
    pair = pd.DataFrame({"season": [train["season"].iloc[-1]] * 2,
                         "home_team_id": ["team:05", "team:00"],
                         "away_team_id": ["team:00", "team:05"]})
    strong, weak = markets(m.predict_matrix(pair)).p_home
    assert strong > weak


def test_score_driven_refuses_bad_input(synthetic_league):
    with pytest.raises(ValueError):
        build_model({**SD, "attack_step": -0.1})
    with pytest.raises(ValueError):
        build_model({**SD, "carryover": 1.2})
    with pytest.raises(ValueError):
        build_model(SD).fit(synthetic_league.head(10), synthetic_league["kickoff_utc"].iloc[-1])
    with pytest.raises(RuntimeError):
        build_model(SD).predict_matrix(synthetic_league.tail(2))


def test_average_is_the_mean_of_its_members(synthetic_league):
    train, as_of, tgt = _split(synthetic_league)
    avg = build_model({"model": "average", "members": MEMBERS}).fit(train, as_of)
    parts = [build_model(c).fit(train, as_of).predict_matrix(tgt) for c in MEMBERS]
    p = avg.predict_matrix(tgt)
    np.testing.assert_allclose(p, np.mean(parts, axis=0))
    np.testing.assert_allclose(markets(p).p_draw, np.mean([markets(x).p_draw for x in parts], 0))
    assert [m["model"] for m in avg.config()["members"]] == ["naive", "elo", "score_driven"]


def test_average_fails_if_a_member_fails(synthetic_league):
    train, as_of, _ = _split(synthetic_league)
    with pytest.raises(ValueError):
        build_model({"model": "average", "members": MEMBERS}).fit(train.head(10), as_of)
    with pytest.raises(ValueError):
        build_model({"model": "average", "members": MEMBERS[:1]})


def test_candidate_config_is_frozen():
    doc = json.loads((ROOT / "config" / "models_v4_average_candidate.json").read_text())
    v1 = json.loads((ROOT / "config" / "models.json").read_text())["models"]
    assert doc["config_hash"] == config_hash(doc["models"])
    assert doc["version"] == "candidate_v4_average"
    dc, elo, sd = doc["models"][0]["members"]
    assert dc in v1 and elo in v1 and sd["model"] == "score_driven"
    build_model(doc["models"][0])
