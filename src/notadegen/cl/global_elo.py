"""Global club Elo over domestic top flights plus the Champions League (``elo_global``).

Research experiment (docs/research/cl_domestic_strength.md). The question: does domestic-league
form improve 90-minute CL forecasts over the CL-only ``elo_cl``?

Method (established, not new): one Elo scale for every club, replayed over domestic league
matches and CL matches in the order their results became available, as ClubElo does for
European clubs. League strength is not a parameter: it emerges because CL matches move rating
points between clubs of different leagues, and domestic matches spread them inside a league.
Elo as a football forecaster: Hvattum & Arntzen (2010), Int. J. Forecasting 26(3), 460-470. The
optional per-league offset ``delta_L`` (added to a club's rating in CL matches only, updated by
cross-league CL results with its own K and shrunk toward 0 at each season boundary) is the
"league offset with shrinkage" design from docs/research/track_a_champions_league.md.

Details:

* Domestic matches: K ``k_dom``, home advantage ``hfa_dom``. CL matches: K ``k_cl``, home
  advantage ``hfa_cl``, none at neutral venues. Both use the goal-difference multiplier of the
  league Elo (World Football Elo).
* New clubs: a club first seen in a league that already had a covered season starts at the
  mean of the three lowest regressed ratings of last season's clubs (promoted-club prior, as
  ``EloModel``). A club first seen in a league's first covered season, or first seen in the CL,
  gets the ``elo_cl`` association prior (CL pool mean + ``newcomer_offset``, shrunk toward its
  association's CL clubs); league-entry clubs add ``entry_offset`` (they are not CL clubs).
* Season boundary (first event with a later season label): each covered league's clubs regress
  toward their league mean, other clubs toward the mean of the recent CL pool, offsets shrink
  by ``offset_regression``.
* Goal mapping: the same two Poisson regressions on the pre-match rating difference as
  ``EloModel.fit``, fitted on CL matches only.

Leakage: the model loads the domestic frame itself (``domestic_path``, default
``data/cl/domestic_matches.csv``) and keeps only rows with ``result_available_utc < as_of``,
asserting it, so ``cl_walk_forward``'s assertions on the CL training rows stay valid and the
domestic rows obey the same RETRO_V1 rule. Replay order is by result availability, so the
events usable at a later anchor always extend those usable at an earlier one; the replay state
is cached between anchors only when that prefix is verified event by event.

Domestic data: openfootball/football.json (CC0), pinned commit below, top flights of England,
Germany, Spain, Italy, France, Portugal and the Netherlands. ``ingest_domestic`` writes
``data/cl/domestic_matches.csv`` from pinned snapshots; ``load_domestic`` reads it.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections import defaultdict
from dataclasses import asdict, dataclass
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

import numpy as np
import pandas as pd

from notadegen import ids
from notadegen.availability import RETRO_V1, AvailabilityPolicy
from notadegen.cl.build import team_key
from notadegen.ingest.openfootball import TeamResolver, normalize_team_name, parse_matches
from notadegen.ingest.sources import FOOTBALL_JSON, SourceFile, acquire, season_dir, season_label
from notadegen.models.elo import EloConfig, EloModel, _gd_mult
from notadegen.snapshots import LookaheadError, Snapshot, SnapshotStore

ROOT = Path(__file__).resolve().parents[3]
DOMESTIC_ALIAS_PATH = ROOT / "config" / "team_aliases_domestic_cl.json"
# Same default as the CLI and the dashboard: ./data relative to the working directory.
DEFAULT_DOMESTIC_PATH = Path("data") / "cl" / "domestic_matches.csv"
DOMESTIC_REPO = FOOTBALL_JSON
# Cloned and checked on 2026-12-10 (LICENSE.md is CC0 1.0); same commit as PINNED_REFS.
DOMESTIC_PINNED_REF = "e0819dc1af0f2e38c95e7c402529725d16316b71"
# league code -> (association code as in the CL frame, kickoff time zone, first season start
# year in the pinned commit). Times in the files are local: Bundesliga 15:30, Serie A 20:45,
# Ligue 1 21:00, Eredivisie 14:30, Primeira Liga 20:15 are the usual local slots.
LEAGUES = {
    "en.1": ("ENG", "Europe/London", 2010),
    "de.1": ("GER", "Europe/Berlin", 2010),
    "es.1": ("ESP", "Europe/Madrid", 2012),
    "it.1": ("ITA", "Europe/Rome", 2013),
    "fr.1": ("FRA", "Europe/Paris", 2014),
    "pt.1": ("POR", "Europe/Lisbon", 2018),
    "nl.1": ("NED", "Europe/Amsterdam", 2018),
}
DOMESTIC_LAST_SEASON = 2026  # 2026/27, in progress at the pinned commit
ASSOC_LOOKBACK_SEASONS = 3  # as notadegen.cl.models
DOMESTIC_COLUMNS = ["fixture_id", "league", "country", "season", "kickoff_utc",
                    "kickoff_date_local", "kickoff_tz", "home_team_id", "away_team_id", "home",
                    "away", "status", "fthg", "ftag", "result_available_utc"]


# --- data ---------------------------------------------------------------------------------------

def domestic_files(leagues: dict = LEAGUES, last: int = DOMESTIC_LAST_SEASON) -> list[SourceFile]:
    return [SourceFile(DOMESTIC_REPO, f"{season_dir(y)}/{code}.json", season_label(y), "json")
            for code, (_, _, first) in leagues.items() for y in range(first, last + 1)]


def league_of_path(path: str) -> str:
    return path.rsplit("/", 1)[-1].removesuffix(".json")


def load_domestic_aliases(path: Path = DOMESTIC_ALIAS_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _key(name: str) -> str:
    return ids.slugify(normalize_team_name(name)[0])


def build_domestic_frame(items: list[tuple[str, str, bytes, Snapshot]], *,
                         aliases: dict | None = None, cl_teams: dict[str, str] | None = None,
                         policy: AvailabilityPolicy = RETRO_V1) -> tuple[pd.DataFrame, dict]:
    """Parse (league code, season label, raw football.json bytes, snapshot) items.

    ``cl_teams`` maps CL team id -> association (from the CL frame); with it, every listed CL
    target is checked to exist with the league's association and every CL club of a covered
    association that is never matched is reported. Returns (frame, report); identity errors are
    report issues with severity "error" (the caller decides whether to stop).
    """
    aliases = aliases or load_domestic_aliases()
    issues: list[dict] = []
    rows: list[dict] = []
    names_in_season: dict[tuple[str, str], set[str]] = defaultdict(set)
    id_names: dict[str, set[str]] = defaultdict(set)
    id_leagues: dict[str, set[str]] = defaultdict(set)
    id_by_raw: dict[tuple[str, str], str] = {}
    for league, season, raw, snap in sorted(items, key=lambda x: (x[0], x[1])):
        if league not in aliases["leagues"]:
            issues.append({"league": league, "season": season, "severity": "error",
                           "message": "league missing from the alias table"})
            continue
        la = aliases["leagues"][league]
        country, tz = la["country"], LEAGUES.get(league, (None, "UTC", 0))[1]
        overrides = {r: _key(c) for r, c in la["to_cl"].items()}
        overrides.update({r: _key(c) for r, c in la["renames"].items()})
        display = {**{r: normalize_team_name(c)[0] for r, c in la["to_cl"].items()},
                   **{r: normalize_team_name(c)[0] for r, c in la["renames"].items()}}
        resolver = TeamResolver(overrides=overrides, provider="openfootball-domestic")
        comp = ids.make_id("competition", league)
        sid = ids.make_id("season", f"{league}|{season}")
        pr = parse_matches(raw, competition_id=comp, season_id=sid, kickoff_tz=tz,
                           snapshot=snap, resolver=resolver, key_round=False)
        issues += [{"league": league, "season": season, "severity": "warning", "message": m}
                   for m in pr.issues]
        ft = {r["fixture_id"]: (r["home_goals"], r["away_goals"])
              for r in pr.results if r["phase"] == "FT"}
        inv = {}
        for raw_name, tid in resolver.mappings.items():
            inv[tid] = display.get(raw_name, normalize_team_name(raw_name)[0])
            names_in_season[(league, season)].add(raw_name)
            id_names[tid].add(raw_name)
            id_leagues[tid].add(league)
            id_by_raw[(league, raw_name)] = tid
        for f in pr.fixtures:
            hg, ag = ft.get(f["fixture_id"], (np.nan, np.nan))
            rows.append({
                "fixture_id": f["fixture_id"], "league": league, "country": country,
                "season": season, "kickoff_utc": f["kickoff_utc"],
                "kickoff_date_local": f["kickoff_date_local"], "kickoff_tz": tz,
                "home_team_id": f["home_team_id"], "away_team_id": f["away_team_id"],
                "home": inv[f["home_team_id"]], "away": inv[f["away_team_id"]],
                "status": "played" if np.isfinite(hg) else "scheduled",
                "fthg": hg, "ftag": ag,
                "result_available_utc": policy.result_available_at(
                    f["kickoff_utc"], f["kickoff_date_local"], tz),
            })
    issues += _identity_issues(aliases, names_in_season, id_by_raw, id_leagues, cl_teams)
    frame = pd.DataFrame(rows, columns=DOMESTIC_COLUMNS)
    frame["kickoff_utc"] = pd.to_datetime(frame["kickoff_utc"], utc=True)
    frame["result_available_utc"] = pd.to_datetime(frame["result_available_utc"], utc=True)
    dup = frame["fixture_id"].duplicated(keep=False)
    if dup.any():
        issues.append({"league": None, "season": None, "severity": "error",
                       "message": f"{int(dup.sum())} duplicate domestic fixture ids"})
    frame = frame.sort_values(["result_available_utc", "fixture_id"]).reset_index(drop=True)
    cl_ids = set(cl_teams or {})
    matched = sorted({t for t in id_by_raw.values() if t in cl_ids})
    report = {
        "n_matches": len(frame), "n_played": int(frame["fthg"].notna().sum()),
        "by_league_season": {f"{lg} {s}": [int(n), int(p)] for (lg, s), (n, p) in
                             frame.groupby(["league", "season"])["fthg"]
                             .agg(["size", "count"]).iterrows()},
        "n_teams": len(id_leagues), "n_cl_clubs_matched": len(matched),
        "issues": issues,
    }
    return frame, report


def _identity_issues(aliases, names_in_season, id_by_raw, id_leagues, cl_teams) -> list[dict]:
    out = []

    def err(league, msg):
        out.append({"league": league, "season": None, "severity": "error", "message": msg})

    for league, la in aliases["leagues"].items():
        country = la["country"]
        for table in ("to_cl", "renames"):
            targets = defaultdict(list)
            for r, c in la[table].items():
                targets[_key(c)].append(r)
            for group in targets.values():
                for (lg, season), names in names_in_season.items():
                    both = [g for g in group if g in names]
                    if lg == league and len(both) > 1:
                        err(league, f"{season}: {both} map to one club but appear together")
        for r, c in la["to_cl"].items():
            tid, _ = team_key(c)
            if cl_teams is not None and tid not in cl_teams:
                err(league, f"to_cl target {c!r} ({r!r}) is not a CL team")
            elif cl_teams is not None and cl_teams[tid] != country:
                err(league, f"to_cl target {c!r} has association {cl_teams[tid]}, not {country}")
    for tid, lgs in id_leagues.items():
        if len(lgs) > 1:
            err(None, f"team id {tid} appears in several leagues: {sorted(lgs)}")
    seen_season = defaultdict(set)  # (league, season, id) -> raw names
    for (lg, season), names in names_in_season.items():
        for n in names:
            seen_season[(lg, season, id_by_raw[(lg, n)])].add(n)
    for (lg, season, tid), names in seen_season.items():
        if len(names) > 1:
            err(lg, f"{season}: different names {sorted(names)} resolve to one team id {tid}")
    if cl_teams is not None:
        for (lg, raw), tid in id_by_raw.items():
            if tid in cl_teams and raw not in aliases["leagues"][lg]["to_cl"]:
                err(lg, f"{raw!r} matches CL team id {tid} without a reviewed to_cl entry")
        covered = {aliases["leagues"][lg]["country"] for lg, _ in id_by_raw}
        matched = set(id_by_raw.values())
        for tid, assoc in sorted(cl_teams.items()):
            if assoc in covered and tid not in matched:
                out.append({"league": None, "season": None, "severity": "issue",
                            "message": f"CL club {tid} ({assoc}) not found in domestic data"})
    return out


def cl_team_assoc(cl_frame: pd.DataFrame) -> dict[str, str]:
    h = dict(zip(cl_frame["home_team_id"], cl_frame["home_assoc"], strict=True))
    h.update(zip(cl_frame["away_team_id"], cl_frame["away_assoc"], strict=True))
    return h


def save_domestic(frame: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # LF and UTF-8 on every platform, so the file's sha256 (recorded in ledger inputs and test
    # logs) is the same on Windows and Linux for the same data
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temporary = Path(tmp.name)
    try:
        frame.to_csv(temporary, index=False, date_format="%Y-%m-%dT%H:%M:%S%z",
                     lineterminator="\n", encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def read_domestic_csv(path: Path | BytesIO) -> pd.DataFrame:
    df = pd.read_csv(path)
    for c in ("kickoff_utc", "result_available_utc"):
        df[c] = pd.to_datetime(df[c], utc=True)
    df["kickoff_date_local"] = pd.to_datetime(df["kickoff_date_local"]).dt.date
    return df


def load_domestic(data_dir: Path | str) -> pd.DataFrame:
    """The ingested domestic frame, ``<data_dir>/cl/domestic_matches.csv``."""
    return read_domestic_csv(Path(data_dir) / "cl" / "domestic_matches.csv")


def ingest_domestic(store: SnapshotStore, data_dir: Path | str, *,
                    local_dir: Path | None = None, cl_frame: pd.DataFrame | None = None,
                    ref: str = DOMESTIC_PINNED_REF) -> dict:
    """Snapshot the pinned football.json files, build and write the domestic frame.

    For the CLI (to be wired by the lead): ``notadegen cl-ingest-domestic [--domestic-dir CLONE]``
    -> ``ingest_domestic(store, data_dir, local_dir=..., cl_frame=load_frame(cl_matches.csv))``.
    Returns the build report plus snapshot ids; exit non-zero when it has errors.
    """
    local = {DOMESTIC_REPO: Path(local_dir)} if local_dir else {}
    files = domestic_files()
    if local_dir:  # a clone may lack seasons that the pinned list names
        files = [f for f in files if (Path(local_dir) / f.path).exists()]
    pairs = acquire(store, files, refs={DOMESTIC_REPO: ref}, local_dirs=local)
    items = [(league_of_path(f.path), f.season_label, store.read(s), s) for f, s in pairs]
    frame, report = build_domestic_frame(
        items, cl_teams=cl_team_assoc(cl_frame) if cl_frame is not None else None)
    save_domestic(frame, Path(data_dir) / "cl" / "domestic_matches.csv")
    report["snapshot_ids"] = [s.snapshot_id for _, s in pairs]
    report["source_urls"] = sorted({s.source_url.rsplit("/", 2)[0] for _, s in pairs})
    return report


# --- model --------------------------------------------------------------------------------------

@dataclass(frozen=True)
class GlobalEloConfig:
    k_dom: float = 20.0
    k_cl: float = 30.0
    hfa_dom: float = 60.0
    hfa_cl: float = 50.0
    season_regression: float = 0.2
    newcomer_offset: float = -50.0
    assoc_weight: float | None = 1.0
    entry_offset: float = -100.0
    offset_k: float | None = None  # None: no league offsets
    offset_regression: float = 0.5
    goal_window_days: int = 6 * 365
    goal_half_life_days: float = 1095.0
    safeguards: bool = True
    domestic_path: str | None = None  # None: data/cl/domestic_matches.csv
    # abstain when the newest domestic result is older than this at the forecast time
    # (None disables; only for synthetic tests whose leagues end early)
    max_domestic_age_days: int | None = 30


_DOMESTIC_CACHE: dict[tuple, dict] = {}
_REPLAY_CACHE: dict[tuple, _State] = {}
_REPLAY_CACHE_LOCK = Lock()
_EVENTS_CACHE: dict[tuple, list] = {}


class DomesticDataMissing(ValueError):
    """Raised when the domestic frame is absent: live collection records an abstention."""


class DomesticDataStale(ValueError):
    """Raised when the newest domestic result is older than ``max_domestic_age_days`` (30: longer
    than any in-season gap of the seven leagues at a CL forecast time, shorter than an
    unrefreshed file) at the forecast time: the ratings would ignore weeks of domestic form."""



def _domestic_events(path: Path) -> dict:
    if not path.exists():
        raise DomesticDataMissing(f"elo_global needs the domestic frame {path}: run "
                                  "`notadegen cl-ingest-domestic` first")
    st = path.stat()
    key = (str(path), st.st_mtime_ns, st.st_size)
    cached = _DOMESTIC_CACHE.get(key)
    if cached is None:
        df = read_domestic_csv(path)
        df = df[df["fthg"].notna() & df["ftag"].notna()]
        df = df.sort_values(["result_available_utc", "kickoff_utc", "fixture_id"])
        cached = {**_events_from_domestic(df.reset_index(drop=True)), "key": key}
        _DOMESTIC_CACHE.clear()
        _DOMESTIC_CACHE[key] = cached
    return cached


def _events_from_domestic(df: pd.DataFrame) -> dict:
    return {"frame": df, "avail": df["result_available_utc"].to_numpy("datetime64[ns]"),
            "ev": list(zip(df["fixture_id"], df["season"], df["home_team_id"],
                           df["away_team_id"], df["country"], df["country"],
                           df["fthg"].astype(int), df["ftag"].astype(int),
                           [False] * len(df), [0] * len(df), strict=True))}


def _assert_before(available: pd.Series, as_of: pd.Timestamp, what: str) -> None:
    """Vectorised ``assert_available``: every row available strictly before ``as_of``."""
    if available.isna().any():
        raise LookaheadError(f"{what}: missing availability times")
    late = available >= as_of
    if late.any():
        raise LookaheadError(f"{int(late.sum())} {what} available at or after {as_of} "
                             f"(latest {available[late].max()})")


def _merged_events(dom: dict, n_dom: int, train: pd.DataFrame, as_of: pd.Timestamp,
                   path: str) -> list[tuple]:
    """Domestic rows before ``as_of`` plus CL training rows, ordered by (availability, kickoff,
    fixture id): the order in which the results arrived. Cached per anchor and training set."""
    cl = train.sort_values(["result_available_utc", "kickoff_utc", "fixture_id"])
    cl_ev = list(zip(cl["fixture_id"], cl["season"], cl["home_team_id"], cl["away_team_id"],
                     cl["home_assoc"], cl["away_assoc"], cl["fthg"].astype(int),
                     cl["ftag"].astype(int), cl["neutral"].astype(bool), [1] * len(cl),
                     strict=True))
    key = (path, dom["key"], n_dom, as_of, tuple(cl_ev),
           tuple(cl["result_available_utc"]), tuple(cl["kickoff_utc"]))
    cached = _EVENTS_CACHE.get(key)
    if cached is not None:
        return cached
    keys = np.concatenate([dom["avail"][:n_dom],
                           cl["result_available_utc"].to_numpy("datetime64[ns]")])
    kick = np.concatenate([dom["frame"]["kickoff_utc"].to_numpy("datetime64[ns]")[:n_dom],
                           cl["kickoff_utc"].to_numpy("datetime64[ns]")])
    kick = np.where(np.isnat(kick), keys, kick)
    evs = dom["ev"][:n_dom] + cl_ev
    fids = np.array([e[0] for e in evs], dtype=object)
    order = np.lexsort((fids, kick.astype("int64"), keys.astype("int64")))
    events = [evs[i] for i in order]
    _EVENTS_CACHE.clear()
    _EVENTS_CACHE[key] = events
    return events


class _State:
    def __init__(self):
        self.r: dict[str, float] = {}
        self.league: dict[str, str] = {}  # covered league country of a domestic club
        self.assoc: dict[str, str] = {}
        self.last_cl: dict[str, int] = {}
        self.active: dict[str, set] = defaultdict(set)
        self.prev_active: dict[str, set] = defaultdict(set)
        self.promoted: dict[str, float] = {}
        self.delta: dict[str, float] = defaultdict(float)
        self.season: str | None = None
        self.idx = -1
        self.done: list = []  # event keys processed, in order
        self.cl_d: dict[str, float] = {}

    def copy(self) -> _State:
        s = _State()
        s.r, s.league, s.assoc, s.last_cl = dict(self.r), dict(self.league), dict(self.assoc), \
            dict(self.last_cl)
        s.active = defaultdict(set, {k: set(v) for k, v in self.active.items()})
        s.prev_active = defaultdict(set, {k: set(v) for k, v in self.prev_active.items()})
        s.promoted, s.delta = dict(self.promoted), defaultdict(float, self.delta)
        s.season, s.idx = self.season, self.idx  # event log and CL diffs are not copied
        return s


class GlobalEloModel(EloModel):
    name = "elo_global"

    def __init__(self, cfg: GlobalEloConfig | None = None, *, use_cache: bool = True,
                 domestic_content: bytes | None = None, **kw):
        self.gcfg = cfg or GlobalEloConfig(**kw)
        c = self.gcfg
        super().__init__(EloConfig(k=c.k_cl, hfa=c.hfa_cl, season_regression=c.season_regression,
                                   goal_window_days=c.goal_window_days,
                                   goal_half_life_days=c.goal_half_life_days,
                                   safeguards=c.safeguards))
        self.use_cache = use_cache
        self.state: _State | None = None
        self.as_of: pd.Timestamp | None = None
        self.domestic_used: pd.DataFrame | None = None
        self.domestic_content = domestic_content

    def config(self) -> dict:
        d = {"model": self.name, **asdict(self.gcfg)}
        if d["domestic_path"] is None:
            d.pop("domestic_path")
        return d

    @property
    def domestic_path(self) -> Path:
        if self.gcfg.domestic_path:
            return Path(self.gcfg.domestic_path)
        env = os.environ.get("NOTADEGEN_DATA_DIR")  # same data folder as the CLI and app
        return Path(env) / "cl" / "domestic_matches.csv" if env else DEFAULT_DOMESTIC_PATH

    # -- rating helpers --
    def _eff(self, s: _State, t: str) -> float:
        r = s.r[t]
        if self.gcfg.offset_k is not None and t in s.league:
            r += s.delta[s.league[t]]
        return r

    @staticmethod
    def _pool(s: _State) -> list[str]:
        return [t for t, i in s.last_cl.items() if s.idx - i <= ASSOC_LOOKBACK_SEASONS]

    def _prior(self, s: _State, assoc: str | None) -> float:
        """elo_cl association prior on the effective scale (CL pool of the last seasons)."""
        pool = self._pool(s)
        if pool:
            mean_all = float(np.mean([self._eff(s, t) for t in pool]))
        elif s.r:
            mean_all = float(np.mean(list(s.r.values())))
        else:
            return 1500.0
        base = mean_all + self.gcfg.newcomer_offset
        if self.gcfg.assoc_weight is None or assoc is None:
            return base
        peers = [self._eff(s, t) for t in pool if s.assoc.get(t) == assoc]
        if not peers:
            return base
        n = len(peers)
        return base + n / (n + self.gcfg.assoc_weight) * (float(np.mean(peers)) - mean_all)

    def _boundary(self, s: _State, season: str) -> None:
        c = self.gcfg
        if s.season is not None and s.r:
            in_league = set()
            for lg, clubs in s.active.items():
                if not clubs:
                    continue
                mean = float(np.mean([s.r[t] for t in clubs]))
                for t in clubs:
                    s.r[t] += c.season_regression * (mean - s.r[t])
                in_league |= clubs
                s.promoted[lg] = float(np.mean(sorted(s.r[t] for t in clubs)[:3]))
            pool = [t for t, i in s.last_cl.items() if s.idx - i <= ASSOC_LOOKBACK_SEASONS
                    and t not in in_league]
            if pool:
                mean = float(np.mean([s.r[t] for t in pool]))
                for t in pool:
                    s.r[t] += c.season_regression * (mean - s.r[t])
            for lg in list(s.delta):
                s.delta[lg] *= 1.0 - c.offset_regression
            s.prev_active = defaultdict(set, {k: v for k, v in s.active.items() if v})
            s.active = defaultdict(set)
        s.season, s.idx = season, s.idx + 1

    def _step(self, s: _State, ev: tuple) -> None:
        fid, season, h, a, ha, aa, x, y, neutral, is_cl = ev
        c = self.gcfg
        if s.season is None or season > s.season:
            self._boundary(s, season)
        if is_cl:
            for t, asc in ((h, ha), (a, aa)):
                if t not in s.r:
                    s.r[t] = self._prior(s, asc)
                s.assoc[t] = asc
                s.last_cl[t] = s.idx
            diff = self._eff(s, h) + (0.0 if neutral else c.hfa_cl) - self._eff(s, a)
            s.cl_d[fid] = diff / 400.0
            k = c.k_cl
        else:
            lg = ha  # the league's association code
            for t in (h, a):
                if t not in s.r:
                    if s.prev_active.get(lg) and lg in s.promoted:
                        s.r[t] = s.promoted[lg]
                    elif not self._pool(s):  # no CL history yet: leagues start level
                        s.r[t] = 1500.0
                    else:
                        s.r[t] = self._prior(s, lg) + c.entry_offset
                s.league[t] = lg
                s.assoc.setdefault(t, lg)
                s.active[lg].add(t)
            diff = s.r[h] + c.hfa_dom - s.r[a]
            k = c.k_dom
        expected = 1.0 / (1.0 + 10 ** (-diff / 400.0))
        score = 1.0 if x > y else 0.5 if x == y else 0.0
        step = _gd_mult(int(x - y)) * (score - expected)
        s.r[h] += k * step
        s.r[a] -= k * step
        if is_cl and c.offset_k is not None:
            lh, la_ = s.league.get(h), s.league.get(a)
            if lh != la_:
                if lh is not None:
                    s.delta[lh] += c.offset_k * step
                if la_ is not None:
                    s.delta[la_] -= c.offset_k * step
        s.done.append(ev)

    # -- fit / predict --
    def fit(self, train: pd.DataFrame, as_of: pd.Timestamp) -> GlobalEloModel:
        self.as_of = pd.Timestamp(as_of)
        return super().fit(train, as_of)

    def replay(self, train: pd.DataFrame) -> np.ndarray:
        if self.as_of is None:
            raise RuntimeError("replay needs fit(train, as_of)")
        as_of = self.as_of
        _assert_before(train["result_available_utc"], as_of, "CL training rows")
        if self.domestic_content is None:
            dom = _domestic_events(self.domestic_path)
        else:
            frame = read_domestic_csv(BytesIO(self.domestic_content)).dropna(
                subset=["fthg", "ftag", "result_available_utc"])
            frame = frame.sort_values(["result_available_utc", "kickoff_utc", "fixture_id"])
            dom = {**_events_from_domestic(frame.reset_index(drop=True)),
                   "key": hashlib.sha256(self.domestic_content).hexdigest()}
        n_dom = int(np.searchsorted(dom["avail"], as_of.to_datetime64(), side="left"))
        max_age = self.gcfg.max_domestic_age_days
        last = pd.Timestamp(dom["avail"][n_dom - 1], tz="UTC") if n_dom else None
        if self.domestic_content is not None and last is None:
            raise DomesticDataStale("elo_global: no domestic results were available before cutoff")
        if max_age is not None and last is not None and as_of - last > pd.Timedelta(days=max_age):
            raise DomesticDataStale(
                f"elo_global: newest domestic result is from {last:%Y-%m-%d}, more than "
                f"{max_age} days before {as_of:%Y-%m-%d}. Rerunning `cl-ingest-domestic` only "
                "helps if its source has newer results; the pinned openfootball/football.json "
                "commit (and, at the 2026-12-10 check, its newest commit) ends on 2026-09-20, "
                "so this needs a newer domestic source (planned for v1.1)")
        self.domestic_used = dom["frame"].iloc[:n_dom]
        _assert_before(self.domestic_used["result_available_utc"], as_of, "domestic rows")
        if n_dom < len(dom["avail"]) and dom["avail"][n_dom] < as_of.to_datetime64():
            raise LookaheadError("domestic frame not sorted by availability")
        events = _merged_events(dom, n_dom, train, as_of, str(self.domestic_path))
        ckey = (tuple(sorted(asdict(self.gcfg).items())), str(self.domestic_path))
        cached = _REPLAY_CACHE.get(ckey) if self.use_cache else None
        if cached is not None and len(cached.done) <= len(events) \
                and events[:len(cached.done)] == cached.done:
            s = cached.copy()
            s.done = list(cached.done)
            s.cl_d = dict(cached.cl_d)
        else:
            s = _State()
        for ev in events[len(s.done):]:
            self._step(s, ev)
        if self.use_cache:
            with _REPLAY_CACHE_LOCK:
                _REPLAY_CACHE.pop(ckey, None)
                if len(_REPLAY_CACHE) >= 256:
                    _REPLAY_CACHE.pop(next(iter(_REPLAY_CACHE)))
                _REPLAY_CACHE[ckey] = s
        d_pre = np.array([s.cl_d[f] for f in train["fixture_id"]], float)
        self.state = s.copy() if self.use_cache else s
        self._season = s.season
        return d_pre

    def _fixture_ratings(self, fixtures: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
        out = []
        for team_col, assoc_col in (("home_team_id", "home_assoc"),
                                    ("away_team_id", "away_assoc")):
            vals = []
            for season, t, asc in zip(fixtures["season"], fixtures[team_col],
                                      fixtures[assoc_col], strict=True):
                s = self.state
                if s.season is not None and season > s.season:
                    s = s.copy()
                    self._boundary(s, season)
                vals.append(self._eff(s, t) if t in s.r else self._prior(s, asc))
            out.append(np.asarray(vals, float))
        return out[0], out[1]

    def rates(self, fixtures: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
        if self.coef is None or self.state is None:
            raise RuntimeError("model not fitted")
        rh, ra = self._fixture_ratings(fixtures)
        neutral = fixtures["neutral"].astype(bool).to_numpy() if "neutral" in fixtures else \
            np.zeros(len(fixtures), bool)
        d = (rh + np.where(neutral, 0.0, self.gcfg.hfa_cl) - ra) / 400.0
        b0, b1, c0, c1 = self.coef
        return np.exp(b0 + b1 * d), np.exp(c0 + c1 * d)


def build_global_elo(cfg: dict, *, domestic_content: bytes | None = None) -> GlobalEloModel:
    cfg = {k: v for k, v in cfg.items() if k not in ("model", "label", "version")}
    return GlobalEloModel(GlobalEloConfig(**cfg), domestic_content=domestic_content)
