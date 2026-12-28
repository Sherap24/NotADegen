"""Private price recorder: Kalshi and bookmaker soccer prices, saved together before kickoff.

Everything comes from one service, The Odds API (https://the-odds-api.com/liveapi/guides/v4/), which
lists Kalshi beside the bookmakers and allows its data to be stored. Prices stay under
``data/prices/`` (git-ignored): never commit, publish or share them. Nothing here places an order.

One paid request returns every upcoming match of a league, so a request is made only when a match
enters one of the ``WINDOWS`` and none has been made in it yet. Listing the matches is free.
The scoring of the recorded prices is in ``notadegen.paper_prices``; docs/prices.md explains both.
"""

from __future__ import annotations

import json
import os
import time
import urllib.parse
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from notadegen.ingest.football_data_org import (
    ApiError,
    CredentialsMissing,
    Transport,
    load_api_key,
    redact,
    urllib_transport,
)
from notadegen.locks import FileLock
from notadegen.timeutil import utc_now

API_BASE = "https://api.the-odds-api.com/v4/sports"
ENV_KEY = "THE_ODDS_API_KEY"
DEFAULT_LEAGUES = ("soccer_epl",)
VENUE = "kalshi"
SHARP_BOOKS = ("pinnacle", "betfair_ex_eu", "matchbook", "smarkets")
BOOKMAKERS = (VENUE, *SHARP_BOOKS)  # up to ten bookmakers cost the same as one region: 1 credit

# How long before kickoff each price is wanted: (earliest, latest). The first run inside a window
# records it. Premier League line-ups are out by the start of the "lineups" window.
WINDOWS = {
    "day": (timedelta(hours=24), timedelta(hours=22)),
    "three_hours": (timedelta(hours=3), timedelta(hours=2)),
    "lineups": (timedelta(minutes=60), timedelta(minutes=35)),
    "close": (timedelta(minutes=5), timedelta(0)),
}
MATCH_LIST_MAX_AGE = timedelta(hours=6)
CREDIT_RESERVE = 20  # stop before the monthly allowance runs out
POLL_SECONDS = 20
RETRY_SECONDS = 60  # doubled after each failure in a row: a bad answer can cost a credit
RETRY_MAX_SECONDS = 1800
TIMEOUT = 20.0


class KeyRejected(ApiError):
    """The service refused the key, or its monthly credits are used up. Retrying will not help."""


def window_of(lead: timedelta) -> str | None:
    """The window a price belongs to, from the time left before kickoff."""
    for name, (earliest, latest) in WINDOWS.items():
        if latest < lead <= earliest:
            return name
    return None


def parse_time(text: str) -> datetime:
    return datetime.fromisoformat(text)


# --- the service ---------------------------------------------------------------------------------
class OddsApi:
    def __init__(self, key: str, transport: Transport = urllib_transport):
        self._key = key
        self._transport = transport
        self.credits_left: int | None = None

    def _get(self, path: str, **params: str) -> list[dict]:
        url = f"{API_BASE}/{path}?" + urllib.parse.urlencode({"apiKey": self._key, **params})
        try:
            r = self._transport(url, {"Accept": "application/json"}, TIMEOUT)
        except OSError as exc:  # includes URLError and timeouts
            raise ApiError(f"network error: {redact(str(exc), self._key)}") from None
        left = r.headers.get("x-requests-remaining")
        if left is not None:
            self.credits_left = int(float(left))
        if r.status != 200:
            detail = redact(r.body[:200].decode("utf-8", "replace"), self._key)
            kind = KeyRejected if r.status in (401, 403) else ApiError
            raise kind(f"The Odds API answered {r.status}: {detail}", r.status)
        try:
            rows = json.loads(r.body)
        except ValueError:
            raise ApiError("The Odds API sent something that is not JSON") from None
        if not isinstance(rows, list):
            raise ApiError("The Odds API sent an unexpected answer")
        return rows

    def matches(self, league: str) -> list[dict]:
        """Upcoming matches. Free."""
        rows = self._get(f"{league}/events", dateFormat="iso")
        return _tidy(rows, lambda e: {"id": e["id"], "kickoff": e["commence_time"]})

    def prices(self, league: str) -> list[dict]:
        """Win, draw and loss prices for every upcoming match. Costs one credit."""
        rows = self._get(f"{league}/odds", bookmakers=",".join(BOOKMAKERS), markets="h2h",
                         oddsFormat="decimal", dateFormat="iso")
        return _tidy(rows, tidy_match)

    def odds(self, league: str, bookmakers: tuple[str, ...], markets: tuple[str, ...]
             ) -> list[dict]:
        """Raw prices of every upcoming match. One credit per market for up to ten bookmakers."""
        return self._get(f"{league}/odds", bookmakers=",".join(bookmakers),
                         markets=",".join(markets), oddsFormat="decimal", dateFormat="iso")


def _tidy(rows: list[dict], keep: Callable[[dict], dict]) -> list[dict]:
    try:
        out = [keep(r) for r in rows]
        for r in out:
            parse_time(r["kickoff"])
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise ApiError(f"The Odds API sent a match in an unexpected form: {exc!r}") from None
    return out


def tidy_match(event: dict) -> dict:
    """Keep what is needed: decimal odds as [home, draw, away] for each bookmaker."""
    names = (event["home_team"], "Draw", event["away_team"])
    books = {}
    for book in event.get("bookmakers", []):
        for market in book.get("markets", []):
            side = {"h2h": "back", "h2h_lay": "lay"}.get(market["key"])
            odds = {o["name"]: float(o["price"]) for o in market.get("outcomes", [])}
            if side is None or not all(n in odds and odds[n] > 1 for n in names):
                continue
            row = books.setdefault(book["key"], {})
            row[side] = [odds[n] for n in names]
            row["updated"] = market.get("last_update") or book.get("last_update")
    return {"id": event["id"], "kickoff": event["commence_time"], "home": names[0],
            "away": names[2], "books": books}


# --- the private store ---------------------------------------------------------------------------
class PriceStore:
    """Append-only file of price snapshots, one JSON object per line."""

    def __init__(self, data_dir: Path):
        self.folder = Path(data_dir) / "prices"
        self.path = self.folder / "snapshots.jsonl"
        self.folder.mkdir(parents=True, exist_ok=True)

    def read(self) -> tuple[list[dict], int]:
        """All snapshots, and how many damaged lines were skipped."""
        if not self.path.exists():
            return [], 0
        rows, damaged = [], 0
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except ValueError:
                damaged += 1
        return rows, damaged

    def append(self, row: dict) -> None:
        with open(self.path, "a+b") as f:
            if f.tell():
                f.seek(-1, os.SEEK_END)
                if f.read(1) != b"\n":  # an earlier write was cut short
                    f.write(b"\n")
            f.write(json.dumps(row, separators=(",", ":")).encode() + b"\n")
            f.flush()
            os.fsync(f.fileno())


# --- recording -----------------------------------------------------------------------------------
def due_windows(kickoffs: list[datetime], taken: list[datetime], now: datetime) -> set[str]:
    """Windows open now for at least one match, with no price request made in them yet."""
    due = set()
    for kickoff in kickoffs:
        name = window_of(kickoff - now)
        if name and not any(window_of(kickoff - t) == name for t in taken):
            due.add(name)
    return due


def leagues_from(text: str | None) -> tuple[str, ...]:
    return tuple(x.strip() for x in (text or "").split(",") if x.strip()) or DEFAULT_LEAGUES


def connect(transport: Transport = urllib_transport) -> OddsApi:
    key = load_api_key(name=ENV_KEY)
    if key is None:
        raise CredentialsMissing(f"{ENV_KEY} is not set. Get a free key at "
                                 "https://the-odds-api.com and add it to .env (docs/prices.md).")
    return OddsApi(key, transport)


def capture(api: OddsApi, store: PriceStore, league: str,
            now_fn: Callable[[], datetime] = utc_now) -> dict:
    """Request and save one set of prices. The time saved is when the answer had arrived."""
    found = api.prices(league)
    now = now_fn()
    matches = [m for m in found if parse_time(m["kickoff"]) > now]
    row = {"league": league, "retrieved": now.isoformat(timespec="seconds"),
           "credits_left": api.credits_left, "matches": matches}
    store.append(row)
    return row


def record(data_dir: Path, api: OddsApi, leagues: tuple[str, ...] = DEFAULT_LEAGUES,
           minutes: float = 0, *, now_fn: Callable[[], datetime] = utc_now,
           sleep: Callable[[float], None] = time.sleep,
           log: Callable[[str], None] = print) -> int:
    """Record every window that opens during the next ``minutes`` (0: check once).

    Returns the number of price requests saved. A failed request is tried again while its window is
    open; a missed window stays missing."""
    store = PriceStore(data_dir)
    lock = FileLock.try_acquire(store.folder / "record.lock", f"pid {os.getpid()}\n")
    if lock is None:
        log("another recorder is already running")
        return 0
    try:
        rows, damaged = store.read()
        if damaged:
            log(f"skipped {damaged} damaged line(s) in {store.path.name}")
        taken = {lg: [parse_time(r["retrieved"]) for r in rows if r["league"] == lg]
                 for lg in leagues}
        kickoffs: dict[str, list[datetime]] = {lg: [] for lg in leagues}
        listed: dict[str, datetime] = {}
        retry_at: dict[str, datetime] = {}
        failures: dict[str, int] = {}
        saved, end = 0, now_fn() + timedelta(minutes=minutes)
        while True:
            for lg in leagues:
                now = now_fn()
                if lg in retry_at and now < retry_at[lg]:
                    continue
                try:
                    if lg not in listed or now - listed[lg] >= MATCH_LIST_MAX_AGE:
                        kickoffs[lg] = [parse_time(m["kickoff"]) for m in api.matches(lg)]
                        listed[lg] = now
                    due = due_windows(kickoffs[lg], taken[lg], now)
                    if not due:
                        continue
                    if api.credits_left is not None and api.credits_left <= CREDIT_RESERVE:
                        log(f"only {api.credits_left} credits left this month: stopping")
                        return saved
                    row = capture(api, store, lg, now_fn)
                except KeyRejected:
                    raise
                except ApiError as exc:
                    wait = min(RETRY_SECONDS * 2 ** failures.get(lg, 0), RETRY_MAX_SECONDS)
                    failures[lg] = failures.get(lg, 0) + 1
                    retry_at[lg] = now + timedelta(seconds=wait)
                    log(f"{lg}: {exc}; trying again in {wait} seconds")
                    continue
                failures[lg] = 0
                taken[lg].append(parse_time(row["retrieved"]))
                saved += 1
                log(f"{row['retrieved']} {lg}: saved {', '.join(sorted(due))} prices for "
                    f"{len(row['matches'])} matches; {api.credits_left} credits left")
            if now_fn() >= end:
                return saved
            sleep(POLL_SECONDS)
    finally:
        lock.release()
