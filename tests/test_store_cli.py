"""DuckDB round-trip and the CLI end to end on a synthetic season (no network)."""

import json

import pandas as pd
import pytest

pytest.importorskip("duckdb")

from test_pipeline import OLD_LAYOUT, _json, _pairs  # noqa: E402

from notadegen import cli  # noqa: E402
from notadegen.availability import RETRO_V1  # noqa: E402
from notadegen.matches import match_frame  # noqa: E402
from notadegen.pipeline import build  # noqa: E402
from notadegen.store import DB_NAME, latest_run, read_tables, write_build  # noqa: E402

JS = _json([{"round": "Matchday 1", "date": "2030-08-10", "time": "15:00",
             "team1": "Synthetic Rovers", "team2": "Example United",
             "score": {"ht": [1, 0], "ft": [2, 1]}}])


def test_duckdb_round_trip_preserves_tables(store, t0, tmp_path):
    res = build(_pairs(store, t0, OLD_LAYOUT, JS))
    db = tmp_path / DB_NAME
    write_build(db, res, res.ingest_run_row(t0))
    back = read_tables(db)
    a = match_frame(res.tables, RETRO_V1)
    b = match_frame(back, RETRO_V1)
    pd.testing.assert_frame_equal(a, b)
    assert latest_run(db)["content_hash"] == res.content_hash
    write_build(db, res, res.ingest_run_row(t0 + pd.Timedelta(days=1)))  # idempotent rebuild
    assert len(read_tables(db)["fixture"]) == len(res.tables["fixture"])


def test_live_build_returns_metadata_of_last_commit_even_with_older_start(store, t0, tmp_path):
    from notadegen.store import read_build

    db = tmp_path / DB_NAME
    res = build(_pairs(store, t0, OLD_LAYOUT, JS))
    later_start = res.ingest_run_row(t0 + pd.Timedelta(minutes=1))
    earlier_start = res.ingest_run_row(t0)
    write_build(db, res, later_start)
    write_build(db, res, earlier_start)
    tables, run = read_build(db)
    assert run["run_id"] == earlier_start["run_id"]
    assert len(tables["fixture"]) == len(res.tables["fixture"])


def _fake_repos(tmp_path):
    eng = tmp_path / "england" / "2030-31"
    eng.mkdir(parents=True)
    (eng / "1-premierleague.txt").write_text(OLD_LAYOUT, encoding="utf-8")
    js = tmp_path / "football.json" / "2030-31"
    js.mkdir(parents=True)
    (js / "en.1.json").write_bytes(JS)
    return tmp_path / "england", tmp_path / "football.json"


def test_cli_ingest_verify_coverage(tmp_path, capsys):
    eng, js = _fake_repos(tmp_path)
    data = tmp_path / "data"
    base = ["--data-dir", str(data)]
    assert cli.main(base + ["ingest", "--england-dir", str(eng), "--json-dir", str(js),
                            "--first-season", "2030", "--last-season", "2030"]) == 0
    assert (data / DB_NAME).exists()
    report = json.loads((data / "reports" / "ingest_report.json").read_text())
    assert report["coverage"][0]["season"] == "2030/31"
    assert cli.main(base + ["verify"]) == 0
    assert "OK: rebuild is identical" in capsys.readouterr().out
    assert cli.main(base + ["coverage"]) == 0


def test_cli_verify_detects_tampering(tmp_path):
    eng, js = _fake_repos(tmp_path)
    data = tmp_path / "data"
    base = ["--data-dir", str(data)]
    cli.main(base + ["ingest", "--england-dir", str(eng), "--json-dir", str(js),
                     "--first-season", "2030", "--last-season", "2030"])
    raw = next(p for p in (data / "raw").rglob("*") if p.is_file() and p.name != "manifest.jsonl"
               and p.read_bytes().startswith(b"="))
    raw.chmod(0o644)
    raw.write_bytes(raw.read_bytes().replace(b"2-1 (1-0)", b"5-1 (1-0)"))
    with pytest.raises(RuntimeError, match="hash check"):
        cli.main(base + ["verify"])
