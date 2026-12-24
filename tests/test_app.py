"""Dashboard data helpers (pure) and Streamlit AppTest smoke tests. Synthetic data only."""

import json
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from conftest import make_synthetic_league
from test_pipeline import _json, _pairs

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from app import dashboard_data as dd  # noqa: E402
from notadegen.evaluation.metrics import summarize  # noqa: E402
from notadegen.evaluation.walkforward import walk_forward  # noqa: E402
from notadegen.pipeline import build  # noqa: E402

TEAMS = ["Alpha Town", "Bravo City", "Charlie Rovers", "Delta United", "Echo Athletic",
         "Foxtrot Wanderers", "Golf Albion", "Hotel County", "India Borough", "Juliet Rangers"]
N_ROUNDS_PLAYED = 16
MODELS = [{"model": m} for m in ("naive", "poisson", "dixon_coles", "elo")]


def synth_txt(n_played_rounds: int = N_ROUNDS_PLAYED) -> str:
    """One synthetic 2030/31 season: 18 rounds of 5 matches; later rounds are unplayed."""
    rng = np.random.default_rng(3)
    n = len(TEAMS)
    ring = list(range(n))
    rounds = []
    for _ in range(n - 1):
        rounds.append([(ring[i], ring[n - 1 - i]) for i in range(n // 2)])
        ring = [ring[0], ring[-1], *ring[1:-1]]
    rounds = rounds + [[(a, h) for h, a in r] for r in rounds]
    lines = ["= Synthetic League 2030/31", "",
             "# Date       Sat Aug 10 2030 - Sun May 18 2031 (281d)", ""]
    for i, rnd in enumerate(rounds):
        day = date(2030, 8, 10) + timedelta(days=7 * i)
        lines += [f"▪ Matchday {i + 1}", f"{day:%a %b} {day.day}"]
        for h, a in rnd:
            if i < n_played_rounds:
                score = f"{rng.poisson(1.6)}-{rng.poisson(1.2)}"
            else:
                score = "v"
            lines.append(f"  15:00  {TEAMS[h]:<22} {score}  {TEAMS[a]}")
    return "\n".join(lines) + "\n"


@pytest.fixture
def built(store, t0):
    return build(_pairs(store, t0, synth_txt(), _json([])))


@pytest.fixture
def frame(built) -> pd.DataFrame:
    return dd.build_frame(built.tables)


def last_played_fixture(df: pd.DataFrame) -> str:
    return dd.played_fixtures(df, "2030/31").iloc[-1]["fixture_id"]


def test_synthetic_season_parses(frame):
    assert len(frame) == 90
    assert frame["fthg"].notna().sum() == 80
    assert frame["home"].nunique() == 10


# --- configuration and files -------------------------------------------------------------------
def test_missing_config_falls_back_with_warning(tmp_path):
    models, frozen, warns = dd.load_models_config(tmp_path / "nope.json")
    assert [m["model"] for m in models] == ["naive", "poisson", "dixon_coles", "elo"]
    assert frozen is None
    assert any("not frozen" in w for w in warns)


def test_frozen_config_is_read(tmp_path):
    from notadegen.evaluation.protocol import freeze

    freeze([{"model": "naive", "window_days": 365}], "test", tmp_path / "models.json")
    models, frozen, warns = dd.load_models_config(tmp_path / "models.json")
    assert models == [{"model": "naive", "window_days": 365}]
    assert frozen and warns == []


def test_missing_reports_degrade_gracefully(tmp_path):
    assert dd.load_ingest_report(tmp_path) is None
    assert dd.load_eval_reports(tmp_path) == {}
    assert dd.coverage_table(None).empty
    assert dd.issues_table(None).empty
    assert dd.run_summary(None) == {}


def test_ingest_report_helpers():
    rep = {"run": {"started_at_utc": "2030-08-01T12:00:00+00:00", "content_hash": "abc",
                   "source_refs": json.dumps({"openfootball/england": "deadbeef"})},
           "full_hash": "def", "coverage": [{"season": "2030/31", "fixtures": 5}],
           "issues_by_check": {"reconcile_time:warning": 2, "parse_txt:error": 1}}
    run = dd.run_summary(rep)
    assert run["source_refs"] == {"openfootball/england": "deadbeef"}
    assert run["content_hash"] == "abc" and run["full_hash"] == "def"
    assert list(dd.coverage_table(rep)["season"]) == ["2030/31"]
    it = dd.issues_table(rep)
    assert set(it["severity"]) == {"warning", "error"} and it["count"].sum() == 3


# --- freshness ---------------------------------------------------------------------------------
def test_freshness_counts_past_fixtures_without_results(frame):
    now = pd.Timestamp("2030-12-20", tz="UTC")  # after every fixture of the synthetic season
    f = dd.freshness(frame, now)
    assert f["past_without_result"] == 10
    assert f["overdue_by_season"] == {"2030/31": 10}
    assert f["latest_result_date"] == date(2030, 11, 23)
    assert f["days_since"] == 27 and f["stale"]
    assert "10 past fixtures" in dd.freshness_message(f)


def test_freshness_not_stale_when_lag_is_small(frame):
    f = dd.freshness(frame, pd.Timestamp("2030-11-25 12:00", tz="UTC"))
    assert f["past_without_result"] == 0 and f["days_since"] == 2 and not f["stale"]


# --- forecast contexts -------------------------------------------------------------------------
def test_retro_context_uses_only_results_before_anchor(frame):
    fid = last_played_fixture(frame)
    ctx = dd.retro_context(frame, fid)
    kick = ctx.fixture.iloc[0]["kickoff_utc"]
    assert ctx.cutoff == kick - pd.Timedelta(hours=24)
    assert ctx.anchor == ctx.cutoff.floor("D") and ctx.anchor <= ctx.cutoff
    assert (ctx.train["result_available_utc"] < ctx.anchor).all()
    assert fid not in set(ctx.train["fixture_id"])
    assert len(ctx.train) == 75  # rounds 1-15 (the target is in round 16, a week later)
    assert "downloaded after the fact" in ctx.label


def test_scheduled_fixtures_are_real_and_future(frame):
    now = pd.Timestamp("2030-11-25 12:00", tz="UTC")
    sch = dd.scheduled_fixtures(frame, now)
    assert len(sch) == 10 and sch["fthg"].isna().all()
    assert (sch["kickoff_utc"] > now).all()
    assert dd.scheduled_fixtures(frame, pd.Timestamp("2031-01-01", tz="UTC")).empty
    ctx = dd.scheduled_context(frame, sch.iloc[0]["fixture_id"], now)
    assert ctx.cutoff == ctx.anchor <= now
    assert (ctx.train["result_available_utc"] < ctx.anchor).all() and len(ctx.train) == 80


def test_forecast_tables_and_distributions(frame):
    ctx = dd.retro_context(frame, last_played_fixture(frame))
    fits = dd.fit_models(ctx.train, ctx.anchor, MODELS)
    table, mats, abstained = dd.forecast(fits, ctx.fixture)
    assert abstained == {} and list(table.columns) == dd.MARKET_COLUMNS
    assert list(table["Model"]) == ["naive", "poisson", "dixon_coles", "elo"]
    np.testing.assert_allclose(table[["P(home)", "P(draw)", "P(away)"]].sum(axis=1), 1.0)
    assert (table["P(over 1.5)"] >= table["P(over 2.5)"]).all()
    assert (table["P(over 2.5)"] >= table["P(over 3.5)"]).all()
    shown = dd.format_market_table(table)
    assert shown["P(home)"].str.endswith("%").all()
    m = mats["poisson"]
    grid = dd.score_grid(m)
    assert grid.shape == (7, 7) and 0.9 < grid.to_numpy().sum() <= 1.0
    assert len(dd.grid_long(m)) == 49
    d = dd.goal_distributions(m)
    assert d["total"].index[-1] == "8+" and d["home"].index[-1] == "6+"
    for v in d.values():
        assert v["Probability"].sum() == pytest.approx(1.0)
    assert dd.actual_result(ctx.fixture) is not None


def test_models_abstain_when_training_data_is_missing(frame):
    now = pd.Timestamp("2030-08-01", tz="UTC")
    fid = dd.scheduled_fixtures(frame, now).iloc[0]["fixture_id"]
    ctx = dd.scheduled_context(frame, fid, now)
    assert ctx.train.empty
    table, mats, abstained = dd.forecast(dd.fit_models(ctx.train, ctx.anchor, MODELS),
                                         ctx.fixture)
    assert table.empty and mats == {} and set(abstained) == {m["model"] for m in MODELS}
    assert dd.actual_result(ctx.fixture) is None


def test_thin_data_flag_for_teams_with_little_recent_history(frame):
    ctx = dd.retro_context(frame, last_played_fixture(frame))
    assert dd.limitations(ctx)["thin"] == []
    later = dd.Context(ctx.mode, ctx.fixture, ctx.cutoff, ctx.anchor + pd.Timedelta(days=800),
                       ctx.train, ctx.label)
    lim = dd.limitations(later)
    assert len(lim["thin"]) == 2 and lim["n_train"] == 75


# --- team history ------------------------------------------------------------------------------
def test_team_history(frame):
    teams = dd.team_options(frame)
    assert set(teams) == set(TEAMS)
    tid = teams["Alpha Town"]
    m = dd.team_matches(frame, tid)
    assert len(m) == 16 and m["date"].is_monotonic_increasing
    s = dd.season_summary(m).iloc[0]
    assert s["P"] == 16 and s["W"] + s["D"] + s["L"] == 16
    assert s["Pts"] == 3 * s["W"] + s["D"] and s["GD"] == s["GF"] - s["GA"]
    assert s["GF"] == m["gf"].sum()
    last = dd.last_results(m, 10)
    assert len(last) == 10 and last["Date"].is_monotonic_decreasing
    assert set(last["Result"]) <= {"W", "D", "L"}
    roll = dd.rolling_goals(m, 10)
    assert list(roll.columns) == ["Goals for", "Goals against"] and len(roll) > 5
    cut = dd.team_matches(frame, tid, pd.Timestamp("2030-09-15", tz="UTC"))
    assert 0 < len(cut) < 16
    assert dd.season_summary(dd.team_matches(frame, tid, pd.Timestamp("2020-01-01", tz="UTC"))
                             ).empty


# --- evaluation reports ------------------------------------------------------------------------
@pytest.fixture(scope="module")
def eval_report() -> dict:
    df = make_synthetic_league(n_teams=8, seasons=3)
    preds = walk_forward(df, MODELS, ["2032/33"])
    rep = json.loads(json.dumps(summarize(preds, n_boot=40), default=str))
    rep.update({"split": "dev", "config_hash": "abc123", "label": "retrospective backtest",
                "test_set_status": "untouched"})
    return rep


def test_eval_tables(eval_report):
    h = dd.eval_header(eval_report)
    assert h["n_fixtures"] == eval_report["n_fixtures"] and h["test_set_status"] == "untouched"
    mt = dd.metrics_table(eval_report)
    assert list(mt["Model"]) == sorted(eval_report["models"])
    assert "Log loss 1X2" in mt.columns and "[" in mt.iloc[0]["Log loss 1X2"]
    diff = dd.diff_table(eval_report)
    assert "naive" not in set(diff["Model"]) and len(diff) == 3
    pairs = dd.ci_includes_zero(eval_report)
    flagged = sum("CI includes 0" in str(v) for v in diff.to_numpy().ravel())
    assert flagged == len(pairs)
    cal = dd.calibration_summary(eval_report)
    assert set(cal["Market"]) == set(dd.CALIBRATION_LABELS.values())
    assert not dd.by_season_frame(eval_report).empty
    rates = dd.base_rate_table(eval_report)
    assert rates.loc[rates["Market"] == "Draw", "Observed"].iloc[0] == pytest.approx(
        eval_report["observed"]["draw"])
    mean_home = rates.loc[rates["Market"] == "Home win", "poisson"].iloc[0]
    assert 0.0 < mean_home < 1.0


def test_load_eval_reports_reads_available_splits(tmp_path, eval_report):
    (tmp_path / "reports").mkdir()
    (tmp_path / "reports" / "eval_validation.json").write_text(json.dumps(eval_report))
    (tmp_path / "reports" / "eval_test.json").write_text("not json")
    assert list(dd.load_eval_reports(tmp_path)) == ["validation"]


# --- Streamlit AppTest (CI only: needs streamlit and duckdb) ----------------------------------
def write_data_dir(base: Path, built, eval_report) -> None:
    from notadegen import cli
    from notadegen.quality import coverage_rows
    from notadegen.store import DB_NAME, write_build

    t = datetime(2030, 8, 1, 12, 0, tzinfo=UTC)
    run = built.ingest_run_row(t)
    write_build(base / DB_NAME, built, run)
    reports = base / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    report = {"run": run, "full_hash": built.full_hash,
              "coverage": coverage_rows(built.tables, built.stats, t.date()),
              "issues_by_check": cli._issue_counts(built.tables["data_issue"])}
    (reports / "ingest_report.json").write_text(
        json.dumps(report, default=cli._json_default), encoding="utf-8")
    (reports / "eval_dev.json").write_text(json.dumps(eval_report), encoding="utf-8")


def app_test(monkeypatch, data_dir: Path):
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("NOTADEGEN_DATA_DIR", str(data_dir))
    return AppTest.from_file(str(REPO / "app" / "streamlit_app.py"), default_timeout=180)


def test_app_renders_every_section(monkeypatch, tmp_path, built, eval_report):
    pytest.importorskip("streamlit")
    pytest.importorskip("duckdb")
    write_data_dir(tmp_path, built, eval_report)
    at = app_test(monkeypatch, tmp_path)
    at.run(timeout=180)
    assert not at.exception
    for section in ["Overview", "Fixture forecast", "Team history", "Model evaluation",
                    "Limitations & warnings", "Data coverage & freshness"]:
        at.sidebar.radio(key="section").set_value(section).run(timeout=180)
        assert not at.exception, section
    # forecast, retrospective default: a table of model probabilities is shown
    at.sidebar.radio(key="section").set_value("Fixture forecast").run(timeout=180)
    assert len(at.dataframe) >= 1
    at.radio(key="mode").set_value("Scheduled fixtures (2026/27)").run(timeout=180)
    assert not at.exception


def test_public_mode_hides_local_details(monkeypatch, tmp_path, built, eval_report):
    """NOTADEGEN_PUBLIC=1: no local data path or machine status in the sidebar."""
    pytest.importorskip("streamlit")
    pytest.importorskip("duckdb")
    write_data_dir(tmp_path, built, eval_report)
    monkeypatch.setenv("NOTADEGEN_PUBLIC", "1")
    at = app_test(monkeypatch, tmp_path)
    at.run(timeout=180)
    assert not at.exception
    captions = [c.value for c in at.sidebar.caption]
    assert not any(str(tmp_path) in c for c in captions)
    assert not any("Last scheduled run" in c for c in captions)
    assert any("Public read-only view" in c for c in captions)


def test_overview_charts_from_report(eval_report):
    from app import ui
    diffs = ui.diff_frame(eval_report)
    assert not diffs.empty and set(diffs["Verdict"]) <= {
        "Better than naive", "Not distinguishable", "Worse than naive"}
    assert ui.diff_charts(eval_report)
    assert ui.reliability_chart(eval_report, "p_home", "Home win") is not None
    assert ui.model_color("naive") == ui.NEUTRAL
    assert ui.model_color("poisson") == ui.model_color("poisson (v2.1)")


def test_app_without_database_shows_commands(monkeypatch, tmp_path):
    pytest.importorskip("streamlit")
    at = app_test(monkeypatch, tmp_path / "empty")
    at.run(timeout=60)
    assert not at.exception
    assert any("uv run notadegen ingest" in c.value for c in at.code)
    assert len(at.error) == 1


def test_app_without_reports_degrades_gracefully(monkeypatch, tmp_path, built, eval_report):
    pytest.importorskip("streamlit")
    pytest.importorskip("duckdb")
    write_data_dir(tmp_path, built, eval_report)
    for p in (tmp_path / "reports").iterdir():
        p.unlink()
    at = app_test(monkeypatch, tmp_path)
    at.run(timeout=180)
    assert not at.exception
    at.sidebar.radio(key="section").set_value("Model evaluation").run(timeout=180)
    assert not at.exception and len(at.info) >= 1


# --- Sprint 2: current-fixture intelligence and prospective ledger -------------------------------
NOW_SYNTH = "2030-11-28T12:00:00+00:00"  # synthetic 2030/31: rounds 17-18 are still to play


def test_intel_helpers(frame):
    from app import intel_data as intel
    cut = pd.Timestamp(NOW_SYNTH)
    team = frame["home_team_id"].iloc[0]
    ft = intel.form_table(frame, team, cut)
    assert set(ft["Venue"]) == {"All", "Home", "Away"}
    assert (ft["Matches"] <= ft["Last N"]).all()
    adj = intel.opponent_adjusted(frame, team, cut)
    assert adj is not None and adj["matches"] >= 3
    up = intel.upcoming_table(frame, cut, days=14)
    assert len(up) == 10 and up["fthg"].isna().all() and (up["kickoff_utc"] > cut).all()
    rc = intel.rest_and_congestion(frame, team, up["kickoff_utc"].iloc[0])
    assert rc["rest_days"] is not None and rc["rest_days"] > 0
    assert 1 <= rc["matches_28d"] <= 4
    cfgs, warns = intel.model_configs()
    assert any(c["label"].endswith("v1 (frozen)") for c in cfgs) and not warns
    # no ledger and no research: views are empty, never invented
    assert all(v.empty for v in intel.evidence_view(REPO / "nope", "A", "B", "2030-12-01")
               .values())


def test_opponent_adjustment_uses_only_results_before_cutoff(frame):
    from app import intel_data as intel
    cut = pd.Timestamp(NOW_SYNTH)
    team = frame["home_team_id"].iloc[0]
    later = frame.copy()
    future = later["kickoff_utc"] > cut
    later.loc[future, ["fthg", "ftag"]] = 9.0  # results after the cut-off must not matter
    assert intel.opponent_adjusted(frame, team, cut) == intel.opponent_adjusted(later, team, cut)
    assert intel.form_table(frame, team, cut).equals(intel.form_table(later, team, cut))


def test_app_upcoming_and_ledger_pages(monkeypatch, tmp_path, built, eval_report):
    pytest.importorskip("streamlit")
    pytest.importorskip("duckdb")
    from notadegen.ledger import Ledger
    from notadegen.prospective import build_inputs, collect, load_model_sets
    from notadegen.research import EvidenceStore
    from notadegen.snapshots import SnapshotStore
    from notadegen.store import DB_NAME, latest_run, read_tables

    write_data_dir(tmp_path, built, eval_report)
    now = pd.Timestamp(NOW_SYNTH)
    tables = read_tables(tmp_path / DB_NAME)
    inputs = build_inputs(tables, latest_run(tmp_path / DB_NAME), SnapshotStore(tmp_path),
                          (now - pd.Timedelta(hours=1)).to_pydatetime())
    sets = {k: v for k, v in load_model_sets().items()}
    led = Ledger(tmp_path / "ledger" / "forecasts.jsonl",
                 clock=lambda: inputs.as_of)
    summary = collect(led, inputs, sets)
    assert summary["recorded"] == 0 and summary["abstained"] > 0 and led.verify()[0]
    r = inputs.frame[inputs.frame["fthg"].isna()].iloc[0]
    EvidenceStore(tmp_path / "research" / "evidence.jsonl").import_items([{
        "fixture_date": str(r["kickoff_utc"].date()), "team": r["home"], "category": "injury",
        "status": "reported", "claim": "Invented test item.", "source_url": "https://example.com/x",
        "source_name": "Example", "retrieved_at_utc": "2030-11-27T10:00:00Z",
        "player": "Invented Player", "availability": "out", "position": "FWD",
        "season_starts": 10, "team_matches_played": 12,
        "stats_source_url": "https://example.com/stats"}],
        source_file="t.json", now=now.to_pydatetime())
    monkeypatch.setenv("NOTADEGEN_NOW", NOW_SYNTH)
    at = app_test(monkeypatch, tmp_path)
    at.run(timeout=180)
    assert not at.exception
    assert at.header[0].value == "Overview"  # landing page
    at.sidebar.radio(key="section").set_value("Upcoming fixtures").run(timeout=180)
    assert not at.exception
    assert at.header[0].value == "Upcoming fixtures"
    assert any("kickoff is provisional" in i.value for i in at.info)
    assert any("Simulated current time" in w.value for w in at.warning)
    assert any("Availability impact" in m.value for m in at.markdown)

    # Add a resolved fixture from a confirmed schedule to exercise the cohort display.
    inputs.source = "football-data.org"
    inputs.current = inputs.frame[["fixture_id"]]
    assert collect(led, inputs, sets)["recorded"] > 0
    forecast = next(rec for rec in led.records() if not rec["abstained"])
    kickoff = pd.Timestamp(forecast["kickoff_utc"])
    finished = kickoff + pd.Timedelta(hours=4)
    led.clock = finished.to_pydatetime
    led.add_outcome(fixture_id=forecast["fixture_id"], fthg=1, ftag=0, status="played",
                    observed_at_utc=finished.to_pydatetime(), snapshot_id=None, source="test",
                    kickoff_utc=kickoff.to_pydatetime())
    at.sidebar.radio(key="section").set_value("Prospective ledger").run(timeout=180)
    assert not at.exception
    assert any("integrity verified" in s.value for s in at.success)
    assert any(forecast["code_fingerprint"] in e.label and "prospective_v2" in e.label
               for e in at.expander)


def test_pl_refresh_uses_same_cutoff_for_display_and_fit(
    monkeypatch, tmp_path, built, eval_report
):
    pytest.importorskip("streamlit")
    pytest.importorskip("duckdb")
    from functools import partial

    from notadegen.ingest import football_data_org as fdo
    from notadegen.prospective import PROSPECTIVE_V2, build_inputs
    from notadegen.research import EvidenceStore
    from notadegen.snapshots import SnapshotStore
    from notadegen.store import DB_NAME, latest_run

    write_data_dir(tmp_path, built, eval_report)
    monkeypatch.setattr(fdo, "assess", partial(fdo.assess, expected_teams=len(TEAMS),
                                             expected_fixtures=len(TEAMS) * (len(TEAMS) - 1)))
    url = fdo.FootballDataOrgClient.url("competitions/PL/matches")
    now = pd.Timestamp(NOW_SYNTH).floor("h") + pd.Timedelta(minutes=10)
    source = dd.build_frame(built.tables)
    matches = []
    for i, r in enumerate(source.itertuples(), 1):
        played = pd.notna(r.fthg)
        matches.append({
            "id": i, "season": {"startDate": "2030-08-10"},
            "utcDate": r.kickoff_utc.isoformat(),
            "status": "FINISHED" if played else "TIMED",
            "homeTeam": {"id": TEAMS.index(r.home) + 1, "name": r.home},
            "awayTeam": {"id": TEAMS.index(r.away) + 1, "name": r.away},
            "score": {"fullTime": {"home": int(r.fthg), "away": int(r.ftag)}} if played else {},
        })
    store = SnapshotStore(tmp_path)

    def save(observed):
        # Invented provider payload in an isolated store, exercising the live-only selection.
        return store.save(json.dumps({"competition": {"code": "PL"}, "matches": matches})
                          .encode(), url, observed.to_pydatetime())

    first = save(now - pd.Timedelta(minutes=5))
    upcoming = source[source["fthg"].isna() & (source["kickoff_utc"] > now)]
    nxt = upcoming.sort_values("kickoff_utc").iloc[0]
    EvidenceStore(tmp_path / "research" / "evidence.jsonl").import_items([{
        "fixture_date": str(nxt["kickoff_utc"].date()), "team": nxt["home"],
        "category": "injury", "status": "reported", "claim": "Invented test item.",
        "source_url": "https://example.com/x", "source_name": "Example",
        "retrieved_at_utc": "2030-11-27T10:00:00Z", "player": "Invented Player",
        "availability": "out", "position": "FWD", "season_starts": 10,
        "team_matches_played": 12, "stats_source_url": "https://example.com/stats"}],
        source_file="t.json", now=now.to_pydatetime())
    fits = []
    monkeypatch.setitem(sys.modules, "dashboard_data", dd)
    real_fit = dd.fit_models

    def capture(train, anchor, configs):
        fits.append((anchor, len(train), train["fthg"].sum()))
        return real_fit(train, anchor, configs)

    monkeypatch.setattr(dd, "fit_models", capture)
    monkeypatch.setenv("NOTADEGEN_NOW", now.isoformat())
    at = app_test(monkeypatch, tmp_path).run(timeout=180)
    at.sidebar.radio(key="section").set_value("Upcoming fixtures").run(timeout=180)
    assert not at.exception
    assert not at.error, [item.value for item in at.error]
    assert fits == [(now, N_ROUNDS_PLAYED * 5, source["fthg"].sum())]
    assert any(f"Fit input pool: {N_ROUNDS_PLAYED * 5} eligible results"
               in item.value for item in at.markdown)

    assert any("Availability impact" in m.value for m in at.markdown)
    assert any("Home (central)" in d.value.columns for d in at.dataframe)  # scenario rendered

    matches[0]["score"]["fullTime"]["home"] += 1
    snap = save(now + pd.Timedelta(seconds=5))
    later = now + pd.Timedelta(seconds=10)
    run = latest_run(tmp_path / DB_NAME)
    inputs = build_inputs(built.tables, run, store, later.to_pydatetime())
    assert inputs.policy == PROSPECTIVE_V2
    assert [s["snapshot_id"] for s in inputs.snapshots[1:]] == [
        first.snapshot_id, snap.snapshot_id]
    result_times = inputs.frame.set_index("fixture_id")["result_available_utc"]
    for match_id, observation in [(1, snap), (2, first)]:
        fixture_id = inputs.current.set_index("provider_match_id").loc[match_id, "fixture_id"]
        assert result_times.loc[fixture_id] == observation.observed_at_utc
    at_boundary = build_inputs(built.tables, run, store, snap.observed_at_utc)
    assert at_boundary.snapshots[-1]["snapshot_id"] == first.snapshot_id
    monkeypatch.setenv("NOTADEGEN_NOW", later.isoformat())
    at.run(timeout=180)
    assert not at.exception
    assert fits[-1] == (later, N_ROUNDS_PLAYED * 5, source["fthg"].sum() + 1)
    assert any(snap.snapshot_id[:12] in item.value and "PL matches" in item.value
               and f"{snap.observed_at_utc:%Y-%m-%d %H:%M:%S} UTC" in item.value
               for item in at.info)

    bad = store.save(b"[]", url, (now + pd.Timedelta(seconds=1)).to_pydatetime())
    inputs = build_inputs(built.tables, run, store, later.to_pydatetime())
    assert any(bad.snapshot_id[:12] in warning for warning in inputs.warnings)
    assert [s["snapshot_id"] for s in inputs.snapshots[1:]] == [snap.snapshot_id]
    available = inputs.frame["result_available_utc"].dropna()
    assert available.eq(snap.observed_at_utc).all()

    read = store.read

    def read_with_missing_prior(snapshot):
        if snapshot == bad:
            raise FileNotFoundError(snapshot.raw_path)
        return read(snapshot)

    monkeypatch.setattr(store, "read", read_with_missing_prior)
    inputs = build_inputs(built.tables, run, store, later.to_pydatetime())
    assert any("could not verify" in warning and bad.snapshot_id[:12] in warning
               for warning in inputs.warnings)
    assert inputs.frame["result_available_utc"].dropna().eq(snap.observed_at_utc).all()


def test_pl_history_held_after_all_inputs_are_first_observed(built, store, t0):
    from notadegen.ledger import LedgerError
    from notadegen.prospective import build_inputs

    first = store.save(b"first invented history input", "https://example.com/a",
                       t0 + timedelta(seconds=5))
    second = store.save(b"second invented history input", "https://example.com/b",
                        t0 + timedelta(seconds=10))
    store.save(store.read(first), first.source_url, t0 + timedelta(minutes=1))
    run = built.ingest_run_row(t0)
    run["snapshot_ids"] = json.dumps([first.snapshot_id, second.snapshot_id])
    with pytest.raises(LedgerError, match="history"):
        build_inputs(built.tables, run, store, second.observed_at_utc)
    inputs = build_inputs(built.tables, run, store, t0 + timedelta(seconds=11))
    assert inputs.snapshots[0]["observed_at_utc"] == second.observed_at_utc.isoformat()
    run["snapshot_ids"] = json.dumps(["legacy-missing"])
    fallback = build_inputs(built.tables, run, store, t0 + timedelta(seconds=1))
    assert fallback.snapshots[0]["observed_at_utc"] == t0.isoformat()
    assert any("no local observation metadata" in warning for warning in fallback.warnings)


@pytest.mark.parametrize("competition", ["PL", "CL"])
def test_v2_outcome_keeps_provider_observation_separate_from_availability(frame, competition):
    from unittest.mock import Mock

    from notadegen.prospective import PROSPECTIVE_V2, Inputs, record_outcomes

    result = frame.loc[frame["fthg"].notna()].iloc[[0]].copy()
    fixture_id = result.iloc[0]["fixture_id"]
    kickoff = result.iloc[0]["kickoff_utc"]
    observed = kickoff + pd.Timedelta(hours=2)
    available = kickoff + pd.Timedelta(hours=3)
    result["result_available_utc"] = available
    current = result.assign(snapshot_id="provider", observed_at_utc=observed)
    ledger = Mock()
    ledger.forecasts.return_value = pd.DataFrame({"fixture_id": [fixture_id]})
    inputs = Inputs(result, available.to_pydatetime(), "football-data.org",
                    [{"observed_at_utc": kickoff.isoformat()}], current=current,
                    competition=competition, policy=PROSPECTIVE_V2)
    assert record_outcomes(ledger, inputs) == 0
    ledger.add_outcome.assert_not_called()
    inputs.as_of += timedelta(seconds=1)
    assert record_outcomes(ledger, inputs) == 1
    assert ledger.add_outcome.call_args.kwargs["observed_at_utc"] == observed
    assert ledger.add_outcome.call_args.kwargs["snapshot_id"] == "provider"


def test_status_summary_reads_local_files_only(tmp_path):
    import json as _json
    from datetime import UTC, datetime

    dd_mod = dd

    def no_task():
        return None

    now = datetime(2030, 10, 1, 12, tzinfo=UTC)
    rows = dict((a, (b, c)) for a, b, c in dd_mod.status_summary(tmp_path, now,
                                                                  task_state=no_task))
    assert rows["Last scheduled run"][1] == "info" and rows["Live data retrieved"][1] == "info"
    (tmp_path / "reports").mkdir()
    (tmp_path / "reports" / "last_run.json").write_text(_json.dumps(
        {"started_at_utc": "2030-10-01T11:05:00+00:00", "ok": True,
         "competitions": {"PL": {"collect": {"abstain_reasons": []}}, "CL": {}},
         "blocked_competitions": {"CL": ["error: 9 CL fixtures ... without a result ..."]}}))
    rows = dict((a, (b, c)) for a, b, c in dd_mod.status_summary(tmp_path, now,
                                                                  task_state=no_task))
    assert rows["Last scheduled run"][1] == "ok"
    assert "past run" in rows["Last scheduled run"][0]
    assert rows["PL forecast readiness"][1] == "ok"
    assert rows["CL forecast readiness"] == (
        "BLOCKED at last run: results incomplete (forecasts abstain)", "warn")
    (tmp_path / "reports" / "last_run.json").write_text(_json.dumps(
        {"started_at_utc": "2030-09-29T11:05:00+00:00", "ok": False}))
    assert dd_mod.status_summary(tmp_path, now, task_state=no_task)[0][2] == "warn"
    rows = dict((a, (b, c)) for a, b, c in dd_mod.status_summary(
        tmp_path, now, task_state=lambda: "disabled"))
    assert rows["Windows task"] == ("registered but DISABLED", "warn")


def test_windows_task_state_parses_schtasks():
    from types import SimpleNamespace as NS
    xml = "<Task><Settings><Enabled>false</Enabled></Settings></Task>".encode("utf-16")
    assert dd.windows_task_state(runner=lambda a: NS(returncode=0, stdout=xml)) == "disabled"
    ok = b"<Task><Settings><Enabled>true</Enabled></Settings></Task>"
    assert dd.windows_task_state(runner=lambda a: NS(returncode=0, stdout=ok)) == "enabled"
    assert dd.windows_task_state(runner=lambda a: NS(returncode=1, stdout=b"")) == \
        "not registered"


def test_report_groups():
    assert dd.report_group("test (v2.1)") == "Premier League v2.1"
    assert dd.report_group("test") == "Premier League v1 (frozen)"
    assert dd.report_group("Champions League test (CL v1)") == "Champions League (CL v1)"


def test_app_champions_league_pages(monkeypatch, tmp_path, built, eval_report):
    """CL pages on SYNTHETIC CL data: upcoming fixtures with 90-minute forecasts, the
    qualification tab, data status, evaluation and ledger, all without exceptions."""
    pytest.importorskip("streamlit")
    pytest.importorskip("duckdb")
    import test_cl_live as cl_fx

    write_data_dir(tmp_path, built, eval_report)
    from notadegen.cl.build import save_frame
    from notadegen.cl.live import history_path, matches_url, teams_url
    from notadegen.snapshots import SnapshotStore
    save_frame(cl_fx._history(), history_path(tmp_path))
    store = SnapshotStore(tmp_path)
    store.save((cl_fx.FX / "football_data_org_cl_teams_synthetic.json").read_bytes(),
               teams_url(), cl_fx.OBSERVED)
    store.save((cl_fx.FX / "football_data_org_cl_matches_synthetic.json").read_bytes(),
               matches_url(), cl_fx.OBSERVED)
    monkeypatch.setenv("NOTADEGEN_NOW", cl_fx.AS_OF.isoformat())
    at = app_test(monkeypatch, tmp_path)
    at.run(timeout=180)
    at.sidebar.radio(key="competition").set_value("Champions League").run(timeout=300)
    assert not at.exception
    at.sidebar.radio(key="section_CL").set_value("Upcoming fixtures").run(timeout=300)
    assert not at.exception
    assert any("Champions League" in h.value for h in at.header)
    # cl_v1 has no domestic dependency; the selected fixture gets a market table
    at.selectbox[0].set_value("cl_v1").run(timeout=300)
    assert not at.exception
    assert len(at.dataframe) >= 1
    # Inadequate inputs (a later clock: MD7 results missing): override off by default, no
    # probabilities; switching it on shows the override warning beside the forecasts.
    monkeypatch.setenv("NOTADEGEN_NOW", "2031-01-22T12:00:00+00:00")
    at.run(timeout=300)
    assert not at.exception
    box = [c for c in at.checkbox if c.key == "cl_force"]
    assert box and box[0].value is False
    assert any("Abstaining" in i.value for i in at.info)
    assert not any("override is ON" in w.value for w in at.warning)
    box[0].check().run(timeout=300)
    assert not at.exception
    assert any("override is ON" in w.value for w in at.warning)
    monkeypatch.setenv("NOTADEGEN_NOW", cl_fx.AS_OF.isoformat())
    at.run(timeout=300)
    for section in ["Overview", "Data coverage & freshness", "Model evaluation",
                    "Prospective ledger", "Limitations & warnings"]:
        at.sidebar.radio(key="section_CL").set_value(section).run(timeout=180)
        assert not at.exception, section
