"""Live Champions League path on SYNTHETIC football-data.org responses (invented clubs/scores).

Fixtures (tests/fixtures/synthetic/):
* openfootball_cl_history_synthetic.json: three earlier seasons as cl.txt text, 35 clubs.
* football_data_org_cl_matches_synthetic.json: a 2030/31 season, 36-club league phase (one club
  new to the history), match days 1-6 played, 7-8 scheduled, knockouts with undecided clubs.
* football_data_org_cl_teams_synthetic.json: the club list with areas.
* football_data_org_cl_knockouts_synthetic.json: two-legged ties, extra time, a shoot-out without
  regularTime, a future leg and a final.
"""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from notadegen.cl import live
from notadegen.cl.build import build_frame, save_frame, team_key
from notadegen.cl.ties import expected_goals, extra_time_win, p_advance, p_win_single
from notadegen.ingest import football_data_org as fdo
from notadegen.ledger import Ledger
from notadegen.snapshots import Snapshot, SnapshotStore

FX = Path(__file__).parent / "fixtures" / "synthetic"
OBSERVED = datetime(2031, 1, 19, 12, tzinfo=UTC)
AS_OF = datetime(2031, 1, 19, 13, tzinfo=UTC)  # MD7 kicks off 2031-01-21 20:00 (T-72h bucket)


def _history() -> pd.DataFrame:
    seasons = json.loads((FX / "openfootball_cl_history_synthetic.json").read_text())["seasons"]
    frame, rep = build_frame([(k, v.encode()) for k, v in seasons.items()],
                             aliases={"aliases": {}})
    assert not rep["issues"]
    return frame


@pytest.fixture
def data(tmp_path):
    """A data dir with CL history and CL snapshots. The snapshots are stored as real (not
    synthetic) only so the prospective path can be exercised; the content is invented."""
    save_frame(_history(), live.history_path(tmp_path))
    store = SnapshotStore(tmp_path)
    store.save((FX / "football_data_org_cl_teams_synthetic.json").read_bytes(), live.teams_url(),
               OBSERVED)
    store.save((FX / "football_data_org_cl_matches_synthetic.json").read_bytes(),
               live.matches_url(), OBSERVED)
    return tmp_path


def _rec(aliases=None, areas=None):
    return live.ClTeamReconciler(live.history_index(_history()), aliases=aliases or {},
                                 areas=areas)


# --- identity ---------------------------------------------------------------------------------
def test_identity_history_newcomer_alias_and_ambiguity():
    rec = _rec(areas={7999: "CYP", 7100: "DEU"})
    known = rec.resolve({"id": 7000, "name": "Alder FC"})
    assert known.method == "name" and known.assoc == "ENG"
    assert known.team_id == team_key("Alder FC (ENG)")[0]
    new = rec.resolve({"id": 7999, "name": "Mirefield Athletic"})
    assert new.method == "new_team" and new.assoc == "CYP"
    # a renamed club: the provider name differs from the history; an explicit alias maps it
    rec2 = _rec(aliases={"Alder Football Club Ltd": "Alder FC (ENG)"})
    renamed = rec2.resolve({"id": 5, "name": "Alder Football Club Ltd"})
    assert renamed.method == "alias" and renamed.team_id == known.team_id
    # without the alias it is reported as new, with the history club suggested (not applied)
    rec3 = _rec(areas={6: "DEU"})
    guess = rec3.resolve({"id": 6, "name": "SV Birch Rovers"})
    assert guess.method == "new_team" and guess.team_id != team_key("Birch FC (ESP)")[0]
    # ISO area code mapped to the football association code
    assert guess.assoc == "GER"
    # two provider clubs on one id: an error, never a guess
    with pytest.raises(fdo.SchemaError, match="ambiguous"):
        rec.resolve({"id": 12345, "name": "Alder"})


# --- parsing: stages, 90-minute scores, legs, neutral final ------------------------------------
def test_knockouts_extra_time_penalties_legs_and_final():
    doc = json.loads((FX / "football_data_org_cl_knockouts_synthetic.json").read_text())
    s = Snapshot("snap1", live.matches_url(), datetime(2031, 5, 1, tzinfo=UTC), None, None, 1,
                 "x", "application/json", True)
    parsed, issues = live.parse_cl_matches(doc, s, _rec())
    by = parsed.set_index("provider_match_id")
    # extra time: the 90-minute score is regularTime (2-1), never fullTime (3-1)
    assert (by.loc[991002, "fthg"], by.loc[991002, "ftag"]) == (2, 1)
    assert (by.loc[991002, "aet_h"], by.loc[991002, "aet_a"]) == (3, 1)
    # shoot-out without regularTime: 90-minute score unknown, reported
    assert pd.isna(by.loc[991004, "fthg"]) and by.loc[991004, "pen_h"] == 5
    assert any("without regularTime" in i for i in issues)
    frame, tie_issues = live.to_cl_frame(parsed)
    f = frame.set_index(parsed["provider_match_id"])
    assert f.loc[991001, "leg"] == 1 and f.loc[991002, "leg"] == 2
    assert f.loc[991001, "tie_id"] == f.loc[991002, "tie_id"]
    assert f.loc[991002, "decided_by"] == "extra_time"
    assert f.loc[991007, "neutral"] and not f.loc[991005, "neutral"]
    assert pd.isna(f.loc[991004, "fthg"])  # unknown 90 minutes is not a result
    assert not tie_issues  # aggregate 2-2 after 90 minutes -> extra time is consistent


def test_extra_time_after_unequal_aggregate_is_flagged():
    doc = json.loads((FX / "football_data_org_cl_knockouts_synthetic.json").read_text())
    doc["matches"][1]["score"]["regularTime"] = {"home": 3, "away": 0}  # agg 3-1 to B
    s = Snapshot("snap1", live.matches_url(), datetime(2031, 5, 1, tzinfo=UTC), None, None, 1,
                 "x", "application/json", True)
    parsed, _ = live.parse_cl_matches(doc, s, _rec())
    _, tie_issues = live.to_cl_frame(parsed)
    assert any("unequal 90-minute aggregate" in m for m in tie_issues)


# --- assessment profile ---------------------------------------------------------------------
def test_cl_profile_and_pl_defaults_unchanged(data):
    got = live.parse_held(SnapshotStore(data), _history(), AS_OF)
    _, parsed, issues, *_ = got
    a = fdo.assess(parsed, issues, AS_OF, profile=fdo.PROFILES["CL"])
    assert a.ok, a.errors
    assert a.n_teams == 36 and a.new_teams == ["Mirefield Athletic"]
    assert not any("expected 380" in w for w in a.warnings)
    # an extra league-phase match is an error; a second final too
    extra = pd.concat([parsed, parsed.iloc[[0]].assign(fixture_id="dup")])
    assert any("LEAGUE_STAGE" in e for e in
               fdo.assess(extra, [], AS_OF, profile=fdo.PROFILES["CL"]).errors)
    fin = parsed.iloc[[0, 1]].assign(stage="FINAL")
    assert any("single match" in e for e in
               fdo.assess(fin, [], AS_OF, profile=fdo.PROFILES["CL"]).errors)
    # the league path keeps its 380/20 defaults
    pl = fdo.assess(parsed, [], AS_OF)
    assert any("expected 380" in w for w in pl.warnings)
    assert any("expected 20" in e for e in pl.errors)


def test_league_parser_rejects_cl_rows(data):
    doc = json.loads((FX / "football_data_org_cl_matches_synthetic.json").read_text())
    s = Snapshot("s", live.matches_url(), OBSERVED, None, None, 1, "x", "application/json", True)
    rows, issues = fdo.parse_matches(doc, s, fdo.TeamReconciler(set()))
    assert rows.empty and all("not mapped to the league parser" in i for i in issues)


# --- prospective inputs, ledger, dashboard view ---------------------------------------------
def test_inputs_merge_and_availability(data):
    inp = live.build_cl_inputs(data, SnapshotStore(data), AS_OF)
    assert inp.competition == "CL" and inp.source == fdo.PROVIDER
    assert not inp.errors, inp.errors
    cur = inp.frame[inp.frame["season"] == "2030/31"]
    assert len(cur) == 144 and cur["fthg"].notna().sum() == 108
    played = cur[cur["fthg"].notna()]
    assert (played["result_available_utc"] >= pd.Timestamp(OBSERVED)).all()
    assert len(inp.frame) == 408 + 144


def test_inputs_refuse_history_held_after_forecast_time(data):
    from notadegen.ledger import LedgerError
    with pytest.raises(LedgerError):
        live.build_cl_inputs(data, SnapshotStore(data), datetime(2000, 1, 1, tzinfo=UTC))


def test_cl_rejects_history_from_a_different_build_than_its_report(data):
    from notadegen.ledger import LedgerError

    reports = data / "reports"
    reports.mkdir()
    (reports / "cl_ingest.json").write_text(json.dumps({"content_hash": "older-build"}),
                                           encoding="utf-8")
    with pytest.raises(LedgerError, match="does not match"):
        live.build_cl_inputs(data, SnapshotStore(data), AS_OF)


def test_cl_refresh_preserves_observation_of_unchanged_result(data):
    store = SnapshotStore(data)
    newer = AS_OF - timedelta(minutes=1)
    latest = store.save((FX / "football_data_org_cl_matches_synthetic.json").read_bytes(),
                        live.matches_url(), newer)
    inputs = live.build_cl_inputs(data, store, AS_OF)
    played = inputs.frame.loc[inputs.frame["season"].eq("2030/31") & inputs.frame.fthg.notna()]
    assert played.result_available_utc.max() == pd.Timestamp(OBSERVED)
    entries = [s for s in inputs.snapshots if s["snapshot_id"] == latest.snapshot_id]
    assert {s["observed_at_utc"] for s in entries} == {OBSERVED.isoformat(), newer.isoformat()}


def test_cl_missing_archived_payload_keeps_latest_verified_snapshot(data):
    store = SnapshotStore(data)
    archived = store.save(b'{"matches":[]}', live.matches_url(), OBSERVED - timedelta(hours=1))
    (store.root / archived.raw_path).chmod(0o644)
    (store.root / archived.raw_path).unlink()
    inputs = live.build_cl_inputs(data, store, AS_OF)
    assert not inputs.errors
    assert any("archived CL snapshot unavailable" in warning for warning in inputs.warnings)
    assert archived.snapshot_id not in {s["snapshot_id"] for s in inputs.snapshots}


def test_collect_cl_into_ledger_and_outcomes(data, monkeypatch):
    # No domestic file in this data folder: CL v2's elo_global must abstain, not crash.
    monkeypatch.setenv("NOTADEGEN_DATA_DIR", str(data))
    store = SnapshotStore(data)
    inp = live.build_cl_inputs(data, store, AS_OF)
    led = Ledger(data / "ledger" / "forecasts.jsonl", clock=lambda: AS_OF)
    s = live.collect_cl(led, inp)
    sets = live.load_cl_model_sets()
    n_models = sum(len(d["models"]) for d in sets.values())
    assert s["competition"] == "CL" and s["abstained"] == s["fixtures"]  # elo_global only
    assert s["recorded"] + s["abstained"] == n_models * s["fixtures"] > 0
    reasons = [x for r in led.records() if r.get("abstained") for x in r["abstain_reasons"]]
    assert any("cl-ingest-domestic" in x for x in reasons)
    rec = led.records()[0]
    assert rec["competition"] == "CL" and rec["model_version"] == "cl_v1"
    assert rec["config_hash"] == "fbdb0585cfb75265"
    assert {"p_home", "p_draw", "p_away", "p_over_2_5"} <= set(rec["markets"])
    assert led.verify()[0]
    # a later snapshot with match day 7 played -> 90-minute outcomes appended
    doc = json.loads((FX / "football_data_org_cl_matches_synthetic.json").read_text())
    for m in doc["matches"]:
        if m.get("matchday") == 7:
            m["status"] = "FINISHED"
            m["score"]["fullTime"] = {"home": 1, "away": 1}
    later = datetime(2031, 1, 23, 12, tzinfo=UTC)
    store.save(json.dumps(doc).encode(), live.matches_url(), later)
    inp2 = live.build_cl_inputs(data, store, later + timedelta(minutes=5))
    led2 = Ledger(led.path, clock=lambda: later + timedelta(minutes=5))
    from notadegen.prospective import prospective_summary, record_outcomes
    assert record_outcomes(led2, inp2) > 0
    summ = prospective_summary(led2, n_boot=20)
    assert "CL" in summ["by_competition"] and not summ["by_horizon"]


def test_dashboard_view(data):
    view = live.cl_dashboard_view(data, AS_OF, days_ahead=14)
    assert not view.inputs.errors and view.config_hash == "fbdb0585cfb75265"
    assert len(view.fixtures) == 36 and not view.model_errors  # MD7 + MD8
    models = set(view.forecasts["model"])
    assert {"naive", "elo_cl", "poisson"} <= models
    p = view.forecasts[["p_home", "p_draw", "p_away"]].sum(axis=1)
    assert np.allclose(p, 1.0)
    assert view.ties.empty  # no knockout tie with decided clubs yet


def test_scheduled_run_runs_cl_without_breaking_pl(data, monkeypatch):
    from notadegen.scheduled import scheduled_run
    monkeypatch.delenv("FOOTBALL_DATA_ORG_API_KEY", raising=False)
    monkeypatch.chdir(data)
    st = scheduled_run(data, fetch=False, now_fn=lambda: AS_OF)
    assert "no database" in st["competitions"]["PL"]["error"]  # PL fails: no PL database
    cl = st["competitions"]["CL"]
    assert cl["collect"]["recorded"] > 0 and st["steps"]["ledger"]["ok"]
    st2 = scheduled_run(data, fetch=False, competitions=("PL",), now_fn=lambda: AS_OF)
    assert "CL" not in st2["competitions"]


# --- tie simulator (hand-computable) ----------------------------------------------------------
def _point(h, a, g=10):
    m = np.zeros((g + 1, g + 1))
    m[h, a] = 1.0
    return m


def test_ties_hand_computed():
    # A won leg 1 2-0; leg 2 (B at home) certainly 1-0 to B -> A advances on aggregate
    assert p_advance((2, 0), _point(1, 0)) == 1.0
    # leg 2 certainly 2-0 to B -> aggregate level; both expect 0 extra-time goals here
    # (expected goals 2 and 0 -> ET rates 2/3 and 0): A cannot score in ET
    p = p_advance((2, 0), _point(2, 0))
    lam_b, lam_a = 2.0, 0.0
    assert p == pytest.approx(extra_time_win(lam_a, lam_b))
    assert p == pytest.approx(0.5 * np.exp(-2 / 3))  # only a goalless ET reaches penalties
    # zero expected goals in ET -> penalties 50/50
    assert p_advance((1, 1), _point(0, 0)) == pytest.approx(0.5)
    # leg 1 unknown: a 50/50 mixture of A winning 1-0 and losing 0-1, leg 2 0-0
    m1 = 0.5 * _point(1, 0) + 0.5 * _point(0, 1)
    assert p_advance(m1, _point(0, 0)) == pytest.approx(0.5)
    # single final: home win 0.5, draw 0.2 -> with zero ET goals penalties split the draw
    m = 0.5 * _point(1, 0) + 0.2 * _point(0, 0) + 0.3 * _point(0, 1)
    lam_h, lam_a = expected_goals(m)
    assert p_win_single(m) == pytest.approx(0.5 + 0.2 * extra_time_win(lam_h, lam_a))
    assert 0.5 < p_win_single(m) < 0.7


def test_tie_table_uses_leg1_score():
    season = pd.DataFrame({
        "tie_id": ["t", "t"], "round": ["Round of 16"] * 2, "stage": ["knockout"] * 2,
        "home": ["A", "B"], "away": ["B", "A"], "fixture_id": ["f1", "f2"],
        "kickoff_utc": pd.to_datetime(["2031-03-03 20:00", "2031-03-11 20:00"], utc=True),
        "fthg": [3.0, np.nan], "ftag": [0.0, np.nan]})
    t = live.tie_table(season, {("f2", "m"): _point(2, 0)}, ["m"], {"t"})
    assert t.iloc[0]["leg1_score"] == "3-0" and t.iloc[0]["p_advance_a::m"] == 1.0


def test_tie_table_projects_both_future_legs():
    kickoff = pd.to_datetime(["2031-03-03 20:00", "2031-03-11 20:00"], utc=True)
    season = pd.DataFrame({
        "tie_id": ["t", "t"], "round": ["Round of 16"] * 2, "stage": ["knockout"] * 2,
        "home": ["A", "B"], "away": ["B", "A"], "fixture_id": ["f1", "f2"],
        "kickoff_utc": kickoff, "result_available_utc": pd.to_datetime([None, None], utc=True),
        "fthg": [np.nan, np.nan], "ftag": [np.nan, np.nan]})
    matrices = {("f1", "m"): _point(2, 0), ("f2", "m"): _point(1, 0)}
    cutoff = kickoff[0] - pd.Timedelta(days=1)
    row = live.tie_table(season, matrices, ["m"], {"t"}, as_of=cutoff).iloc[0]
    assert row["p_advance_a::m"] == 1.0
    del matrices[("f2", "m")]
    row = live.tie_table(season, matrices, ["m"], {"t"}, as_of=cutoff).iloc[0]
    assert row["note"] and pd.isna(row["p_advance_a::m"])


def test_tie_table_refuses_legs_that_do_not_mirror():
    season = pd.DataFrame({
        "tie_id": ["t", "t"], "round": ["Round of 16"] * 2, "stage": ["knockout"] * 2,
        "home": ["A", "A"], "away": ["B", "B"], "fixture_id": ["f1", "f2"],
        "kickoff_utc": pd.to_datetime(["2031-03-03 20:00", "2031-03-11 20:00"], utc=True),
        "fthg": [3.0, np.nan], "ftag": [0.0, np.nan]})
    t = live.tie_table(season, {("f2", "m"): _point(2, 0)}, ["m"], {"t"})
    assert "mirror" in t.iloc[0]["note"] and "p_advance_a::m" not in t


@pytest.mark.parametrize("stage", ["playoff", "knockout", "final"])
def test_single_fixture_qualification_requires_final(stage):
    season = pd.DataFrame({
        "tie_id": ["t"], "round": ["Round"], "stage": [stage], "neutral": [True],
        "home": ["A"], "away": ["B"], "fixture_id": ["f1"],
        "kickoff_utc": pd.to_datetime(["2031-03-03 20:00"], utc=True),
        "fthg": [np.nan], "ftag": [np.nan]})
    row = live.tie_table(season, {("f1", "m"): _point(2, 0)}, ["m"], {"t"}).iloc[0]
    if stage == "final":
        assert row["p_advance_a::m"] == 1.0
    else:
        assert row["note"] and "p_advance_a::m" not in row


def test_tie_table_waits_for_first_leg_availability():
    season = pd.DataFrame({
        "tie_id": ["t", "t"], "round": ["Round of 16"] * 2, "stage": ["knockout"] * 2,
        "home": ["A", "B"], "away": ["B", "A"], "fixture_id": ["f1", "f2"],
        "kickoff_utc": pd.to_datetime(["2031-03-03 20:00", "2031-03-11 20:00"], utc=True),
        "result_available_utc": pd.to_datetime(["2031-03-03 23:00", None], utc=True),
        "fthg": [3.0, np.nan], "ftag": [0.0, np.nan]})
    matrices = {("f2", "m"): _point(2, 0)}
    cutoff = pd.Timestamp("2031-03-03 23:00", tz="UTC")
    held = live.tie_table(season, matrices, ["m"], {"t"}, as_of=cutoff).iloc[0]
    assert held["note"] and "p_advance_a::m" not in held
    row = live.tie_table(season, matrices, ["m"], {"t"},
                         as_of=cutoff + pd.Timedelta(seconds=1)).iloc[0]
    assert row["p_advance_a::m"] == 1.0


def test_domestic_model_is_bound_to_captured_bytes(data):
    import hashlib
    import os

    from notadegen.cl.global_elo import DomesticDataMissing

    path = data / "cl" / "domestic_matches.csv"
    path.write_bytes(b"original bytes")
    os.utime(path, (OBSERVED.timestamp(), OBSERVED.timestamp()))
    inputs = live.build_cl_inputs(data, SnapshotStore(data), AS_OF)
    path.write_bytes(b"replacement bytes")
    os.utime(path, (AS_OF.timestamp(), AS_OF.timestamp()))
    model = live._live_model(inputs, {"model": "elo_global"})
    assert model.domestic_content == b"original bytes"
    assert inputs.snapshots[-1]["snapshot_id"] == (
        "sha256:" + hashlib.sha256(model.domestic_content).hexdigest())
    missing = live.build_cl_inputs(data, SnapshotStore(data), AS_OF)
    with pytest.raises(DomesticDataMissing, match="cl-ingest-domestic"):
        live._live_model(missing, {"model": "elo_global"})


def test_models_without_neutral_term_abstain_on_the_final():
    from notadegen.cl.models import NEUTRAL_AWARE, build_cl_live_model
    hist = _history()
    as_of = hist["kickoff_utc"].max() + pd.Timedelta(days=1)
    fx = hist.tail(2).copy().reset_index(drop=True)
    fx["neutral"] = [False, True]
    for cfg in ({"model": "poisson", "half_life_days": 365}, {"model": "naive"}):
        m = build_cl_live_model(cfg).fit(hist, as_of)
        assert m.predict_matrix(fx.iloc[[0]]).shape[0] == 1
        with pytest.raises(ValueError, match="neutral"):
            m.predict_matrix(fx)
    assert "elo_cl" in NEUTRAL_AWARE
    elo = build_cl_live_model({"model": "elo_cl"}).fit(hist, as_of)
    assert elo.predict_matrix(fx).shape[0] == 2


def test_lookalike_club_name_is_an_error_until_reviewed():
    doc = json.loads((FX / "football_data_org_cl_knockouts_synthetic.json").read_text())
    m = doc["matches"][0]
    m["homeTeam"] = {"id": 6, "name": "SV Birch Rovers"}
    s = Snapshot("snap1", live.matches_url(), datetime(2031, 5, 1, tzinfo=UTC), None, None, 1,
                 "x", "application/json", True)
    rec = _rec(areas={6: "ESP"})
    _, issues = live.parse_cl_matches({"matches": [m]}, s, rec)
    assert any(i.startswith("error") and "Birch" in i for i in issues)
    ok = live.ClTeamReconciler(live.history_index(_history()), aliases={}, areas={6: "ESP"},
                               confirmed_new={"SV Birch Rovers"})
    _, issues2 = live.parse_cl_matches({"matches": [m]}, s, ok)
    assert not any(i.startswith("error") and "Birch" in i for i in issues2)


def test_stale_results_error_names_fixtures_status_and_snapshot(data):
    later = datetime(2031, 1, 22, 12, tzinfo=UTC)  # MD7 kicked off 2031-01-21 20:00
    inputs = live.build_cl_inputs(data, SnapshotStore(data), later)
    stale = [e for e in inputs.errors if "without a result" in e]
    assert stale and "status=" in stale[0] and "snapshot observed 2031-01-19" in stale[0]


def test_reviewed_aliases_file_maps_aek_and_lists_newcomers():
    doc = json.loads(live.ALIAS_PATH.read_text(encoding="utf-8"))
    assert team_key(doc["aliases"]["PAE AEK"])[1] == "GRE"
    assert "Como 1907" in doc["confirmed_new"]


def test_diagnose_script_lists_late_matches(data, capsys):
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "diag", Path(__file__).parents[1] / "scripts" / "diagnose_cl_results.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.main(["--data-dir", str(data)], now=datetime(2031, 1, 22, 12, tzinfo=UTC)) == 0
    out = capsys.readouterr().out
    assert "without a final status" in out and "status=" in out and "lastUpdated=" in out
