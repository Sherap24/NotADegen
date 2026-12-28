"""Bookmakers' chances for the combo workflow, from The Odds API (docs/combos.md).

Kalshi is never requested, and any bookmaker not asked for is dropped: Kalshi's data terms bar AI
use and agents work with these numbers. Only chances are kept, never the bookmakers' own prices.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from notadegen.ids import slugify
from notadegen.ingest.football_data_org import ApiError
from notadegen.ingest.openfootball import normalize_team_name
from notadegen.prices import SHARP_BOOKS, OddsApi, parse_time

# Up to ten bookmakers cost the same as one region: 1 credit per market, so 2 a request.
TOTALS_BOOKS = (*SHARP_BOOKS, "williamhill", "marathonbet", "betsson", "betvictor", "coolbet",
                "onexbet")
MARKETS = ("h2h", "totals")
MIN_BOOKS = 2
STALE = timedelta(minutes=10)


def team(name: str) -> str:
    return slugify(normalize_team_name(name.replace(" and ", " & ").strip())[0])


def fair(odds: list[float]) -> list[float]:
    """Decimal odds as chances that add up to 1, with the margin taken out in proportion."""
    raw = [1 / o for o in odds]
    return [x / sum(raw) for x in raw]


def book_chances(event: dict, now: datetime) -> dict[str, list[tuple[float, datetime]]]:
    """Each leg's chance at every usable bookmaker, with the time the price was last seen."""
    out: dict[str, list[tuple[float, datetime]]] = {}
    for book in event.get("bookmakers", []):
        key = book["key"]
        if key not in TOTALS_BOOKS:
            continue
        for market in book.get("markets", []):
            seen = market.get("last_update") or book.get("last_update")
            if not seen or now - parse_time(seen) > STALE:
                continue
            rows = market.get("outcomes", [])
            if market["key"] == "h2h" and key in SHARP_BOOKS:
                names = {event["home_team"]: "home", "Draw": "draw", event["away_team"]: "away"}
                found = {names.get(o["name"]): float(o["price"]) for o in rows}
                legs = ["home", "draw", "away"]
            elif market["key"] == "totals":
                points = {o.get("point") for o in rows}
                line = points.pop() if len(points) == 1 else None
                if line is None or line % 1 != 0.5:  # whole and quarter lines can refund the stake
                    continue
                found = {f"{o['name'].lower()}_{float(line)}": float(o["price"]) for o in rows}
                legs = [f"over_{float(line)}", f"under_{float(line)}"]
            else:
                continue
            if set(found) != set(legs) or min(found.values()) <= 1:
                continue
            for leg, p in zip(legs, fair([found[x] for x in legs]), strict=True):
                if not leg.startswith("under"):
                    out.setdefault(leg, []).append((p, parse_time(seen)))
    return out


def fetch(api: OddsApi, league: str, now: datetime) -> dict[tuple[str, str], dict]:
    """``{(home, away): {"prices": {leg: {low, mid, high, books}}, "priced_at_utc"}}``. Costs two
    credits. Legs with fewer than two bookmakers are left out."""
    out = {}
    try:
        for event in api.odds(league, TOTALS_BOOKS, MARKETS):
            prices, times = {}, []
            for leg, rows in book_chances(event, now).items():
                if len(rows) >= MIN_BOOKS:
                    p = [x for x, _ in rows]
                    prices[leg] = {"low": min(p), "mid": sum(p) / len(p), "high": max(p),
                                   "books": len(p)}
                    times += [t for _, t in rows]
            if prices:
                out[team(event["home_team"]), team(event["away_team"])] = {
                    "prices": prices, "priced_at_utc": min(times).isoformat()}
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise ApiError(f"The Odds API sent a match in an unexpected form: {exc!r}") from None
    return out


def fill(slate: dict, found: dict[tuple[str, str], dict]) -> list[str]:
    """Put the chances into the slate's matches. Returns the matches with none."""
    missing = []
    for m in slate["matches"]:
        hit = found.get((team(m["home"]), team(m["away"])))
        m["prices"] = hit["prices"] if hit else {}
        m["priced_at_utc"] = hit["priced_at_utc"] if hit else None
        if not hit:
            missing.append(m["id"])
    return missing
