"""API-Football (api-sports.io) free plan: historical Premier League injury lists and player
season statistics, for the availability backtest only.

Terms read 2026-12-16 (docs/licensing.md): no resale; publication needs the rights holders'
permission. So responses are cached under ``data/raw/api_football/`` (git-ignored), used for
local research only, and never committed or republished.

Free plan, verified by the owner's probe on 2026-12-17: 100 requests per day, seasons 2022-2024
only (2022 = 2022/23). ``/injuries?league=39&season=S`` returns every pre-match list of that
season in one unpaginated response (records with ``player.type`` "Missing Fixture" or
"Questionable", ``player.reason``, ``team`` and ``fixture`` id and date).

The key is read from the ``API_FOOTBALL_KEY`` environment variable only, sent only in the
``x-apisports-key`` header, and redacted from every error message. It is never written to disk.

``backfill`` is resumable: each response is saved as soon as it arrives, saved files are never
re-requested, and the run stops at a request budget (default 90) or when the server reports
fewer than 5 requests left today.
"""

from __future__ import annotations

import json
import os
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from notadegen.ingest.football_data_org import (
    RateLimiter,
    Response,
    Transport,
    redact,
    urllib_transport,
)
from notadegen.timeutil import utc_now

API_BASE = "https://v3.football.api-sports.io"
ENV_KEY = "API_FOOTBALL_KEY"
LEAGUE_PL = 39
FREE_SEASONS = (2022, 2023, 2024)
PER_MINUTE = 9  # free plan limit is 10/minute; keep one spare
MAX_FREE_PAGE = 3  # free plan: "maximum value of 3 for the Page parameter" (owner's run)


class ApiFootballError(RuntimeError):
    pass


def load_key(env: dict | None = None) -> str | None:
    env = os.environ if env is None else env
    key = (env.get(ENV_KEY) or "").strip()
    return key or None


def raw_dir(data_dir: Path) -> Path:
    return Path(data_dir) / "raw" / "api_football"


def file_for(data_dir: Path, kind: str, season: int, team: int | None = None,
             page: int | None = None) -> Path:
    name = (f"{kind}_{season}" + (f"_t{team}" if team is not None else "")
            + (f"_p{page}" if page is not None else "") + ".json")
    return raw_dir(data_dir) / name


@dataclass
class Client:
    api_key: str
    transport: Transport = urllib_transport
    limiter: RateLimiter = field(default_factory=lambda: RateLimiter(per_minute=PER_MINUTE))
    timeout: float = 30.0
    sleep: Callable[[float], None] = time.sleep
    requests_sent: int = 0
    remaining_today: int | None = None

    def get(self, path: str, params: dict) -> dict:
        url = f"{API_BASE}/{path}?" + urllib.parse.urlencode(sorted(params.items()))
        for attempt in range(3):
            self.limiter.wait()
            try:
                r: Response = self.transport(url, {"x-apisports-key": self.api_key,
                                                   "Accept": "application/json"}, self.timeout)
            except OSError as exc:  # network error: retry with backoff
                if attempt == 2:
                    raise ApiFootballError(redact(f"network error: {exc}", self.api_key)) from None
                self.sleep(5 * (attempt + 1))
                continue
            self.requests_sent += 1
            rem = r.headers.get("x-ratelimit-requests-remaining")
            if rem is not None and rem.strip().lstrip("-").isdigit():
                self.remaining_today = int(rem)
            if r.status == 429 or r.status >= 500:
                if attempt == 2:
                    raise ApiFootballError(f"HTTP {r.status} from {path}")
                self.sleep(15 * (attempt + 1))
                continue
            if r.status != 200:
                raise ApiFootballError(f"HTTP {r.status} from {path}")
            try:
                doc = json.loads(r.body.decode("utf-8"))
            except ValueError as exc:
                raise ApiFootballError(f"invalid JSON from {path}") from exc
            errs = doc.get("errors")
            if errs:  # e.g. {"plan": "..."} or {"token": "..."}; never echo the key
                raise ApiFootballError(redact(f"{path} {params}: {errs}", self.api_key))
            return doc
        raise ApiFootballError(f"no response from {path}")  # pragma: no cover


def _save(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = {"retrieved_at_utc": utc_now().isoformat(), **doc}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8", newline="\n")
    tmp.replace(path)


# The backtest needs injury lists for 2023/24-2024/25 and, as pre-season player importance,
# statistics for the season before each (2022/23-2023/24).
INJURY_SEASONS = (2023, 2024)
PLAYER_SEASONS = (2022, 2023)


def plan(injury_seasons=INJURY_SEASONS, player_seasons=PLAYER_SEASONS) -> list[tuple[str, int]]:
    """Order of work: injury lists first (one request per season), then per-club player
    statistics (the club list, then up to three pages per club)."""
    return [("injuries", s) for s in injury_seasons] + [("players", s) for s in player_seasons]


def backfill(client: Client, data_dir: Path, *, injury_seasons=INJURY_SEASONS,
             player_seasons=PLAYER_SEASONS, budget: int = 90,
             min_remaining: int = 5, log: Callable[[str], None] = print) -> dict:
    """Fetch what is missing, within ``budget`` requests. Returns a progress summary."""
    done, skipped = [], []
    stop = None

    def can_send() -> bool:
        nonlocal stop
        if client.requests_sent >= budget:
            stop = f"request budget of {budget} reached"
        elif client.remaining_today is not None and client.remaining_today < min_remaining:
            stop = f"server reports {client.remaining_today} requests left today"
        return stop is None

    for kind, season in plan(injury_seasons, player_seasons):
        if kind == "injuries":
            path = file_for(data_dir, kind, season)
            if path.exists():
                skipped.append(path.name)
                continue
            if not can_send():
                break
            _save(path, client.get("injuries", {"league": LEAGUE_PL, "season": season}))
            done.append(path.name)
            log(f"saved {path.name}")
            continue
        tpath = file_for(data_dir, "teams", season)
        if not tpath.exists():
            if not can_send():
                break
            _save(tpath, client.get("teams", {"league": LEAGUE_PL, "season": season}))
            done.append(tpath.name)
        team_ids = [r["team"]["id"] for r in
                    json.loads(tpath.read_text(encoding="utf-8-sig"))["response"]]
        for team in team_ids:
            page, total = 1, 1
            while page <= min(total, MAX_FREE_PAGE):
                path = file_for(data_dir, kind, season, team, page)
                if path.exists():
                    total = int(json.loads(path.read_text(encoding="utf-8-sig"))
                                ["paging"]["total"])
                    skipped.append(path.name)
                    page += 1
                    continue
                if not can_send():
                    break
                doc = client.get("players", {"league": LEAGUE_PL, "season": season,
                                             "team": team, "page": page})
                _save(path, doc)
                total = int(doc.get("paging", {}).get("total", page))
                done.append(path.name)
                log(f"saved {path.name} (page {page} of {total})")
                page += 1
            if stop:
                break
        if stop:
            break
    return {"fetched": len(done), "already_saved": len(skipped), "requests": client.requests_sent,
            "remaining_today": client.remaining_today, "stopped": stop,
            "complete": stop is None}


# --- parsing --------------------------------------------------------------------------------------
POSITION = {"Goalkeeper": "GK", "Defender": "DEF", "Midfielder": "MID", "Attacker": "FWD",
            "G": "GK", "D": "DEF", "M": "MID", "F": "FWD"}
TYPE = {"Missing Fixture": "out", "Questionable": "doubtful"}


def injuries(data_dir: Path, season: int):
    """One row per (fixture, team, player) from a saved injury file."""
    import pandas as pd
    path = file_for(data_dir, "injuries", season)
    doc = json.loads(path.read_text(encoding="utf-8-sig"))
    rows = []
    for r in doc.get("response", []):
        p, t, f = r["player"], r["team"], r["fixture"]
        rows.append({"season": season, "api_fixture_id": f["id"],
                     "kickoff_utc": pd.Timestamp(f["date"]).tz_convert("UTC"),
                     "api_team_id": t["id"], "api_team": t["name"],
                     "api_player_id": p["id"], "player": p["name"],
                     "availability": TYPE.get(p.get("type"), "unknown"),
                     "reason": p.get("reason")})
    out = pd.DataFrame(rows)
    return out.drop_duplicates(["api_fixture_id", "api_team_id", "api_player_id"])



def player_season_stats(data_dir: Path, season: int):
    """Premier League starts, appearances and minutes per player and team for one season, from
    per-club files ``players_<season>_t<team>_p<page>.json``.

    The free plan serves at most 3 pages (60 players) per query, so a club with a larger
    registered squad loses its later pages; those clubs are listed in ``df.attrs["truncated"]``
    and their missing players count as "not quantified". Any other missing page is an error."""
    import re

    import pandas as pd
    files = sorted(raw_dir(data_dir).glob(f"players_{season}_t*_p*.json"))
    if not files:
        raise FileNotFoundError(f"no per-club player pages saved for {season}")
    pages: dict[int, dict[int, dict]] = {}
    for fp in files:
        m = re.fullmatch(rf"players_{season}_t(\d+)_p(\d+)\.json", fp.name)
        if m:
            doc = json.loads(fp.read_text(encoding="utf-8-sig"))
            pages.setdefault(int(m[1]), {})[int(m[2])] = doc
    truncated = []
    rows = []
    for team, got in sorted(pages.items()):
        total = int(next(iter(got.values()))["paging"]["total"])
        want = set(range(1, min(total, MAX_FREE_PAGE) + 1))
        if not want <= set(got):
            raise FileNotFoundError(f"season {season} club {team}: pages {sorted(got)} of "
                                    f"{total} saved")
        if total > MAX_FREE_PAGE:
            truncated.append(team)
        for doc in got.values():
            for r in doc.get("response", []):
                p = r["player"]
                for st in r.get("statistics", []):
                    if (st.get("league") or {}).get("id") != LEAGUE_PL:
                        continue
                    g = st.get("games") or {}
                    rows.append({"season": season, "api_player_id": p["id"],
                                 "player": p.get("name"),
                                 "api_team_id": (st.get("team") or {}).get("id"),
                                 "position": POSITION.get(g.get("position")),
                                 "starts": int(g.get("lineups") or 0),
                                 "appearances": int(g.get("appearences") or 0),
                                 "minutes": int(g.get("minutes") or 0)})
    out = pd.DataFrame(rows).drop_duplicates(["api_player_id", "api_team_id"])
    out.attrs["clubs"] = len(pages)
    out.attrs["truncated"] = truncated
    return out
