"""Global club Elo (domestic leagues + CL): identity, leakage, neutral venues, model building.

All clubs, matches and scores are synthetic.
"""

import json
from datetime import UTC, datetime

import numpy as np
import pandas as pd
import pytest

from notadegen.cl.build import team_key
from notadegen.cl.evaluate import cl_walk_forward
from notadegen.cl.global_elo import (
    GlobalEloConfig,
    GlobalEloModel,
    build_domestic_frame,
    read_domestic_csv,
    save_domestic,
)
from notadegen.cl.models import build_cl_model
from notadegen.snapshots import LookaheadError, Snapshot

SNAP = Snapshot(snapshot_id="snap:test", source_url="https://example.invalid/x",
                observed_at_utc=datetime(2040, 1, 1, tzinfo=UTC), bytes=0, raw_path="x")
CLUBS = {"ENG": ["Alpha", "Bravo", "Charlie", "Delta"], "ESP": ["Echo", "Foxtrot", "Golf",
                                                                "Hotel"]}
LEAGUE = {"ENG": "en.1", "ESP": "es.1"}


def _tid(name: str) -> str:
    return team_key(name)[0]


def _json(matches: list[tuple]) -> bytes:
    return json.dumps({"name": "test", "matches": [
        {"round": "Matchday 1", "date": d, "time": "15:00", "team1": a, "team2": b,
         "score": {"ft": [x, y]}} for d, a, b, x, y in matches]}).encode()


ALIASES = {"leagues": {
    "en.1": {"country": "ENG", "to_cl": {"Alpha FC": "Alpha (ENG)", "Alpha": "Alpha (ENG)"},
             "renames": {"Old Bravo": "Bravo"}},
    "es.1": {"country": "ESP", "to_cl": {"Echo CF": "Echo (ESP)"}, "renames": {}},
}}
CL_TEAMS = {_tid("Alpha (ENG)"): "ENG", _tid("Echo (ESP)"): "ESP", _tid("Kilo (ESP)"): "ESP",
            _tid("Zulu (CYP)"): "CYP"}


def test_identity_maps_reviewed_aliases_to_cl_ids_and_reports_unmatched():
    items = [("en.1", "2030/31", _json([("2030-08-10", "Alpha FC", "Old Bravo", 1, 0)]), SNAP),
             ("en.1", "2031/32", _json([("2031-08-10", "Alpha", "Bravo", 2, 2)]), SNAP),
             ("es.1", "2030/31", _json([("2030-08-10", "Echo CF", "Foxtrot", 0, 1)]), SNAP)]
    frame, rep = build_domestic_frame(items, aliases=ALIASES, cl_teams=CL_TEAMS)
    eng0 = frame[(frame["league"] == "en.1") & (frame["season"] == "2030/31")].iloc[0]
    assert eng0["home_team_id"] == _tid("Alpha (ENG)")
    assert set(frame.loc[frame["league"] == "en.1", "away_team_id"]) == {_tid("Bravo")}
    assert rep["n_cl_clubs_matched"] == 2
    errors = [i for i in rep["issues"] if i["severity"] == "error"]
    assert errors == []
    unmatched = [i["message"] for i in rep["issues"] if i["severity"] == "issue"]
    assert len(unmatched) == 1 and _tid("Kilo (ESP)") in unmatched[0]  # never guessed
    assert frame["result_available_utc"].iloc[0] > frame["kickoff_utc"].iloc[0]


def test_identity_collisions_are_errors():
    # Two aliased names of one club in the same season: a merge of two different clubs.
    items = [("en.1", "2030/31", _json([("2030-08-10", "Alpha FC", "Alpha", 1, 0)]), SNAP)]
    _, rep = build_domestic_frame(items, aliases=ALIASES, cl_teams=CL_TEAMS)
    msgs = [i["message"] for i in rep["issues"] if i["severity"] == "error"]
    assert any("appear together" in m for m in msgs)
    assert any("resolve to one team id" in m for m in msgs)
    # A domestic name equal to a CL club but not reviewed in to_cl; and one id in two leagues.
    items = [("es.1", "2030/31", _json([("2030-08-10", "Kilo", "Bravo", 1, 0)]), SNAP),
             ("en.1", "2030/31", _json([("2030-08-10", "Bravo", "Delta", 1, 0)]), SNAP)]
    _, rep = build_domestic_frame(items, aliases=ALIASES, cl_teams=CL_TEAMS)
    msgs = [i["message"] for i in rep["issues"] if i["severity"] == "error"]
    assert any("without a reviewed to_cl entry" in m for m in msgs)
    assert any("several leagues" in m for m in msgs)
    # A to_cl target that is not a CL club, or one from another association.
    bad = {"leagues": {"en.1": {"country": "ENG", "to_cl": {"Alpha": "Echo (ESP)",
                                                            "Delta": "Nobody (ENG)"},
                                "renames": {}}}}
    items = [("en.1", "2030/31", _json([("2030-08-10", "Alpha", "Delta", 1, 0)]), SNAP)]
    _, rep = build_domestic_frame(items, aliases=bad, cl_teams=CL_TEAMS)
    msgs = [i["message"] for i in rep["issues"] if i["severity"] == "error"]
    assert any("association ESP, not ENG" in m for m in msgs)
    assert any("is not a CL team" in m for m in msgs)


def test_real_alias_table_has_no_same_league_target_clash():
    from notadegen.cl.global_elo import load_domestic_aliases
    al = load_domestic_aliases()
    for lg, la in al["leagues"].items():
        assert not set(la["to_cl"]) & set(la["renames"]), lg
        for c in la["to_cl"].values():
            assert c.endswith(")"), (lg, c)  # CL names carry the country code


# --- synthetic seasons -----------------------------------------------------------------------

def _synthetic(n_seasons: int = 3, seed: int = 3) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Domestic double round robins (Aug-May, Saturdays) and CL matches (Tue/Wed) between the
    two leagues' clubs; ENG clubs are stronger than ESP clubs."""
    rng = np.random.default_rng(seed)
    strength = {n: (0.3 if c == "ENG" else -0.1) + rng.normal(0, 0.25)
                for c, ns in CLUBS.items() for n in ns}
    dom, cl = [], []
    for s in range(n_seasons):
        y = 2030 + s
        season = f"{y}/{str(y + 1)[2:]}"
        day = pd.Timestamp(f"{y}-08-10 14:00", tz="UTC")
        for c, ns in CLUBS.items():
            k = 0
            for h in ns:
                for a in ns:
                    if h == a:
                        continue
                    t = day + pd.Timedelta(days=7 * k)
                    k += 1
                    lh = np.exp(0.3 + strength[h] - strength[a])
                    la = np.exp(strength[a] - strength[h])
                    dom.append({"fixture_id": f"d{s}-{h}-{a}", "league": LEAGUE[c], "country": c,
                                "season": season, "kickoff_utc": t, "kickoff_date_local": t.date(),
                                "kickoff_tz": "UTC", "home_team_id": _tid(h),
                                "away_team_id": _tid(a), "home": h, "away": a,
                                "status": "played", "fthg": float(rng.poisson(lh)),
                                "ftag": float(rng.poisson(la)),
                                "result_available_utc": t + pd.Timedelta(hours=3)})
        k = 0
        for h in CLUBS["ENG"] + CLUBS["ESP"]:
            for a in CLUBS["ENG"] + CLUBS["ESP"]:
                if h == a:
                    continue
                t = pd.Timestamp(f"{y}-09-16 19:00", tz="UTC") + pd.Timedelta(days=2 * k)
                k += 1
                hc = "ENG" if h in CLUBS["ENG"] else "ESP"
                ac = "ENG" if a in CLUBS["ENG"] else "ESP"
                neutral = k % 9 == 0
                lh = np.exp((0 if neutral else 0.25) + strength[h] - strength[a])
                la = np.exp(strength[a] - strength[h])
                cl.append({"fixture_id": f"c{s}-{h}-{a}", "season": season, "kickoff_utc": t,
                           "kickoff_tz": "UTC", "kickoff_time_known": True,
                           "kickoff_date_local": t.date(), "home_team_id": _tid(h),
                           "away_team_id": _tid(a), "home": h, "away": a, "status": "played",
                           "fthg": float(rng.poisson(lh)), "ftag": float(rng.poisson(la)),
                           "result_available_utc": t + pd.Timedelta(hours=3), "neutral": neutral,
                           "home_assoc": hc, "away_assoc": ac, "decided_by": "90",
                           "aet_h": np.nan, "aet_a": np.nan, "pen_h": np.nan, "pen_a": np.nan,
                           "ht_h": np.nan, "ht_a": np.nan, "stage": "group"})
    return pd.DataFrame(dom), pd.DataFrame(cl)


@pytest.fixture
def synth(tmp_path):
    dom, cl = _synthetic()
    path = tmp_path / "domestic_matches.csv"
    save_domestic(dom, path)
    return read_domestic_csv(path), cl, path


def _cfg(path, **kw) -> GlobalEloConfig:
    kw.setdefault("max_domestic_age_days", None)  # synthetic leagues end in November
    return GlobalEloConfig(domestic_path=str(path), goal_window_days=3650, **kw)


def test_no_domestic_or_cl_match_at_or_after_the_anchor_is_used(synth):
    dom, cl, path = synth
    anchor = pd.Timestamp("2031-11-01", tz="UTC")
    train = cl[cl["result_available_utc"] < anchor]
    m = GlobalEloModel(_cfg(path)).fit(train, anchor)
    assert (m.domestic_used["result_available_utc"] < anchor).all()
    later = dom[dom["result_available_utc"] >= anchor]
    assert len(later) > 0 and not later["fixture_id"].isin(m.domestic_used["fixture_id"]).any()
    # Rewriting every later domestic result changes nothing at this anchor.
    tgt = cl[cl["kickoff_utc"] > anchor].head(5)
    p1 = m.predict_matrix(tgt)
    dom2 = dom.copy()
    late = dom2["result_available_utc"] >= anchor
    dom2.loc[late, "fthg"], dom2.loc[late, "ftag"] = 9.0, 0.0
    path2 = path.with_name("domestic2.csv")
    save_domestic(dom2, path2)
    p2 = GlobalEloModel(_cfg(path2)).fit(train, anchor).predict_matrix(tgt)
    assert np.allclose(p1, p2)
    # ...while an earlier one does (the domestic data is really used).
    dom3 = dom.copy()
    dom3.loc[~late, "fthg"] = 0.0
    path3 = path.with_name("domestic3.csv")
    save_domestic(dom3, path3)
    p3 = GlobalEloModel(_cfg(path3)).fit(train, anchor).predict_matrix(tgt)
    assert not np.allclose(p1, p3)
    # A CL training row at the anchor is refused.
    leak = pd.concat([train, cl[cl["result_available_utc"] >= anchor].head(1)])
    with pytest.raises(LookaheadError):
        GlobalEloModel(_cfg(path)).fit(leak, anchor)


def test_live_domestic_fit_uses_bytes_after_file_is_replaced(synth):
    dom, cl, path = synth
    anchor = pd.Timestamp("2031-11-01", tz="UTC")
    train = cl[cl["result_available_utc"] < anchor]
    target = cl[cl["kickoff_utc"] > anchor].head(5)
    cfg = _cfg(path)
    original = path.read_bytes()
    expected = GlobalEloModel(cfg).fit(train, anchor).predict_matrix(target)
    save_domestic(dom.assign(fthg=0), path)
    bound = GlobalEloModel(cfg, domestic_content=original).fit(train, anchor)
    changed = GlobalEloModel(cfg, domestic_content=path.read_bytes()).fit(train, anchor)
    assert np.allclose(bound.predict_matrix(target), expected)
    assert not np.allclose(changed.predict_matrix(target), expected)


def test_cached_replay_equals_fresh_replay(synth):
    _, cl, path = synth
    anchors = [pd.Timestamp(x, tz="UTC") for x in ("2031-10-01", "2031-12-01", "2032-10-20")]
    tgt = cl[cl["kickoff_utc"] > anchors[-1]].head(4)
    for a in anchors:
        tr = cl[cl["result_available_utc"] < a]
        cached = GlobalEloModel(_cfg(path, offset_k=5.0)).fit(tr, a)
        fresh = GlobalEloModel(_cfg(path, offset_k=5.0), use_cache=False).fit(tr, a)
        assert cached.state.r == pytest.approx(fresh.state.r)
        assert np.allclose(cached.predict_matrix(tgt), fresh.predict_matrix(tgt))


def test_neutral_venue_has_no_home_advantage(synth):
    _, cl, path = synth
    anchor = pd.Timestamp("2032-12-01", tz="UTC")
    tr = cl[cl["result_available_utc"] < anchor]
    m = GlobalEloModel(_cfg(path, hfa_cl=80.0)).fit(tr, anchor)
    fx = cl[cl["kickoff_utc"] > anchor].head(3).assign(neutral=False)
    lh, la = m.rates(fx)
    lhn, lan = m.rates(fx.assign(neutral=True))
    b1, c1 = m.coef[1], m.coef[3]
    assert np.allclose(np.log(lh) - np.log(lhn), b1 * 80.0 / 400.0)
    assert np.allclose(np.log(la) - np.log(lan), c1 * 80.0 / 400.0)
    # In the replay a neutral CL match's pre-match difference excludes the home advantage.
    s = m.state
    neutral_rows = tr[tr["neutral"]]
    assert len(neutral_rows) > 0
    # Domestic strength flows into CL ratings: ENG clubs end above ESP clubs on average.
    eng = np.mean([s.r[_tid(n)] for n in CLUBS["ENG"]])
    esp = np.mean([s.r[_tid(n)] for n in CLUBS["ESP"]])
    assert eng > esp


def test_neutral_replay_difference(synth):
    _, cl, path = synth
    cl = cl.copy()
    anchor = pd.Timestamp("2032-06-01", tz="UTC")
    tr = cl[cl["result_available_utc"] < anchor]
    i = tr.index[-1]
    a = GlobalEloModel(_cfg(path, hfa_cl=80.0), use_cache=False)
    a.fit(tr.assign(neutral=tr.index == i), anchor)
    b = GlobalEloModel(_cfg(path, hfa_cl=80.0), use_cache=False)
    b.fit(tr.assign(neutral=False), anchor)
    fid = tr.loc[i, "fixture_id"]
    assert a.state is not None and b.state is not None
    da = a.replay(tr.assign(neutral=tr.index == i).loc[[i]])
    db = b.replay(tr.assign(neutral=False).loc[[i]])
    assert db[0] - da[0] == pytest.approx(80.0 / 400.0), fid


def test_build_via_build_cl_model_and_walk_forward(synth):
    _, cl, path = synth
    model = build_cl_model({"model": "elo_global", "label": "x", "k_dom": 15.0,
                            "domestic_path": str(path)})
    assert isinstance(model, GlobalEloModel) and model.gcfg.k_dom == 15.0
    assert "domestic_path" not in GlobalEloModel(GlobalEloConfig()).config()
    cfgs = [{"model": "elo_cl", "k": 30.0},
            {"model": "elo_global", "domestic_path": str(path), "goal_window_days": 3650}]
    preds = cl_walk_forward(cl, cfgs, ["2032/33"])
    assert set(preds["model"]) == {"elo_cl", "elo_global"}
    assert not preds["neutral"].any()
    ok = preds[~preds["abstained"]]
    assert (ok["model"] == "elo_global").any()
    assert np.allclose(ok[["p_home", "p_draw", "p_away"]].sum(axis=1), 1.0)


def test_stale_domestic_data_abstains(synth):
    from notadegen.cl.global_elo import DomesticDataStale
    dom, cl, path = synth
    last = dom["result_available_utc"].max()
    ok = last + pd.Timedelta(days=10)
    GlobalEloModel(_cfg(path, max_domestic_age_days=30)).fit(
        cl[cl["result_available_utc"] < ok], ok)
    late = last + pd.Timedelta(days=45)
    with pytest.raises(DomesticDataStale, match="newer domestic source"):
        GlobalEloModel(_cfg(path, max_domestic_age_days=30)).fit(
            cl[cl["result_available_utc"] < late], late)
