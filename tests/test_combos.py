from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from notadegen.combos import (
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
from notadegen.combos_cli import blank_slate, markdown

NOW = datetime(2026, 1, 3, 12, tzinfo=UTC)


def q(mid, half=0.01):
    return {"bid": round(mid - half, 4), "ask": round(mid + half, 4)}


def match(name="A v B", **changes):
    return {"id": name, "home": name[0], "away": name[-1],
            "kickoff_utc": (NOW + timedelta(hours=3)).isoformat(),
            "priced_at_utc": NOW.isoformat(), "goals": [1.6, 1.1], "p_1x2": [0.49, 0.26, 0.25],
            "prices": {"home": q(0.52), "draw": q(0.25), "away": q(0.23), "over_2.5": q(0.55),
                       "btts_yes": q(0.56)}, **changes}


def legs(*names, m="A v B"):
    return [{"match": m, "leg": x} for x in names]


def slate(*combos, matches=None):
    return {"matches": matches or [match()],
            "combos": [{"legs": c, "ask": a, "quoted_at_utc": NOW.isoformat()} for c, a in combos]}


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
        market_targets({"home": q(0.7), "draw": q(0.3), "away": q(0.3)})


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
    assert two["cautious"] < two["anchored"]


def test_verdicts():
    ms = prepare(slate(), NOW)
    pair = legs("over_2.5", "btts_yes")
    r = price_combo(pair, ms)
    assert price_combo(pair, ms, r["highest_price"])["verdict"] == "worth a look"
    assert price_combo(pair, ms, r["anchored"] - 0.02)["verdict"] == "too close to call"
    assert price_combo(pair, ms, 0.9)["verdict"] == "overpriced"
    keen = prepare(slate(matches=[match(goals=[2.6, 1.9], p_1x2=None)]), NOW)
    r = price_combo(pair, keen)
    mid = price_combo(pair, keen, (r["model"] + r["anchored"]) / 2)
    assert mid["verdict"] == "only our model likes it"


def test_impossible_and_duplicate_legs_are_refused():
    ms = prepare(slate(), NOW)
    for bad in (legs("home", "draw"), legs("home", "home"), legs("home"),
                legs("home", "under_2.5")):
        with pytest.raises(ComboError):
            price_combo(bad, ms)


@pytest.mark.parametrize("change,reason", [
    ({"priced_at_utc": (NOW - timedelta(minutes=31)).isoformat()}, "minutes old"),
    ({"priced_at_utc": (NOW + timedelta(minutes=5)).isoformat()}, "minutes old"),
    ({"priced_at_utc": None}, "missing time"),
    ({"priced_at_utc": "2026-01-03T12:00:00"}, "without a zone"),
    ({"kickoff_utc": NOW.isoformat()}, "kicked off"),
    ({"prices": {}}, "no leg prices"), ({"goals": None}, "")])
def test_unusable_matches_are_skipped_with_a_reason(change, reason):
    report = build_report(slate((legs("home", "over_2.5"), 0.3), matches=[match(**change)]), NOW)
    assert reason in report["skipped_matches"]["A v B"]
    assert not report["combos"] and not report["look_up"] and report["abstained"]


def test_report_ranks_checks_and_catches_tampering():
    s = slate((legs("home", "btts_yes"), 0.6), (legs("over_2.5", "btts_yes"), 0.2),
              (legs("home", "over_2.5"), None))
    report = build_report(s, NOW)
    assert [r["verdict"] for r in report["combos"]] == ["worth a look", "overpriced",
                                                        "needs a quote"]
    assert check_report(s, report) == []
    assert "worth a look" in markdown(report)
    report["combos"][0]["anchored"] += 0.02
    report["combos"][1]["verdict"] = "worth a look"
    problems = check_report(s, report)
    assert any("simulated" in p for p in problems) and any("verdict" in p for p in problems)


def test_old_quote_is_refused():
    s = slate((legs("home", "over_2.5"), 0.3))
    s["combos"][0]["quoted_at_utc"] = (NOW - timedelta(hours=1)).isoformat()
    assert "too old" in build_report(s, NOW)["abstained"][0]["reason"]


def test_blank_slate_keeps_coming_matches_only():
    def row(hours):
        return {"home": "A", "away": "B", "goals": [1.5, 1.2],
                "kickoff_utc": (NOW + timedelta(hours=hours)).isoformat()}
    up = {"matches": [{**row(5), "p": [0.5, 0.3, 0.2]}]}
    s = blank_slate({"made_at_utc": "x", "matches": [row(-1), row(5), row(99)]}, up, 3, NOW)
    assert len(s["matches"]) == 1 and s["matches"][0]["p_1x2"] == [0.5, 0.3, 0.2]
    assert build_report(s, NOW)["skipped_matches"] == {"A v B": "no leg prices"}


def test_cautious_chance_uses_the_bids_and_equal_pairs_appear_once():
    """Found by the review agent: a draw other than 0-0 was listed three times, a cent too high."""
    prices = {"home": q(0.5), "draw": q(0.25), "away": q(0.25), "over_0.5": q(0.92),
              "over_1.5": q(0.74), "btts_yes": q(0.53)}
    s = slate(matches=[match(prices=prices)])
    r = price_combo(legs("draw", "over_0.5"), prepare(s, NOW))
    assert r["cautious"] == pytest.approx(0.24 - 0.09, abs=1e-3)
    draws = [x for x in build_report(s, NOW)["look_up"] if x["legs"][0]["leg"] == "draw"]
    assert len(draws) == 1
