import pytest

from notadegen.ingest.kalshi import NINETY, fill, leg_name, leg_prices, team


def market(**kw):
    return {"status": "active", "rules_primary": f"after {NINETY} or penalties)",
            "yes_bid_dollars": "0.4400", "yes_ask_dollars": "0.4500", "yes_sub_title": "", **kw}


def fake(path, params):
    title = "Tottenham vs Bournemouth"
    pages = {
        "KXEPLGAME": (title, [market(yes_sub_title="Tottenham"), market(yes_sub_title="Tie"),
                              market(yes_sub_title="Bournemouth", rules_primary="extra time")]),
        "KXEPLTOTAL": (f"{title}: Total Goals", [
            market(floor_strike=2.5, strike_type="greater"),
            market(floor_strike=3.5, strike_type="greater", yes_bid_dollars="0.10"),
            market(floor_strike=4.5, strike_type="greater", yes_bid_dollars="0.0000")]),
        "KXEPLBTTS": (f"{title}: BTTS", [market(status="closed")])}
    name, markets = pages[params["series_ticker"]]
    return {"events": [{"title": name, "markets": markets}], "cursor": ""}


def test_only_usable_ninety_minute_prices_are_kept():
    prices = leg_prices(fake, pause=0)
    slate = {"matches": [{"id": "x", "home": "Tottenham Hotspur FC", "away": "AFC Bournemouth"},
                         {"id": "y", "home": "Arsenal FC", "away": "Chelsea FC"}]}
    assert fill(slate, prices, "now") == ["y"]
    assert set(slate["matches"][0]["prices"]) == {"home", "draw", "over_2.5"}
    assert slate["matches"][0]["prices"]["home"] == {"bid": 0.44, "ask": 0.45}
    assert slate["matches"][1] == {"id": "y", "home": "Arsenal FC", "away": "Chelsea FC",
                                   "prices": {}, "priced_at_utc": None}


@pytest.mark.parametrize("short,full", [("Brighton", "Brighton & Hove Albion FC"),
                                        ("Leeds United", "Leeds United FC"),
                                        ("Nottingham Forest", "Nottingham Forest FC")])
def test_names_meet(short, full):
    assert team(short) == team(full)


def test_unknown_contracts_are_ignored():
    assert leg_name("KXEPLGAME", {"yes_sub_title": "Everton"}, "Leeds", "Hull") is None
    assert leg_name("KXEPLTOTAL", {"floor_strike": 2, "strike_type": "greater"}, "", "") is None
