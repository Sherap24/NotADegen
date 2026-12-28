"""MCP server and the grading of its test questions (invented records; no network)."""

import asyncio
import importlib.util
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
from mcp import Client

from notadegen.ledger import _hash

ROOT = Path(__file__).resolve().parents[1]
KICKOFF = datetime(2030, 11, 30, 15, 0, tzinfo=UTC)


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "mcp_server" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


server, evaluate = load("server"), load("evaluate")


def forecast(fixture, home, away, horizon="T-24h", model="dixon_coles", version="baseline_v1",
             p=(0.5, 0.3, 0.2), abstained=False):
    grid = np.full((11, 11), 0.001)
    grid[2, 1] = 0.2
    return {"kind": "forecast", "fixture_id": fixture, "home": home, "away": away,
            "horizon": horizon, "model": model, "model_version": version, "abstained": abstained,
            "abstain_reasons": ["stale data"] if abstained else [], "warnings": [],
            "kickoff_utc": (KICKOFF + timedelta(days=int(fixture))).isoformat(),
            "recorded_at_utc": KICKOFF.isoformat(), "model_config": {}, "config_hash": "c",
            "code_fingerprint": "f", "score_matrix": None if abstained else grid.tolist(),
            "markets": None if abstained else {
                "p_home": p[0], "p_draw": p[1], "p_away": p[2], "exp_home": 1.5, "exp_away": 1.0,
                "p_over_2_5": 0.5, "p_btts": 0.5}}


def chain(rows):
    prev, out = "0" * 64, []
    for i, r in enumerate(rows):
        body = r | {"seq": i, "prev_hash": prev}
        prev = _hash(prev, body)  # the project's own rule, against the server's copy of it
        out.append(body | {"record_hash": prev})
    return out


ROWS = chain([
    forecast("0", "Alpha United FC", "Beta City FC", "T-72h", p=(0.4, 0.3, 0.3)),
    forecast("0", "Alpha United FC", "Beta City FC", "T-24h"),
    forecast("0", "Alpha United FC", "Beta City FC", "T-24h", version="candidate_v3_draw"),
    forecast("0", "Alpha United FC", "Beta City FC", model="elo"),
    forecast("1", "Gamma United FC", "Alpha United FC", abstained=True),
])
FILES = {
    "forecasts.jsonl": ROWS,
    "season.jsonl": [{"day": d, "made_at_utc": d, "clubs": [
        {"club": "Alpha United FC", "title": t, "top_four": 1, "relegated": 0,
         "points": [1, 2, 3]}]} for d, t in (("2030-11-28", 0.1), ("2030-11-29", 0.2))],
    "scoreboard.json": {"cohorts": [{
        "horizon": "T-24h", "code_fingerprint": "f", "matches": 7,
        "models": {"elo@baseline_v1": {"logloss_1x2": {"mean": 1.0}}}}]},
    "coverage.json": {"totals": {"missed": 0}, "windows": []},
}


def published(files):
    return lambda name: ("".join(json.dumps(x) + "\n" for x in files[name])
                         if name.endswith("l") else json.dumps(files[name])).encode()


def call(name, _files=FILES, **args):
    async def run():
        async with Client(server.build(server.Record(fetch=published(_files)))) as client:
            return await client.call_tool(name, args)
    result = asyncio.run(run())
    return result.content[0].text if result.is_error else result.structured_content


def test_every_tool_is_marked_read_only():
    async def run():
        async with Client(server.build(server.Record(fetch=published(FILES)))) as client:
            return (await client.list_tools()).tools
    tools = asyncio.run(run())
    assert len(tools) == 5 and all(t.annotations.read_only_hint for t in tools)


def test_latest_main_model_forecast_by_default():
    out = call("find_forecasts", club="beta")
    assert out["found"] == 1
    row = out["forecasts"][0]
    assert (row["window"], row["model_version"], row["home_win"]) == ("T-24h", "baseline_v1", 0.5)
    assert row["record_id"] == ROWS[1]["record_hash"][:16]
    assert call("find_forecasts", club="beta", latest_only=False)["found"] == 2
    assert call("find_forecasts", kickoff_from="2030-12-01")["forecasts"][0][
        "no_forecast_because"] == ["stale data"]


def test_missing_and_unclear_requests_say_so():
    assert "rather than estimating" in call("find_forecasts", window="T-3h")["note"]
    assert "is not in the record" in call("find_forecasts", club="Juventus")
    assert "more than one club" in call("find_forecasts", club="united")
    assert "must be a date" in call("find_forecasts", kickoff_from="Saturday")
    assert "No season chances for 2031-01-01" in call("season_chances", day="2031-01-01")
    assert "0 records match" in call("get_forecast", record_id="0" * 10)


def test_full_record_and_season():
    out = call("get_forecast", record_id=ROWS[1]["record_hash"][:16])
    assert out["likeliest_scores"][0] == {"score": "2-1", "chance": 0.2}
    assert out["line_in_file"] == 2
    assert call("season_chances", club="alpha")["clubs"][0]["title"] == 0.2
    assert call("season_chances", day="2030-11-28")["clubs"][0]["title"] == 0.1
    assert call("model_scores")["groups"][0]["too_early_to_judge"]
    assert any("results" in m for m in call("record_status")["not_in_the_record"])


@pytest.mark.parametrize("damage", [
    lambda r: r[1]["markets"].update(p_home=0.9), lambda r: r.pop(1), lambda r: r.reverse()])
def test_a_changed_record_is_refused(damage):
    rows = json.loads(json.dumps(ROWS))
    damage(rows)
    for tool in ("find_forecasts", "season_chances", "record_status"):
        assert "can't be trusted" in call(tool, _files=FILES | {"forecasts.jsonl": rows})


def test_files_are_downloaded_again_only_when_old():
    now, seen = [0.0], []
    fetch = published(FILES)
    record = server.Record(fetch=lambda n: seen.append(n) or fetch(n), clock=lambda: now[0])
    record.load(), record.load()
    assert len(seen) == 4
    now[0] = server.MAX_AGE_S + 1
    record.load()
    assert len(seen) == 8


def test_grading():
    case = {"can_answer": True, "number": 0.583, "record_ids": ["750782713cc962bd"]}
    good = {"can_answer": True, "answer": "58%", "number": 0.58, "record_ids": ["750782713cc962bd"]}
    assert evaluate.grade(case, good) == []
    assert evaluate.grade(case, good | {"number": 0.6})
    assert evaluate.grade(case, good | {"record_ids": []})
    assert evaluate.grade(case, good | {"record_ids": [""]})
    assert evaluate.grade(case, good | {"can_answer": False})
    assert evaluate.grade({"can_answer": False}, good)
    assert evaluate.grade({"can_answer": False}, good | {"can_answer": False}) == []


def test_question_file():
    cases = evaluate.SPEC["cases"]
    assert len(cases) == len({c["id"] for c in cases}) == 20
    assert sum(not c["can_answer"] for c in cases) == 7
    assert all("call" in c for c in cases if c["can_answer"])


def test_claude_code_is_found_on_windows_or_its_absence_explained(tmp_path, monkeypatch, capsys):
    on_path = {}
    monkeypatch.setattr(evaluate.shutil, "which",
                        lambda name, path=None: on_path.get(path and str(path)))
    assert evaluate.find_claude() is None
    monkeypatch.setattr(evaluate.sys, "argv", ["evaluate.py"])
    assert evaluate.main() == 1 and "not found" in capsys.readouterr().out

    wrapper = tmp_path / "claude.CMD"  # npm's wrapper cannot take JSON arguments
    on_path[None] = str(wrapper)
    assert evaluate.find_claude() is None
    program = tmp_path / "node_modules/@anthropic-ai/claude-code/bin/claude.exe"
    program.parent.mkdir(parents=True)
    program.touch()
    assert evaluate.find_claude() == str(program)

    del on_path[None]  # installed, but not on PATH
    on_path[str(evaluate.Path.home() / ".local" / "bin")] = "local"
    assert evaluate.find_claude() == "local"


def test_a_missing_output_folder_stops_the_run_before_any_question(tmp_path, monkeypatch):
    monkeypatch.setattr(evaluate, "ask", lambda *a: pytest.fail("a question was asked"))
    monkeypatch.setattr(evaluate.sys, "argv",
                        ["evaluate.py", "--out", str(tmp_path / "missing" / "x.json")])
    with pytest.raises(SystemExit):
        evaluate.main()
