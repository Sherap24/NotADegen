"""Read-only prices of single Premier League contracts from Kalshi's public market data.

No account, key or order. Kalshi limits this data to a member's own trading and forbids sharing it,
so callers keep it under ``data/`` (docs/combos.md).
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable

from notadegen.ids import slugify
from notadegen.ingest.openfootball import normalize_team_name

API = "https://external-api.kalshi.com/trade-api/v2/"
SERIES = ("KXEPLGAME", "KXEPLTOTAL", "KXEPLBTTS")
NINETY = "90 minutes plus stoppage time (does not include extra time"
MAX_GAP = 0.10  # a wider gap between bid and ask is not a usable price
PAUSE = 1.0
NAMES = {"Tottenham": "Tottenham Hotspur", "Newcastle": "Newcastle United",
         "Manchester Utd": "Manchester United", "Nottingham": "Nottingham Forest",
         "Brighton": "Brighton & Hove Albion", "Leeds": "Leeds United", "Hull": "Hull City",
         "Ipswich": "Ipswich Town", "Coventry": "Coventry City"}


def get(path: str, params: dict, attempts: int = 4) -> dict:
    url = API + path + "?" + urllib.parse.urlencode(params)
    for i in range(attempts):
        try:
            with urllib.request.urlopen(url, timeout=30) as resp:  # noqa: S310 - fixed host
                return json.load(resp)
        except urllib.error.HTTPError as exc:
            if exc.code != 429 or i == attempts - 1:
                raise
            time.sleep(PAUSE * 4 * 2**i)
    raise AssertionError("unreachable")


def events(series: str, fetch: Callable[[str, dict], dict] = get, pause: float = PAUSE
           ) -> list[dict]:
    out, cursor = [], ""
    while True:
        page = fetch("events", {"series_ticker": series, "status": "open", "limit": 100,
                                "with_nested_markets": "true", "cursor": cursor})
        out += page["events"]
        cursor = page.get("cursor")
        time.sleep(pause)
        if not cursor or not page["events"]:
            return out


def team(name: str) -> str:
    return slugify(normalize_team_name(NAMES.get(name.strip(), name.strip()))[0])


def leg_name(series: str, market: dict, home: str, away: str) -> str | None:
    if series == "KXEPLBTTS":
        return "btts_yes"
    if series == "KXEPLTOTAL":
        line = market.get("floor_strike")
        ok = market.get("strike_type") == "greater" and line is not None and line % 1 == 0.5
        return f"over_{line}" if ok else None
    label = market["yes_sub_title"]
    if label in ("Tie", "Draw"):
        return "draw"
    return {team(home): "home", team(away): "away"}.get(team(label))


def leg_prices(fetch: Callable[[str, dict], dict] = get, pause: float = PAUSE
               ) -> dict[tuple[str, str], dict[str, dict]]:
    """``{(home, away): {leg: {"bid", "ask"}}}``. Contracts that do not settle on 90 minutes, have
    no two-sided price or a wide gap are left out."""
    out: dict[tuple[str, str], dict[str, dict]] = {}
    for series in SERIES:
        for event in events(series, fetch, pause):
            home, sep, away = event["title"].split(":")[0].partition(" vs ")
            if not sep:
                continue
            for m in event.get("markets", []):
                leg = leg_name(series, m, home, away)
                bid = float(m.get("yes_bid_dollars") or 0)
                ask = float(m.get("yes_ask_dollars") or 0)
                if (leg and m.get("status") == "active" and NINETY in m.get("rules_primary", "")
                        and 0 < bid < ask < 1 and ask - bid <= MAX_GAP + 1e-9):
                    out.setdefault((team(home), team(away)), {})[leg] = {"bid": bid, "ask": ask}
    return out


def fill(slate: dict, prices: dict, at: str) -> list[str]:
    """Put prices into the slate's matches. Returns the matches with none."""
    missing = []
    for m in slate["matches"]:
        found = prices.get((team(m["home"]), team(m["away"])))
        m["prices"], m["priced_at_utc"] = found or {}, at if found else None
        if not found:
            missing.append(m["id"])
    return missing
