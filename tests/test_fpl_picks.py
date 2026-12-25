"""FPL page: fixture ratings and the check on published picks (invented data; no network)."""

import copy
import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest
from test_app import built, eval_report  # noqa: F401  (fixtures)
from test_public_ledger import KICKOFF, _read, world  # noqa: F401  (fixture)

import notadegen.public as public

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2030, 11, 30, 8, 0, tzinfo=UTC)
CLUBS = {"Alpha FC", "Beta FC"}


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location("fpl_picks", ROOT / "scripts" / "fpl_picks.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def picks():
    entry = {"name": "A. Player", "club": "Alpha FC", "why": "Scores often.", "sources": [0]}
    return {"checked_at_utc": NOW.isoformat(), "gameweek": 14,
            "deadline_utc": (NOW + timedelta(days=1)).isoformat(),
            "buy": [{**entry, "position": "FWD", "price": 7.5}], "captain": [entry],
            "sell": [{**entry, "name": "B. Player"}], "wait": [], "news": [],
            "sources": [{"title": "Report", "url": "https://example.com/a", "date": "2030-11-29"}]}


def test_good_picks_pass(tool, picks):
    assert tool.problems(picks, CLUBS, NOW) == []
    picks["buy"][0]["price"] = None  # not reported
    assert tool.problems(picks, CLUBS, NOW) == []


@pytest.mark.parametrize("path, value, message", [
    (("checked_at_utc",), "2030-11-28T08:00:00+00:00", "checked_at_utc"),
    (("deadline_utc",), "2030-11-29T08:00:00+00:00", "deadline_utc"),
    (("gameweek",), 39, "gameweek"),
    (("buy",), [], "buy: needs a list"),
    (("buy", 0, "club"), "Gamma FC", "unknown club"),
    (("buy", 0, "position"), "ST", "position"),
    (("buy", 0, "price"), 75.0, "implausible price"),
    (("buy", 0, "why"), "", "needs a reason"),
    (("buy", 0, "why"), "x" * 300, "no text over"),
    (("buy", 0, "sources"), [], "needs a source"),
    (("buy", 0, "sources"), [1], "needs a source"),
    (("sell", 0, "name"), "A. Player", "in two lists"),
    (("sources", 0, "url"), "javascript:alert(1)", "https link"),
    (("sources", 0, "date"), "2030-11-01", "too old"),
    (("sources", 0, "date"), None, "missing"),
])
def test_bad_picks_are_refused(tool, picks, path, value, message):
    doc = copy.deepcopy(picks)
    spot = doc
    for key in path[:-1]:
        spot = spot[key]
    spot[path[-1]] = value
    assert any(message in p for p in tool.problems(doc, CLUBS, NOW))


def test_run_rates_coming_fixtures_once_a_day(world):  # noqa: F811
    at = KICKOFF - timedelta(hours=30)
    assert world(at)["fixtures"] == "updated"
    doc = _read(world, "fixtures.json")
    assert doc["matches"]
    times = [pd.Timestamp(m["kickoff_utc"]) for m in doc["matches"]]
    assert times == sorted(times) and times[0] > pd.Timestamp(at)
    for m in doc["matches"]:
        assert m["home"] != m["away"]
        assert all(0 < g < 8 for g in m["goals"]) and all(0 < c < 1 for c in m["clean_sheet"])
    # A side's clean sheet is the chance that the other side scores none.
    for i in (0, 1):
        ranked = sorted(doc["matches"], key=lambda m: m["goals"][1 - i])
        assert ranked[0]["clean_sheet"][i] > ranked[-1]["clean_sheet"][i]
    assert world(at + timedelta(minutes=30))["fixtures"] == "already made today"
    later = world(KICKOFF + timedelta(hours=5), results=[pd.Timestamp(KICKOFF)])
    assert later["fixtures"] == "updated"
    left = {m["kickoff_utc"] for m in _read(world, "fixtures.json")["matches"]}
    assert pd.Timestamp(KICKOFF).isoformat() not in left


def test_a_rating_fault_never_stops_the_forecasts(world, monkeypatch):  # noqa: F811
    def broken(*_):
        raise RuntimeError("boom")
    monkeypatch.setattr(public, "fixture_ratings", broken)
    st = world(KICKOFF - timedelta(hours=30))
    assert st["fixtures"] == "not updated: boom" and st["recorded"] > 0
    assert not (world.out / "fixtures.json").exists()


def test_page_reads_the_files_that_are_published(tool):
    js = (ROOT / "site" / "fpl.js").read_text(encoding="utf-8")
    assert f"{tool.BRANCH}/{tool.NAME}" in js and f"ledger/{public.FIXTURES_FILE}" in js
    assert public.FIXTURES_FILE in public.PUBLISHED
    assert 'href="fpl.html"' in (ROOT / "site" / "index.html").read_text(encoding="utf-8")
