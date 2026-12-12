"""football-data.org adapter, tested on SYNTHETIC files in the documented v4 shape (no network)."""

import json
from datetime import UTC, datetime, timedelta

import pandas as pd
import pytest

from notadegen import ids
from notadegen.ingest import football_data_org as fdo

URL = fdo.FootballDataOrgClient.url("competitions/PL/matches", {"season": 2030})
SURL = fdo.FootballDataOrgClient.url("competitions/PL/standings", {"season": 2030})
NAMES = ["Northbridge", "Southvale", "Eastmoor United", "Westleigh Rovers"]
KNOWN = {ids.make_id("team", ids.slugify(n)) for n in NAMES[:3]}  # Westleigh: no history


def _load(store, fixtures_dir, name="football_data_org_matches_synthetic.json", t=None):
    return fdo.load_snapshot_file(store, fixtures_dir / name, source_url=URL, synthetic=True,
                                  observed_at=t or datetime(2030, 9, 30, 12, tzinfo=UTC))


def test_parse_matches_statuses_scores_and_identity(store, fixtures_dir):
    res = _load(store, fixtures_dir)
    df, issues = fdo.parse_matches(res.data, res.snapshot, fdo.TeamReconciler(KNOWN, {}))
    assert len(df) == 12 and df["fixture_id"].is_unique
    assert df["kickoff_utc"].dt.tz is not None
    by = df.set_index("provider_status")
    assert set(df["status"]) == {"played", "awarded", "postponed", "in_play", "scheduled"}
    # live (IN_PLAY) and unplayed scores are never treated as results
    assert pd.isna(by.loc["IN_PLAY", "fthg"]) and pd.isna(by.loc["POSTPONED", "fthg"])
    assert df.loc[df["status"] == "played", "fthg"].notna().all()
    # SCHEDULED means the kickoff time is not confirmed
    assert not by.loc["SCHEDULED", "kickoff_time_confirmed"]
    # Same deterministic ids as the historical pipeline: "AFC Southvale" -> "Southvale"
    assert ids.make_id("team", "southvale") in set(df["home_team_id"]) | set(df["away_team_id"])
    assert any("Westleigh Rovers FC" in i and "no history" in i for i in issues)
    assert (df.loc[df["home"] == "Westleigh Rovers FC", "home_identity"] == "new_team").all()


def test_alias_overrides_name_matching():
    r = fdo.TeamReconciler(KNOWN, {"Westleigh Rovers FC": "Northbridge"})
    ident = r.resolve({"id": 1, "name": "Westleigh Rovers FC"})
    assert ident.method == "alias" and ident.team_id == ids.make_id("team", "northbridge")


def test_schema_errors_are_reported_not_guessed(store, fixtures_dir):
    res = _load(store, fixtures_dir)
    data = json.loads(json.dumps(res.data))
    data["matches"][0]["score"]["fullTime"] = {"home": None, "away": None}  # FINISHED, no score
    data["matches"][1]["utcDate"] = "2030-08-17T14:00:00+02:00"  # not UTC
    data["matches"][2]["status"] = "WEIRD"
    data["matches"][3]["homeTeam"] = None
    data["matches"][4] = "malformed row"
    df, issues = fdo.parse_matches(data, res.snapshot, fdo.TeamReconciler(KNOWN, {}))
    assert len(df) == 7
    errs = [i for i in issues if i.startswith("error")]
    assert any("without a full-time score" in e for e in errs)
    assert any("not UTC" in e for e in errs)
    assert any("unknown status" in e for e in errs)
    with pytest.raises(fdo.SchemaError):
        fdo.parse_matches({"nope": []}, res.snapshot, fdo.TeamReconciler(KNOWN, {}))


def test_reschedule_and_postponement_history(store, fixtures_dir):
    a = _load(store, fixtures_dir)
    b = _load(store, fixtures_dir, "football_data_org_matches_synthetic_later.json",
              datetime(2030, 10, 2, tzinfo=UTC))
    rec = fdo.TeamReconciler(KNOWN, {})
    rows = pd.concat([fdo.parse_matches(a.data, a.snapshot, rec)[0],
                      fdo.parse_matches(b.data, b.snapshot, rec)[0]])
    ch = fdo.kickoff_changes(rows)
    assert set(ch["change"]) == {"kickoff", "status"}
    moved = ch[ch["change"] == "kickoff"].iloc[0]
    assert moved["new"] == pd.Timestamp("2030-12-03T19:45:00Z")
    assert {"POSTPONED", "IN_PLAY"} == set(ch.loc[ch["change"] == "status", "old"])


def test_assessment_flags_synthetic_stale_and_pending(store, fixtures_dir):
    res = _load(store, fixtures_dir)
    df, issues = fdo.parse_matches(res.data, res.snapshot, fdo.TeamReconciler(KNOWN, {}))
    now = datetime(2030, 10, 5, tzinfo=UTC)
    a = fdo.assess(df, issues, now, expected_teams=4, expected_fixtures=12)
    assert not a.ok
    assert any("SYNTHETIC" in e for e in a.errors)
    assert any("old" in e for e in a.errors)  # observed 2030-09-30, > 24 h before now
    assert a.results_pending >= 1  # IN_PLAY on 2030-09-04 never finished in this snapshot
    assert a.n_postponed == 1 and a.new_teams == ["Westleigh Rovers FC"]


def test_standings_parse(store, fixtures_dir):
    path = fixtures_dir / "football_data_org_standings_synthetic.json"
    snap = fdo.load_snapshot_file(store, path,
                                  source_url=SURL, synthetic=True)
    st = fdo.parse_standings(snap.data, snap.snapshot, fdo.TeamReconciler(KNOWN, {}))
    assert list(st["position"]) == [1, 2, 3, 4] and (st["type"] == "TOTAL").all()


def test_match_frame_availability_uses_observation_time(store, fixtures_dir):
    t_obs = datetime(2030, 9, 30, 12, tzinfo=UTC)
    res = _load(store, fixtures_dir, t=t_obs)
    df, _ = fdo.parse_matches(res.data, res.snapshot, fdo.TeamReconciler(KNOWN, {}))
    mf = fdo.to_match_frame(df)
    played = mf[mf["fthg"].notna()]
    # a result is usable no earlier than when we actually held the snapshot
    assert (played["result_available_utc"] >= pd.Timestamp(t_obs)).all()
    assert mf.loc[mf["fthg"].isna(), "result_available_utc"].isna().all()


def test_merge_current_reports_conflicts(store, fixtures_dir):
    res = _load(store, fixtures_dir)
    df, _ = fdo.parse_matches(res.data, res.snapshot, fdo.TeamReconciler(KNOWN, {}))
    cur = fdo.to_match_frame(df)
    hist = cur.copy()
    i = hist.index[hist["fthg"].notna()][0]
    hist.loc[i, "fthg"] = hist.loc[i, "fthg"] + 1
    merged, issues = fdo.merge_current(hist, cur)
    assert len(merged) == len(cur)
    assert any("score conflict" in s for s in issues)


@pytest.mark.parametrize("revision", ["score", "kickoff", "omission", "status"])
def test_result_observation_stops_at_last_revision(store, fixtures_dir, revision):
    res = _load(store, fixtures_dir)
    original, _ = fdo.parse_matches(res.data, res.snapshot, fdo.TeamReconciler(KNOWN, {}))
    middle = original.assign(observed_at_utc=pd.Timestamp("2030-10-01T10:05Z"))
    current = original.assign(observed_at_utc=pd.Timestamp("2030-10-01T10:10Z"))
    changed, stable = original.index[original["status"] == "played"][:2]
    if revision == "score":
        middle.loc[changed, "fthg"] += 1
    elif revision == "kickoff":
        middle.loc[changed, "kickoff_utc"] += pd.Timedelta(hours=1)
    elif revision == "omission":
        middle = middle.drop(changed)
    else:
        middle.loc[changed, "status"] = "awarded"
    observed = fdo.continuous_result_observations(current, [middle, original])
    assert observed.loc[changed] == current.loc[changed, "observed_at_utc"]
    assert observed.loc[stable] == original.loc[stable, "observed_at_utc"]
    frame = fdo.to_match_frame(current, result_observed_at=observed)
    assert frame.loc[stable, "result_available_utc"] == observed.loc[stable]


# --- client: credentials, caching, retries, rate limits -------------------------------------------
class FakeTransport:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, url, headers, timeout):
        self.calls.append((url, dict(headers), timeout))
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def _client(store, transport, key="SECRET-KEY-123", now=None):
    sleeps = []
    clock = [0.0]
    lim = fdo.RateLimiter(per_minute=2, clock=lambda: clock[0],
                          sleep=lambda s: (sleeps.append(s), clock.__setitem__(0, clock[0] + s)))
    c = fdo.FootballDataOrgClient(key, store, transport=transport, limiter=lim,
                                  sleep=sleeps.append,
                                  now=now or (lambda: datetime(2030, 10, 1, tzinfo=UTC)))
    return c, sleeps


OK = fdo.Response(200, {"content-type": "application/json"}, b'{"matches": []}')


def test_missing_key_raises_clear_error(store):
    c, _ = _client(store, FakeTransport([]), key=None)
    with pytest.raises(fdo.CredentialsMissing, match=fdo.ENV_KEY):
        c.get("competitions/PL/matches")
    assert fdo.load_api_key({fdo.ENV_KEY: "replace-me"}, dotenv=None) is None
    assert fdo.load_api_key({fdo.ENV_KEY: " abc "}, dotenv=None) == "abc"


@pytest.mark.parametrize("line,want", [
    ('{k}="k-1"', "k-1"), ("export {k}=k-2", "k-2"), ("{k}=k-3  # my key", "k-3"),
    ("{k}='k-4' # q", "k-4"), ("OTHER=x", None), ("{k}=replace-me", None)])
def test_dotenv_key(tmp_path, line, want):
    p = tmp_path / ".env"
    p.write_text(line.format(k=fdo.ENV_KEY) + "\n", encoding="utf-8")
    assert fdo.load_api_key({}, dotenv=p) == want


def test_key_only_in_header_and_never_in_snapshot_or_errors(store):
    t = FakeTransport([OK, fdo.Response(403, {}, b'{"message": "bad token SECRET-KEY-123"}')])
    c, _ = _client(store, t)
    res = c.get("competitions/PL/matches", {"season": 2030})
    url, headers, timeout = t.calls[0]
    assert headers["X-Auth-Token"] == "SECRET-KEY-123" and "SECRET" not in url
    assert timeout > 0
    assert "SECRET" not in res.snapshot.source_url
    assert "SECRET" not in store.manifest_path.read_text()
    with pytest.raises(fdo.ApiError) as e:
        c.get("competitions/PL/standings", use_cache=False)
    assert "SECRET" not in str(e.value) and e.value.status == 403


def test_cache_avoids_repeat_requests(store):
    t = FakeTransport([OK])
    c, _ = _client(store, t)
    c.get("competitions/PL/matches")
    again = c.get("competitions/PL/matches")
    assert again.from_cache and len(t.calls) == 1


def test_retrieval_timestamp_captured_before_response_processing(store, monkeypatch):
    receipt = datetime(2030, 10, 1, 10, 5, tzinfo=UTC)
    clock = [receipt]
    c, _ = _client(store, FakeTransport([OK]), now=lambda: clock[0])
    monkeypatch.setattr(c.limiter, "observe",
                        lambda _: clock.__setitem__(0, receipt + timedelta(seconds=10)))
    result = c.get("competitions/PL/matches", use_cache=False)
    assert result.snapshot.observed_at_utc == receipt
    assert c.get("competitions/PL/matches").snapshot == result.snapshot


def test_cache_ignores_synthetic_and_expired(store, fixtures_dir):
    fdo.load_snapshot_file(store, fixtures_dir / "football_data_org_matches_synthetic.json",
                           source_url=fdo.FootballDataOrgClient.url("competitions/PL/matches"),
                           synthetic=True, observed_at=datetime(2030, 10, 1, tzinfo=UTC))
    t = FakeTransport([OK])
    c, _ = _client(store, t)
    assert not c.get("competitions/PL/matches").from_cache  # synthetic never served as cache
    c.now = lambda: datetime(2030, 10, 1, 1, tzinfo=UTC)
    t.responses.append(OK)
    assert not c.get("competitions/PL/matches").from_cache  # older than the 10 min TTL


def test_retries_on_429_5xx_and_network_errors(store):
    import http.client
    t = FakeTransport([fdo.Response(429, {"x-requestcounter-reset": "7"}, b"{}"),
                       fdo.Response(503, {}, b"oops"), TimeoutError("slow"),
                       http.client.IncompleteRead(b"x"), OK])
    c, sleeps = _client(store, t)
    res = c.get("competitions/PL/matches", use_cache=False)
    assert res.data == {"matches": []} and len(t.calls) == 5
    assert 8.0 in sleeps  # waited for the server's reset counter + 1 s


def test_gives_up_after_max_retries(store):
    t = FakeTransport([fdo.Response(500, {}, b"")] * 5)
    c, _ = _client(store, t)
    with pytest.raises(fdo.ApiError, match="giving up"):
        c.get("x", use_cache=False)


def test_rate_limiter_spaces_requests():
    clock, slept = [0.0], []

    def sleep(s):
        slept.append(s)
        clock[0] += s
    lim = fdo.RateLimiter(per_minute=3, clock=lambda: clock[0], sleep=sleep)
    for _ in range(7):
        lim.wait()
    assert len(slept) == 2 and all(s > 59 for s in slept)
    lim.observe({"x-requests-available-minute": "0", "x-requestcounter-reset": "30"})
    before = clock[0]
    lim.wait()
    assert clock[0] - before >= 30


def test_fetch_current_end_to_end_with_fake_transport(store, fixtures_dir):
    body = (fixtures_dir / "football_data_org_matches_synthetic.json").read_bytes()
    sbody = (fixtures_dir / "football_data_org_standings_synthetic.json").read_bytes()
    t = FakeTransport([fdo.Response(200, {}, body), fdo.Response(200, {}, sbody)])
    c, _ = _client(store, t, now=lambda: datetime(2030, 9, 30, 13, tzinfo=UTC))
    cur = fdo.fetch_current(c, KNOWN, season=2030)
    assert len(cur.matches) == 12 and len(cur.standings) == 4 and len(cur.snapshots) == 2
    # real (non-synthetic) observation recorded by the client; checks still run
    assert not cur.assessment.ok  # 4 teams, expected 20
    assert any("teams, expected 20" in e for e in cur.assessment.errors)
    assert {m["method"] for m in cur.team_mappings} == {"name", "new_team"}
    assert fdo.latest_snapshot(store, fdo.API_BASE, prefix=True) is not None
    # a season=2030 back-fill is never mistaken for the current-season URL
    current = fdo.FootballDataOrgClient.url("competitions/PL/matches")
    assert fdo.latest_snapshot(store, current) is None
    assert c.requests_sent == 2 and timedelta(0) <= c.cache_ttl


def test_field_probe_reports_statuses_not_values(store):
    import json as _json

    from notadegen.audit.fdo_probe import field_coverage, latest_finished_id, probe
    doc = {"matches": [
        {"id": 1, "status": "FINISHED", "utcDate": "2030-09-01T14:00:00Z"},
        {"id": 2, "status": "FINISHED", "utcDate": "2030-09-20T14:00:00Z"},
        {"id": 3, "status": "TIMED", "utcDate": "2030-10-20T14:00:00Z"}]}
    assert latest_finished_id(doc) == 2
    detail = {"id": 2, "homeTeam": {"lineup": [], "statistics": {"corner_kicks": 7}},
              "goals": [{"minute": 3, "scorer": {"name": "Secret Player"}}],
              "score": {"halfTime": {"home": 0, "away": 0}}}
    body = fdo.Response(200, {"content-type": "application/json"},
                        _json.dumps(detail).encode())
    c, _ = _client(store, FakeTransport([body]))
    rep = probe(c, "PL", doc)
    cov = rep["single_match_endpoint"]
    assert cov["homeTeam.lineup"]["status"] == "empty"
    assert cov["goals"]["status"] == "1 items"
    assert cov["bookings"]["status"] == "absent"
    assert cov["homeTeam.statistics"]["keys_found"] == ["corner_kicks"]
    assert rep["requests_sent"] == 1
    assert "Secret Player" not in _json.dumps(rep)
    assert field_coverage({})["goals"]["status"] == "absent"
