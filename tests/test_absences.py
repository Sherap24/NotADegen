"""Availability scenario (invented clubs and players only)."""

from datetime import UTC, datetime

import numpy as np
import pandas as pd
import pytest

from notadegen.absences import (
    DEFAULT_PRIOR,
    adjust_matrix,
    evaluate_ledger,
    outlook,
    scenario_table,
    team_absences,
    team_impact,
    tilt_matrix,
)
from notadegen.models.base import markets, poisson_matrix
from notadegen.research import EvidenceError, EvidenceStore, validate_item

NOW = datetime(2026, 12, 16, 12, tzinfo=UTC)
KO = pd.Timestamp("2026-12-19T15:00Z")
BASE = {"fixture_date": "2026-12-19", "team": "Northbridge FC", "category": "injury",
        "status": "confirmed", "claim": "Invented example claim.",
        "source_url": "https://example.com/news", "source_name": "Example club site",
        "retrieved_at_utc": "2026-12-15T10:00:00Z", "availability": "out", "position": "FWD",
        "season_starts": "15", "team_matches_played": "15",
        "stats_source_url": "https://example.com/stats", "player": "Player A"}


def store(tmp_path, items, now=NOW):
    st = EvidenceStore(tmp_path / "evidence.jsonl")
    res = st.import_items(items, source_file="t.json", now=now)
    assert not res["errors"], res["errors"]
    return st.frame()


# --- validation ---------------------------------------------------------------------------------
def test_structured_fields_validated():
    v = validate_item(BASE, NOW)
    assert v["season_starts"] == 15 and v["availability"] == "out" and v["model_input"] is False
    for change, msg in [({"availability": "maybe"}, "availability"),
                        ({"position": "WING"}, "position"),
                        ({"season_starts": "16"}, "<="),
                        ({"team_matches_played": ""}, "together"),
                        ({"stats_source_url": ""}, "stats_source_url"),
                        ({"season_starts": "1.5"}, "whole"),
                        ({"player": ""}, "player")]:
        with pytest.raises(EvidenceError, match=msg):
            validate_item({**BASE, **change}, NOW)


def test_old_items_keep_their_ids():
    """Items without the new fields hash exactly as before the fields existed."""
    import hashlib
    import json

    from notadegen.research import FIELDS
    plain = {k: v for k, v in BASE.items() if k not in
             ("availability", "position", "season_starts", "team_matches_played",
              "stats_source_url")}
    v = validate_item(plain, NOW)
    body = json.dumps({k: v[k] for k in FIELDS}, sort_keys=True)
    assert v["evidence_id"] == hashlib.sha256(body.encode()).hexdigest()[:16]


# --- selection ----------------------------------------------------------------------------------
def test_no_items_means_no_data_not_full_strength(tmp_path):
    ev = store(tmp_path, [BASE])
    ab = team_absences(ev, "AFC Southvale", KO)
    imp = team_impact(ab)
    assert ab.empty and imp["has_data"] is False and imp["scenarios"]["central"]["gd"] == 0


def test_latest_item_wins_and_available_cancels(tmp_path):
    later = {**BASE, "availability": "available", "claim": "Back in training.",
             "retrieved_at_utc": "2026-12-16T09:00:00Z"}
    store(tmp_path, [BASE], now=datetime(2026, 12, 15, 11, tzinfo=UTC))
    ev = store(tmp_path, [later])
    ab = team_absences(ev, "Northbridge", KO)
    assert list(ab["status"]) == ["available"]
    assert team_impact(ab)["n_applied"] == 0
    # As known before the later item was retrieved, the player was out.
    early = team_absences(ev, "Northbridge", KO, as_of="2026-12-15T12:00Z")
    assert list(early["status"]) == ["applied"]


def test_items_imported_after_forecast_time_are_ignored(tmp_path):
    ev = store(tmp_path, [BASE], now=NOW)  # imported 2026-12-16 12:00
    assert team_absences(ev, "Northbridge", KO, as_of="2026-12-16T11:00Z").empty
    assert len(team_absences(ev, "Northbridge", KO, as_of="2026-12-16T13:00Z")) == 1


def test_stale_returned_and_unquantified(tmp_path):
    items = [{**BASE, "player": "Old News", "retrieved_at_utc": "2026-12-01T10:00:00Z"},
             {**BASE, "player": "Back Soon", "expected_return": "2026-12-18"},
             {**BASE, "player": "No Stats", "season_starts": "", "team_matches_played": "",
              "stats_source_url": ""},
             {**BASE, "player": "Doubt", "availability": "doubtful", "position": "DEF",
              "season_starts": "10", "team_matches_played": "15"}]
    ab = team_absences(store(tmp_path, items), "Northbridge", KO).set_index("player")
    assert ab.loc["Old News", "status"] == "stale"
    assert ab.loc["Back Soon", "status"] == "returned"
    assert ab.loc["No Stats", "status"] == "not quantified"
    assert ab.loc["Doubt", "status"] == "applied"
    assert ab.loc["Doubt", "weight"] == pytest.approx(10 / 15 * 0.5, abs=1e-3)


# --- impact and matrices --------------------------------------------------------------------------
def test_impact_split_and_cap(tmp_path):
    ev = store(tmp_path, [BASE])
    imp = team_impact(team_absences(ev, "Northbridge", KO))
    c = imp["scenarios"]["central"]
    assert c["gd"] == pytest.approx(0.12) and c["attack"] == pytest.approx(0.084)
    many = [{**BASE, "player": f"P{i}", "position": "DEF"} for i in range(10)]
    imp = team_impact(team_absences(store(tmp_path / "b", many), "Northbridge", KO))
    assert imp["capped"] and imp["scenarios"]["high"]["gd"] == pytest.approx(DEFAULT_PRIOR.cap_gd)
    assert imp["scenarios"]["low"]["gd"] <= imp["scenarios"]["central"]["gd"]


def test_tilt_of_poisson_is_a_rate_change():
    m = poisson_matrix(np.array([1.5]), np.array([1.1]))[0]
    t = tilt_matrix(m, 1.3, 1.25)
    ref = poisson_matrix(np.array([1.3]), np.array([1.25]))[0]
    assert np.abs(t - ref).max() < 1e-6


def test_adjust_matrix_direction_and_zero_case():
    m = poisson_matrix(np.array([1.5]), np.array([1.1]))[0]
    none = {"scenarios": {}}
    same, eh, ea = adjust_matrix(m, none, none)
    assert np.array_equal(same, m)
    home_out = {"scenarios": {"central": {"attack": 0.1, "defence": 0.05, "gd": 0.15}}}
    adj, th, ta = adjust_matrix(m, home_out, none)
    assert th == pytest.approx(eh - 0.1) and ta == pytest.approx(ea + 0.05)
    assert markets(adj[None]).p_home[0] < markets(m[None]).p_home[0]
    assert adj.sum() == pytest.approx(1.0)


def test_scenario_table_orders_scenarios():
    m = poisson_matrix(np.array([1.5]), np.array([1.1]))[0]
    home = {"scenarios": {s: {"attack": a, "defence": a, "gd": 2 * a}
                          for s, a in (("low", 0.01), ("central", 0.06), ("high", 0.13))}}
    t = scenario_table({"poisson": m}, home, {"scenarios": {}}).iloc[0]
    assert t["Home (high)"] < t["Home (central)"] < t["Home (low)"] < t["Home (unadj.)"]


# --- outlook and evaluation -----------------------------------------------------------------------
def test_outlook_marks_missing_news(tmp_path):
    ev = store(tmp_path, [BASE])
    fx = pd.DataFrame([{"kickoff_utc": KO, "home": "Northbridge FC", "away": "AFC Southvale"}])
    o = outlook(ev, fx, as_of=pd.Timestamp(NOW) + pd.Timedelta(hours=1)).set_index("team")
    assert o.loc["Northbridge FC", "net_gd_central"] == pytest.approx(-0.12)
    assert o.loc["AFC Southvale", "net_gd_central"] == pytest.approx(0.12)
    assert o.loc["AFC Southvale", "team_news"] == "no availability data"


def test_evaluate_ledger_uses_only_prior_news(tmp_path):
    ev = store(tmp_path, [BASE])
    m = poisson_matrix(np.array([1.5]), np.array([1.1]))[0]
    scored = pd.DataFrame([
        {"record_hash": "a", "fixture_id": "f1", "model": "poisson", "model_version": "v1",
         "horizon": "T-24h", "home": "Northbridge FC", "away": "AFC Southvale",
         "kickoff_utc": KO, "forecast_time_utc": pd.Timestamp("2026-12-18T15:00Z"),
         "fthg": 0, "ftag": 1},
        {"record_hash": "b", "fixture_id": "f1", "model": "poisson", "model_version": "v1",
         "horizon": "T-72h", "home": "Northbridge FC", "away": "AFC Southvale",
         "kickoff_utc": KO, "forecast_time_utc": pd.Timestamp("2026-12-16T11:00Z"),
         "fthg": 0, "ftag": 1}]).set_index("record_hash", drop=False)
    rep = evaluate_ledger(scored, {"a": m, "b": m}, ev, n_boot=50)
    assert rep["n_forecasts"] == 1  # the T-72h forecast predates the import
    assert rep["mean_diff"] < 0  # home weakened and lost: adjusted is better here
    assert "too few" in rep["verdict"]


def test_cli_evaluate_without_ledger(tmp_path, capsys):
    from notadegen.cli import main
    assert main(["--data-dir", str(tmp_path), "availability-evaluate"]) == 0
    assert "no resolved ledger forecasts" in capsys.readouterr().out
