"""Draw adjustment (shadow candidate v3): identity at theta 0, coherent markets, training-only."""

import json

import numpy as np
import pandas as pd
import pytest

from notadegen.evaluation.protocol import ROOT, config_hash
from notadegen.models import build_model
from notadegen.models.base import markets, poisson_matrix, validate_matrix
from notadegen.models.draws import DrawAdjustModel, apply_draw_theta, draw_rates

DC = {"model": "dixon_coles", "half_life_days": 365, "ridge": 4.0}


def _split(df):
    as_of = df["result_available_utc"].iloc[-6] + pd.Timedelta(seconds=1)
    return df[df["result_available_utc"] < as_of], as_of, df.tail(5).reset_index(drop=True)


def test_theta_zero_is_identity_and_positive_theta_raises_draws():
    m = poisson_matrix(np.array([1.6, 0.9]), np.array([1.1, 1.4]))
    np.testing.assert_allclose(apply_draw_theta(m, 0.0), m)
    up = validate_matrix(apply_draw_theta(m, 0.2))
    assert (markets(up).p_draw > markets(m).p_draw).all()
    # home:away odds among non-draws are unchanged
    r0 = markets(m).p_home / markets(m).p_away
    np.testing.assert_allclose(markets(up).p_home / markets(up).p_away, r0)


def test_fixed_zero_matches_base(synthetic_league):
    train, as_of, tgt = _split(synthetic_league)
    base = build_model(dict(DC)).fit(train, as_of).predict_matrix(tgt)
    wrapped = build_model({**DC, "draw_mode": "fixed", "draw_theta": 0.0})
    assert isinstance(wrapped, DrawAdjustModel)
    np.testing.assert_allclose(wrapped.fit(train, as_of).predict_matrix(tgt), base)


def test_adaptive_theta_uses_training_rates_only(synthetic_league):
    train, as_of, tgt = _split(synthetic_league)
    cfg = {**DC, "draw_mode": "adaptive", "draw_beta": 1.0, "draw_half_life_days": 365.0}
    m = build_model(dict(cfg)).fit(train, as_of)
    recent, long = draw_rates(train, as_of, 365.0), draw_rates(train, as_of, None)
    want = np.log(recent / (1 - recent)) - np.log(long / (1 - long))
    assert m.theta == pytest.approx(want)
    # changing the targets' outcomes cannot change the forecast
    t2 = tgt.assign(fthg=0, ftag=0)
    np.testing.assert_allclose(m.predict_matrix(tgt), m.predict_matrix(t2))


def test_bad_config_rejected():
    with pytest.raises(ValueError):
        build_model({**DC, "draw_mode": "sometimes"})


def test_candidate_config_is_frozen():
    doc = json.loads((ROOT / "config" / "models_v3_draw_candidate.json").read_text())
    assert doc["config_hash"] == config_hash(doc["models"])
    assert doc["version"] == "candidate_v3_draw"
