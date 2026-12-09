"""Parser for openfootball ``football.json`` match files (CC0).

Observed in real samples on 2026-12-09 (see docs/data_sources.md):
* ``score`` is a dict ``{"ht": [h, a], "ft": [h, a], "et": [...], "p": [...]}``, a bare list
  ``[h, a]`` (full time only), or absent for unplayed fixtures.
* ``time`` is local kickoff time without a zone.
* Club names change form between seasons ("Tottenham Hotspur" vs "Tottenham Hotspur FC"), and
  UCL names carry a country code ("Arsenal FC (ENG)").
* The UCL 2024/25 JSON stores some shoot-outs as a tie (``"p": [4, 4]``) while the matching
  football.txt says 1-4; shoot-outs are therefore validated, not trusted.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date

from notadegen import ids
from notadegen.schema import SCHEMA_VERSION
from notadegen.snapshots import Snapshot
from notadegen.timeutil import local_to_utc

SOURCE = "openfootball"
_COUNTRY_SUFFIX = re.compile(r"\s*\(([A-Z]{3})\)\s*$")
_CLUB_AFFIXES = re.compile(r"^(AFC|FC)\s+|\s+(FC|AFC)$")


def normalize_team_name(name: str) -> tuple[str, str | None]:
    """Return (normalized name, country code or None). Conservative: strips only FC/AFC affixes
    and a trailing '(XXX)' country code. Anything else must go through provider_mapping."""
    country = None
    m = _COUNTRY_SUFFIX.search(name)
    if m:
        country = m.group(1)
        name = name[: m.start()]
    name = _CLUB_AFFIXES.sub("", name.strip()).strip()
    return name, country


@dataclass
class TeamResolver:
    """Maps provider team strings to stable team IDs and records every mapping used."""

    overrides: dict[str, str] = field(default_factory=dict)  # provider string -> canonical key
    provider: str = SOURCE
    mappings: dict[str, str] = field(default_factory=dict)  # provider string -> team_id

    def resolve(self, provider_name: str) -> str:
        if provider_name not in self.mappings:
            key = self.overrides.get(provider_name)
            if key is None:
                key = ids.slugify(normalize_team_name(provider_name)[0])
            self.mappings[provider_name] = ids.make_id("team", key)
        return self.mappings[provider_name]

    def mapping_rows(self) -> list[dict]:
        return [
            {"entity_type": "team", "internal_id": tid, "provider": self.provider,
             "provider_key": name,
             "valid_from": None, "valid_to": None}
            for name, tid in sorted(self.mappings.items())
        ]


@dataclass
class ParseResult:
    fixtures: list[dict]
    results: list[dict]
    issues: list[str]


def _phases(score) -> dict[str, list[int]]:
    if score is None:
        return {}
    if isinstance(score, list):
        return {"FT": score}
    out = {}
    for src, phase in (("ht", "HT"), ("ft", "FT"), ("et", "AET"), ("p", "PEN")):
        if score.get(src) is not None:
            out[phase] = score[src]
    return out


def parse_matches(
    raw: bytes,
    *,
    competition_id: str,
    season_id: str,
    kickoff_tz: str,
    snapshot: Snapshot,
    resolver: TeamResolver,
    key_round: bool = True,
) -> ParseResult:
    """Parse one football.json file. ``key_round=False`` for leagues, where a (season, home,
    away) pair is unique and the round label must not change a fixture's ID."""
    doc = json.loads(raw)
    fixtures, results, issues = [], [], []
    prov = {
        "source": SOURCE,
        "snapshot_id": snapshot.snapshot_id,
        "retrieved_at_utc": snapshot.observed_at_utc,
        "schema_version": SCHEMA_VERSION,
    }
    for i, m in enumerate(doc.get("matches", [])):
        home = resolver.resolve(m["team1"])
        away = resolver.resolve(m["team2"])
        # Round is part of the key: in cups the same home/away pair can meet twice in a season
        # (league phase, then knockout). A postponed match keeps its round, so its ID is stable.
        fixture_id = ids.make_id(
            "fixture", ids.fixture_key(competition_id, season_id, home, away,
                            m.get("round") if key_round else None)
        )
        day = date.fromisoformat(m["date"])
        hhmm = m.get("time") or None
        phases = _phases(m.get("score"))
        status = "played" if "FT" in phases else "scheduled"
        fixtures.append({
            "fixture_id": fixture_id, "competition_id": competition_id, "season_id": season_id,
            "stage": None, "round": m.get("round"), "leg": None,
            "home_team_id": home, "away_team_id": away, "neutral_venue": False,
            "kickoff_utc": local_to_utc(day, hhmm, kickoff_tz),
            "kickoff_date_local": day, "kickoff_time_local": hhmm, "kickoff_tz": kickoff_tz,
            "kickoff_time_known": hhmm is not None, "status": status,
            "original_date_local": None, **prov,
        })
        problems = _validate(i, m, phases)
        issues.extend(problems)
        if any("invalid" in p for p in problems):
            continue  # never load a malformed score
        for phase, (hg, ag) in phases.items():
            results.append({"fixture_id": fixture_id, "phase": phase,
                            "home_goals": hg, "away_goals": ag, **prov})
    return ParseResult(fixtures, results, issues)


def _validate(i: int, m: dict, phases: dict[str, list[int]]) -> list[str]:
    where = f"match {i} ({m.get('date')} {m.get('team1')} v {m.get('team2')})"
    out = []
    for phase, score in phases.items():
        if (not isinstance(score, list) or len(score) != 2
                or any(isinstance(g, bool) or not isinstance(g, int) or g < 0 for g in score)):
            out.append(f"{where}: invalid {phase} score {score}")
    if out:
        return out
    if "PEN" in phases:
        if "AET" not in phases:
            out.append(f"{where}: penalties without extra time")
        if phases["PEN"][0] == phases["PEN"][1]:
            out.append(f"{where}: shoot-out recorded as a tie {phases['PEN']}")
    if "AET" in phases and "FT" in phases:
        if any(e < f for e, f in zip(phases["AET"], phases["FT"], strict=True)):
            out.append(f"{where}: extra-time score lower than full time")
    if "HT" in phases and "FT" in phases:
        if any(h > f for h, f in zip(phases["HT"], phases["FT"], strict=True)):
            out.append(f"{where}: half-time score higher than full time")
    return out
