"""API-Football backfill and parsers (fake transport, invented records)."""

import json

import pytest

from notadegen.ingest import api_football as af
from notadegen.ingest.football_data_org import RateLimiter, Response

KEY = "test-key-1234567890"


def fake_transport(pages=3, fail_with=None, calls=None):
    def t(url, headers, timeout):
        assert headers["x-apisports-key"] == KEY and KEY not in url
        if calls is not None:
            calls.append(url)
        if fail_with:
            return Response(200, {}, json.dumps({"errors": fail_with, "response": []}).encode())
        if "/teams" in url:
            body = {"errors": [], "paging": {"current": 1, "total": 1},
                    "response": [{"team": {"id": 10}}, {"team": {"id": 11}}]}
        elif "/injuries" in url:
            body = {"errors": [], "results": 1, "paging": {"current": 1, "total": 1},
                    "response": [{"player": {"id": 1, "name": "A. Player", "type":
                                             "Missing Fixture", "reason": "Knee Injury"},
                                  "team": {"id": 10, "name": "Northbridge"},
                                  "fixture": {"id": 99, "date": "2023-08-12T14:00:00+00:00"}}]}
        else:
            page = int(url.split("page=")[1].split("&")[0])
            team = int(url.split("team=")[1].split("&")[0])
            total = pages if team == 10 else 4  # club 11 has more than the free plan serves
            assert page <= 3
            body = {"errors": [], "paging": {"current": page, "total": total},
                    "response": [{"player": {"id": page, "name": f"P{page}"},
                                  "statistics": [{"league": {"id": 39}, "team": {"id": team},
                                                  "games": {"position": "Midfielder",
                                                            "lineups": 20, "appearences": 25,
                                                            "minutes": 1900}},
                                                 {"league": {"id": 45}, "team": {"id": 10},
                                                  "games": {"lineups": 3}}]}]}
        return Response(200, {"x-ratelimit-requests-remaining": "80"}, json.dumps(body).encode())
    return t


def client(transport):
    return af.Client(KEY, transport=transport,
                     limiter=RateLimiter(per_minute=1000, sleep=lambda s: None),
                     sleep=lambda s: None)


def test_backfill_resumes_within_budget(tmp_path):
    calls = []
    r1 = af.backfill(client(fake_transport(calls=calls)), tmp_path, budget=4, log=lambda m: None)
    assert r1["fetched"] == 4 and not r1["complete"] and "budget" in r1["stopped"]
    r2 = af.backfill(client(fake_transport(calls=calls)), tmp_path, budget=50, log=lambda m: None)
    # 2 injury lists + per season (club list + 3 pages x 2 clubs) = 16 requests in total
    assert r2["complete"] and r2["fetched"] == 12
    assert len(calls) == 16 and len(set(calls)) == 16  # nothing fetched twice
    for f in af.raw_dir(tmp_path).iterdir():
        assert KEY not in f.read_text(encoding="utf-8")


def test_stops_when_server_quota_low(tmp_path):
    def t(url, headers, timeout):
        r = fake_transport()(url, headers, timeout)
        return Response(200, {"x-ratelimit-requests-remaining": "3"}, r.body)
    res = af.backfill(client(t), tmp_path, budget=50, log=lambda m: None)
    assert res["requests"] == 1 and "left today" in res["stopped"]


def test_api_errors_raise_without_key(tmp_path):
    with pytest.raises(af.ApiFootballError, match="plan") as e:
        af.backfill(client(fake_transport(fail_with={"plan": f"no access {KEY}"})), tmp_path,
                    log=lambda m: None)
    assert KEY not in str(e.value)
    assert not list(af.raw_dir(tmp_path).glob("*.json"))


def test_parsers(tmp_path):
    af.backfill(client(fake_transport()), tmp_path, budget=50, log=lambda m: None)
    inj = af.injuries(tmp_path, 2023)
    assert inj.iloc[0]["availability"] == "out" and inj.iloc[0]["api_fixture_id"] == 99
    ps = af.player_season_stats(tmp_path, 2022)
    assert len(ps) == 6 and set(ps["position"]) == {"MID"} and ps["starts"].eq(20).all()
    assert ps.attrs["truncated"] == [11]  # 4 pages, free plan serves 3
    (af.raw_dir(tmp_path) / "players_2023_t10_p3.json").unlink()
    with pytest.raises(FileNotFoundError, match="pages"):
        af.player_season_stats(tmp_path, 2023)


def test_missing_key_message(tmp_path, monkeypatch):
    from notadegen.cli import main
    monkeypatch.delenv(af.ENV_KEY, raising=False)
    with pytest.raises(SystemExit, match="API_FOOTBALL_KEY is not set"):
        main(["--data-dir", str(tmp_path), "apifootball-backfill"])
