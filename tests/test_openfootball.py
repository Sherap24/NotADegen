from datetime import UTC, datetime

from notadegen.db import connect, create_schema, insert_rows
from notadegen.ingest.openfootball import TeamResolver, normalize_team_name, parse_matches


def _parse(store, t0, fixtures_dir, name, tz="Europe/London"):
    raw = (fixtures_dir / name).read_bytes()
    snap = store.save(raw, f"file://synthetic/{name}", t0, is_synthetic=True)
    resolver = TeamResolver()
    res = parse_matches(raw, competition_id="competition:test", season_id="season:test",
                        kickoff_tz=tz, snapshot=snap, resolver=resolver)
    return res, resolver


def test_normalize_team_name():
    assert normalize_team_name("Synthetic Rovers FC (AAA)") == ("Synthetic Rovers", "AAA")
    assert normalize_team_name("AFC Example") == ("Example", None)
    assert normalize_team_name("Example Sport Club") == ("Example Sport Club", None)


def test_league_parse_statuses_phases_and_utc(store, t0, fixtures_dir):
    res, resolver = _parse(store, t0, fixtures_dir, "openfootball_league_synthetic.json")
    assert len(res.fixtures) == 5
    statuses = [f["status"] for f in res.fixtures]
    assert statuses.count("scheduled") == 1 and statuses.count("played") == 4
    first = res.fixtures[0]
    assert first["kickoff_utc"] == datetime(2030, 8, 16, 14, 0, tzinfo=UTC)
    no_time = res.fixtures[2]
    assert no_time["kickoff_utc"] is None and no_time["kickoff_time_known"] is False
    # bare-list score is full time only
    assert {r["phase"] for r in res.results if r["fixture_id"] == res.fixtures[1]["fixture_id"]} \
        == {"FT"}
    # "Synthetic Rovers" and "Synthetic Rovers FC" resolve to one team
    assert len(set(resolver.mappings.values())) == 4
    assert any("half-time score higher" in i for i in res.issues)


def test_cup_validation_catches_bad_shootouts_and_invalid_scores(store, t0, fixtures_dir):
    res, _ = _parse(store, t0, fixtures_dir, "openfootball_cup_synthetic.json", "Europe/Berlin")
    joined = "\n".join(res.issues)
    assert "shoot-out recorded as a tie [4, 4]" in joined
    assert "penalties without extra time" in joined
    assert "invalid FT score" in joined
    bad = res.fixtures[4]["fixture_id"]
    assert not [r for r in res.results if r["fixture_id"] == bad]
    # same home/away pair in two rounds gives two fixtures
    assert res.fixtures[0]["fixture_id"] != res.fixtures[1]["fixture_id"]
    phases = {r["phase"] for r in res.results if r["fixture_id"] == res.fixtures[1]["fixture_id"]}
    assert phases == {"HT", "FT", "AET", "PEN"}


def test_parsed_rows_load_into_duckdb(store, t0, fixtures_dir):
    res, resolver = _parse(store, t0, fixtures_dir, "openfootball_league_synthetic.json")
    con = connect()
    create_schema(con)
    assert insert_rows(con, "fixture", res.fixtures) == 5
    assert insert_rows(con, "result", res.results) == len(res.results)
    insert_rows(con, "provider_mapping", resolver.mapping_rows())
    n = con.execute("SELECT count(*) FROM fixture WHERE kickoff_utc IS NULL").fetchone()[0]
    assert n == 1


def test_reparse_is_deterministic(store, t0, fixtures_dir):
    a, _ = _parse(store, t0, fixtures_dir, "openfootball_league_synthetic.json")
    b, _ = _parse(store, t0, fixtures_dir, "openfootball_league_synthetic.json")
    assert [f["fixture_id"] for f in a.fixtures] == [f["fixture_id"] for f in b.fixtures]
