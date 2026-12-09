import json
from datetime import date

import pytest

from notadegen.evaluation import protocol
from notadegen.ingest.football_data import read_results, reconcile_folder, team_id_for


def test_read_results_both_date_formats(fixtures_dir):
    new = read_results((fixtures_dir / "football_data_synthetic_2025.csv").read_bytes())
    old = read_results((fixtures_dir / "football_data_synthetic_2005.csv").read_bytes())
    assert new[0]["date"] == date(2030, 8, 16) and new[0]["time"] == "15:00"
    assert old[0]["date"] == date(2005, 8, 13) and old[0]["time"] is None
    assert team_id_for("Man United") == team_id_for("Manchester United")


def test_reconcile_folder_counts_agreement(tmp_path, fixtures_dir):
    (tmp_path / "E0_2526.csv").write_bytes(
        (fixtures_dir / "football_data_synthetic_2025.csv").read_bytes())
    rows = read_results((tmp_path / "E0_2526.csv").read_bytes())
    recs = [{"home_team_id": r["home_team_id"], "away_team_id": r["away_team_id"],
             "kickoff_date_local": r["date"], "kickoff_time_local": r["time"],
             "fthg": r["fthg"], "ftag": r["ftag"]} for r in rows]
    recs[0]["fthg"] += 1
    res = reconcile_folder(tmp_path, recs[:-1])
    assert res.matched == len(rows) - 1 and res.ft_agree == len(rows) - 2
    assert len(res.mismatches) == 1 and len(res.unmatched) == 1


def test_freeze_guard_and_test_status(tmp_path):
    cfg_path, log = tmp_path / "models.json", tmp_path / "runs.jsonl"
    doc = protocol.freeze([{"model": "naive"}], "test", path=cfg_path)
    protocol.guard_test(protocol.load_config(cfg_path))
    assert protocol.test_status(doc["config_hash"], log) == "untouched"
    protocol.log_test_run(doc, "abc", log)
    assert "frozen configuration only" in protocol.test_status(doc["config_hash"], log)
    edited = json.loads(cfg_path.read_text())
    edited["models"][0]["window_days"] = 10
    cfg_path.write_text(json.dumps(edited))
    with pytest.raises(RuntimeError):
        protocol.guard_test(protocol.load_config(cfg_path))
    refrozen = protocol.freeze(edited["models"], "retuned", path=cfg_path)
    assert protocol.test_status(refrozen["config_hash"], log).startswith("NOT untouched")


def test_splits_do_not_overlap():
    seen = [s for v in protocol.SPLITS.values() for s in v]
    assert len(seen) == len(set(seen))
    assert protocol.SPLITS["test"] == ["2025/26"]
    assert max(protocol.SPLITS["dev"]) < min(protocol.SPLITS["validation"])
