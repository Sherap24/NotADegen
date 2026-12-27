"""News agent trial: the rules, the record, the job and the score (invented data; no network)."""

import copy
import importlib.util
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from test_app import built, eval_report  # noqa: F401  (fixtures)
from test_public_ledger import (  # noqa: F401  (fixtures)
    KICKOFF,
    FakeGitHub,
    _git,
    _read,
    remote,
    tool,
    world,
)

import notadegen.news_agent as news
import notadegen.public as public
from notadegen.ledger import Ledger, LedgerError
from notadegen.public import check_publication

NOW = KICKOFF - timedelta(hours=10)


def base(i=0, kickoff=KICKOFF, **change):
    return {"kind": "forecast", "abstained": False, "horizon": "T-24h", "model": "dixon_coles",
            "model_version": "baseline_v1", "record_hash": f"{i:064x}", "fixture_id": f"f{i:03}",
            "home": "Alpha FC", "away": "Beta FC", "kickoff_utc": kickoff.isoformat(),
            "recorded_at_utc": (kickoff - timedelta(hours=23)).isoformat(),
            "markets": {"p_home": 0.5, "p_draw": 0.3, "p_away": 0.2}, **change}


def entry(b, points=(-3, 1, 2)):
    return {"base_hash": b["record_hash"], "home": b["home"], "away": b["away"],
            "points": list(points), "why": "Alpha miss their first-choice goalkeeper.",
            "evidence": [{"team": b["home"], "claim": "Goalkeeper ruled out.",
                          "status": "confirmed", "url": "https://example.com/news",
                          "published_date": "2030-11-29",
                          "read_at_utc": (NOW - timedelta(minutes=9)).isoformat()}]}


def proposal(*matches):
    return {"version": news.VERSION, "ai_model": "test-model",
            "made_at_utc": (NOW - timedelta(minutes=5)).isoformat(), "matches": list(matches)}


def test_registered_choices():
    """Changing any of these after the first entry would break the trial (docs/news_agent.md)."""
    assert (news.DECLARED, news.VERSION, news.BASE) == (
        "2026-12-27", "news_agent_v1", ("dixon_coles", "baseline_v1"))
    assert (news.MAX_POINTS, news.STEP_POINTS, news.CLAIM_RATIO) == (5.0, 0.5, 20.0)
    assert (news.HORIZON, news.MIN_MATCHES, news.STEP) == ("T-24h", 100, 10)


def test_a_good_proposal_passes_and_a_change_needs_a_source():
    b = base()
    good, bad = news.check(proposal(entry(b)), [b], NOW)
    assert len(good) == 1 and bad == []
    assert news.nudged(b, [-3, 1, 2]) == [0.47, 0.31, 0.22]
    assert news.check(proposal({**entry(b, (0, 0, 0)), "evidence": []}), [b], NOW)[1] == []
    assert "at least one source" in news.check(
        proposal({**entry(b), "evidence": []}), [b], NOW)[1][0]


@pytest.mark.parametrize("path, value, message", [
    (("points",), [-5.5, 5.5, 0], "more than 5 points"),
    (("points",), [-3, 1, 1], "add up to zero"),
    (("points",), [-0.3, 0.3, 0], "steps of 0.5"),
    (("points",), [float("nan"), 0, 0], "three numbers"),
    (("points",), [True, 0, -1], "three numbers"),
    (("points",), "none", "three numbers"),
    (("home",), "Beta FC", "clubs do not match"),
    (("why",), "", "why is needed"),
    (("why",), "x" * 301, "why is needed"),
    (("evidence",), None, "must be a list"),
    (("evidence", 0), "x", "must be an object"),
    (("evidence", 0, "status"), "unverified", "status must be"),
    (("evidence", 0, "url"), "http://example.com", "https link"),
    (("evidence", 0, "url"), "https://example.com/<b>", "https link"),
    (("evidence", 0, "url"), "https://www.kalshi.com/x", "not an allowed source"),
    (("evidence", 0, "url"), "https://sports.williamhill.com/x", "not an allowed source"),
    (("evidence", 0, "read_at_utc"), NOW.isoformat(), "read_at_utc"),
    (("evidence", 0, "read_at_utc"), "2030-11-30T04:00:00", "read_at_utc"),  # no time zone
    (("evidence", 0, "published_date"), "2030-11-20", "past 7 days"),
    (("evidence", 0, "published_date"), "2030-12-01", "past 7 days"),
])
def test_bad_entries_are_refused_without_blocking_others(path, value, message):
    b, other = base(), base(1)
    m = copy.deepcopy(entry(b))
    spot = m
    for k in path[:-1]:
        spot = spot[k]
    spot[path[-1]] = value
    good, bad = news.check(proposal(m, entry(other)), [b, other], NOW)
    assert [x[1]["fixture_id"] for x in good] == ["f001"]
    assert any(message in p for p in bad), bad


def test_whole_proposals_that_are_refused():
    b = base()
    for change, message in (({"version": "news_agent_v2"}, "version"),
                            ({"made_at_utc": (NOW + timedelta(minutes=1)).isoformat()}, "made_at"),
                            ({"made_at_utc": (NOW - timedelta(hours=25)).isoformat()}, "made_at"),
                            ({"ai_model": None}, "ai_model"), ({"matches": []}, "1 to 20")):
        good, bad = news.check({**proposal(entry(b)), **change}, [b], NOW)
        assert not good and message in bad[0]
    assert news.check([], [b], NOW)[0] == []
    twice = news.check(proposal(entry(b), entry(b)), [b], NOW)
    assert len(twice[0]) == 1 and "listed twice" in twice[1][0]
    early = base(recorded_at_utc=NOW.isoformat())
    assert "before the forecast" in news.check(proposal(entry(early)), [early], NOW)[1][0]


def test_only_open_day_before_forecasts_are_due():
    b = base()
    assert news.due([b], [], NOW) == [b]
    assert news.due([b], [{"base_hash": b["record_hash"]}], NOW) == []
    assert news.due([b], [], KICKOFF - news.MARGIN) == []
    for change in ({"horizon": "T-3h"}, {"abstained": True}, {"model": "average"}):
        assert news.due([base(**change)], [], NOW) == []


def test_the_first_entry_is_final_and_the_chain_shows_edits(tmp_path):
    path, inbox, bs = tmp_path / news.NEWS_FILE, tmp_path / "in.json", [base(), base(1)]
    assert news.record(path, inbox, bs, NOW) == "no proposal"
    inbox.write_text(json.dumps(proposal(entry(bs[0]))), encoding="utf-8")
    assert news.record(path, inbox, bs, NOW) == "recorded 1"
    assert news.record(path, inbox, bs, NOW) == "nothing new"
    # A later proposal can add a match but not change one that is recorded.
    inbox.write_text(json.dumps(proposal(entry(bs[0], (5, 0, -5)), entry(bs[1]))),
                     encoding="utf-8")
    assert news.record(path, inbox, bs, NOW) == "recorded 1"
    held = news.read_record(path)
    assert [r["points"] for r in held] == [[-3, 1, 2]] * 2
    path.write_text(path.read_text(encoding="utf-8").replace("0.47", "0.48", 1), encoding="utf-8")
    with pytest.raises(LedgerError, match="line 1"):
        news.read_record(path)
    inbox.write_bytes(b" " * (news.MAX_BYTES + 1))
    with pytest.raises(ValueError, match="too large"):
        news.record(path, inbox, bs, NOW)


def test_score_waits_for_100_matches_then_compares_with_the_same_forecast(tmp_path):
    n = 120
    bs = [base(i, KICKOFF + timedelta(days=i)) for i in range(n)]
    lines, prev = [], news.GENESIS
    for i, b in enumerate(bs[:-1]):  # one match has no entry
        points = [5, 0, -5] if i % 2 else [0, 0, 0]
        body = {"kind": news.KIND, "seq": i, "prev_hash": prev, "version": news.VERSION,
                "recorded_at_utc": (KICKOFF + timedelta(days=i, hours=-5)).isoformat(),
                "base_hash": b["record_hash"], "fixture_id": b["fixture_id"],
                "kickoff_utc": b["kickoff_utc"], "points": points, "p": news.nudged(b, points)}
        prev = news._hash(prev, body)
        lines.append(json.dumps({**body, "record_hash": prev}) + "\n")
    path = tmp_path / news.NEWS_FILE
    path.write_text("".join(lines), encoding="utf-8")

    class Results:  # every match is a home win
        def __init__(self, k):
            self.k = k

        def records(self):
            return bs

        def outcomes(self):
            return {b["fixture_id"]: {"kickoff_utc": b["kickoff_utc"], "fthg": 1, "ftag": 0}
                    for b in bs[:self.k]}

    fixtures = pd.DataFrame({"fixture_id": [b["fixture_id"] for b in bs],
                             "kickoff_utc": [pd.Timestamp(b["kickoff_utc"]) for b in bs],
                             "status": "scheduled"})
    end = KICKOFF + timedelta(days=n + 1)
    early = news.summary(path, Results(99), fixtures, end)
    assert early["matches"] == 99 and "ratio" not in early
    s = news.summary(path, Results(n), fixtures, end)
    assert s["matches_used"] == 110
    assert s["log_loss_difference"] == pytest.approx(np.log(0.5 / 0.55) / 2, abs=1e-4)
    assert s["ratio"] == pytest.approx(1.1**55, rel=0.05) and s["verdict"] == "ahead"
    assert s["coverage"] == {"possible": n, "entered": n - 1, "changed": 59}
    assert "119 of 120" in "\n".join(news.readme_lines(s))
    assert news.readme_lines(None) == []


def test_public_job_records_publishes_and_never_lets_the_agent_block_it(
        world, remote, tool, monkeypatch):  # noqa: F811
    api, at = FakeGitHub(remote), KICKOFF - timedelta(hours=20)
    tool.pull(world.out)
    assert world(at)["news"] == "no proposal"
    first = tool.publish(world.out, "o/r", api=api, now=at)
    b = news.due(Ledger(world.out / "forecasts.jsonl").records(), [], at)[0]

    def propose(doc):
        blob = _git(remote, "hash-object", "-w", "--stdin", data=doc).decode().strip()
        tree = _git(remote, "mktree",
                    data=f"100644 blob {blob}\t{news.INBOX_FILE}\n".encode()).decode().strip()
        _git(remote, "update-ref", "refs/heads/news-agent",
             _git(remote, "commit-tree", tree, "-m", "x").decode().strip())
        for f in world.out.glob("*"):
            f.unlink()
        tool.pull(world.out)

    propose(b"not json")
    st = world(at + timedelta(hours=1))
    assert st["news"].startswith("not updated") and not (world.out / news.NEWS_FILE).exists()

    propose(json.dumps(proposal(entry(b))).encode())
    before = (world.out / "forecasts.jsonl").read_bytes()
    assert world(NOW)["news"] == "recorded 1"
    assert (world.out / "forecasts.jsonl").read_bytes() == before  # the ledger is untouched
    assert _read(world, "scoreboard.json")["news_agent"]["matches"] == 0
    second = tool.publish(world.out, "o/r", api=api, now=NOW)
    assert first and second
    names = _git(remote, "ls-tree", "--name-only", "ledger").decode().split()
    assert news.NEWS_FILE in names and news.INBOX_FILE not in names

    entries = news.read_record(world.out / news.NEWS_FILE)
    lines = tool.line_commits(tool.fetch_history("origin"), news.NEWS_FILE)
    assert lines == [second]
    assert check_publication(entries, lines, {second: NOW}) == []
    assert "at or after kickoff" in check_publication(entries, lines, {second: KICKOFF})[0]

    # A fault in the agent's code leaves the forecasts running.
    monkeypatch.setattr(public, "record_news", lambda *a: 1 / 0)
    monkeypatch.setattr(public, "news_summary", lambda *a: 1 / 0)
    st = world(KICKOFF - timedelta(hours=2))
    assert st["recorded"] > 0 and st["news"].startswith("not updated")


def test_agent_script_lists_checks_and_submits(remote, tmp_path, monkeypatch, capsys):  # noqa: F811
    spec = importlib.util.spec_from_file_location(
        "news_script", Path(__file__).resolve().parents[1] / "scripts" / "news_agent.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    for k in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(k, "t@t")

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW.astimezone(tz or UTC)

    monkeypatch.setattr(script, "datetime", Clock)
    b = base()
    blob = _git(remote, "hash-object", "-w", "--stdin",
                data=(json.dumps(b) + "\n").encode()).decode().strip()
    tree = _git(remote, "mktree",
                data=f"100644 blob {blob}\tforecasts.jsonl\n".encode()).decode().strip()
    _git(remote, "update-ref", "refs/heads/ledger",
         _git(remote, "commit-tree", tree, "-m", "x").decode().strip())
    assert script.main(["due"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["percent"] == [50.0, 30.0, 20.0]
    path = tmp_path / "p.json"
    path.write_text(json.dumps(proposal(entry(b, (9, 0, -9)))), encoding="utf-8")
    assert script.main(["submit", str(path)]) == 1  # refused, and nothing is pushed
    assert not _git(remote, "for-each-ref", "refs/heads/news-agent")
    for _ in range(2):  # a second proposal goes on top of the first
        path.write_text(json.dumps(proposal(entry(b))), encoding="utf-8")
        assert script.main(["submit", str(path)]) == 0
    assert _git(remote, "rev-list", "--count", "news-agent").decode().strip() == "2"
