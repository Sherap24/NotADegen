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
    led = Ledger(tmp_path / "ledger" / "forecasts.jsonl", clock=lambda: as_of.to_pydatetime())
    return df, as_of, led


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


@pytest.mark.parametrize("fallback", [True, False])
def test_pl_abstains_until_kickoff_confirmed(setup, fallback):
    df, as_of, led = setup
    inputs = _inputs(df, as_of)
    inputs.source = "openfootball-only" if fallback else "football-data.org"
    in_window = inputs.frame["kickoff_utc"].between(as_of, as_of + pd.Timedelta(hours=72))
    inputs.frame.loc[in_window, "kickoff_time_known"] = fallback
    if not fallback:
        inputs.current = inputs.frame.loc[in_window, ["fixture_id"]]

    first = collect(led, inputs, SETS)
    assert first["recorded"] == 0 and first["abstained"] == 3
    assert all("kickoff" in r["abstain_reasons"][0] for r in led.records())
    assert collect(led, inputs, SETS)["skipped_existing"] == 3

    inputs.source = "football-data.org"
    inputs.current = inputs.frame.loc[in_window, ["fixture_id"]]
    inputs.frame.loc[in_window, "kickoff_time_known"] = True
    confirmed = collect(led, inputs, SETS)
    assert confirmed["recorded"] == 3 and confirmed["abstained"] == 0
    assert led.verify()[0]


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
    assert led.add_forecast(ok) is not None
    assert led.add_forecast(ok) is None  # identical abstention is not repeated


def test_outcomes_scoring_and_summary(setup):
    df, as_of, led = setup
    collect(led, _inputs(df, as_of), SETS)
    # later run: all results known
    later = df["kickoff_utc"].max() + pd.Timedelta(days=2)
    led.clock = lambda: later.to_pydatetime()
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


def test_summary_keeps_policy_and_fingerprint_cohorts_separate(setup, capsys):
    from notadegen.cli import main
    from notadegen.ledger import RESERVED

    df, as_of, led = setup
    collect(led, _inputs(df, as_of), SETS)
    sample = {key: value for key, value in led.records()[0].items() if key not in RESERVED}
    versions = [
        {"fixture_id": "changed-policy", "policy": "prospective_v2"},
        {"fixture_id": "changed-code", "code_fingerprint": "new-code"},
        {"fixture_id": "legacy", "policy": None},
        {"fixture_id": "no-common-fixture", "code_fingerprint": "new-code", "model": "poisson"},
    ]
    for version in versions:
        rec = sample | version
        if rec["policy"] is None:
            del rec["policy"]
        led.add_forecast(rec)

    finished = pd.Timestamp(sample["kickoff_utc"]) + pd.Timedelta(hours=4)
    led.clock = finished.to_pydatetime
    for fid in led.forecasts()["fixture_id"].unique():
        led.add_outcome(fixture_id=fid, fthg=1, ftag=0, status="played",
                        observed_at_utc=finished.to_pydatetime(), snapshot_id=None, source="test",
                        kickoff_utc=pd.Timestamp(sample["kickoff_utc"]).to_pydatetime())
    before = led.path.read_bytes()
    data_dir = led.path.parent.parent
    assert main(["--data-dir", str(data_dir), "ledger", "--n-boot", "5"]) == 0
    assert "prospective_v2" in capsys.readouterr().out
    report = json.loads((data_dir / "reports" / "prospective_report.json").read_text())
    assert report["n_forecasts"] == 7 and not report["by_horizon"]
    cohorts = {(c["policy"], c["code_fingerprint"]): c for c in report["by_cohort"]}
    fp = sample["code_fingerprint"]
    assert set(cohorts) == {("prospective_v1", fp), ("prospective_v2", fp),
                            ("prospective_v1", "new-code"), ("unknown", fp)}
    assert cohorts[("prospective_v1", fp)]["n_fixtures"] == 1
    assert len(cohorts[("prospective_v1", fp)]["models"]) == 3
    disjoint = cohorts[("prospective_v1", "new-code")]
    assert disjoint["n_fixtures"] == 0 and not disjoint["models"]
    assert disjoint["resolved_fixtures_by_model"] == {"naive@test_v": 1, "poisson@test_v": 1}
    assert led.path.read_bytes() == before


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


def _fc(as_of, **kw):
    return {"fixture_id": "f", "kickoff_utc": as_of + pd.Timedelta(hours=5),
            "forecast_time_utc": as_of, "horizon": "T-24h", "model": "m",
            "model_version": "v", "config_hash": "h", "code_fingerprint": "c",
            "data": {"snapshots": []}, "warnings": [], "abstained": False,
            "markets": {"p_home": 0.5}, "score_matrix": [[1.0]], **kw}


def test_back_dated_forecast_refused(setup):
    _, as_of, led = setup
    old = as_of - pd.Timedelta(days=30)
    with pytest.raises(LedgerError, match="back-dated"):
        led.add_forecast(_fc(old, kickoff_utc=as_of + pd.Timedelta(hours=5)))
    rec = led.add_forecast(_fc(as_of))
    assert rec["recorded_at_utc"] == as_of.isoformat()


def test_rescheduled_fixture_new_forecast_and_old_one_void(setup):
    _, as_of, led = setup
    led.add_forecast(_fc(as_of))
    new_ko = as_of + pd.Timedelta(days=20)
    led.clock = lambda: (new_ko - pd.Timedelta(hours=10)).to_pydatetime()
    led.add_forecast(_fc(new_ko - pd.Timedelta(hours=10), kickoff_utc=new_ko))
    led.clock = lambda: (new_ko + pd.Timedelta(hours=4)).to_pydatetime()
    led.add_outcome(fixture_id="f", fthg=1, ftag=0, status="played",
                    observed_at_utc=(new_ko + pd.Timedelta(hours=3)).to_pydatetime(),
                    snapshot_id=None, source="t", kickoff_utc=new_ko.to_pydatetime())
    sc = led.scored()
    assert len(sc) == 1 and sc["kickoff_utc"].iloc[0] == new_ko  # the stale one is void


def test_abstention_does_not_block_a_later_forecast(setup):
    _, as_of, led = setup
    ab = _fc(as_of, abstained=True, abstain_reasons=["error: stale"])
    ab.pop("markets")
    assert led.add_forecast(ab) is not None
    assert led.add_forecast(ab) is None  # identical abstention not repeated
    assert led.add_forecast(_fc(as_of)) is not None
    with pytest.raises(LedgerError, match="already recorded"):
        led.add_forecast(_fc(as_of))


def test_torn_line_reported_not_crashing(setup):
    _, as_of, led = setup
    led.add_forecast(_fc(as_of))
    with led.path.open("a") as fh:
        fh.write('{"kind": "forec')
    ok, msg, _ = led.verify()
    assert not ok and "not valid JSON" in msg


def test_reserved_fields_and_lock(setup):
    _, as_of, led = setup
    with pytest.raises(LedgerError, match="reserved"):
        led.add_forecast(_fc(as_of, kind="outcome"))
    led.lock_timeout = 0.3
    led.lock_path.write_text("other run")
    with pytest.raises(LedgerError, match="locked"):
        led.add_forecast(_fc(as_of))
    led.lock_path.unlink()
    assert led.add_forecast(_fc(as_of)) is not None and not led.lock_path.exists()


def test_old_lock_still_blocks_append(setup, tmp_path):
    import os
    import time as _t
    ledger = Ledger(tmp_path / "l.jsonl", lock_timeout=0.3)
    ledger.lock_path.write_text("999999")
    with pytest.raises(LedgerError, match="locked"):
        with ledger._locked():
            pass
    old = _t.time() - 3600
    os.utime(ledger.lock_path, (old, old))
    with pytest.raises(LedgerError, match="locked"):
        with ledger._locked():
            pass
    assert ledger.lock_path.exists()


def test_abstention_reason_numbers_do_not_create_duplicates():
    from notadegen.ledger import reason_code
    assert reason_code("snapshot is 25.3 h old") == reason_code("snapshot is 31 h old")
    assert reason_code("no domestic data") != reason_code("snapshot is 31 h old")


def test_cache_sees_appends_by_another_instance(setup):
    df, as_of, led = setup
    collect(led, _inputs(df, as_of), SETS)
    n = len(led.records())
    other = Ledger(led.path, clock=led.clock)
    assert other.verify()[0] and len(other.records()) == n
    # tamper through the file: the first instance's cache must not hide it
    lines = led.path.read_text().splitlines()
    rec = json.loads(lines[0])
    rec["markets"]["p_home"] = 0.99
    lines[0] = json.dumps(rec, sort_keys=True, separators=(",", ":"))
    led.path.write_text("\n".join(lines) + "\n")
    assert not led.verify()[0]

@pytest.mark.parametrize("delay", [timedelta(minutes=1), timedelta(minutes=11)])
def test_append_rechecks_clock_after_verification(setup, monkeypatch, delay):
    _, as_of, led = setup
    verify = led.verify

    def slow_verify():
        result = verify()
        led.clock = lambda: (as_of + delay).to_pydatetime()
        return result

    monkeypatch.setattr(led, "verify", slow_verify)
    kickoff = as_of + pd.Timedelta(minutes=1 if delay == timedelta(minutes=1) else 20)
    with pytest.raises(LedgerError, match="kickoff|back-dated"):
        led.add_forecast(_fc(as_of, kickoff_utc=kickoff))
    assert not led.path.exists()


def test_legacy_late_forecast_is_visible_but_not_scored(setup):
    _, as_of, led = setup
    kickoff = as_of + pd.Timedelta(minutes=1)
    # Reproduce an old writer that stamped a record after its pre-lock check.
    rec = _fc(as_of, kickoff_utc=kickoff)
    led.clock = lambda: kickoff.to_pydatetime()
    led._append("forecast", rec)
    later = kickoff + pd.Timedelta(hours=4)
    led.clock = lambda: later.to_pydatetime()
    led.add_outcome(fixture_id="f", fthg=0, ftag=0, status="played",
                    observed_at_utc=later, snapshot_id=None, source="t", kickoff_utc=kickoff)
    assert led.verify()[0] and len(led.forecasts()) == 1
    assert led.scored().empty


def test_same_score_at_corrected_kickoff_resolves_forecast(setup):
    _, as_of, led = setup
    rec = led.add_forecast(_fc(as_of))
    kickoff = pd.Timestamp(rec["kickoff_utc"])
    later = kickoff + pd.Timedelta(hours=4)
    led.clock = lambda: later.to_pydatetime()
    result = dict(fixture_id="f", fthg=0, ftag=0, status="played",
                  observed_at_utc=later, snapshot_id=None, source="t")
    led.add_outcome(**result, kickoff_utc=kickoff - pd.Timedelta(hours=1))
    assert led.scored().empty
    assert led.add_outcome(**result, kickoff_utc=kickoff)["correction"]
    assert led.add_outcome(**result, kickoff_utc=kickoff) is None
    assert len(led.scored()) == 1

def test_lock_wait_crossing_kickoff_refuses_append(setup, monkeypatch):
    from notadegen import ledger

    _, as_of, led = setup
    kickoff = as_of + pd.Timedelta(minutes=1)
    led.lock_path.write_text("other run")

    def release_after_kickoff(_seconds):
        led.lock_path.unlink()
        led.clock = lambda: kickoff.to_pydatetime()

    monkeypatch.setattr(ledger.time, "sleep", release_after_kickoff)
    with pytest.raises(LedgerError, match="kickoff"):
        led.add_forecast(_fc(as_of, kickoff_utc=kickoff))
    assert not led.path.exists()


def test_short_append_is_reported_and_blocks_next_write(setup, monkeypatch):
    from notadegen import ledger

    _, as_of, led = setup
    led.add_forecast(_fc(as_of))
    write = ledger.os.write

    def short_write(fd, data):
        return write(fd, data[:-1] if data.startswith(b"{") else data)

    with monkeypatch.context() as patch:
        patch.setattr(ledger.os, "write", short_write)
        with pytest.raises(LedgerError, match="short ledger write"):
            led.add_forecast(_fc(as_of, fixture_id="second"))
    assert not led.verify()[0]
    with pytest.raises(LedgerError, match="verification"):
        led.add_forecast(_fc(as_of, fixture_id="third"))

def test_open_crossing_kickoff_refuses_append(setup, monkeypatch):
    from notadegen import ledger

    _, as_of, led = setup
    kickoff = as_of + pd.Timedelta(minutes=1)
    open_file = ledger.os.open

    def slow_open(path, *args, **kwargs):
        fd = open_file(path, *args, **kwargs)
        if path == led.path:
            led.clock = lambda: kickoff.to_pydatetime()
        return fd

    monkeypatch.setattr(ledger.os, "open", slow_open)
    with pytest.raises(LedgerError, match="kickoff"):
        led.add_forecast(_fc(as_of, kickoff_utc=kickoff))
    assert not led.path.exists()

def test_stale_outcome_cannot_overwrite_correction_written_while_waiting(setup, monkeypatch):
    from contextlib import contextmanager

    _, as_of, led = setup
    now = as_of.to_pydatetime()
    outcome = dict(fixture_id="f", ftag=0, status="played", snapshot_id=None, source="t",
                   kickoff_utc=now - timedelta(hours=4))
    led.add_outcome(**outcome, fthg=1, observed_at_utc=now - timedelta(hours=2))
    other = Ledger(led.path, clock=led.clock)
    lock = led._locked

    @contextmanager
    def after_other_writer():
        other.add_outcome(**outcome, fthg=3, observed_at_utc=now)
        with lock():
            yield

    monkeypatch.setattr(led, "_locked", after_other_writer)
    assert led.add_outcome(**outcome, fthg=2, observed_at_utc=now - timedelta(hours=1)) is None
    assert led.outcomes()["f"]["fthg"] == 3
    assert len(led.records()) == 2
