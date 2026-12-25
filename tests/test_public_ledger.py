"""Public ledger: run, publish, watch and verify (invented data; no network)."""

import base64
import csv
import importlib.util
import io
import json
import subprocess
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path

import pandas as pd
import pytest
from test_app import TEAMS, built, dd, eval_report, write_data_dir  # noqa: F401  (fixtures)

pytest.importorskip("duckdb")

from notadegen.ingest import football_data_org as fdo  # noqa: E402
from notadegen.ledger import Ledger, LedgerError  # noqa: E402
from notadegen.prospective import MODEL_SETS, build_inputs, load_model_sets  # noqa: E402
from notadegen.public import (  # noqa: E402
    MODEL_VERSIONS,
    REFERENCE,
    check_publication,
    points_changes,
    public_run,
)
from notadegen.record import forecast_table, past_matches  # noqa: E402
from notadegen.snapshots import SnapshotStore  # noqa: E402
from notadegen.store import DB_NAME, read_build  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
N_MODELS = 6  # four v1 models and two trials
KICKOFF = datetime(2030, 11, 30, 15, 0, tzinfo=UTC)  # five synthetic matches in round 17


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location(
        "public_ledger", ROOT / "scripts" / "public_ledger.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def world(tmp_path, built, eval_report, monkeypatch):  # noqa: F811
    """A data folder plus ``run(at, results)``, one cloud run on a fresh provider response."""
    n = len(TEAMS)
    monkeypatch.setattr(fdo, "assess", partial(fdo.assess, expected_teams=n,
                                               expected_fixtures=n * (n - 1)))
    data, out = tmp_path / "data", tmp_path / "public"
    write_data_dir(data, built, eval_report)
    source = dd.build_frame(built.tables)
    url = fdo.FootballDataOrgClient.url("competitions/PL/matches")

    def run(at, results=(), deducted=None, live=(), model_sets=None):
        matches, table = [], {t: [0] * 4 for t in TEAMS}
        for i, r in enumerate(source.itertuples(), 1):
            score = (int(r.fthg), int(r.ftag)) if pd.notna(r.fthg) else None
            if r.kickoff_utc in results:
                score = (2, 1)
            if score:
                for t, x, y in ((r.home, *score), (r.away, *score[::-1])):
                    table[t] = [a + b for a, b in zip(
                        table[t], (1, 3 * (x > y) + (x == y), x, y), strict=True)]
            status = "IN_PLAY" if r.kickoff_utc in live else "FINISHED" if score else "TIMED"
            matches.append({
                "id": i, "season": {"startDate": "2030-08-10"},
                "utcDate": r.kickoff_utc.isoformat(), "status": status,
                "homeTeam": {"id": TEAMS.index(r.home) + 1, "name": r.home},
                "awayTeam": {"id": TEAMS.index(r.away) + 1, "name": r.away},
                "score": {"fullTime": {"home": score[0], "away": score[1]}} if score else {}})
        SnapshotStore(data).save(
            json.dumps({"competition": {"code": "PL"}, "matches": matches}).encode(), url,
            at - timedelta(seconds=5))
        rows = [{"position": 1, "team": {"id": TEAMS.index(t) + 1, "name": t}, "playedGames": n,
                 "points": p - (3 if t == deducted else 0), "goalsFor": x, "goalsAgainst": y,
                 "goalDifference": x - y} for t, (n, p, x, y) in table.items()]
        SnapshotStore(data).save(
            json.dumps({"standings": [{"type": "TOTAL", "table": rows}]}).encode(),
            fdo.FootballDataOrgClient.url("competitions/PL/standings"),
            at - timedelta(seconds=4))
        return public_run(data, out, fetch=False, now_fn=lambda: at,
                          model_sets=model_sets)

    run.data, run.out = data, out
    return run


def _read(world, name):
    return json.loads((world.out / name).read_text(encoding="utf-8"))


def test_runs_cover_windows_score_results_and_publish_no_results(world):
    start = KICKOFF - timedelta(hours=73)
    assert world(start)["recorded"] == 0  # nothing in the window yet
    n_models = N_MODELS
    for lead in (71, 23, 2):
        st = world(KICKOFF - timedelta(hours=lead))
        assert st["recorded"] == 5 * n_models and not st["input_errors"]
    page = (world.out / "README.md").read_text(encoding="utf-8")
    assert "30 Nov 2030 15:00" in page and fdo.PROVIDER in page.lower()

    st = world(KICKOFF + timedelta(hours=5), results=[pd.Timestamp(KICKOFF)])
    cover = _read(world, "coverage.json")
    # The first window opened before the record started, so only the later two are counted.
    assert cover["totals"] == {"forecast": 10, "partial": 0, "abstained": 0, "missed": 0}
    board = _read(world, "scoreboard.json")
    assert {c["horizon"] for c in board["cohorts"]} == {"T-72h", "T-24h", "T-3h"}
    for c in board["cohorts"]:
        assert c["matches"] == 5 and len(c["models"]) == n_models
        assert "minus_baseline" in c["models"]["dixon_coles@baseline_v1"]["logloss_1x2"]
        assert "ci95" not in c["models"]["dixon_coles@baseline_v1"]["logloss_1x2"]  # one week
    ledger = Ledger(world.out / "forecasts.jsonl")
    assert {r["kind"] for r in ledger.records()} == {"forecast"}
    assert not any("fthg" in r for r in ledger.records())


def test_skipped_runs_are_reported_as_missed(world):
    world(KICKOFF - timedelta(hours=71))
    world(KICKOFF + timedelta(hours=5), results=[pd.Timestamp(KICKOFF)])
    cover = _read(world, "coverage.json")
    assert cover["totals"]["missed"] == 10
    assert {w["horizon"] for w in cover["windows"]} == {"T-24h", "T-3h"}


def test_model_added_later_does_not_mark_earlier_windows_partial(world):
    every = load_model_sets({v: MODEL_SETS[v] for v in MODEL_VERSIONS})
    before = {v: doc for v, doc in every.items() if v != "candidate_v4_average"}
    world(KICKOFF - timedelta(hours=73), model_sets=before)
    world(KICKOFF - timedelta(hours=71), model_sets=before)
    world(KICKOFF - timedelta(hours=23), model_sets=before)
    world(KICKOFF - timedelta(hours=20), model_sets=every)  # the new model joins mid-window
    world(KICKOFF - timedelta(hours=2), model_sets=before)  # and is then missing from a later one
    world(KICKOFF + timedelta(hours=5), results=[pd.Timestamp(KICKOFF)], model_sets=every)
    by_horizon = _read(world, "coverage.json")["by_horizon"]
    assert by_horizon["T-24h"] == {"forecast": 5, "partial": 0, "abstained": 0, "missed": 0}
    assert by_horizon["T-3h"] == {"forecast": 0, "partial": 5, "abstained": 0, "missed": 0}


def test_matches_about_to_start_are_left_out(world):
    assert world(KICKOFF - timedelta(minutes=9))["recorded"] == 0
    assert world(KICKOFF - timedelta(minutes=11))["recorded"] == 5 * N_MODELS


def test_no_current_data_records_nothing(world):
    with pytest.raises(LedgerError, match="nothing was recorded"):
        public_run(world.data, world.out, fetch=False,
                   now_fn=lambda: KICKOFF - timedelta(hours=20))
    assert not (world.out / "forecasts.jsonl").exists()


def test_season_chances_are_added_once_a_day(world):
    at = KICKOFF - timedelta(hours=30)
    assert world(at, deducted="Echo Athletic")["season"] == "updated"
    first = (world.out / "season.jsonl").read_text(encoding="utf-8")
    line = json.loads(first)
    assert line["points_changes"] == {"Echo Athletic": -3} and line["matches_left"] == 10
    assert len(line["clubs"]) == 10
    assert sum(c["title"] for c in line["clubs"]) == pytest.approx(1, abs=0.001)
    assert not {"fthg", "score", "played"} & set(line["clubs"][0])  # chances, not results
    assert world(at + timedelta(hours=1))["season"] == "already made today"
    st = world(KICKOFF + timedelta(hours=1), live=[pd.Timestamp(KICKOFF)])
    assert "being played" in st["season"]
    assert (world.out / "season.jsonl").read_text(encoding="utf-8") == first
    assert world(KICKOFF + timedelta(hours=5), results=[pd.Timestamp(KICKOFF)])["season"] \
        == "updated"
    assert (world.out / "season.jsonl").read_text(encoding="utf-8").startswith(first)


def test_importance_is_written_once_a_day_without_results(world):
    at = KICKOFF - timedelta(hours=30)
    assert world(at)["importance"] == "updated"
    first = _read(world, "importance.json")
    assert first["day"] == at.date().isoformat() and len(first["matches"]) == 10
    m = first["matches"][0]
    assert 0 <= m["decides"] <= 1 and set(m["home"]["title"]) == {"now", "win", "draw", "loss"}
    assert m["home"]["title"]["win"] >= m["home"]["title"]["now"] >= m["home"]["title"]["loss"]
    text = json.dumps(first)
    assert not any(word in text for word in ("score", "fthg", "ftag", "points", "played"))
    season = json.loads((world.out / "season.jsonl").read_text(encoding="utf-8"))
    title = {c["club"]: c["title"] for c in season["clubs"]}
    for m in first["matches"]:  # the same simulated seasons as the season chances
        for side in ("home", "away"):
            assert m[side]["title"]["now"] == pytest.approx(title[m[side]["club"]], abs=0.001)
    assert world(at + timedelta(hours=1))["importance"] == "already made today"
    st = world(KICKOFF + timedelta(hours=1), live=[pd.Timestamp(KICKOFF)])
    assert "being played" in st["importance"] and _read(world, "importance.json") == first
    world(KICKOFF + timedelta(hours=29), results=[pd.Timestamp(KICKOFF)])
    assert all(pd.Timestamp(m["kickoff_utc"]) > pd.Timestamp(KICKOFF)
               for m in _read(world, "importance.json")["matches"])


def test_an_importance_fault_never_blocks_the_forecasts(world, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("no luck")

    monkeypatch.setattr("notadegen.public.importance", broken)
    st = world(KICKOFF - timedelta(hours=30))
    assert st["importance"] == "not updated: no luck"
    assert st["season"] == "updated" and st["records"] == 5 * N_MODELS
    assert (world.out / "README.md").exists() and not (world.out / "importance.json").exists()


def test_league_table_must_agree_with_the_results():
    done = pd.DataFrame([("a", "b", 2.0, 0.0)],
                        columns=["home_team_id", "away_team_id", "fthg", "ftag"])
    table = pd.DataFrame([("TOTAL", "a", 1, 3, 2, 2), ("TOTAL", "b", 1, 0, 0, -2)],
                         columns=["type", "team_id", "played", "points", "goals_for",
                                  "goal_difference"])
    assert points_changes(done, table) == {}
    assert points_changes(done, table.assign(points=[3, -4])) == {"b": -4}
    for bad in (table.assign(played=[2, 1]), table.assign(points=[4, 0]), table.iloc[:1], None):
        with pytest.raises(ValueError, match="table"):
            points_changes(done, bad)


def test_upcoming_file_lists_only_matches_to_come(world):
    world(KICKOFF - timedelta(hours=30))
    up = _read(world, "upcoming.json")
    assert len(up["matches"]) == 5 and up["model"] == "dixon_coles@baseline_v1"
    assert all(sum(m["p"]) == pytest.approx(1, abs=0.001) for m in up["matches"])
    world(KICKOFF + timedelta(hours=5), results=[pd.Timestamp(KICKOFF)])
    assert _read(world, "upcoming.json")["matches"] == []


def test_forecasts_come_with_reasons_and_stay_after_kickoff(world):
    for lead in (71, 23):
        assert world(KICKOFF - timedelta(hours=lead))["record"] == "updated"
    m = _read(world, "upcoming.json")["matches"][0]
    assert set(m["models"]) == {"dixon_coles", "poisson", "elo"}
    assert m["models"]["dixon_coles"] == m["p"] and len(m["goals"]) == 2
    chances = [s[2] for s in m["scores"]]
    assert len(chances) == 3 and chances == sorted(chances, reverse=True)
    assert m["first"]["recorded_at_utc"] < m["recorded_at_utc"] < m["kickoff_utc"]
    assert _read(world, "past.json")["matches"] == []

    world(KICKOFF + timedelta(hours=5), results=[pd.Timestamp(KICKOFF)])
    past = _read(world, "past.json")["matches"]
    assert len(past) == 5 and m in past  # the same forecast, unchanged
    rows = list(csv.DictReader((world.out / "forecasts.csv").open(encoding="utf-8")))
    records = Ledger(world.out / "forecasts.jsonl").records()
    assert [r["record_hash"] for r in rows] == [r["record_hash"] for r in records]
    assert all(r["recorded_at_utc"] < r["kickoff_utc"] for r in rows)


def test_scores_are_published_only_when_the_owner_turns_them_on(world):
    at = KICKOFF + timedelta(hours=5)
    world(KICKOFF - timedelta(hours=23))
    world(at, results=[pd.Timestamp(KICKOFF)])
    assert not any("result" in m for m in _read(world, "past.json")["matches"])
    assert "final_" not in (world.out / "forecasts.csv").read_text(encoding="utf-8")

    tables, build = read_build(world.data / DB_NAME)
    inputs = build_inputs(tables, build, SnapshotStore(world.data), at + timedelta(minutes=1))
    records = Ledger(world.out / "forecasts.jsonl").records()
    past = past_matches(records, inputs, REFERENCE, show_results=True)
    assert [m["result"] for m in past] == [[2, 1]] * 5
    table = csv.DictReader(io.StringIO(forecast_table(records, inputs, show_results=True)))
    assert {(r["final_home_goals"], r["final_away_goals"]) for r in table} == {("2", "1")}
    # While a match is being played it has no score
    during = build_inputs(tables, build, SnapshotStore(world.data), KICKOFF + timedelta(hours=1))
    assert not any("result" in m for m in past_matches(records, during, REFERENCE,
                                                       show_results=True))


def test_postponed_and_moved_matches(world):
    world(KICKOFF - timedelta(hours=23))
    tables, build = read_build(world.data / DB_NAME)
    inputs = build_inputs(tables, build, SnapshotStore(world.data), KICKOFF + timedelta(hours=5))
    records = Ledger(world.out / "forecasts.jsonl").records()
    ids = [r["fixture_id"] for r in records if r["model"] == "elo"]
    frame = inputs.frame.set_index("fixture_id", drop=False)
    frame.loc[ids[0], "status"] = "postponed"
    frame.loc[ids[1], "kickoff_utc"] += pd.Timedelta(days=9)
    frame.loc[ids[2], "kickoff_utc"] -= pd.Timedelta(hours=2)  # a void forecast isn't shown
    past = past_matches(records, replace(inputs, frame=frame.reset_index(drop=True)), REFERENCE)
    assert len(past) == 3 and sum(m.get("off", False) for m in past) == 1


def test_a_fault_in_the_extras_never_blocks_the_forecasts(world, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("no luck")

    monkeypatch.setattr("notadegen.public.past_matches", broken)
    st = world(KICKOFF - timedelta(hours=30))
    assert st["record"] == "not updated: no luck" and st["records"] == 5 * N_MODELS


def _git(repo, *args, data=None):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t",
                           *args], check=True, stdout=subprocess.PIPE, input=data).stdout


class FakeGitHub:
    """Answers the few API calls ``publish`` makes by writing to a bare repository."""

    def __init__(self, repo):
        self.repo, self.signed = repo, True

    def __call__(self, method, path, body=None):
        part = path.split("/git/")[1]
        if part == "blobs":
            raw = base64.b64decode(body["content"])
            return {"sha": self._sha("hash-object", "-w", "--stdin", data=raw)}
        if part == "trees":
            text = "".join(f"{t['mode']} blob {t['sha']}\t{t['path']}\n" for t in body["tree"])
            return {"sha": self._sha("mktree", data=text.encode())}
        if part == "commits":
            assert not {"author", "committer", "signature"} & set(body)
            parents = [x for p in body["parents"] for x in ("-p", p)]
            return {"sha": self._sha("commit-tree", body["tree"], *parents, "-m",
                                     body["message"]),
                    "verification": {"verified": self.signed}}
        assert body.get("force") in (None, False)
        _git(self.repo, "update-ref", "refs/heads/ledger", body["sha"])
        return {}

    def _sha(self, *args, data=None):
        return _git(self.repo, *args, data=data).decode().strip()


@pytest.fixture
def remote(tmp_path, monkeypatch):
    bare, clone = tmp_path / "remote.git", tmp_path / "clone"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    subprocess.run(["git", "init", "-q", str(clone)], check=True)
    _git(clone, "remote", "add", "origin", str(bare))
    monkeypatch.chdir(clone)
    return bare


def test_publish_round_trip_and_public_check(world, remote, tool):
    api = FakeGitHub(remote)
    shas = []
    for lead in (71, 23):
        at = KICKOFF - timedelta(hours=lead)
        for f in world.out.glob("*"):
            f.unlink()  # every cloud run starts on an empty machine
        assert bool(tool.pull(world.out)) == bool(shas)
        world(at)
        shas.append(tool.publish(world.out, "o/r", api=api, now=at + timedelta(minutes=1)))
    tool.pull(world.out)
    assert tool.publish(world.out, "o/r", api=api, now=KICKOFF) is None  # nothing changed
    (world.out / "season.jsonl").unlink()
    with pytest.raises(SystemExit, match="missing published files: season.jsonl"):
        tool.publish(world.out, "o/r", api=api, now=KICKOFF)
    tool.pull(world.out)

    records = Ledger(world.out / "forecasts.jsonl").records()
    ref = tool.fetch_history("origin")
    days = (world.out / "season.jsonl").read_text(encoding="utf-8").splitlines()
    made = [datetime.fromisoformat(json.loads(d)["made_at_utc"]) for d in days]
    by_day = tool.line_commits(ref, "season.jsonl")
    assert by_day == shas
    prompt = {s: m + timedelta(minutes=1) for s, m in zip(shas, made, strict=True)}
    assert tool.check_season(days, by_day, prompt) == []
    prompt[shas[1]] += timedelta(hours=2)
    assert len(tool.check_season(days, by_day, prompt)) == 1

    lines = tool.line_commits(ref)
    n = 5 * N_MODELS
    assert lines == [shas[0]] * n + [shas[1]] * n
    on_time = dict.fromkeys(shas, KICKOFF - timedelta(hours=1))
    assert check_publication(records, lines, on_time) == []
    late = check_publication(records, lines, {**on_time, shas[1]: KICKOFF})
    assert len(late) == n and "at or after kickoff" in late[0]
    unsigned = check_publication(records, lines, {shas[0]: on_time[shas[0]]})
    assert len(unsigned) == n and "not signed" in unsigned[0]


def test_publish_refuses_rewrites_late_records_and_unsigned_commits(world, remote, tool):
    api = FakeGitHub(remote)
    tool.pull(world.out)
    at = KICKOFF - timedelta(hours=2)
    world(at)
    with pytest.raises(SystemExit, match="past kickoff"):
        tool.publish(world.out, "o/r", api=api, now=KICKOFF)
    api.signed = False
    with pytest.raises(SystemExit, match="did not sign"):
        tool.publish(world.out, "o/r", api=api, now=at)
    assert tool.pull(world.out) == ""  # neither attempt created the branch
    api.signed = True
    tool.publish(world.out, "o/r", api=api, now=at)
    tool.pull(world.out)
    path = world.out / "forecasts.jsonl"
    path.write_bytes(b"".join(path.read_bytes().splitlines(keepends=True)[1:]))
    with pytest.raises(SystemExit, match="does not extend"):
        tool.publish(world.out, "o/r", api=api, now=at)


def test_unreachable_remote_never_looks_like_a_new_ledger(tmp_path, remote, tool):
    with pytest.raises(SystemExit, match="could not read"):
        tool.pull(tmp_path / "x", remote=str(tmp_path / "missing.git"))


def test_watch_opens_one_issue_and_closes_it(tmp_path, tool):
    now = datetime(2030, 12, 1, tzinfo=UTC)
    window = {"home": "Alpha", "away": "Bravo", "horizon": "T-3h", "state": "missed",
              "closed_at_utc": (now - timedelta(hours=2)).isoformat()}
    issues, last, season = [], now - timedelta(hours=1), now - timedelta(hours=20)

    def api(method, path, body=None):
        if "/actions/" in path:
            return {"workflow_runs": [{"run_started_at": last.isoformat()}]}
        if method == "GET":
            return [i for i in issues if i["state"] == "open"]
        if method == "POST":
            issues.append({"number": 1, "state": "open", **body})
        else:
            issues[0]["state"] = body["state"]

    def check(windows):
        (tmp_path / "coverage.json").write_text(json.dumps({"windows": windows}))
        (tmp_path / "season.jsonl").write_text(json.dumps({"made_at_utc": season.isoformat()}))
        return tool.watch(tmp_path, "owner/repo", api=api, now=now)

    assert check([]) == [] and issues == []
    assert len(check([window])) == 1 and len(check([window])) == 1
    assert len(issues) == 1 and issues[0]["assignees"] == ["owner"]
    assert "Alpha v Bravo" in issues[0]["body"]
    assert check([]) == [] and issues[0]["state"] == "closed"
    last = now - timedelta(hours=5)
    assert "last successful run" in check([])[0]
    last, season = now, now - timedelta(hours=40)
    assert "season chances" in check([])[0]
