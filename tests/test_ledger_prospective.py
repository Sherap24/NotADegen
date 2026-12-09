"""Append-only ledger and prospective collection (synthetic league, invented data)."""

import json
from datetime import timedelta

import numpy as np
import pandas as pd
import pytest

from notadegen.evaluation.protocol import config_hash
from notadegen.ledger import Ledger, LedgerError, fold_matrix, horizon_for
from notadegen.prospective import Inputs, collect, prospective_summary, record_outcomes

CFGS = [{"model": "naive"}, {"model": "poisson"},
        {"model": "dixon_coles", "safeguards": True, "totals_shrink": 0.5}]
SETS = {"test_v": {"config_hash": config_hash(CFGS), "models": CFGS}}


def _inputs(df, as_of, errors=()):
    future = df["kickoff_utc"] > as_of
    frame = df.copy()
    frame.loc[future, ["fthg", "ftag"]] = np.nan
    frame.loc[future, "status"] = "scheduled"
    frame.loc[future, "result_available_utc"] = pd.NaT
    snaps = [{"snapshot_id": "abc123", "source": "test",
              "observed_at_utc": (as_of - pd.Timedelta(hours=1)).isoformat()}]
    return Inputs(frame, as_of.to_pydatetime(), "test", snaps, list(errors), ["w1"])


@pytest.fixture
def setup(synthetic_league, tmp_path):
    df = synthetic_league
    # 30 h before a kickoff late in the last season -> that fixture is in the T-72h bucket
    k = df["kickoff_utc"].iloc[-10]
    as_of = k - pd.Timedelta(hours=30)
    return df, as_of, Ledger(tmp_path / "ledger" / "forecasts.jsonl")


def test_horizon_buckets():
    assert horizon_for(timedelta(hours=100)) is None
    assert horizon_for(timedelta(hours=72)) == "T-72h"
    assert horizon_for(timedelta(hours=30)) == "T-72h"
    assert horizon_for(timedelta(hours=24)) == "T-24h"
    assert horizon_for(timedelta(hours=2)) == "T-3h"
    assert horizon_for(timedelta(0)) is None


def test_collect_records_forecasts_and_refuses_duplicates(setup):
    df, as_of, led = setup
    s = collect(led, _inputs(df, as_of), SETS)
    assert s["recorded"] == 3 * s["fixtures"] > 0 and s["abstained"] == 0
    again = collect(led, _inputs(df, as_of), SETS)
    assert again["recorded"] == 0 and again["skipped_existing"] == s["recorded"]
    ok, msg, head = led.verify()
    assert ok, msg
    rec = led.records()[0]
    assert rec["forecast_time_utc"] < rec["kickoff_utc"]
    assert rec["data"]["data_snapshot_id"] and rec["code_fingerprint"]
    assert abs(sum(map(sum, rec["score_matrix"])) - 1) < 1e-9
    assert abs(rec["markets"]["p_home"] + rec["markets"]["p_draw"] + rec["markets"]["p_away"]
               - 1) < 1e-9


def test_stale_inputs_abstain_with_reasons(setup):
    df, as_of, led = setup
    s = collect(led, _inputs(df, as_of, errors=["error: stale"]), SETS)
    assert s["recorded"] == 0 and s["abstained"] > 0
    f = led.forecasts()
    assert f["abstained"].all()
    assert all("error: stale" in r["abstain_reasons"] for r in led.records())


def test_tampering_is_detected_and_blocks_appends(setup):
    df, as_of, led = setup
    collect(led, _inputs(df, as_of), SETS)
    lines = led.path.read_text().splitlines()
    rec = json.loads(lines[0])
    rec["markets"]["p_home"] = 0.99
    lines[0] = json.dumps(rec, sort_keys=True, separators=(",", ":"))
    led.path.write_text("\n".join(lines) + "\n")
    ok, msg, _ = led.verify()
    assert not ok and "modified" in msg
    with pytest.raises(LedgerError, match="verification"):
        led.add_outcome(fixture_id="x", fthg=1, ftag=0, status="played",
                        observed_at_utc=as_of.to_pydatetime(), snapshot_id=None, source="t",
                        kickoff_utc=(as_of - pd.Timedelta(hours=3)).to_pydatetime())


def test_deleting_a_line_breaks_the_chain(setup):
    df, as_of, led = setup
    collect(led, _inputs(df, as_of), SETS)
    lines = led.path.read_text().splitlines()
    led.path.write_text("\n".join(lines[1:]) + "\n")
    assert not led.verify()[0]


def test_forecast_guards(setup):
    df, as_of, led = setup
    base = {"fixture_id": "f", "kickoff_utc": as_of, "forecast_time_utc": as_of,
            "horizon": "T-3h", "model": "m", "model_version": "v", "config_hash": "h",
            "code_fingerprint": "c", "data": {"snapshots": []}, "warnings": [],
            "abstained": True}
    with pytest.raises(LedgerError, match="before kickoff"):
        led.add_forecast(base)
    ok = {**base, "kickoff_utc": as_of + pd.Timedelta(hours=1)}
    with pytest.raises(LedgerError, match="synthetic"):
        led.add_forecast({**ok, "is_synthetic": True})
    late = {**ok, "data": {"snapshots": [{"snapshot_id": "s",
                                          "observed_at_utc": as_of.isoformat()}]}}
    with pytest.raises(LedgerError, match="observed at or after"):
        led.add_forecast(late)
    with pytest.raises(LedgerError, match="distribution"):
        led.add_forecast({**ok, "abstained": False})
    led.add_forecast(ok)
    with pytest.raises(LedgerError, match="already recorded"):
        led.add_forecast(ok)


def test_outcomes_scoring_and_summary(setup):
    df, as_of, led = setup
    collect(led, _inputs(df, as_of), SETS)
    # later run: all results known
    later = df["kickoff_utc"].max() + pd.Timedelta(days=2)
    inp = _inputs(df, later)
    assert record_outcomes(led, inp) > 0
    assert record_outcomes(led, inp) == 0  # idempotent
    scored = led.scored()
    assert len(scored) == len(led.forecasts()) and scored["p_score_actual"].between(0, 1).all()
    summ = prospective_summary(led, n_boot=50)
    assert summ["n_forecasts"] == len(scored)
    assert "T-72h" in summ["by_horizon"]
    assert set(summ["by_horizon"]["T-72h"]["models"]) == {
        "naive@test_v", "poisson@test_v", "dixon_coles@test_v"}
    assert led.verify()[0]


def test_outcome_before_kickoff_refused(setup):
    _, as_of, led = setup
    with pytest.raises(LedgerError, match="after kickoff"):
        led.add_outcome(fixture_id="x", fthg=1, ftag=0, status="played",
                        observed_at_utc=as_of.to_pydatetime(), snapshot_id=None, source="t",
                        kickoff_utc=as_of.to_pydatetime())


def test_fold_matrix_keeps_mass():
    m = np.full((16, 16), 1 / 256)
    f = np.array(fold_matrix(m))
    assert f.shape == (11, 11) and abs(f.sum() - 1) < 1e-9
