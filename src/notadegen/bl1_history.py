"""Offline BL1 pilot over the completed seasons in the pinned openfootball tree."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from collections import defaultdict
from datetime import date, datetime, time
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

from notadegen import ids
from notadegen.ingest.openfootball import TeamResolver, normalize_team_name
from notadegen.ingest.sources import (
    FOOTBALL_JSON,
    PINNED_REFS,
    SourceFile,
    raw_url,
    season_dir,
    season_label,
)
from notadegen.pipeline import LeagueProfile, build
from notadegen.quality import RECONCILED, coverage_rows, issue
from notadegen.snapshots import Snapshot, SnapshotStore
from notadegen.timeutil import utc_now

BL1 = LeagueProfile("de.1", "Bundesliga", "GER", "Europe/Berlin", 18)
FIRST_SEASON, LAST_SEASON = 2010, 2025
EXPECTED_FIXTURES = BL1.expected_teams * (BL1.expected_teams - 1)
REVISION = PINNED_REFS[FOOTBALL_JSON]
ALIASES = Path(__file__).resolve().parents[2] / "config" / "team_aliases_domestic_cl.json"
# Other exact provider spellings reviewed at the pinned revision. Alias spellings are taken
# from the existing domestic Elo review so the canonical team keys agree across products.
CLUBS = {
    "1. FC Heidenheim 1846", "1. FC Kaiserslautern", "1. FC Köln", "1. FC Nürnberg",
    "1. FSV Mainz 05", "Arminia Bielefeld", "Eintracht Braunschweig", "FC Augsburg",
    "FC Ingolstadt 04", "FC St. Pauli 1910", "Fortuna Düsseldorf", "Hamburger SV",
    "Hannover 96", "Hertha BSC", "Holstein Kiel", "SC Freiburg", "SC Paderborn 07",
    "SV Darmstadt 98", "SV Werder Bremen", "SpVgg Greuther Fürth 1903", "VfL Bochum 1848",
}


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _json(value: object) -> bytes:
    return (json.dumps(value, sort_keys=True, ensure_ascii=False, default=_iso) + "\n").encode()


def _iso(value: date) -> str:
    return value.isoformat()


def _source(year: int) -> SourceFile:
    return SourceFile(FOOTBALL_JSON, f"{season_dir(year)}/{BL1.key}.json",
                      season_label(year), "json")


def _blob(repo: Path, path: str) -> bytes:
    # Disable replacement objects and partial clone fetches. HEAD and the worktree are irrelevant.
    env = {**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_NO_REPLACE_OBJECTS": "1"}
    proc = subprocess.run(
        ["git", "-C", str(repo.resolve()), "cat-file", "blob", f"{REVISION}:{path}"],
        env=env, capture_output=True, timeout=30, check=False,
    )
    if proc.returncode:
        raise ValueError(f"missing pinned input {REVISION}:{path}: "
                         f"{proc.stderr.decode(errors='replace').strip()}")
    return proc.stdout


def _identity_rules() -> dict[str, str]:
    league = json.loads(ALIASES.read_bytes())["leagues"][BL1.key]
    names = {name: name for name in CLUBS}
    names.update(league["to_cl"])
    names.update(league["renames"])
    return {raw: ids.slugify(normalize_team_name(canonical)[0])
            for raw, canonical in names.items()}


def _source_issues(raw: bytes, year: int, overrides: dict[str, str]) -> list[dict]:
    label = season_label(year)
    sid = BL1.season_id(label)
    matches = json.loads(raw)["matches"]
    if not isinstance(matches, list):
        raise ValueError("matches must be a list")
    if not matches:
        return [issue("league_fixtures", "error",
                      f"{label}: 0 fixtures, expected {EXPECTED_FIXTURES}",
                      season_id=sid)]
    issues = []
    zone = ZoneInfo(BL1.timezone)
    for index, match in enumerate(matches, 1):
        try:
            day = date.fromisoformat(match["date"])
            clock = match.get("time")
            if clock is not None and not isinstance(clock, str):
                raise ValueError("kickoff time must be a string or null")
            if clock:
                hour, minute = map(int, clock.strip().split(":"))
                local = datetime.combine(day, time(hour, minute), zone)
                if local.utcoffset() != local.replace(fold=1).utcoffset():
                    raise ValueError(f"ambiguous or nonexistent {BL1.timezone} kickoff "
                                     f"{day} {clock}")
            score = match.get("score")
            if score is not None and not isinstance(score, (dict, list)):
                raise ValueError("score must be an object, array or null")
        except (ValueError, KeyError, TypeError) as exc:
            issues.append(issue("match_input", "error", f"{label}: match {index}: {exc}",
                                season_id=sid))

    names = {m[k] for m in matches for k in ("team1", "team2")}
    if any(not isinstance(name, str) for name in names):
        raise ValueError("team names must be strings")
    issues.extend(issue("unresolved_team", "error", f"{label}: {name!r}", season_id=sid)
                  for name in sorted(names - overrides.keys()))
    resolver = TeamResolver(overrides=overrides)
    by_id = defaultdict(list)
    for name in sorted(names & overrides.keys()):
        by_id[resolver.resolve(name)].append(name)
    for tid, spellings in sorted(by_id.items()):
        if len(spellings) > 1:
            issues.append(issue("team_collision", "error", f"{label}: {spellings} share {tid}",
                                season_id=sid))
    return issues


def _audit(tables: dict, stats: dict, years: range) -> tuple[list[dict], list[dict]]:
    # For this completed-season profile, parser warnings about inconsistent score phases
    # are integrity errors. Missing HT and time are reported by the shared quality checks.
    issues = [
        issue(i["check_name"], "error", i["detail"], season_id=i["season_id"])
        if i["check_name"] == "parse_json" and i["severity"] != "error" else i
        for i in tables["data_issue"]
    ]

    scores = defaultdict(set)
    for result in tables["result"]:
        if result["source"] != RECONCILED:
            key = result["fixture_id"], result["phase"]
            scores[key].add((result["home_goals"], result["away_goals"]))
    raw_fixtures = {f["fixture_id"]: f for f in tables["fixture"] if f["source"] != RECONCILED}
    for (fid, phase), values in sorted(scores.items()):
        if len(values) > 1:
            issues.append(issue("score_conflict", "error", f"{phase} scores {sorted(values)}",
                                season_id=raw_fixtures[fid]["season_id"], fixture_id=fid))
        if phase not in {"FT", "HT"}:
            issues.append(issue("unexpected_score_phase", "error", phase,
                                season_id=raw_fixtures[fid]["season_id"], fixture_id=fid))

    fixtures = defaultdict(list)
    for f in raw_fixtures.values():
        fixtures[f["season_id"]].append(f)
    for year in years:
        label = season_label(year)
        sid = BL1.season_id(label)
        start, end = date(year, 7, 1), date(year + 1, 7, 1)
        fs = fixtures[sid]
        for f in fs:
            fid = f["fixture_id"]
            if not start <= f["kickoff_date_local"] < end:
                issues.append(issue("season_date", "error", f"{label}: {f['kickoff_date_local']}",
                                    season_id=sid, fixture_id=fid))
            if f["home_team_id"] == f["away_team_id"]:
                issues.append(issue("self_fixture", "error", f"{label}: same club on both sides",
                                    season_id=sid, fixture_id=fid))
            if (fid, "FT") not in scores:
                issues.append(issue("result_gap", "error", f"{label}: missing full-time score",
                                    season_id=sid, fixture_id=fid))
    tables["data_issue"] = issues
    coverage = coverage_rows(tables, stats, date(LAST_SEASON + 1, 7, 1))
    by_label = {row["season"]: row for row in coverage}
    for year in years:
        label = season_label(year)
        row = by_label.setdefault(label, {"season": label, "fixtures": 0, "results_ft": 0})
        fs = fixtures[BL1.season_id(label)]
        row["teams"] = len({f[k] for f in fs for k in ("home_team_id", "away_team_id")})
        row["expected_teams"] = BL1.expected_teams
        row["expected_fixtures"] = EXPECTED_FIXTURES
        row["expected_results_ft"] = EXPECTED_FIXTURES
    return list(by_label.values()), issues


def _output(tables: dict) -> bytes:
    # Observation time belongs to the manifest. Canonical content is reproducible even
    # when acquired again. Source rows are retained as immutable raw snapshots.
    out = {}
    for name in ("competition", "season", "team", "provider_mapping", "fixture", "result"):
        out[name] = [
            {k: v for k, v in row.items() if k != "retrieved_at_utc"}
            for row in tables[name]
            if name not in {"fixture", "result"} or row["source"] == RECONCILED
        ]
    return _json(out)


def build_history(repo: Path, root: Path, first: int, last: int) -> dict:
    """Audit local Git blobs and publish only a complete accepted build."""
    if not FIRST_SEASON <= first <= last <= LAST_SEASON:
        raise ValueError(f"expected season range within {FIRST_SEASON}–{LAST_SEASON}")
    years = range(first, last + 1)
    license_bytes = _blob(repo, "LICENSE.md")
    if not license_bytes.startswith(b"CC0 1.0 Universal"):
        raise ValueError("pinned source license does not match CC0 1.0")
    overrides = _identity_rules()
    root.mkdir(parents=True, exist_ok=True)
    # Reserve a unique bundle path up front. Only current.json makes a bundle visible
    # to readers. Avoid renaming a populated directory, which Windows can deny.
    bundle = TemporaryDirectory(dir=root, prefix="bundle-", delete=False)
    candidate = Path(bundle.name)
    publishing = False
    try:
        store = SnapshotStore(candidate)
        inputs, pairs, issues = [], [], []
        for year in years:
            sf = _source(year)
            try:
                raw = _blob(repo, sf.path)
                issues.extend(_source_issues(raw, year, overrides))
            except (ValueError, KeyError, TypeError) as exc:
                issues.append(issue("source_input", "error", f"{sf.path}: {exc}",
                                    season_id=BL1.season_id(sf.season_label)))
                continue
            snap = store.save(raw, raw_url(sf.repo, REVISION, sf.path), utc_now(),
                              content_type="application/json")
            inputs.append({"path": sf.path, "season": sf.season_label,
                           "sha256": snap.snapshot_id, "snapshot": json.loads(snap.to_json())})
            pairs.append((sf, store.read(snap), snap))
        report = {
            "competition": "BL1", "profile_version": 1, "first_season": first, "last_season": last,
            "source_repo": FOOTBALL_JSON, "source_revision": REVISION, "license": "CC0-1.0",
            "license_sha256": _sha(license_bytes), "identity_sha256": _sha(_json(overrides)),
            "inputs": inputs,
        }
        if issues:
            return {**report, "accepted": False, "issues": issues}
        try:
            built = build(pairs, profile=BL1, team_overrides=overrides)
        except (ValueError, KeyError, TypeError) as exc:
            return {**report, "accepted": False,
                    "issues": [issue("parse_input", "error", str(exc))]}
        coverage, issues = _audit(built.tables, built.stats, years)
        accepted = all(i["severity"] != "error" for i in issues)
        report.update(accepted=accepted, coverage=coverage, issues=issues)
        if accepted:
            output = _output(built.tables)
            report["output_sha256"] = _sha(output)
            report["bundle"] = candidate.name
            (candidate / "LICENSE.md").write_bytes(license_bytes)
            publishing = True
            _publish(root, candidate, output, report)
        return report
    finally:
        if not publishing:
            bundle.cleanup()


def _publish(root: Path, candidate: Path, output: bytes, report: dict) -> None:
    # The bundle is immutable once published. A reader captures current.json once.
    # A crash before the final replace can leave an orphan bundle, but no partial current view.
    (candidate / "history.json").write_bytes(output)
    manifest = _json(report)
    (candidate / "manifest.json").write_bytes(manifest)
    pending = candidate / ".pending-current.json"
    pending.write_bytes(manifest)
    os.replace(pending, root / "current.json")


def audit_history(root: Path) -> dict:
    """Verify the published output and all accepted raw snapshots against their manifest."""
    manifest = (root / "current.json").read_bytes()
    report = json.loads(manifest)
    if not report["accepted"] or report["competition"] != "BL1":
        raise ValueError("current manifest is not an accepted BL1 build")
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", report["bundle"]):
        raise ValueError("invalid bundle name")
    bundle = root / report["bundle"]
    if (bundle / "manifest.json").read_bytes() != manifest:
        raise ValueError("published manifest differs from bundle manifest")
    if _sha((bundle / "history.json").read_bytes()) != report["output_sha256"]:
        raise ValueError("published output failed its hash check")
    if _sha((bundle / "LICENSE.md").read_bytes()) != report["license_sha256"]:
        raise ValueError("published license failed its hash check")
    if not (bundle / "raw").is_dir():
        raise ValueError("published raw snapshots are missing")
    store = SnapshotStore(bundle)
    first, last = report["first_season"], report["last_season"]
    if (type(first) is not int or type(last) is not int
            or not FIRST_SEASON <= first <= last <= LAST_SEASON):
        raise ValueError("invalid published season range")
    sources = [_source(year) for year in range(first, last + 1)]
    inputs = report["inputs"]
    if len(inputs) != len(sources):
        raise ValueError("published input inventory does not cover the declared seasons")
    revision = report["source_revision"]
    if report["source_repo"] != FOOTBALL_JSON or not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("invalid published source repository or revision")
    snapshots = []
    for sf, item in zip(sources, inputs, strict=True):
        if (item["path"], item["season"]) != (sf.path, sf.season_label):
            raise ValueError(f"published input inventory is missing or out of order at {sf.path}")
        snap = Snapshot.from_json(json.dumps(item["snapshot"]))
        digest = item["sha256"]
        if snap.snapshot_id != digest or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError(f"{sf.path}: inconsistent input hash")
        if (snap.source_url != raw_url(sf.repo, revision, sf.path)
                or snap.raw_path != f"raw.githubusercontent.com/{digest[:2]}/{digest}"):
            raise ValueError(f"{sf.path}: inconsistent snapshot location")
        if len(store.read(snap)) != snap.bytes:
            raise ValueError(f"{sf.path}: inconsistent snapshot size")
        snapshots.append(snap)
    if store.list() != snapshots:
        raise ValueError("published snapshot observations differ from the raw manifest")
    return report
