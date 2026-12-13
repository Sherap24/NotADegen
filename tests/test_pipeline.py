"""M1 pipeline on synthetic source files: parsing, reconciliation rules, checks, hashes."""

import json
from datetime import UTC, date, datetime, timedelta

import pytest

from notadegen.availability import RETRO_V1
from notadegen.ingest.openfootball import TeamResolver
from notadegen.ingest.openfootball_txt import parse_league_txt
from notadegen.ingest.sources import ENGLAND, FOOTBALL_JSON, SourceFile
from notadegen.matches import match_frame
from notadegen.pipeline import build
from notadegen.quality import RECONCILED, check_league_season

OLD_LAYOUT = """= Synthetic League 2030/31

# Date       Sat Aug 10 2030 - Sun May 18 2031 (281d)

▪ Matchday 1
Sat Aug 10
  15:00  Synthetic Rovers      2-1 (1-0)  Example United
         Fictional City FC     0-0  Placeholder Athletic
Sun Jan 5
  16:30  Example United        1-3 (0-2)  Synthetic Rovers
"""

NEW_LAYOUT = """= England | Synthetic League 2030/31

# Dates    Sat Aug 10 2030 - Sun May 18 2031 (281d)

▪ Regular Season - 1
Sat Aug 10 2030
  15:00   Synthetic Rovers  2-1 (1-0)  Example United
                  (A SCORER 10', B SCORER 50';
                   C SCORER 70')
          Fictional City FC  v Placeholder Athletic
"""


def _snap(store, content: bytes, url: str, t):
    return store.save(content, url, t, is_synthetic=True)


def test_txt_old_layout_years_times_and_ht(store, t0):
    s = _snap(store, OLD_LAYOUT.encode(), "https://example.invalid/a.txt", t0)
    r = parse_league_txt(OLD_LAYOUT.encode(), competition_id="c", season_id="s",
                         kickoff_tz="Europe/London", snapshot=s, resolver=TeamResolver())
    assert r.issues == []
    days = [f["kickoff_date_local"] for f in r.fixtures]
    assert days == [date(2030, 8, 10), date(2030, 8, 10), date(2031, 1, 5)]
    assert [f["kickoff_time_local"] for f in r.fixtures] == ["15:00", "15:00", "16:30"]
    assert r.fixtures[0]["kickoff_utc"] == datetime(2030, 8, 10, 14, 0, tzinfo=UTC)  # BST
    assert r.fixtures[2]["kickoff_utc"] == datetime(2031, 1, 5, 16, 30, tzinfo=UTC)  # GMT
    phases = {(x["fixture_id"], x["phase"]) for x in r.results}
    assert (r.fixtures[1]["fixture_id"], "HT") not in phases  # no HT given
    assert len([x for x in r.results if x["phase"] == "FT"]) == 3


def test_txt_new_layout_scorers_and_unplayed(store, t0):
    s = _snap(store, NEW_LAYOUT.encode(), "https://example.invalid/b.txt", t0)
    r = parse_league_txt(NEW_LAYOUT.encode(), competition_id="c", season_id="s",
                         kickoff_tz="Europe/London", snapshot=s, resolver=TeamResolver())
    assert r.issues == []
    assert [f["status"] for f in r.fixtures] == ["played", "scheduled"]
    assert r.fixtures[0]["round"] == "Matchday 1"


def _json(matches):
    return json.dumps({"name": "x", "matches": matches}).encode()


def _pairs(store, t0, txt, js):
    raw = "https://raw.githubusercontent.com"
    txt_path, js_path = "2030-31/1-premierleague.txt", "2030-31/en.1.json"
    a = _snap(store, txt.encode(), f"{raw}/{ENGLAND}/abc/{txt_path}", t0)
    b = _snap(store, js, f"{raw}/{FOOTBALL_JSON}/def/{js_path}", t0)
    return [(SourceFile(ENGLAND, txt_path, "2030/31", "txt"), txt.encode(), a),
            (SourceFile(FOOTBALL_JSON, js_path, "2030/31", "json"), js, b)]


def test_empty_pl_input_cannot_replace_a_build(store, t0):
    raw = _json([])
    path = "2030-31/en.1.json"
    url = f"https://raw.githubusercontent.com/{FOOTBALL_JSON}/def/{path}"
    snapshot = _snap(store, raw, url, t0)
    with pytest.raises(ValueError):
        build([(SourceFile(FOOTBALL_JSON, path, "2030/31", "json"), raw, snapshot)])


def test_reconciliation_rules(store, t0):
    js = _json([
        # same score, kickoff an hour later in JSON -> JSON time wins
        {"round": "Matchday 1", "date": "2030-08-10", "time": "16:00", "team1": "Synthetic Rovers",
         "team2": "Example United", "score": {"ht": [1, 0], "ft": [2, 1]}},
        # FT conflict -> error, result excluded
        {"round": "Matchday 1", "date": "2030-08-10", "time": "15:00", "team1": "Fictional City",
         "team2": "Placeholder Athletic", "score": {"ft": [1, 0]}},
        # date conflict (JSON year wrong) -> primary date kept
        {"round": "Matchday 1", "date": "2030-01-05", "time": "16:30", "team1": "Example United",
         "team2": "Synthetic Rovers", "score": {"ht": [0, 2], "ft": [1, 3]}},
    ])
    res = build(_pairs(store, t0, OLD_LAYOUT, js))
    rec = {f["fixture_id"]: f for f in res.tables["fixture"] if f["source"] == RECONCILED}
    checks = {(i["check_name"], i["severity"]) for i in res.tables["data_issue"]}
    assert ("reconcile_time", "warning") in checks
    assert ("reconcile_ft", "error") in checks
    assert ("reconcile_date", "warning") in checks
    by_day = sorted(rec.values(), key=lambda f: (f["kickoff_date_local"], f["home_team_id"]))
    aug10 = {f["kickoff_time_local"] for f in by_day
             if f["kickoff_date_local"] == date(2030, 8, 10)}
    assert aug10 == {"16:00", "15:00"}
    assert max(f["kickoff_date_local"] for f in rec.values()) == date(2031, 1, 5)
    df = match_frame(res.tables, RETRO_V1)
    assert df["fthg"].notna().sum() == 2  # the disputed match has no usable result
    stats = next(iter(res.stats.values()))
    assert stats.ft_compared == 3 and stats.ft_agree == 2


def test_rebuild_and_content_hash(store, t0):
    js = _json([])
    pairs = _pairs(store, t0, OLD_LAYOUT, js)
    a, b = build(pairs), build(pairs)
    assert a.full_hash == b.full_hash and a.content_hash == b.content_hash
    later = _pairs(store, t0 + timedelta(days=30), OLD_LAYOUT, js)  # same bytes, later fetch
    c = build(later)
    assert c.content_hash == a.content_hash
    assert c.full_hash != a.full_hash
    changed = build(_pairs(store, t0, OLD_LAYOUT.replace("2-1 (1-0)", "3-1 (1-0)"), js))
    assert changed.content_hash != a.content_hash


def test_team_identity_is_stable_across_spellings(store, t0):
    js = _json([{"round": "Matchday 1", "date": "2030-08-10", "time": "15:00",
                 "team1": "Synthetic Rovers FC", "team2": "AFC Example United",
                 "score": {"ft": [2, 1]}}])
    res = build(_pairs(store, t0, OLD_LAYOUT, js))
    assert len(res.tables["team"]) == 4
    providers = {(m["provider"], m["provider_key"]) for m in res.tables["provider_mapping"]}
    assert ("openfootball", "Synthetic Rovers FC") in providers
    assert ("openfootball-txt", "Synthetic Rovers") in providers


def test_league_checks_find_duplicates_and_gaps():
    f = {"kickoff_time_known": True, "status": "played", "kickoff_date_local": date(2030, 8, 10)}
    fixtures = [{**f, "fixture_id": "a", "home_team_id": "x", "away_team_id": "y"},
                {**f, "fixture_id": "b", "home_team_id": "x", "away_team_id": "y"},
                {**f, "fixture_id": "c", "home_team_id": "y", "away_team_id": "x"}]
    results = [{"fixture_id": "a", "phase": "FT", "home_goals": 1, "away_goals": 0}]
    names = {i["check_name"] for i in check_league_season(fixtures, results, season_id="s",
                                                          label="t", expected_teams=2)}
    assert {"duplicate_fixture", "league_fixtures", "ft_missing", "league_team_matches"} <= names
