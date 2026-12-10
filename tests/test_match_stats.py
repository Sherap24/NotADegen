"""Manual football-data.co.uk match statistics import (SYNTHETIC files only)."""

import importlib.util
import json
from datetime import UTC, date, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from notadegen import match_stats as ms
from notadegen.ingest.football_data import read_results, team_id_for

FD = Path(__file__).parent / "fixtures" / "synthetic" / "football_data_co_uk"
ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2031, 1, 5, 12, 0, tzinfo=UTC)
TEAMS = ["Synthetic Rovers", "Example United", "Fictional City", "Placeholder Athletic"]
TIMES = {date(2030, 8, 16): "15:00", date(2030, 8, 17): "12:30", date(2030, 8, 23): "17:30"}


def canonical(files=("E0_3031.csv", "E0_0506.csv"), *, shift=None, score=None) -> dict:
    """Synthetic canonical PL tables agreeing with the fixture files (optionally altered)."""
    tables = {"season": [], "team": [{"team_id": team_id_for(n), "canonical_name": n,
                                      "country": "ENG"} for n in TEAMS],
              "fixture": [], "result": []}
    for f in files:
        season = ms.season_from_name(f)
        tables["season"].append({"season_id": season, "label": season})
        for k, r in enumerate(read_results((FD / f).read_bytes())):
            fid = f"fixture:{f}:{k}"
            day = r["date"] if shift is None or k != shift[0] else shift[1]
            hhmm = r["time"]
            ko = (pd.Timestamp(f"{day} {hhmm}", tz="Europe/London").tz_convert("UTC")
                  .to_pydatetime() if hhmm else None)
            tables["fixture"].append({
                "fixture_id": fid, "source": "reconciled", "season_id": season,
                "kickoff_utc": ko, "kickoff_date_local": day, "kickoff_time_local": hhmm,
                "kickoff_time_known": hhmm is not None, "kickoff_tz": "Europe/London",
                "home_team_id": r["home_team_id"], "away_team_id": r["away_team_id"],
                "status": "played"})
            hg, ag = r["fthg"], r["ftag"]
            if score is not None and k == score:
                hg += 1
            tables["result"].append({"fixture_id": fid, "source": "reconciled", "phase": "FT",
                                     "home_goals": hg, "away_goals": ag})
    return tables


def folder(tmp_path, *names, edit=None) -> Path:
    d = tmp_path / "downloads"
    d.mkdir(exist_ok=True)
    for n in names:
        raw = (FD / n).read_bytes()
        if edit:
            raw = edit(raw)
        (d / n).write_bytes(raw)
    return d


def run(tmp_path, d, tables=None, **kw) -> dict:
    return ms.import_folder(d, tmp_path / "data", tables or canonical(), now=NOW, **kw)


def test_imports_both_header_generations_and_encodings(tmp_path):
    rep = run(tmp_path, folder(tmp_path, "E0_3031.csv", "E0_0506.csv"))
    assert rep["ok"], rep
    assert rep["totals"] == {"files": 2, "imported": 2, "already_imported": 0, "rejected": 0,
                             "rows_added": 7, "rows_stored": 7}
    df = ms.load(tmp_path / "data")
    assert list(df.columns) == ms.COLUMNS and len(df) == 7
    old = df[df["season"] == "2005/06"]
    assert set(old["referee"]) == {"M Déan", "P Örsted"}  # latin-1 decoded
    assert old["odds_1x2_pre_max_home"].notna().all()  # BbMxH alias
    assert old["ah_pre_line"].eq(-0.25).all() and old["home_fouls"].isna().all()
    assert old["kickoff_utc"].isna().all()
    new = df[df["season"] == "2030/31"].sort_values("match_date")
    for c in ("home_shots", "away_shots_on_target", "home_corners", "away_fouls", "home_yellow",
              "odds_1x2_pre_b365_home", "odds_1x2_close_pinnacle_away", "odds_ou25_pre_avg_over",
              "odds_ou25_close_b365_under", "ah_close_line", "odds_ah_close_avg_away"):
        assert new[c].notna().all(), c
    assert new["odds_1x2_pre_pinnacle_home"].isna().sum() == 1
    assert (new["source"] == ms.SOURCE).all() and new["file_sha256"].str.len().eq(64).all()
    assert new["row_number"].tolist() == [1, 2, 3, 4]
    assert new["fixture_id"].notna().all() and new["canonical_score_agrees"].eq(True).all()
    files = {f["file"]: f for f in rep["files"]}
    f31 = files["E0_3031.csv"]
    assert f31["coverage"]["home_shots"] == 1.0
    assert f31["missing_values"]["odds_1x2_pre_pinnacle_home"] == 1
    assert "home_fouls" in files["E0_0506.csv"]["columns_absent"]
    assert f31["fixture_match"]["exact"] == 4 and f31["score_agreement"]["agree"] == 4
    assert f31["kickoff_time_agreement"] == {"compared": 3, "agree": 3, "differences": []}
    assert set(rep["coverage_by_season"]) == {"2005/06", "2030/31"}
    assert "never commit" in rep["restrictions"]


def test_availability_times(tmp_path):
    run(tmp_path, folder(tmp_path, "E0_3031.csv"))
    df = ms.load(tmp_path / "data").sort_values("match_date")
    first, last = df.iloc[0], df.iloc[-1]
    # 15:00 BST = 14:00 UTC; + 2h30 match window + 30 min publication.
    assert first["kickoff_utc"] == pd.Timestamp("2030-08-16 14:00", tz="UTC")
    assert first["usable_from_utc"] == pd.Timestamp("2030-08-16 17:00", tz="UTC")
    # No kickoff time: end of the London day (23:00 UTC in summer) + 30 min.
    assert pd.isna(last["kickoff_utc"])
    assert last["usable_from_utc"] == pd.Timestamp("2030-08-24 23:30", tz="UTC")
    assert (df["availability_policy"] == "retrospective_v1").all()


def test_reimport_is_idempotent_and_newer_file_supersedes(tmp_path):
    d = folder(tmp_path, "E0_3031.csv")
    run(tmp_path, d)
    before = (tmp_path / "data" / "research_stats" / "match_stats.csv").read_bytes()
    rep = run(tmp_path, d)
    assert rep["files"][0]["status"] == "already_imported" and rep["totals"]["rows_added"] == 0
    assert (tmp_path / "data" / "research_stats" / "match_stats.csv").read_bytes() == before
    # An updated download of the same season (one corrected stat) replaces the older rows.
    (d / "E0_3031.csv").unlink()
    raw = (FD / "E0_3031.csv").read_text(encoding="utf-8-sig").replace("A Referee", "Z Referee", 1)
    (d / "E0_3031_v2.csv").write_text(raw, encoding="utf-8")
    rep = run(tmp_path, d)
    assert rep["ok"] and len(rep["superseded"]) == 4
    df = ms.load(tmp_path / "data")
    assert len(df) == 4 and set(df["source_file"]) == {"E0_3031_v2.csv"}
    assert "Z Referee" in set(df["referee"])


def test_unmapped_team_rejects_whole_file(tmp_path):
    d = folder(tmp_path, "E0_3031.csv",
               edit=lambda b: b.replace(b"Fictional City", b"Imaginary FC"))
    rep = run(tmp_path, d)
    f = rep["files"][0]
    assert f["status"] == "rejected" and not rep["ok"]
    assert any("unmapped team names" in e and "Imaginary FC" in e for e in f["errors"])
    assert ms.load(tmp_path / "data").empty


def test_duplicate_rows_rejected(tmp_path):
    def dup(b: bytes) -> bytes:
        lines = b.split(b"\r\n")
        return b"\r\n".join([*lines[:2], lines[1], *lines[2:]])
    rep = run(tmp_path, folder(tmp_path, "E0_3031.csv", edit=dup))
    f = rep["files"][0]
    assert f["status"] == "rejected"
    assert f["duplicates"] == ["2030-08-16 Synthetic Rovers v Example United"]


def test_score_mismatch_and_shifted_date_are_reported(tmp_path):
    tables = canonical(shift=(2, date(2030, 8, 22)), score=0)
    rep = run(tmp_path, folder(tmp_path, "E0_3031.csv"), tables)
    f = rep["files"][0]
    assert f["status"] == "imported"
    assert f["score_agreement"]["compared"] == 4 and f["score_agreement"]["agree"] == 3
    assert "football-data 2-1, canonical 3-1" in f["score_agreement"]["mismatches"][0]
    assert len(f["fixture_match"]["shifted"]) == 1 and f["fixture_match"]["exact"] == 3
    df = ms.load(tmp_path / "data").sort_values("match_date")
    assert df["canonical_score_agrees"].tolist()[0] in (False, "False")
    assert df["canonical_date_offset_days"].tolist()[2] == -1


def test_unmatched_fixture_is_a_warning(tmp_path):
    tables = canonical(files=("E0_0506.csv",))
    tables["team"] = canonical()["team"]
    rep = run(tmp_path, folder(tmp_path, "E0_3031.csv"), tables)
    f = rep["files"][0]
    assert f["status"] == "imported" and len(f["fixture_match"]["unmatched"]) == 4
    assert ms.load(tmp_path / "data")["fixture_id"].isna().all()


def test_missing_required_columns_and_bad_values(tmp_path):
    rep = run(tmp_path, folder(tmp_path, "E0_3031.csv",
                               edit=lambda b: b.replace(b",FTHG,", b",GoalsH,", 1)))
    assert "missing required columns: ['FTHG']" in rep["files"][0]["errors"][0]
    rep = run(tmp_path, folder(tmp_path, "E0_0506.csv",
                               edit=lambda b: b.replace(b"13/08/05", b"13/08/2031")))
    assert any("outside season 2005/06" in e for e in rep["files"][0]["errors"])
    rep = run(tmp_path, folder(tmp_path, "E0_0506.csv",
                               edit=lambda b: b.replace(b",1.71,", b",n/a,")))
    assert any("'n/a' is not a number" in e for e in rep["files"][0]["errors"])
    assert ms.load(tmp_path / "data").empty


def test_other_divisions_and_bad_names(tmp_path):
    e1 = lambda b: b.replace(b"\nE0,", b"\nE1,")  # noqa: E731
    rep = run(tmp_path, folder(tmp_path, "E0_0506.csv", edit=e1))
    assert "not the Premier League" in rep["files"][0]["errors"][0]
    rep = run(tmp_path, folder(tmp_path, "E0_0506.csv", edit=e1), allow_other_divisions=True)
    assert rep["ok"] and rep["files"][0]["fixture_match"]["not_checked_other_division"] == 3
    d = tmp_path / "other"
    d.mkdir()
    (d / "premier.csv").write_bytes((FD / "E0_0506.csv").read_bytes())
    rep = run(tmp_path, d)
    assert "no season code" in rep["files"][0]["errors"][0]
    assert ms.season_from_name("E0_2425.csv") == "2024/25"
    assert ms.season_from_name("9900.csv") == "1999/00"
    assert ms.season_from_name("E0_2426.csv") is None


def test_load_empty_and_team_recent_stats(tmp_path):
    empty = ms.load(tmp_path / "nothing")
    assert empty.empty and list(empty.columns) == ms.COLUMNS
    sr = team_id_for("Synthetic Rovers")
    assert ms.team_recent_stats(empty, sr, NOW).empty
    run(tmp_path, folder(tmp_path, "E0_3031.csv"))
    df = ms.load(tmp_path / "data")
    # Before the first match's results are usable: nothing.
    assert ms.team_recent_stats(df, sr, pd.Timestamp("2030-08-16 16:59", tz="UTC")).empty
    one = ms.team_recent_stats(df, sr, pd.Timestamp("2030-08-16 17:01", tz="UTC"))
    assert len(one) == 1 and one.iloc[0]["venue"] == "H" and one.iloc[0]["goals_for"] == 2
    both = ms.team_recent_stats(df, sr, NOW)
    assert both["venue"].tolist() == ["A", "H"] and both.iloc[0]["goals_against"] == 2
    row = df[df["away_team_id"] == sr].iloc[0]
    assert both.iloc[0]["shots_for"] == row["away_shots"]
    assert len(ms.team_recent_stats(df, sr, NOW, n=1)) == 1
    with pytest.raises(ValueError):
        ms.team_recent_stats(df, sr, datetime(2031, 1, 1))


def test_write_report_is_json(tmp_path):
    rep = run(tmp_path, folder(tmp_path, "E0_3031.csv"))
    p = ms.write_report(rep, tmp_path / "data")
    assert p.name == "match_stats_import.json" and json.loads(p.read_text())["ok"]


def test_match_stats_are_not_a_model_input():
    pkg = ROOT / "src" / "notadegen"
    for p in [*(pkg / "models").glob("*.py"), *(pkg / "evaluation").glob("*.py"),
              pkg / "prospective.py", pkg / "matches.py", pkg / "ledger.py"]:
        text = p.read_text(encoding="utf-8")
        assert "match_stats" not in text and "research_stats" not in text, p


# --- experiment ---------------------------------------------------------------------------------
def _experiment_module():
    spec = importlib.util.spec_from_file_location(
        "experiment_shot_ratings", ROOT / "scripts" / "experiment_shot_ratings.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def synthetic_stats(frame: pd.DataFrame, seed: int = 11) -> pd.DataFrame:
    """Shots related to goals, so the rating has some signal (invented numbers)."""
    rng = np.random.default_rng(seed)
    p = frame.dropna(subset=["fthg"])
    hs = rng.poisson(6 + 3 * p["fthg"].to_numpy())
    as_ = rng.poisson(5 + 3 * p["ftag"].to_numpy())
    return pd.DataFrame({
        "fixture_id": p["fixture_id"].to_numpy(),
        "usable_from_utc": p["result_available_utc"].to_numpy(),
        "home_shots": hs, "away_shots": as_,
        "home_shots_on_target": np.minimum(hs, rng.poisson(1 + p["fthg"].to_numpy() * 1.5)),
        "away_shots_on_target": np.minimum(as_, rng.poisson(1 + p["ftag"].to_numpy() * 1.5)),
        "home_corners": rng.poisson(5, len(p)), "away_corners": rng.poisson(4, len(p))})


def test_experiment_runs_end_to_end_on_synthetic_data():
    from conftest import make_synthetic_league
    mod = _experiment_module()
    frame = make_synthetic_league(n_teams=8, seasons=4)
    stats = synthetic_stats(frame)
    seasons = sorted(frame["season"].unique())
    out = mod.run_experiment(frame, stats, seasons[2:], min_train=60, n_boot=50)
    assert out["n_fixtures"] > 50
    for m in ("naive_base_rate", "shot_rating_glm"):
        r = out["models"][m]
        for k in ("logloss_total", "logloss_over_2_5", "brier_over_2_5"):
            lo, hi = r[k]["ci95"]
            assert lo <= r[k]["mean"] <= hi
        assert "calibration_over_2_5" in r
    assert "diff_vs_naive_base_rate" in out["models"]["shot_rating_glm"]["logloss_total"]
    assert out["glm_coefficients_last"]["n_train"] >= 60
    with pytest.raises(ValueError, match="validation"):
        mod.check_split("validation", allow=False)
