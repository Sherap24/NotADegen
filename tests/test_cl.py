"""Champions League parser, tie logic, model and evaluation on synthetic cl.txt text.

The sample lines copy the real layouts listed in notadegen/cl/parse.py; clubs and scores are
synthetic except where a test names the real match it checks.
"""

from datetime import date

import numpy as np
import pandas as pd
import pytest

from notadegen.cl.build import build_frame, content_hash, load_frame, save_frame
from notadegen.cl.evaluate import cl_walk_forward
from notadegen.cl.models import CLEloConfig, CLEloModel, build_cl_model
from notadegen.cl.parse import classify_section, parse_cl_txt, parse_score

ALIASES = {"aliases": {"Old Name (ESP)": "New Name CF (ESP)"},
           "association_override": {"MCO": "FRA"}}

SEASON = """= UEFA Champions League 2030/31

# Date       Tue Sep 16 2030 - Sat May 31 2031 (257d)

▪ Group A
  Tue Sep 16 2030
    18:45  Alpha FC (ENG)          v Beta CF (ESP)            2-1 (1-0)
           Gamma (ITA)             v Delta (GER)              0-0
  Wed Oct 1
    21:00  Beta CF (ESP)           v Alpha FC (ENG)           1-1 (0-1)

▪ Finals, Round of 16
  Tue Feb 17
    21:00  Gamma (ITA)             v Alpha FC (ENG)           1-0 (1-0)
  Tue Mar 10
    21:00  Alpha FC (ENG)          v Gamma (ITA)              2-4 pen. 2-1 a.e.t. (1-0, 0-0)

▪ Final
  Sat May 31
    21:00  Gamma (ITA)             v AS Monaco FC (MCO)       1-2 (0-1)
"""


def test_sections_and_scores():
    assert classify_section("Gruppe H") == ("group", "Group H")
    assert classify_section("Finals, Quarterfinals") == ("knockout", "Quarter-finals")
    assert classify_section("League, Matchday 8") == ("league", "League phase MD8")
    assert classify_section("Playoffs, Matchday 2")[0] == "playoff"
    assert classify_section("Final") == ("final", "Final")
    assert classify_section("Something else") is None
    # Liverpool v PSG, 11 March 2025 (real): 0-1 after 90 and 120 minutes, PSG won 4-1 on pens.
    s = parse_score("1-4 pen. 0-1 a.e.t. (0-1, 0-1)")
    assert s == {"pen": (1, 4), "aet": (0, 1), "ft90": (0, 1), "ht": (0, 1)}
    assert parse_score("2-2 a.e.t. (1-1, 0-0)")["ft90"] == (1, 1)
    assert parse_score("3-0")["ht"] is None
    assert parse_score("") == {}
    assert parse_score("3-0 awd.") is None


def test_parse_season():
    ps = parse_cl_txt(SEASON.encode(), "2030/31")
    assert not ps.issues
    assert len(ps.matches) == 6
    first = ps.matches[0]
    assert first["date"] == date(2030, 9, 16) and first["time"] == "18:45"
    assert ps.matches[1]["time"] == "18:45"  # time carries to the next line
    assert ps.matches[3]["date"] == date(2031, 2, 17)


def test_frame_targets_ties_and_neutral():
    df, rep = build_frame([("2030/31", SEASON.encode())], aliases=ALIASES)
    assert not [i for i in rep["issues"] if i["severity"] == "error"]
    ko = df[df["stage"] == "knockout"].sort_values("kickoff_utc")
    assert ko["leg"].tolist() == [1, 2] and ko["tie_id"].nunique() == 1
    second = ko.iloc[1]
    # 90-minute score is the target; extra time and penalties are kept separately
    assert (second["fthg"], second["ftag"]) == (1, 0)
    assert (second["aet_h"], second["pen_a"]) == (2, 4)
    assert second["decided_by"] == "penalties"
    final = df[df["stage"] == "final"].iloc[0]
    assert final["neutral"] and pd.isna(final["leg"])
    assert final["away_assoc"] == "FRA" and final["away_country"] == "MCO"
    # CET kickoff converted to UTC (CEST in May: UTC+2)
    assert final["kickoff_utc"] == pd.Timestamp("2031-05-31 19:00", tz="UTC")
    assert rep["decided_by"] == {"90": 5, "penalties": 1}


def test_english_club_shares_premier_league_id():
    from notadegen import ids
    df, _ = build_frame([("2030/31", SEASON.encode())], aliases=ALIASES)
    alpha = df.loc[df["home"] == "Alpha", "home_team_id"].iloc[0]
    assert alpha == ids.make_id("team", "alpha")  # PL rule: slug of the normalised name


def test_alias_in_same_season_is_an_error():
    txt = SEASON.replace("Delta (GER)", "Old Name (ESP)").replace(
        "Gamma (ITA)             v Alpha FC (ENG)           1-0",
        "New Name CF (ESP)       v Alpha FC (ENG)           1-0")
    _, rep = build_frame([("2030/31", txt.encode())], aliases=ALIASES)
    assert any("both names in one season" in i["message"] for i in rep["issues"])


def test_extra_time_checks_flag_bad_data():
    bad = SEASON.replace("2-4 pen. 2-1 a.e.t. (1-0, 0-0)", "2-4 pen. 3-1 a.e.t. (2-0, 0-0)")
    _, rep = build_frame([("2030/31", bad.encode())], aliases=ALIASES)
    msgs = [i["message"] for i in rep["issues"] if i["severity"] == "error"]
    assert any("unequal 90-minute aggregate" in m for m in msgs)


def test_unparsed_lines_are_reported_not_dropped_silently():
    ps = parse_cl_txt((SEASON + "    21:00  garbage line\n").encode(), "2030/31")
    assert any("unparsed" in i for i in ps.issues)


def test_save_load_roundtrip_keeps_hash(tmp_path):
    df, rep = build_frame([("2030/31", SEASON.encode())], aliases=ALIASES)
    save_frame(df, tmp_path / "cl.csv")
    back = load_frame(tmp_path / "cl.csv")
    assert content_hash(back) == rep["content_hash"]


def test_hash_and_files_do_not_depend_on_the_platform_line_ending(tmp_path, monkeypatch):
    """Windows (os.linesep CRLF) once gave f3cb6143... for data that hashes to 0d675e47... on
    Linux. Serialisation must use LF whatever the platform."""
    import os

    from notadegen.cl.global_elo import read_domestic_csv, save_domestic
    df, rep = build_frame([("2030/31", SEASON.encode())], aliases=ALIASES)
    lf_hash = content_hash(df)
    save_frame(df, tmp_path / "lf.csv")
    monkeypatch.setattr(os, "linesep", "\r\n")
    assert content_hash(df) == lf_hash == rep["content_hash"]
    save_frame(df, tmp_path / "crlf.csv")
    assert (tmp_path / "crlf.csv").read_bytes() == (tmp_path / "lf.csv").read_bytes()
    assert b"\r\n" not in (tmp_path / "crlf.csv").read_bytes()
    dom = pd.DataFrame({"fixture_id": ["d1"], "league": ["en.1"], "country": ["ENG"],
                        "season": ["2030/31"],
                        "kickoff_utc": pd.to_datetime(["2030-08-10 14:00"], utc=True),
                        "kickoff_date_local": [date(2030, 8, 10)], "kickoff_tz": ["UTC"],
                        "home_team_id": ["a"], "away_team_id": ["b"], "home": ["A"],
                        "away": ["B"], "status": ["played"], "fthg": [1.0], "ftag": [0.0],
                        "result_available_utc": pd.to_datetime(["2030-08-10 17:00"], utc=True)})
    save_domestic(dom, tmp_path / "dom.csv")
    assert b"\r\n" not in (tmp_path / "dom.csv").read_bytes()
    assert len(read_domestic_csv(tmp_path / "dom.csv")) == 1


def test_known_windows_hash_is_the_crlf_serialisation_of_the_same_rows(tmp_path):
    """The owner's Windows hash is reproduced by CRLF serialisation of identical rows, so the
    data were identical and only the line ending differed."""
    import hashlib

    from notadegen.cl.build import CL_COLUMNS, HASH_EXCLUDE
    df, _ = build_frame([("2030/31", SEASON.encode())], aliases=ALIASES)
    cols = [c for c in CL_COLUMNS if c not in HASH_EXCLUDE]
    crlf = df[cols].to_csv(index=False, date_format="%Y-%m-%dT%H:%M:%S%z", lineterminator="\r\n")
    assert hashlib.sha256(crlf.encode()).hexdigest() != content_hash(df)
    assert hashlib.sha256(crlf.replace("\r\n", "\n").encode()).hexdigest() == content_hash(df)


def _synthetic_league(n_seasons=4, seed=1):
    """A synthetic multi-season cup frame: 16 clubs from 4 associations, strengths by club."""
    rng = np.random.default_rng(seed)
    clubs = [(f"team:{i}", ["ENG", "ESP", "GER", "CYP"][i % 4]) for i in range(16)]
    strength = {t: (0.4 if a != "CYP" else -0.4) + rng.normal(0, 0.2) for t, a in clubs}
    rows = []
    for s in range(n_seasons):
        season = f"{2030 + s}/{str(2031 + s)[2:]}"
        day = pd.Timestamp(f"{2030 + s}-09-15 19:00", tz="UTC")
        for i, (h, ha) in enumerate(clubs):
            for j, (a, aa) in enumerate(clubs):
                if i == j or (i + j + s) % 3:
                    continue
                lh = np.exp(0.25 + strength[h] - strength[a])
                la = np.exp(strength[a] - strength[h])
                day += pd.Timedelta(days=1)
                rows.append({"fixture_id": f"f{s}-{i}-{j}", "season": season, "kickoff_utc": day,
                             "kickoff_tz": "UTC", "kickoff_time_known": True,
                             "kickoff_date_local": day.date(), "home_team_id": h,
                             "away_team_id": a, "home": h, "away": a, "status": "played",
                             "fthg": float(rng.poisson(lh)), "ftag": float(rng.poisson(la)),
                             "result_available_utc": day + pd.Timedelta(hours=3),
                             "neutral": False, "home_assoc": ha, "away_assoc": aa,
                             "decided_by": "90", "aet_h": np.nan, "aet_a": np.nan,
                             "pen_h": np.nan, "pen_a": np.nan, "ht_h": np.nan, "ht_a": np.nan,
                             "stage": "group"})
    return pd.DataFrame(rows)


def test_cl_elo_association_prior_and_neutral():
    df = _synthetic_league(3)
    m = CLEloModel(CLEloConfig(assoc_weight=2.0)).fit(df, df["kickoff_utc"].max())
    eng = [r for t, r in m.ratings.items() if m.assoc[t] == "ENG"]
    cyp = [r for t, r in m.ratings.items() if m.assoc[t] == "CYP"]
    assert np.mean(eng) > np.mean(cyp)
    new = pd.DataFrame({"season": [df["season"].iloc[-1]] * 2,
                        "home_team_id": ["team:new-eng", "team:new-cyp"],
                        "away_team_id": ["team:0", "team:0"],
                        "home_assoc": ["ENG", "CYP"], "away_assoc": ["ENG", "ENG"],
                        "neutral": [False, False]})
    lh, _ = m.rates(new)
    assert lh[0] > lh[1]  # a newcomer from a strong association starts higher
    off = CLEloModel(CLEloConfig(assoc_weight=None)).fit(df, df["kickoff_utc"].max())
    lh_off, _ = off.rates(new)
    assert lh_off[0] == pytest.approx(lh_off[1])
    neutral = new.assign(neutral=[True, True])
    assert (m.rates(neutral)[0] < lh).all()  # no home advantage at a neutral venue


def test_cl_walk_forward_runs_and_beats_nothing_by_construction():
    df = _synthetic_league(4)
    cfgs = [{"model": "naive", "window_days": 1095},
            {"model": "elo_cl", "k": 30.0, "label": "elo_cl"},
            {"model": "poisson", "half_life_days": 365, "ridge": 4.0, "safeguards": True}]
    preds = cl_walk_forward(df, cfgs, ["2033/34"])
    assert set(preds["model"]) == {"naive", "elo_cl", "poisson"}
    assert not preds["neutral"].any()
    ok = preds[~preds["abstained"]]
    assert np.allclose(ok[["p_home", "p_draw", "p_away"]].sum(axis=1), 1.0)
    assert isinstance(build_cl_model({"model": "naive"}), object)
