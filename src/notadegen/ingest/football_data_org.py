"""football-data.org v4 adapter: current fixtures, results and standings.

Official documentation (read 2026-12-09):
  https://docs.football-data.org/general/v4/competition.html  (endpoints, filters, sample keys)
  https://docs.football-data.org/general/v4/match.html        (Match object, status enum)
  https://docs.football-data.org/general/v4/lookup_tables.html (status and duration enums)
  https://docs.football-data.org/general/v4/policies.html     (10 requests/min on the free plan)

Credentials: the key is read from the ``FOOTBALL_DATA_ORG_API_KEY`` environment variable (or a
local, git-ignored ``.env``). It is sent only in the ``X-Auth-Token`` header, never stored in a
snapshot URL, report or log, and every error message passes through ``redact``.

Every response body is saved first as an immutable snapshot (sha256, real retrieval time,
canonical URL without credentials). Parsing works from those snapshots, so the same bytes can be
re-parsed later and forecasts can cite exactly what they used.

Not yet verified against live authenticated responses: the parser follows the documented schema
and is tested on clearly labelled synthetic files in that shape (tests/fixtures/synthetic/).
"""

from __future__ import annotations

import http.client
import json
import os
import random
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd

from notadegen import __version__, ids
from notadegen.ingest.openfootball import normalize_team_name
from notadegen.ingest.sources import COMPETITION_KEY
from notadegen.snapshots import Snapshot, SnapshotStore
from notadegen.timeutil import utc_now

PROVIDER = "football-data.org"
API_BASE = "https://api.football-data.org/v4"
ENV_KEY = "FOOTBALL_DATA_ORG_API_KEY"
PLACEHOLDER_KEYS = {"", "replace-me"}
FREE_TIER_PER_MINUTE = 10

# Competition code -> internal competition key. Champions League rows are parsed by
# notadegen.cl.live (stages, legs, 90-minute scores); parse_matches here is the league path and
# accepts LEAGUE_CODES only.
COMPETITIONS = {"PL": COMPETITION_KEY, "CL": "uefa.cl"}
LEAGUE_CODES = {"PL"}

# Status enum (lookup_tables.html) -> internal status
STATUS_MAP = {
    "SCHEDULED": "scheduled",  # date known, kickoff time may not be confirmed
    "TIMED": "scheduled",      # kickoff time confirmed
    "IN_PLAY": "in_play", "PAUSED": "in_play", "EXTRA_TIME": "in_play",
    "PENALTY_SHOOTOUT": "in_play",
    "FINISHED": "played",
    "AWARDED": "awarded",
    "POSTPONED": "postponed", "SUSPENDED": "suspended", "CANCELLED": "cancelled",
}
FINAL_STATUSES = {"played", "awarded"}


class CredentialsMissing(RuntimeError):
    pass


class ApiError(RuntimeError):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class SchemaError(ValueError):
    pass


# --- credentials ---------------------------------------------------------------------------------
def load_api_key(env: dict | None = None, dotenv: Path | None = Path(".env"),
                 name: str = ENV_KEY) -> str | None:
    """Key from the environment, else from a local .env file. None if absent or a placeholder."""
    env = os.environ if env is None else env
    key = (env.get(name) or "").strip()
    if not key and dotenv is not None and dotenv.exists():
        for line in dotenv.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line.startswith("export "):
                line = line[len("export "):]
            found, sep, value = line.partition("=")
            if sep and found.strip() == name:
                value = value.strip()
                if value[:1] in ('"', "'"):
                    value = value[1:].split(value[0], 1)[0]
                else:
                    value = value.split(" #", 1)[0].strip()
                key = value
    return None if key in PLACEHOLDER_KEYS else key


def redact(text: str, secret: str | None) -> str:
    if secret and secret in text:
        text = text.replace(secret, "[REDACTED]")
    return text


# --- transport -----------------------------------------------------------------------------------
@dataclass
class Response:
    status: int
    headers: dict[str, str]
    body: bytes


Transport = Callable[[str, dict[str, str], float], Response]


def urllib_transport(url: str, headers: dict[str, str], timeout: float) -> Response:
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 - fixed https host
            return Response(r.status, {k.lower(): v for k, v in r.headers.items()}, r.read())
    except urllib.error.HTTPError as e:
        return Response(e.code, {k.lower(): v for k, v in (e.headers or {}).items()},
                        e.read() if e.fp else b"")


@dataclass
class RateLimiter:
    """Sliding one-minute window, plus the server's own counters when it sends them."""

    per_minute: int = FREE_TIER_PER_MINUTE - 1  # one spare request of headroom
    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep
    sent: deque = field(default_factory=deque)
    blocked_until: float = 0.0

    def wait(self) -> None:
        now = self.clock()
        if self.blocked_until > now:
            self.sleep(self.blocked_until - now)
            now = self.clock()
        while self.sent and now - self.sent[0] >= 60:
            self.sent.popleft()
        if len(self.sent) >= self.per_minute:
            self.sleep(60 - (now - self.sent[0]) + 0.1)
            now = self.clock()
            while self.sent and now - self.sent[0] >= 60:
                self.sent.popleft()
        self.sent.append(now)

    def observe(self, headers: dict[str, str]) -> None:
        """Honour X-Requests-Available-Minute / X-RequestCounter-Reset if present (header names
        per third-party descriptions; absent headers are ignored)."""
        avail = headers.get("x-requests-available-minute")
        reset = headers.get("x-requestcounter-reset")
        try:
            if avail is not None and int(avail) <= 0 and reset is not None:
                self.blocked_until = self.clock() + float(reset) + 0.5
        except ValueError:
            pass


@dataclass
class FetchResult:
    snapshot: Snapshot
    data: dict
    from_cache: bool


class FootballDataOrgClient:
    def __init__(self, api_key: str | None, store: SnapshotStore, *,
                 transport: Transport = urllib_transport, timeout: float = 20.0,
                 max_retries: int = 4, backoff_seconds: float = 2.0,
                 cache_ttl: timedelta = timedelta(minutes=10),
                 limiter: RateLimiter | None = None,
                 now: Callable[[], datetime] = utc_now,
                 sleep: Callable[[float], None] = time.sleep):
        self.api_key = api_key
        self.store = store
        self.transport = transport
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff = backoff_seconds
        self.cache_ttl = cache_ttl
        self.limiter = limiter or RateLimiter(sleep=sleep)
        self.now = now
        self.sleep = sleep
        self.requests_sent = 0

    @staticmethod
    def url(path: str, params: dict | None = None) -> str:
        q = urllib.parse.urlencode(sorted((params or {}).items()))
        return f"{API_BASE}/{path.lstrip('/')}" + (f"?{q}" if q else "")

    def cached(self, url: str) -> Snapshot | None:
        cutoff = self.now() - self.cache_ttl
        hits = [s for s in self.store.list()
                if s.source_url == url and s.observed_at_utc >= cutoff and not s.is_synthetic]
        return max(hits, key=lambda s: s.observed_at_utc) if hits else None

    def get(self, path: str, params: dict | None = None, *, use_cache: bool = True
            ) -> FetchResult:
        url = self.url(path, params)
        if use_cache and (snap := self.cached(url)) is not None:
            return FetchResult(snap, json.loads(self.store.read(snap)), True)
        if not self.api_key:
            raise CredentialsMissing(
                f"{ENV_KEY} is not set. Register for a free key at football-data.org and set it "
                "in your environment or a local .env file (never commit it).")
        headers = {"X-Auth-Token": self.api_key, "Accept": "application/json",
                   "User-Agent": f"notadegen-research/{__version__}"}
        last = "no attempt"
        for attempt in range(self.max_retries + 1):
            self.limiter.wait()
            self.requests_sent += 1
            try:
                resp = self.transport(url, headers, self.timeout)
            except ValueError:  # e.g. a malformed key in a header; never echo the message
                raise ApiError(f"request could not be sent: the {ENV_KEY} value or the URL is "
                               "malformed (check the key for spaces or line breaks)", 0) from None
            except (urllib.error.URLError, TimeoutError, OSError,
                    http.client.HTTPException) as exc:
                last = redact(f"network error: {exc}", self.api_key)
                self._backoff(attempt)
                continue
            if resp.status == 200:
                observed = self.now()
            self.limiter.observe(resp.headers)
            if resp.status == 200:
                try:
                    data = json.loads(resp.body)
                except json.JSONDecodeError as exc:
                    raise ApiError(f"invalid JSON from {url}: {exc}", 200) from None
                snap = self.store.save(resp.body, url, observed,
                                       content_type=resp.headers.get("content-type"))
                return FetchResult(snap, data, False)
            msg = _error_message(resp.body)
            last = redact(f"HTTP {resp.status} for {url}: {msg}", self.api_key)
            if resp.status == 429:
                reset = resp.headers.get("x-requestcounter-reset")
                self.sleep(float(reset) + 1 if reset and reset.isdigit() else 60)
                continue
            if resp.status >= 500:
                self._backoff(attempt)
                continue
            raise ApiError(last, resp.status)  # 400/401/403/404: retrying will not help
        raise ApiError(f"giving up after {self.max_retries + 1} attempts: {last}")

    def _backoff(self, attempt: int) -> None:
        self.sleep(self.backoff * (2 ** attempt) + random.uniform(0, 0.5))


def _error_message(body: bytes) -> str:
    try:
        return str(json.loads(body).get("message", ""))[:200]
    except (json.JSONDecodeError, AttributeError):
        return body[:200].decode("utf-8", "replace")


# --- team identity -------------------------------------------------------------------------------
TEAM_MAP_PATH = (Path(__file__).resolve().parents[3] / "config"
                 / "team_aliases_football_data_org.json")


@dataclass
class TeamIdentity:
    team_id: str
    method: str  # "alias" | "name" | "new_team"
    provider_id: int | None
    provider_name: str


class TeamReconciler:
    """Provider team -> internal team_id.

    1. An explicit alias in config/team_aliases_football_data_org.json (provider name ->
       canonical name), for names that normalisation cannot match.
    2. The openfootball normalisation (strip FC/AFC, slugify), which yields the same deterministic
       team_id as the historical data when the club names agree.
    A resulting id that is not among ``known_team_ids`` is reported as ``new_team`` (no history:
    models use the promoted-team prior) rather than silently treated as known.
    """

    def __init__(self, known_team_ids: set[str], aliases: dict[str, str] | None = None):
        self.known = set(known_team_ids)
        if aliases is None:
            aliases = (json.loads(TEAM_MAP_PATH.read_text(encoding="utf-8"))["aliases"]
                       if TEAM_MAP_PATH.exists() else {})
        self.aliases = aliases
        self.seen: dict[int | str, TeamIdentity] = {}

    def resolve(self, team: dict) -> TeamIdentity:
        name = team.get("name") or team.get("shortName")
        if not name:
            raise SchemaError(f"team without a name: {team}")
        key = team.get("id", name)
        if key in self.seen:
            return self.seen[key]
        if name in self.aliases:
            canon, method = self.aliases[name], "alias"
        else:
            canon, method = normalize_team_name(name)[0], "name"
        tid = ids.make_id("team", ids.slugify(canon))
        if tid not in self.known:
            method = "new_team"
        ident = TeamIdentity(tid, method, team.get("id"), name)
        self.seen[key] = ident
        return ident

    def mapping_rows(self) -> list[dict]:
        return [{"entity_type": "team", "internal_id": i.team_id, "provider": PROVIDER,
                 "provider_key": str(i.provider_id or i.provider_name), "provider_name":
                 i.provider_name, "method": i.method} for i in self.seen.values()]


# --- parsing -------------------------------------------------------------------------------------
def parse_utc(value: str | None) -> datetime | None:
    """ISO-8601 with an explicit UTC designator (``Z`` or +00:00). Anything else is rejected."""
    if not value:
        return None
    ts = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if ts.tzinfo is None or ts.utcoffset() != timedelta(0):
        raise SchemaError(f"timestamp is not UTC: {value}")
    return ts.astimezone(UTC)


def season_label(start_date: str) -> str:
    y = int(start_date[:4])
    return f"{y}/{str(y + 1)[2:]}"


def season_id_for(label: str, competition_key: str = COMPETITION_KEY) -> str:
    return ids.make_id("season", f"{competition_key}|{label}")


MATCH_COLUMNS = [
    "fixture_id", "provider_match_id", "competition_code", "season", "season_id", "matchday",
    "stage", "status", "provider_status", "kickoff_utc", "kickoff_time_confirmed",
    "home_team_id", "away_team_id", "home", "away", "home_provider_id", "away_provider_id",
    "home_identity", "away_identity", "fthg", "ftag", "hthg", "htag", "duration",
    "last_updated_utc", "snapshot_id", "observed_at_utc", "is_synthetic",
]


def parse_matches(data: dict, snapshot: Snapshot, teams: TeamReconciler
                  ) -> tuple[pd.DataFrame, list[str]]:
    """Normalise a /competitions/{code}/matches response. Returns (rows, issues)."""
    if not isinstance(data, dict) or not isinstance(data.get("matches"), list):
        raise SchemaError("response has no 'matches' list")
    comp = data.get("competition") or {}
    if not isinstance(comp, dict):
        raise SchemaError("response competition is not an object")
    issues: list[str] = []
    rows = []
    for m in data["matches"]:
        if not isinstance(m, dict):
            issues.append("error: match is not an object")
            continue
        try:
            rows.append(_match_row(m, comp, snapshot, teams, issues))
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            issues.append(f"error: match {m.get('id')}: {exc}")
    df = pd.DataFrame(rows, columns=MATCH_COLUMNS)
    dup = df["fixture_id"].duplicated(keep=False)
    if dup.any():
        provider_ids = sorted(df.loc[dup, "provider_match_id"], key=str)[:6]
        issues.append(f"error: {int(dup.sum())} rows share a fixture identity "
                      f"(provider ids {provider_ids})")
    for col in ("kickoff_utc", "last_updated_utc", "observed_at_utc"):
        df[col] = pd.to_datetime(df[col], utc=True)
    return df, issues


def _match_row(m: dict, comp: dict, snap: Snapshot, teams: TeamReconciler,
               issues: list[str]) -> dict:
    code = (m.get("competition") or comp).get("code")
    if code not in LEAGUE_CODES:
        raise SchemaError(f"competition {code!r} is not mapped to the league parser")
    season = m.get("season") or {}
    if not season.get("startDate"):
        raise SchemaError("season.startDate missing")
    label = season_label(season["startDate"])
    sid = season_id_for(label, COMPETITIONS[code])
    comp_id = ids.make_id("competition", COMPETITIONS[code])
    home, away = teams.resolve(m["homeTeam"]), teams.resolve(m["awayTeam"])
    if home.team_id == away.team_id:
        raise SchemaError("home and away resolve to the same team")
    pstatus = m.get("status")
    if pstatus not in STATUS_MAP:
        raise SchemaError(f"unknown status {pstatus!r}")
    status = STATUS_MAP[pstatus]
    score = m.get("score") or {}
    ft, ht = score.get("fullTime") or {}, score.get("halfTime") or {}
    fthg, ftag = ft.get("home"), ft.get("away")
    duration = score.get("duration")
    if status in FINAL_STATUSES:
        if fthg is None or ftag is None:
            raise SchemaError(f"{pstatus} without a full-time score")
        if duration not in (None, "REGULAR"):
            issues.append(f"warning: match {m.get('id')} duration {duration}: league model "
                          "uses 90-minute scores only")
        if fthg < 0 or ftag < 0:
            raise SchemaError("negative score")
    else:
        fthg = ftag = None  # live or unplayed scores are never used as results
    fixture_id = ids.make_id("fixture", ids.fixture_key(comp_id, sid, home.team_id, away.team_id))
    for ident in (home, away):
        if ident.method == "new_team":
            issues.append(f"warning: team {ident.provider_name!r} has no history in the "
                          "database (new to the league or an unmapped name)")
    return {
        "fixture_id": fixture_id, "provider_match_id": m.get("id"), "competition_code": code,
        "season": label, "season_id": sid, "matchday": m.get("matchday"),
        "stage": m.get("stage"), "status": status, "provider_status": pstatus,
        "kickoff_utc": parse_utc(m.get("utcDate")),
        "kickoff_time_confirmed": pstatus != "SCHEDULED",
        "home_team_id": home.team_id, "away_team_id": away.team_id,
        "home": home.provider_name, "away": away.provider_name,
        "home_provider_id": home.provider_id, "away_provider_id": away.provider_id,
        "home_identity": home.method, "away_identity": away.method,
        "fthg": fthg, "ftag": ftag, "hthg": ht.get("home") if fthg is not None else None,
        "htag": ht.get("away") if fthg is not None else None, "duration": duration,
        "last_updated_utc": parse_utc(m.get("lastUpdated")),
        "snapshot_id": snap.snapshot_id, "observed_at_utc": snap.observed_at_utc,
        "is_synthetic": snap.is_synthetic,
    }


STANDING_COLUMNS = ["type", "position", "team_id", "team", "identity", "played", "won", "draw",
                    "lost", "points", "goals_for", "goals_against", "goal_difference", "form",
                    "snapshot_id", "observed_at_utc"]


def parse_standings(data: dict, snapshot: Snapshot, teams: TeamReconciler) -> pd.DataFrame:
    if "standings" not in data:
        raise SchemaError("response has no 'standings'")
    rows = []
    for block in data["standings"]:
        for r in block.get("table", []):
            ident = teams.resolve(r["team"])
            rows.append({"type": block.get("type"), "position": r["position"],
                         "team_id": ident.team_id, "team": ident.provider_name,
                         "identity": ident.method, "played": r.get("playedGames"),
                         "won": r.get("won"), "draw": r.get("draw"), "lost": r.get("lost"),
                         "points": r.get("points"), "goals_for": r.get("goalsFor"),
                         "goals_against": r.get("goalsAgainst"),
                         "goal_difference": r.get("goalDifference"), "form": r.get("form"),
                         "snapshot_id": snapshot.snapshot_id,
                         "observed_at_utc": snapshot.observed_at_utc})
    return pd.DataFrame(rows, columns=STANDING_COLUMNS)


# --- history of observations: reschedules and postponements -------------------------------------
def kickoff_changes(observations: pd.DataFrame) -> pd.DataFrame:
    """Given parsed rows from several snapshots, list every change of kickoff time or status per
    fixture, in observation order (rescheduled and postponed fixtures)."""
    if observations.empty:
        return pd.DataFrame(columns=["fixture_id", "observed_at_utc", "change", "old", "new"])
    out = []
    obs = observations.sort_values(["fixture_id", "observed_at_utc"])
    for fid, g in obs.groupby("fixture_id", sort=False):
        prev = None
        for r in g.itertuples():
            if prev is not None:
                if r.kickoff_utc != prev.kickoff_utc:
                    out.append((fid, r.observed_at_utc, "kickoff", prev.kickoff_utc,
                                r.kickoff_utc))
                if r.provider_status != prev.provider_status:
                    out.append((fid, r.observed_at_utc, "status", prev.provider_status,
                                r.provider_status))
            prev = r
    return pd.DataFrame(out, columns=["fixture_id", "observed_at_utc", "change", "old", "new"])


# --- freshness and completeness -------------------------------------------------------------------
@dataclass
class Assessment:
    ok: bool
    observed_at_utc: datetime | None
    age_hours: float | None
    n_fixtures: int
    n_teams: int
    n_played: int
    n_postponed: int
    results_pending: int  # kickoff long past, no final result in the snapshot
    new_teams: list[str]
    errors: list[str]
    warnings: list[str]

    def as_dict(self) -> dict:
        d = dict(self.__dict__)
        if self.observed_at_utc is not None:
            d["observed_at_utc"] = self.observed_at_utc.isoformat()
        return d


@dataclass(frozen=True)
class CompetitionProfile:
    """What a complete season of one competition looks like (football-data.org stage codes).

    ``team_stage``: count clubs only among matches of this stage (the CL league phase); None
    counts every club. ``stage_counts``: the most matches a stage can have; a league-phase
    shortfall is a warning, any excess an error.
    """
    code: str
    expected_teams: int
    expected_fixtures: int | None  # exact count for a league; None for a cup
    max_fixtures: int
    team_stage: str | None = None
    stage_counts: tuple[tuple[str, int], ...] = ()
    two_leg_stages: tuple[str, ...] = ()
    single_match_stages: tuple[str, ...] = ()


PROFILES = {
    "PL": CompetitionProfile("PL", 20, 380, 380),
    # 2024/25 format: 36-club league phase (8 matches each = 144), two-legged knockout play-offs
    # (8 ties), round of 16, quarter- and semi-finals, a single final: 189 matches at most.
    "CL": CompetitionProfile(
        "CL", 36, None, 189, team_stage="LEAGUE_STAGE",
        stage_counts=(("LEAGUE_STAGE", 144), ("PLAYOFFS", 16), ("LAST_16", 16),
                      ("QUARTER_FINALS", 8), ("SEMI_FINALS", 4), ("FINAL", 1)),
        two_leg_stages=("PLAYOFFS", "LAST_16", "QUARTER_FINALS", "SEMI_FINALS"),
        single_match_stages=("FINAL",)),
}


def stage_checks(matches: pd.DataFrame, profile: CompetitionProfile) -> tuple[list, list]:
    """Per-stage completeness and pairing checks for a cup profile. Returns (errors, warnings)."""
    errors: list[str] = []
    warnings: list[str] = []
    counts = matches["stage"].value_counts().to_dict()
    for stage, most in profile.stage_counts:
        n = int(counts.get(stage, 0))
        if n > most:
            errors.append(f"error: {n} {stage} matches, at most {most} expected")
        elif stage == profile.team_stage and n and n < most:
            warnings.append(f"warning: {n} {stage} matches listed, {most} expected")
    unknown = sorted(set(counts) - {s for s, _ in profile.stage_counts} - {"GROUP_STAGE"})
    if unknown:
        warnings.append(f"warning: unexpected stages {unknown}")
    for stage in profile.two_leg_stages:
        g = matches[matches["stage"] == stage]
        pairs = g.apply(lambda r: frozenset((r["home_team_id"], r["away_team_id"])), axis=1) \
            if len(g) else pd.Series(dtype=object)
        for pair, n in pairs.value_counts().items():
            if n != 2:
                warnings.append(f"warning: {stage} tie {sorted(pair)} has {n} legs listed, "
                                "2 expected")
    for stage in profile.single_match_stages:
        n = int(counts.get(stage, 0))
        if n > 1:
            errors.append(f"error: {n} {stage} matches, a single match expected")
    return errors, warnings


def assess(matches: pd.DataFrame, issues: list[str], now: datetime, *,
           max_age: timedelta = timedelta(hours=24), expected_fixtures: int = 380,
           expected_teams: int = 20, result_grace: timedelta = timedelta(hours=6),
           profile: CompetitionProfile | None = None) -> Assessment:
    """Explicit freshness and completeness checks for one competition-season snapshot.

    Without ``profile`` the league checks use ``expected_fixtures``/``expected_teams`` (the
    Premier League defaults); with a cup profile the counts are per stage."""
    errors = [i for i in issues if i.startswith("error")]
    warnings = [i for i in issues if not i.startswith("error")]
    if matches.empty:
        return Assessment(False, None, None, 0, 0, 0, 0, 0, [], errors + ["error: no matches"],
                          warnings)
    observed = matches["observed_at_utc"].max().to_pydatetime()
    age = (now - observed).total_seconds() / 3600
    team_rows = matches
    if profile is not None:
        expected_teams = profile.expected_teams
        if profile.team_stage is not None:
            in_stage = matches[matches["stage"] == profile.team_stage]
            if len(in_stage):
                team_rows = in_stage
            elif (matches["stage"] == "GROUP_STAGE").any():  # pre-2024/25 format: 32 clubs
                team_rows = matches[matches["stage"] == "GROUP_STAGE"]
                expected_teams = 32
    teams = set(team_rows["home_team_id"]) | set(team_rows["away_team_id"])
    pending = matches[(matches["kickoff_utc"] < pd.Timestamp(now - result_grace))
                      & ~matches["status"].isin(["played", "awarded", "postponed",
                                                 "cancelled"])]
    new = sorted(set(matches.loc[matches["home_identity"] == "new_team", "home"])
                 | set(matches.loc[matches["away_identity"] == "new_team", "away"]))
    if age > max_age.total_seconds() / 3600:
        errors.append(f"error: snapshot is {age:.1f} h old (limit {max_age})")
    if profile is not None:
        if profile.expected_fixtures is not None and len(matches) != profile.expected_fixtures:
            warnings.append(f"warning: {len(matches)} fixtures, expected "
                            f"{profile.expected_fixtures}")
        if len(matches) > profile.max_fixtures:
            errors.append(f"error: {len(matches)} fixtures, at most {profile.max_fixtures}")
        if profile.stage_counts:
            se, sw = stage_checks(matches, profile)
            errors += se
            warnings += sw
    elif len(matches) != expected_fixtures:
        warnings.append(f"warning: {len(matches)} fixtures, expected {expected_fixtures}")
    if len(teams) != expected_teams:
        errors.append(f"error: {len(teams)} teams, expected {expected_teams}")
    if len(pending):
        warnings.append(f"warning: {len(pending)} fixtures kicked off more than "
                        f"{result_grace} ago without a final result")
    if matches["is_synthetic"].any():
        errors.append("error: SYNTHETIC data, not usable for real forecasts")
    return Assessment(not errors, observed, round(age, 2), len(matches), len(teams),
                      int(matches["status"].isin(["played", "awarded"]).sum()),
                      int((matches["status"] == "postponed").sum()), len(pending), new,
                      errors, warnings)


# --- merging into the model frame -----------------------------------------------------------------
def continuous_result_observations(current: pd.DataFrame,
                                   prior: Iterable[pd.DataFrame]) -> pd.Series:
    """Earliest uninterrupted observation of each current final result.

    Supply earlier frames from the same endpoint in newest-first order, including
    omissions. Frames use fixture_id, kickoff_utc, status, fthg, ftag and
    observed_at_utc. The returned timestamps align with current's index.
    """
    fields = ["kickoff_utc", "status", "fthg", "ftag"]
    eligible = (current["status"].isin(FINAL_STATUSES)
                & current[fields].notna().all(axis=1)
                & ~current["fixture_id"].duplicated(keep=False))
    observed = current["observed_at_utc"].where(eligible)
    active = current.loc[eligible, ["fixture_id", *fields]].set_index("fixture_id")
    if active.empty:
        return observed
    indices = pd.Series(current.index[eligible], index=active.index)
    for previous in prior:
        older = (previous.drop_duplicates("fixture_id", keep=False)
                 .set_index("fixture_id").reindex(active.index))
        active = active.loc[active.eq(older[fields]).fillna(False).all(axis=1)
                            & older["observed_at_utc"].notna()]
        if active.empty:
            break
        observed.loc[indices.loc[active.index].to_numpy()] = (
            older.loc[active.index, "observed_at_utc"].array)
    return observed


def to_match_frame(matches: pd.DataFrame, *, publication_delay: timedelta = timedelta(hours=3),
                   result_observed_at: pd.Series | None = None
                   ) -> pd.DataFrame:
    """Rows in the ``matches.match_frame`` layout. A result is usable from the later of
    kickoff + ``publication_delay`` and the snapshot's real observation time (prospective
    availability: we must have held the data)."""
    m = matches
    played = m["status"].isin(["played", "awarded"])
    ko_local = m["kickoff_utc"].dt.tz_convert("Europe/London")
    observed = m["observed_at_utc"]
    if result_observed_at is not None:
        observed = result_observed_at.fillna(observed)
    avail = pd.concat([m["kickoff_utc"] + publication_delay, observed],
                      axis=1).max(axis=1)
    return pd.DataFrame({
        "fixture_id": m["fixture_id"], "season": m["season"], "season_id": m["season_id"],
        "kickoff_utc": m["kickoff_utc"], "kickoff_date_local": ko_local.dt.date,
        "kickoff_time_known": m["kickoff_time_confirmed"], "kickoff_tz": "Europe/London",
        "home_team_id": m["home_team_id"], "away_team_id": m["away_team_id"],
        "home": m["home"], "away": m["away"], "status": m["status"],
        "fthg": m["fthg"].where(played).astype(float),
        "ftag": m["ftag"].where(played).astype(float),
        "result_available_utc": avail.where(played),
    })


def merge_current(history: pd.DataFrame, current: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """History frame (openfootball) with the current-season rows replaced by football-data.org's.

    football-data.org is authoritative for the seasons it covers; disagreements on a final score
    are reported, never silently overwritten in either direction.
    """
    issues = []
    seasons = set(current["season"])
    old = history[history["season"].isin(seasons)].set_index("fixture_id")
    cur = current.set_index("fixture_id")
    both = old.index.intersection(cur.index)
    for fid in both:
        a, b = old.loc[fid], cur.loc[fid]
        if pd.notna(a["fthg"]) and pd.notna(b["fthg"]) and (
                a["fthg"] != b["fthg"] or a["ftag"] != b["ftag"]):
            issues.append(f"score conflict {a['home']} v {a['away']}: openfootball "
                          f"{int(a['fthg'])}-{int(a['ftag'])}, {PROVIDER} "
                          f"{int(b['fthg'])}-{int(b['ftag'])}")
    only_old = old.index.difference(cur.index)
    if len(only_old):
        issues.append(f"{len(only_old)} openfootball fixtures in {sorted(seasons)} are absent "
                      f"from {PROVIDER} (identity mismatch?)")
    keep = history[~history["season"].isin(seasons)]
    out = pd.concat([keep, current[history.columns.intersection(current.columns)]],
                    ignore_index=True)
    order = out["kickoff_utc"].fillna(pd.to_datetime(out["kickoff_date_local"])
                                      .dt.tz_localize("UTC"))
    out = (out.assign(_o=order).sort_values(["_o", "fixture_id"]).drop(columns="_o")
           .reset_index(drop=True))
    return out, issues


# --- orchestration --------------------------------------------------------------------------------
@dataclass
class CurrentData:
    matches: pd.DataFrame
    standings: pd.DataFrame
    issues: list[str]
    assessment: Assessment
    snapshots: list[Snapshot]
    team_mappings: list[dict]


def fetch_current(client: FootballDataOrgClient, known_team_ids: set[str], *,
                  competition: str = "PL", season: int | None = None,
                  use_cache: bool = True) -> CurrentData:
    """Two requests (matches + standings), well inside the free-tier limit."""
    params = {"season": season} if season else {}
    teams = TeamReconciler(known_team_ids)
    mres = client.get(f"competitions/{competition}/matches", params, use_cache=use_cache)
    matches, issues = parse_matches(mres.data, mres.snapshot, teams)
    snaps = [mres.snapshot]
    standings = pd.DataFrame(columns=STANDING_COLUMNS)
    try:
        sres = client.get(f"competitions/{competition}/standings", params, use_cache=use_cache)
        standings = parse_standings(sres.data, sres.snapshot, teams)
        snaps.append(sres.snapshot)
    except (ApiError, SchemaError) as exc:
        issues.append(f"warning: standings unavailable: {exc}")
    return CurrentData(matches, standings, issues, assess(matches, issues, client.now()), snaps,
                       teams.mapping_rows())


def load_snapshot_file(store: SnapshotStore, path: Path, *, source_url: str,
                       synthetic: bool, observed_at: datetime | None = None) -> FetchResult:
    """Import a saved API response (manual download or a synthetic test file) as a snapshot.

    The observation time is the import time unless given: we only know we held the bytes from
    now on, so it is never back-dated."""
    body = path.read_bytes()
    data = json.loads(body)
    snap = store.save(body, source_url, observed_at or utc_now(), is_synthetic=synthetic,
                      content_type="application/json")
    return FetchResult(snap, data, False)


def latest_snapshot(store: SnapshotStore, url: str, before: datetime | None = None,
                    *, allow_synthetic: bool = False, prefix: bool = False) -> Snapshot | None:
    """Latest snapshot of exactly ``url`` (so a back-fill of an old season, which has a
    ``?season=`` query, is never mistaken for current data), or any URL starting with it."""
    snaps = [s for s in store.list()
             if (s.source_url.startswith(url) if prefix else s.source_url == url)
             and (allow_synthetic or not s.is_synthetic)
             and (before is None or s.observed_at_utc < before)]
    return max(snaps, key=lambda s: s.observed_at_utc) if snaps else None
