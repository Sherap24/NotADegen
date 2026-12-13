"""M1 build: raw snapshots -> parsed source rows -> reconciled canonical tables -> hashes.

The build is a pure function of the input snapshots (their bytes and recorded observation
times), so rebuilding from the same snapshots reproduces every table byte for byte. The
*content* hash leaves out retrieval times, so two machines that fetch the same pinned commits get
the same content hash.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime

from notadegen import __version__, ids
from notadegen.ingest.openfootball import ParseResult, TeamResolver, normalize_team_name
from notadegen.ingest.openfootball import parse_matches as parse_json
from notadegen.ingest.openfootball_txt import parse_league_txt
from notadegen.ingest.sources import COMPETITION_KEY, KICKOFF_TZ, SourceFile, ref_of
from notadegen.quality import (
    ReconcileStats,
    check_league_season,
    issue,
    reconcile_season,
)
from notadegen.schema import SCHEMA_VERSION, TABLES_BY_NAME
from notadegen.snapshots import Snapshot
from notadegen.timeutil import require_utc

COMPETITION_ID = ids.make_id("competition", COMPETITION_KEY)
BUILT_TABLES = ("competition", "season", "team", "provider_mapping", "fixture", "result",
                "snapshot", "data_issue")


@dataclass(frozen=True)
class LeagueProfile:
    key: str
    name: str
    country: str
    timezone: str
    expected_teams: int

    @property
    def competition_id(self) -> str:
        return ids.make_id("competition", self.key)

    def season_id(self, label: str) -> str:
        return ids.make_id("season", f"{self.key}|{label}")


PREMIER_LEAGUE = LeagueProfile(COMPETITION_KEY, "Premier League", "ENG", KICKOFF_TZ, 20)


def season_id_for(label: str) -> str:
    return PREMIER_LEAGUE.season_id(label)


@dataclass
class BuildResult:
    tables: dict[str, list[dict]]
    stats: dict[str, ReconcileStats] = field(default_factory=dict)
    table_hashes: dict[str, str] = field(default_factory=dict)
    content_hash: str = ""
    full_hash: str = ""
    snapshot_ids: list[str] = field(default_factory=list)
    source_refs: dict[str, str] = field(default_factory=dict)

    def ingest_run_row(self, started_at_utc: datetime) -> dict:
        return {
            "run_id": hashlib.sha256(
                f"{started_at_utc.isoformat()}|{self.content_hash}".encode()).hexdigest()[:24],
            "started_at_utc": require_utc(started_at_utc),
            "snapshot_ids": json.dumps(self.snapshot_ids),
            "source_refs": json.dumps(self.source_refs, sort_keys=True),
            "content_hash": self.content_hash,
            "table_hashes": json.dumps(self.table_hashes, sort_keys=True),
            "code_version": __version__,
        }


def _canon(v):
    if isinstance(v, datetime):
        return require_utc(v).isoformat()
    if isinstance(v, date):
        return v.isoformat()
    return v


def table_hash(name: str, rows: list[dict], *, exclude: tuple[str, ...] = ()) -> str:
    cols = [c.name for c in TABLES_BY_NAME[name].all_columns() if c.name not in exclude]
    pk = TABLES_BY_NAME[name].primary_key
    ordered = sorted(rows, key=lambda r: tuple(str(r.get(k)) for k in pk))
    h = hashlib.sha256()
    h.update(json.dumps(cols).encode())
    for r in ordered:
        h.update(json.dumps([_canon(r.get(c)) for c in cols], ensure_ascii=False).encode())
        h.update(b"\n")
    return h.hexdigest()


def _snapshot_row(s: Snapshot) -> dict:
    return {"snapshot_id": s.snapshot_id, "source_url": s.source_url,
            "observed_at_utc": s.observed_at_utc, "published_at_utc": s.published_at_utc,
            "event_time_utc": s.event_time_utc, "bytes": s.bytes, "raw_path": s.raw_path,
            "content_type": s.content_type, "is_synthetic": s.is_synthetic}


def build(pairs: list[tuple[SourceFile, bytes, Snapshot]], *,
          profile: LeagueProfile = PREMIER_LEAGUE,
          team_overrides: dict[str, str] | None = None) -> BuildResult:
    """Build canonical tables from (source file, raw bytes, snapshot) triples."""
    resolvers = {"openfootball-txt": TeamResolver(provider="openfootball-txt"),
                 "openfootball": TeamResolver(overrides=team_overrides or {})}
    parsed: dict[str, dict[str, tuple[ParseResult, Snapshot]]] = defaultdict(dict)
    tables: dict[str, list[dict]] = {t: [] for t in BUILT_TABLES}
    issues: list[dict] = []
    refs: dict[str, str] = {}
    for sf, raw, snap in sorted(pairs, key=lambda p: (p[0].season_label, p[0].kind)):
        sid = profile.season_id(sf.season_label)
        common = {"competition_id": profile.competition_id, "season_id": sid,
                  "kickoff_tz": profile.timezone,
                  "snapshot": snap, "resolver": resolvers[sf.provider]}
        if sf.kind == "txt":
            pr = parse_league_txt(raw, **common)
        else:
            pr = parse_json(raw, **common, key_round=False)
        for text in pr.issues:
            sev = "error" if "invalid" in text else "warning"
            issues.append(issue(f"parse_{sf.kind}", sev, f"{sf.season_label}: {text}",
                                season_id=sid))
        parsed[sf.season_label][sf.kind] = (pr, snap)
        tables["fixture"].extend(pr.fixtures)
        tables["result"].extend(pr.results)
        tables["snapshot"].append(_snapshot_row(snap))
        refs[sf.repo] = ref_of(snap)

    stats: dict[str, ReconcileStats] = {}
    for label, by_kind in sorted(parsed.items()):
        sid = profile.season_id(label)
        primary = by_kind.get("txt") or by_kind.get("json")
        secondary = by_kind.get("json") if "txt" in by_kind else None
        observed = max(s.observed_at_utc for _, s in by_kind.values())
        sb = reconcile_season(primary[0], secondary[0] if secondary else None, season_id=sid,
                              tz=profile.timezone, retrieved_at_utc=observed,
                              schema_version=SCHEMA_VERSION)
        stats[sid] = sb.stats
        issues.extend(sb.issues)
        excluded = {i["fixture_id"] for i in sb.issues if i["severity"] == "error"}
        rec_results = [r for r in sb.results if r["fixture_id"] not in excluded]
        tables["fixture"].extend(sb.fixtures)
        league = check_league_season(sb.fixtures, rec_results, season_id=sid, label=label,
                                     expected_teams=profile.expected_teams)
        issues.extend(league)
        dup = {i["fixture_id"] for i in league if i["check_name"].startswith("duplicate")}
        rec_results = [r for r in rec_results if r["fixture_id"] not in dup]
        tables["result"].extend(rec_results)
        dates = [f["kickoff_date_local"] for f in sb.fixtures]
        tables["season"].append({"season_id": sid, "competition_id": profile.competition_id,
                                 "label": label, "start_date": min(dates),
                                 "end_date": max(dates), "format": "double_round_robin"})

    tables["competition"].append({"competition_id": profile.competition_id, "name": profile.name,
                                  "country": profile.country, "kind": "league", "gender": "men"})
    names: dict[str, str] = {}
    for res in resolvers.values():
        for provider_name, tid in sorted(res.mappings.items()):
            names.setdefault(tid, normalize_team_name(provider_name)[0])
        tables["provider_mapping"].extend(res.mapping_rows())
    tables["team"] = [{"team_id": t, "canonical_name": n, "country": profile.country}
                      for t, n in sorted(names.items())]
    tables["data_issue"] = list({i["issue_id"]: i for i in issues}.values())

    out = BuildResult(tables=tables, stats=stats, source_refs=refs,
                      snapshot_ids=sorted({s["snapshot_id"] for s in tables["snapshot"]}))
    full = hashlib.sha256()
    content = hashlib.sha256()
    for name in BUILT_TABLES:
        excl = ("retrieved_at_utc", "observed_at_utc", "source_url")
        out.table_hashes[name] = table_hash(name, tables[name], exclude=excl)
        content.update(f"{name}:{out.table_hashes[name]}".encode())
        full.update(f"{name}:{table_hash(name, tables[name])}".encode())
    out.content_hash, out.full_hash = content.hexdigest(), full.hexdigest()
    return out
