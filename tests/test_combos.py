import json
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from notadegen import bookmaker_lines
from notadegen.combos import (
    SAFETY,
    ComboError,
    base_grid,
    build_report,
    check_report,
    fee,
    highest_price,
    joint,
    leg_mask,
    market_targets,
    prepare,
    price_combo,
    tilt,
)
from notadegen.combos_cli import blank_slate, markdown, shortlist
from notadegen.ingest.football_data_org import ApiError, Response
from notadegen.prices import OddsApi

NOW = datetime(2026, 1, 3, 12, tzinfo=UTC)


def q(mid, half=0.01):
    return {"low": round(mid - half, 4), "mid": mid, "high": round(mid + half, 4), "books": 3}


def match(name="A v B", **changes):
    return {"id": name, "home": name[0], "away": name[-1],
            "kickoff_utc": (NOW + timedelta(hours=3)).isoformat(),
            "priced_at_utc": NOW.isoformat(), "goals": [1.6, 1.1], "p_1x2": [0.49, 0.26, 0.25],
            "prices": {"home": q(0.52), "draw": q(0.25), "away": q(0.23), "over_2.5": q(0.55)},
            **changes}


def legs(*names, m="A v B"):
    return [{"match": m, "leg": x} for x in names]


def slate(*combos, matches=None):
    return {"matches": matches or [match()], "combos": [{"legs": c} for c in combos]}


@pytest.mark.parametrize("leg,score,pays", [
    ("over_2.5", (2, 1), True), ("under_2.5", (2, 1), False), ("btts_no", (3, 0), True),
    ("home_over_1.5", (2, 0), True), ("away_under_0.5", (2, 0), True),
    ("home_by_over_1.5", (2, 1), False), ("away_by_over_1.5", (0, 2), True)])
def test_leg_masks(leg, score, pays):
    assert leg_mask(leg)[score] == pays


@pytest.mark.parametrize("leg", ["corners_over_9.5", "over_2", "home_by_over_1", "scorer"])
def test_unsupported_legs_are_refused(leg):
    with pytest.raises(ComboError):
        leg_mask(leg)


def test_tilt_matches_the_prices_and_keeps_a_distribution():
    targets = market_targets(match()["prices"])
    g = tilt(base_grid([1.6, 1.1], [0.49, 0.26, 0.25]), targets)
    assert g.sum() == pytest.approx(1) and (g >= 0).all()
    for leg, p in targets.items():
        assert joint(g, [leg]) == pytest.approx(p, abs=1e-4)


def test_tilt_leaves_a_grid_that_already_agrees():
    g = base_grid([1.6, 1.1])
    assert np.allclose(tilt(g, {"home": joint(g, ["home"])}), g, atol=1e-6)


def test_contradictory_prices_abstain():
    with pytest.raises(ComboError, match="contradict"):
        tilt(base_grid([1.6, 1.1]), {"over_2.5": 0.3, "over_3.5": 0.6})
    with pytest.raises(ComboError, match="add up"):
        market_targets({"home": q(0.7), "draw": q(0.3), "away": q(0.3), "over_2.5": q(0.5)})


def test_fee_rounds_up_and_highest_price_leaves_room_for_it():
    assert fee(0.5) == pytest.approx(0.0175)
    assert fee(0.01) == pytest.approx(0.0007)
    for value in (0.05, 0.31, 0.72):
        p = highest_price(value)
        assert p + fee(p) <= value < p + 0.01 + fee(p + 0.01)
    assert highest_price(0.005) == 0


def test_same_match_legs_are_not_multiplied_and_different_matches_are():
    ms = prepare(slate(matches=[match(), match("C v D")]), NOW)
    one = price_combo(legs("over_2.5", "btts_yes"), ms)
    assert one["lift"] > 1.3 and one["same_match"]
    two = price_combo(legs("home") + legs("over_2.5", m="C v D"), ms)
    assert two["lift"] == pytest.approx(1) and not two["same_match"]
    assert two["cautious"] < two["chance"] - SAFETY


def test_cautious_chance_covers_every_bookmaker_and_a_margin():
    tight = match(prices={k: q(v["mid"], 0) for k, v in match()["prices"].items()})
    pair = legs("over_2.5", "btts_yes")
    sure = price_combo(pair, prepare(slate(matches=[tight]), NOW))
    r = price_combo(pair, prepare(slate(), NOW))
    assert sure["cautious"] == pytest.approx(sure["chance"] - SAFETY, abs=1e-4)
    assert r["cautious"] < sure["cautious"] - 0.005
    assert r["highest_price"] + fee(r["highest_price"]) <= r["cautious"]


def test_impossible_and_duplicate_legs_are_refused():
    ms = prepare(slate(), NOW)
    for bad in (legs("home", "draw"), legs("home", "home"), legs("home"),
                legs("home", "corners")):
        with pytest.raises(ComboError):
            price_combo(bad, ms)


@pytest.mark.parametrize("change,reason", [
    ({"priced_at_utc": (NOW - timedelta(minutes=31)).isoformat()}, "minutes old"),
    ({"priced_at_utc": (NOW + timedelta(minutes=5)).isoformat()}, "minutes old"),
    ({"priced_at_utc": None}, "missing time"),
    ({"priced_at_utc": "2026-01-03T12:00:00"}, "without a zone"),
    ({"kickoff_utc": NOW.isoformat()}, "kicked off"),
    ({"prices": {}}, "no bookmaker chances"),
    ({"prices": {"over_2.5": q(0.5)}}, "win, draw and loss"),
    ({"prices": {k: q(v) for k, v in (("home", 0.5), ("draw", 0.25), ("away", 0.25))}},
     "total goals"), ({"goals": None}, "")])
def test_unusable_matches_are_skipped_with_a_reason(change, reason):
    report = build_report(slate(legs("home", "over_2.5"), matches=[match(**change)]), NOW)
    assert reason in report["skipped_matches"]["A v B"]
    assert not report["combos"] and not report["pairs"] and report["abstained"]


def test_report_checks_and_catches_tampering():
    s = slate(legs("home", "btts_yes"), legs("home", "draw"))
    report = build_report(s, NOW)
    assert len(report["combos"]) == 1 and "cannot all happen" in report["abstained"][0]["reason"]
    assert check_report(s, report) == []
    assert "Pay at most" in markdown(report)
    report["combos"][0]["chance"] += 0.02
    report["pairs"][0]["highest_price"] += 0.05
    problems = check_report(s, report)
    assert any("simulated" in p for p in problems) and any("fee" in p for p in problems)


def test_equal_pairs_appear_once_and_the_shortlist_is_short():
    pairs = build_report(slate(), NOW)["pairs"]
    masks = [(leg_mask(r["legs"][0]["leg"]) & leg_mask(r["legs"][1]["leg"])).tobytes()
             for r in pairs]
    assert len(set(masks)) == len(masks)
    short = shortlist(pairs)
    assert len(short) == 2 and all(r["chance"] >= 0.1 for r in short)


def test_blank_slate_keeps_coming_matches_only():
    def row(hours):
        return {"home": "A", "away": "B", "goals": [1.5, 1.2],
                "kickoff_utc": (NOW + timedelta(hours=hours)).isoformat()}
    up = {"matches": [{**row(5), "p": [0.5, 0.3, 0.2]}]}
    s = blank_slate({"made_at_utc": "x", "matches": [row(-1), row(5), row(99)]}, up, 3, NOW)
    assert len(s["matches"]) == 1 and s["matches"][0]["p_1x2"] == [0.5, 0.3, 0.2]
    assert build_report(s, NOW)["skipped_matches"] == {"A v B": "no bookmaker chances"}


# --- bookmakers ----------------------------------------------------------------------------------
def book(key, h2h=(2.0, 3.6, 4.0), line=2.5, age=1, over=1.9):
    seen = (NOW - timedelta(minutes=age)).isoformat().replace("+00:00", "Z")
    names = ("Brighton and Hove Albion", "Draw", "Leeds United")
    return {"key": key, "markets": [
        {"key": "h2h", "last_update": seen,
         "outcomes": [{"name": n, "price": p} for n, p in zip(names, h2h, strict=True)]},
        {"key": "totals", "last_update": seen,
         "outcomes": [{"name": "Over", "price": over, "point": line},
                      {"name": "Under", "price": 1.9, "point": line}]}]}


def api(*books, asked=None):
    def transport(url, headers, timeout):
        if asked is not None:
            asked.append(url)
        body = [{"home_team": "Brighton and Hove Albion", "away_team": "Leeds United",
                 "bookmakers": list(books)}]
        return Response(200, {"x-requests-remaining": "9"}, json.dumps(body).encode())
    return OddsApi("made-up", transport)


def found(*books, **kw):
    return bookmaker_lines.fetch(api(*books, **kw), "soccer_epl", NOW)


def test_bookmakers_become_margin_free_ranges_and_fill_the_slate():
    asked = []
    rows = found(book("pinnacle"), book("smarkets", h2h=(2.2, 3.5, 3.6)), asked=asked)
    s = {"matches": [{"id": "x", "home": "Brighton & Hove Albion FC", "away": "Leeds United FC"},
                     {"id": "y", "home": "Arsenal FC", "away": "Chelsea FC"}]}
    assert bookmaker_lines.fill(s, rows) == ["y"]
    p = s["matches"][0]["prices"]
    assert set(p) == {"home", "draw", "away", "over_2.5"}
    assert p["home"]["low"] < p["home"]["mid"] < p["home"]["high"]
    assert sum(p[x]["mid"] for x in ("home", "draw", "away")) == pytest.approx(1)
    assert p["over_2.5"]["mid"] == pytest.approx(0.5)
    assert "kalshi" not in asked[0]


def test_kalshi_stale_single_and_refundable_prices_are_dropped():
    assert found(book("pinnacle"), book("kalshi")) == {}
    assert found(book("pinnacle"), book("smarkets", age=11)) == {}
    two = found(book("pinnacle", line=2.75), book("smarkets", line=2.75))
    assert "over_2.75" not in next(iter(two.values()))["prices"]
    soft = found(book("williamhill"), book("betsson"))
    assert set(next(iter(soft.values()))["prices"]) == {"over_2.5"}


def test_unexpected_answer_is_reported():
    with pytest.raises(ApiError, match="unexpected form"):
        found({"key": "pinnacle", "markets": [{"last_update": NOW.isoformat()}]})
